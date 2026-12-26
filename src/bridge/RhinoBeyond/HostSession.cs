using System.Diagnostics;
using System.Text.Json;
using RhinoBeyond.Engine;
using Rhino;

namespace RhinoBeyond;

// One UI-thread owner per attachment. Never reuse a released generation.
internal sealed class HostSession
{
    const string Slots = SessionFiles.Slots;
    Dictionary<string, object?>? binding;
    FileStream? launcherLease, rhinoLease;
    SharedStorageLease? storageLease;
    SessionPaths? sessionPaths;
    Mutex? slotMutex;
    Process? worker;
    BoundBridge? bridge;
    string readyPath = "", activePath = "", requestId = "";
    string problem = "";
    string? invalidationReason;
    bool invalidationPublished;
    bool busy, invalid, notifyDisconnect;

    internal bool Attached => binding != null;
    internal bool NeedsCleanup => invalid;
    internal bool Busy => busy;
    internal string Problem => problem;
    internal bool Owns(string token) => binding != null && token == (string)binding["token"]!;
    internal bool MatchesSerial(uint serial) => binding != null && serial.ToString() == (string)binding["document_serial"]!;

    static string Text(JsonElement value, string key) => value.GetProperty(key).GetString() ?? "";

    internal string State => binding == null ? "available" : busy ? "unconfirmed_or_running" : invalid ? "cleanup_pending" : "connected";

    internal string StatusText() => binding == null
        ? "RhinoBeyond 연결 준비됨. connect_01-list_up tool → connect_02-session tool로 저장된 현재 문서를 선택하세요."
        : "RhinoBeyond " + binding["label"] + " · " + Path.GetFileName((string)binding["model_path"]!) +
          (busy ? " · 요청 처리 중 또는 결과 확인 필요" : invalid ? " · 연결 정리 대기" : " · 연결됨");

    internal void Own(JsonElement request)
    {
        if (binding == null || !Owns(Text(request, "session_token")))
            throw new InvalidOperationException("다른 연결이거나 종료된 RhinoBeyond 연결입니다.");
    }

    internal void RegisterWorker(JsonElement request, int pid, Action<Process> exited)
    {
        if (invalid || worker != null) throw new InvalidOperationException("Worker 등록 상태가 다릅니다.");
        var candidate = Process.GetProcessById(request.GetProperty("pid").GetInt32());
        try
        {
            if (candidate.Id == pid || !candidate.ProcessName.Equals("python", StringComparison.OrdinalIgnoreCase) ||
                candidate.StartTime.ToUniversalTime().Ticks.ToString() != Text(request, "process_start_ticks"))
                throw new InvalidOperationException("Worker 프로세스가 다릅니다.");
            _ = candidate.Handle;
            worker = candidate;
            candidate.EnableRaisingEvents = true;
            candidate.Exited += (_, _) => exited(candidate);
            if (candidate.HasExited) throw new InvalidOperationException("Worker가 이미 종료됐습니다.");
        }
        catch { if (worker == candidate) worker = null; candidate.Dispose(); throw; }
    }

    internal bool IsWorker(Process candidate) => ReferenceEquals(worker, candidate);

    internal void Begin(JsonElement request)
    {
        if (invalid || busy || worker == null || worker.HasExited || bridge?.IsRunning != true)
            throw new InvalidOperationException("Rhino 연결이 변경됐거나 이전 요청이 아직 끝나지 않았습니다.");
        requestId = Text(request, "request_id");
        if (!Guid.TryParseExact(requestId, "N", out _)) throw new InvalidOperationException("잘못된 요청 ID입니다.");
        busy = true;
    }

    internal void End(JsonElement request)
    {
        if (!busy || Text(request, "request_id") != requestId)
            throw new InvalidOperationException("완료할 요청이 현재 요청과 다릅니다.");
        busy = false; requestId = "";
    }

    static FileStream Lease(string storage, string name)
        => new(Path.Combine(storage, name), FileMode.OpenOrCreate, FileAccess.ReadWrite, FileShare.None);

    internal Dictionary<string, object?> Attach(string storage, string model, string token, RhinoDoc doc,
        string commonData, string engine, int pid, string startTicks, Func<char, bool> slotAvailable, Func<char, Mutex> createMutex)
    {
        try
        {
            if (!SessionFiles.Same(storage, SessionFiles.Paths(model, "A", token).Storage))
                throw new IOException("Unexpected project storage path.");
            Directory.CreateDirectory(Path.Combine(storage, "tmp"));
            storageLease = new SharedStorageLease(storage);
            string? selected = null;
            foreach (var slot in Slots)
            {
                var candidate = createMutex(slot);
                bool owned = false, keep = false;
                try
                {
                    owned = RhinoHost.Acquire(candidate, 0);
                    if (owned && slotAvailable(slot))
                    { slotMutex = candidate; selected = slot.ToString(); keep = true; break; }
                }
                finally
                {
                    if (!keep) { if (owned) candidate.ReleaseMutex(); candidate.Dispose(); }
                }
            }
            if (selected == null) throw new InvalidOperationException("사용 가능한 RhinoBeyond 슬롯 A-J가 없습니다.");
            int port = 5501 + Slots.IndexOf(selected, StringComparison.Ordinal);
            sessionPaths = SessionFiles.Paths(model, selected, token, true);
            launcherLease = Lease(sessionPaths.SessionDir, "launcher.lock");
            rhinoLease = Lease(sessionPaths.SessionDir, "rhino.lock");
            using (Lease(sessionPaths.SessionDir, "mcp.lock")) { }
            readyPath = sessionPaths.ReadyPath;
            activePath = Path.Combine(commonData, selected, "active.json");
            binding = NativeBinding.Create(sessionPaths, selected, port, doc.RuntimeSerialNumber,
                pid, startTicks, engine, doc.ModelUnitSystem.ToString(), "beyond");
            binding["call_root"] = sessionPaths.CallRoot;
            invalid = false; busy = false; problem = "";
            Directory.CreateDirectory(Path.GetDirectoryName(activePath)!);
            // Existing maintenance and the original RHP see this reservation.
            SessionFiles.WriteJson(activePath, binding);
            NativeBinding.Publish(binding, readyPath);
            bridge = new BoundBridge(port, readyPath, token, model, doc.RuntimeSerialNumber);
            bridge.Start();
            if (!bridge.IsRunning) throw new IOException("이 Rhino의 브리지 포트 시작을 확인하지 못했습니다.");
            binding["status"] = "started";
            NativeBinding.Publish(binding, sessionPaths.LaunchPath);
            NativeBinding.Publish(binding, readyPath);
            NativeBinding.Publish(binding, activePath);
            RhinoApp.WriteLine(StatusText());
            return binding;
        }
        catch
        {
            if (binding != null) Release();
            else ReleaseLeases();
            throw;
        }
    }

    internal void Invalidate(string reason)
    {
        if (binding == null) { return; }
        problem = reason;
        invalid = true;
        // Idle can retry release while the worker or native work still holds ownership.
        if (invalidationPublished && invalidationReason == reason) { return; }
        invalidationReason = reason;
        invalidationPublished = false;
        try
        {
            NativeBinding.Invalidate(binding, readyPath, reason, bridge);
            invalidationPublished = true;
        }
        catch (Exception ex) { RhinoApp.WriteLine("RhinoBeyond 연결 무효화/중단 확인 필요: " + ex.Message); }
    }

    internal void CheckDocument()
    {
        if (binding == null || invalid) return;
        var doc = RhinoDoc.ActiveDoc;
        if (doc == null || !NativeBinding.MatchesDocument(binding, doc.Path, doc.RuntimeSerialNumber))
            Invalidate("연결된 문서 또는 파일명이 변경됐습니다.");
        else if (bridge != null && !bridge.IsRunning)
            Invalidate("이 연결의 native bridge가 종료됐습니다.");
    }

    internal bool Release()
    {
        if (binding == null) return true;
        Invalidate(invalidationReason ?? "MCP 연결 종료");
        if (worker != null && !worker.HasExited) return false;
        try
        {
            if (!NativeBinding.Release(binding, sessionPaths!.SessionDir, readyPath, activePath, bridge, ReleaseLeases)) return false;
        }
        catch (Exception ex) { problem = "점유 기록 정리 실패: " + ex.Message; return false; }
        worker?.Dispose(); worker = null;
        bridge = null; binding = null;
        busy = false; invalid = false; requestId = ""; problem = "";
        invalidationReason = null; invalidationPublished = false;
        if (notifyDisconnect)
        {
            notifyDisconnect = false;
            RhinoApp.WriteLine("RhinoBeyond 연결 해제를 완료했습니다. Rhino와 작업 파일은 유지됩니다.");
        }
        return true;
    }

    void ReleaseLeases()
    {
        rhinoLease?.Dispose(); rhinoLease = null;
        launcherLease?.Dispose(); launcherLease = null;
        storageLease?.Dispose(); storageLease = null;
        sessionPaths = null;
        if (slotMutex != null) { slotMutex.ReleaseMutex(); slotMutex.Dispose(); slotMutex = null; }
    }

    internal string DisconnectFromRhino()
    {
        if (binding == null) return "RhinoBeyond 연결이 없습니다.";
        notifyDisconnect = false;
        Invalidate("Rhino에서 MCP 연결 해제 요청");
        if (Release()) return "RhinoBeyond 연결을 해제했습니다. Rhino와 작업 파일은 유지됩니다.";
        notifyDisconnect = true;
        return busy
            ? "RhinoBeyond 연결 해제를 요청했습니다. 처리 중인 작업의 완료를 확인한 뒤 자동으로 정리합니다. 완료 여부가 불확실하면 잠금을 유지합니다."
            : "RhinoBeyond 연결 해제를 요청했습니다. 연결한 클라이언트가 worker와 점유를 자동으로 정리합니다. 완료 안내를 기다리세요.";
    }
}
