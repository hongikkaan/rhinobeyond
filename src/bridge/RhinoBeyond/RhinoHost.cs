using System.Diagnostics;
using System.Net.NetworkInformation;
using System.Text.Json;
using RhinoBeyond.Engine;
using Rhino;
using RuntimeEnvironment = RhinoBeyond.Engine.RuntimeEnvironment;
using EApplication = Eto.Forms.Application;

namespace RhinoBeyond;

internal sealed class RhinoHost : IDisposable
{
    const string Slots = SessionFiles.Slots;
    readonly string engine, commonData, discoveryPath;
    readonly string hostId = Guid.NewGuid().ToString("N");
    readonly string accessToken = Guid.NewGuid().ToString("N") + Guid.NewGuid().ToString("N");
    readonly string pipeName, startTicks;
    readonly int pid = Environment.ProcessId;
    readonly ControlPipe control;
    HostSession session = new();
    bool disposed;

    internal RhinoHost()
    {
        engine = RuntimeEnvironment.RuntimeDirectory(typeof(RhinoHost).Assembly.Location);
        commonData = RuntimeEnvironment.SlotDirectory(engine);
        if (!File.Exists(Path.Combine(engine, "mcp_server.py")))
            throw new InvalidOperationException("공용 Engine을 찾을 수 없습니다. Rhino 플러그인 위치를 확인하세요.");
        using var current = Process.GetCurrentProcess();
        startTicks = current.StartTime.ToUniversalTime().Ticks.ToString();
        pipeName = "RhinoBeyond-" + pid + "-" + hostId;
        var discovery = Path.Combine(RuntimeEnvironment.SourceRoot(engine), "beyond", "data", "hosts");
        Directory.CreateDirectory(discovery);
        discoveryPath = Path.Combine(discovery, hostId + ".json");
        control = new ControlPipe(pipeName, accessToken, Dispatch, OwnerDisconnected);
        try
        {
            PublishMenu();
            RhinoApp.AppSettingsChanged += SettingsChanged;
            RhinoDoc.ActiveDocumentChanged += DocumentChanged;
            RhinoDoc.EndSaveDocument += AfterSave;
            RhinoDoc.CloseDocument += BeforeClose;
            RhinoApp.Idle += AfterIdle;
        }
        catch { Dispose(); throw; }
    }

    static string Text(JsonElement value, string key) => value.GetProperty(key).GetString() ?? "";
    static void Save(string path, object value) => SessionFiles.WriteJson(path, value);

    internal void PublishMenu()
    {
        Guid[] modes;
        try {
            modes = Rhino.Display.DisplayModeDescription.GetDisplayModes()
                .Where(mode => mode.InMenu).Select(mode => mode.Id).Distinct().Order().ToArray();
        }
        catch (Exception ex) {
            modes = [];
            RhinoApp.WriteLine("RhinoBeyond display mode menu unavailable: " + ex.Message);
        }
        Save(discoveryPath, new { schema = "rhinobeyond-rhino-host", protocol = 1, host_id = hostId,
            pid, process_start_ticks = startTicks, pipe = pipeName, access_token = accessToken,
            display_mode_ids = modes });
    }

    void SettingsChanged(object? sender, EventArgs e)
    {
        if (disposed) return;
        try { PublishMenu(); }
        catch (Exception ex) { RhinoApp.WriteLine("RhinoBeyond display mode discovery: " + ex.Message); }
    }

    Task<object> OnUi(Func<object> action, CancellationToken cancellation = default)
    {
        var completion = new TaskCompletionSource<object>(TaskCreationOptions.RunContinuationsAsynchronously);
        var app = EApplication.Instance;
        if (app == null) { completion.SetException(new InvalidOperationException("Rhino UI unavailable.")); return completion.Task; }
        app.AsyncInvoke(() =>
        {
            if (cancellation.IsCancellationRequested) { completion.TrySetCanceled(cancellation); return; }
            try { completion.TrySetResult(action()); }
            catch (Exception ex) { completion.TrySetException(ex); }
        });
        return completion.Task;
    }

    async Task<object> Dispatch(JsonElement request, CancellationToken cancellation)
    {
        if (Text(request, "action") != "detach")
            return await OnUi(() => Handle(request), cancellation).ConfigureAwait(false);
        // Stop/accept completion is asynchronous; do not report a normal detach
        // as unconfirmed merely because the listener is finishing on another thread.
        for (int attempt = 0; attempt < 100; attempt++)
        {
            bool released = (bool)await OnUi(() => {
                if (session.Attached) session.Own(request);
                return Release();
            }, cancellation).ConfigureAwait(false);
            if (released) return new { detached = true };
            await Task.Delay(20, cancellation).ConfigureAwait(false);
        }
        throw new IOException("Native 작업 또는 worker 종료가 확인되지 않아 소유권을 유지합니다.");
    }

    async Task OwnerDisconnected(string token)
    {
        if (disposed) return;
        await OnUi(() =>
        {
            if (!disposed && session.Owns(token))
            {
                session.Invalidate(session.Busy ? "MCP 연결이 실행 중 끊겨 결과 확인이 필요합니다." : "MCP 연결 종료");
                Release();
            }
            return true;
        }).ConfigureAwait(false);
    }

    internal string StatusText() => session.StatusText();

    object Describe()
    {
        session.CheckDocument();
        // Background Rhino windows can skip RhinoApp.Idle; clear exited/invalid sessions on demand.
        if (session.NeedsCleanup && !session.Busy) Release();
        var doc = RhinoDoc.ActiveDoc;
        bool saved = doc != null && !string.IsNullOrWhiteSpace(doc.Path) && File.Exists(doc.Path);
        return new { host_id = hostId, pid, process_start_ticks = startTicks,
            model_path = saved ? SessionFiles.Canonical(doc!.Path) : null,
            document_serial = saved ? doc!.RuntimeSerialNumber.ToString() : null,
            supported_slots = Slots, state = session.State, reason = session.Problem, saved,
            modified = doc?.Modified, read_only = doc?.IsReadOnly };
    }

    object Handle(JsonElement request)
    {
        if (disposed) throw new ObjectDisposedException(nameof(RhinoHost));
        switch (Text(request, "action"))
        {
            case "describe": return Describe();
            case "attach": return Attach(request);
            case "status": session.Own(request); return Describe();
            case "worker":
                var owner = session;
                owner.Own(request);
                owner.RegisterWorker(request, pid, candidate =>
                {
                    if (disposed) return;
                    _ = OnUi(() =>
                    {
                        if (!disposed && ReferenceEquals(session, owner) && owner.IsWorker(candidate))
                        {
                            owner.Invalidate(owner.Busy ? "Worker가 실행 중 종료됐습니다. 결과를 확인하세요." : "Worker 종료");
                            owner.Release();
                        }
                        return true;
                    });
                });
                return new { registered = true };
            case "begin":
                session.Own(request);
                session.CheckDocument();
                session.Begin(request);
                return new { accepted = true };
            case "end":
                session.Own(request);
                session.End(request);
                return new { completed = true };
            case "fail":
                session.Own(request);
                session.Invalidate("요청 결과 확인 필요: " + Text(request, "reason"));
                return new { state = session.State, retained = true };
            default: throw new InvalidOperationException("지원하지 않는 RhinoBeyond 제어 요청입니다.");
        }
    }

    internal static bool Acquire(Mutex mutex, int milliseconds)
    {
        try { return mutex.WaitOne(milliseconds); }
        catch (AbandonedMutexException) { return true; }
    }

    static bool Listening(int port) => IPGlobalProperties.GetIPGlobalProperties().GetActiveTcpListeners().Any(x => x.Port == port);

    bool SlotAvailable(char slot)
    {
        if (Listening(5501 + Slots.IndexOf(slot))) return false;
        try
        {
            foreach (var r in SessionFiles.SlotRecords(commonData, slot))
            {
                if (!r.TryGetProperty("pid", out var id) || id.ValueKind != JsonValueKind.Number) continue;
                Process other;
                try { other = Process.GetProcessById(id.GetInt32()); }
                catch (ArgumentException) { continue; }
                using (other)
                    if (other.ProcessName.Equals("Rhino", StringComparison.OrdinalIgnoreCase) &&
                        other.StartTime.ToUniversalTime().Ticks.ToString() == Text(r, "process_start_ticks")) return false;
            }
        }
        catch { return false; }
        return true;
    }

    void CheckOtherOwner()
    {
        foreach (var slot in Slots)
        foreach (var r in SessionFiles.SlotRecords(commonData, slot))
        {
            if (r.TryGetProperty("pid", out var id) && id.ValueKind == JsonValueKind.Number && id.GetInt32() == pid &&
                Text(r, "process_start_ticks") == startTicks)
                throw new InvalidOperationException("이 Rhino에 기존 RhinoBeyond 연결이 있습니다. 현재 작업을 유지합니다.");
        }
    }

    object Attach(JsonElement request)
    {
        if (session.Attached) throw new InvalidOperationException("이미 연결됐거나 정리를 기다리는 Rhino입니다.");
        // Original external launch markers persist even after its old worker exits.
        var start = Path.Combine(engine, "rhino_start.py");
        var oldStart = Path.Combine(RuntimeEnvironment.SourceRoot(engine), "mcp", "runtime", "rhino_start.py");
        if (!string.IsNullOrEmpty(Environment.GetEnvironmentVariable("RHINOBEYOND_SESSION_FOLDER")) ||
            !string.IsNullOrEmpty(Environment.GetEnvironmentVariable("RHINOBEYOND_SESSION_TOKEN")) ||
            Environment.GetCommandLineArgs().Any(a => a.Contains(start, StringComparison.OrdinalIgnoreCase) ||
                a.Contains(oldStart, StringComparison.OrdinalIgnoreCase)))
            throw new InvalidOperationException("기존 RhinoBeyond 실행기로 연 Rhino입니다. beyond는 일반적으로 실행한 Rhino에서 사용하세요.");
        var doc = RhinoDoc.ActiveDoc;
        var model = Text(request, "model_path");
        var serial = Text(request, "document_serial");
        var token = Text(request, "session_token");
        if (doc == null || string.IsNullOrWhiteSpace(doc.Path) || !SessionFiles.Same(doc.Path, model) ||
            serial != doc.RuntimeSerialNumber.ToString() || request.GetProperty("pid").GetInt32() != pid ||
            Text(request, "process_start_ticks") != startTicks || !Guid.TryParseExact(token, "N", out _))
            throw new InvalidOperationException("선택한 Rhino 문서가 변경됐습니다. 연결 목록을 다시 확인하세요.");
        model = SessionFiles.Canonical(model);
        var storage = SessionFiles.Paths(model, "A", token).Storage;
        using var gate = new Mutex(false, @"Local\RhinoBeyond_Process_Maintenance");
        if (!Acquire(gate, 2000)) throw new InvalidOperationException("RhinoBeyond 시작 또는 정리가 진행 중입니다. 잠시 후 다시 연결하세요.");
        try
        {
            CheckOtherOwner();
            session = new HostSession();
            return session.Attach(storage, model, token, doc, commonData, engine, pid, startTicks, SlotAvailable,
                slot => new Mutex(false, @"Local\RhinoBeyond_Dedicated_CLI_" + slot));
        }
        finally { gate.ReleaseMutex(); }
    }

    void DocumentChanged(object? sender, DocumentEventArgs e) => session.CheckDocument();
    void AfterSave(object? sender, DocumentSaveEventArgs e) => session.CheckDocument();
    void AfterIdle(object? sender, EventArgs e)
    {
        if (!disposed && session.NeedsCleanup) Release();
    }
    void BeforeClose(object? sender, DocumentEventArgs e)
    {
        if (e.Document != null && session.MatchesSerial(e.Document.RuntimeSerialNumber))
            session.Invalidate("연결된 문서가 닫혔습니다.");
    }

    internal bool Release() => session.Release();

    internal string DisconnectFromRhino() => session.DisconnectFromRhino();

    public void Dispose()
    {
        if (disposed) return;
        disposed = true;
        RhinoApp.AppSettingsChanged -= SettingsChanged;
        RhinoDoc.ActiveDocumentChanged -= DocumentChanged;
        RhinoDoc.EndSaveDocument -= AfterSave;
        RhinoDoc.CloseDocument -= BeforeClose;
        RhinoApp.Idle -= AfterIdle;
        try { Release(); } // A pending session retains its leases. Shutdown is not a detach receipt.
        finally
        {
            control.Dispose();
            try { File.Delete(discoveryPath); }
            catch (IOException) { }
        }
    }
}
