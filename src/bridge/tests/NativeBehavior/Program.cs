using System.Buffers.Binary;
using System.Diagnostics;
using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Text.Json;
using System.Threading.Channels;
using RhinoBeyond.Engine;
using Rhino;

var root = Directory.CreateDirectory(Path.GetFullPath(args.Single())).FullName;
CheckRuntimeLayout(root);
CheckStorageTransition(root);
CheckStorageLease(root);
await CheckNativeDispatch(root);
await CheckNativeDispatch(Directory.CreateDirectory(Path.Combine(root, "late")).FullName, true);

static void CheckStorageTransition(string root)
{
    var local = Directory.CreateDirectory(Path.Combine(root, "transition")).FullName;
    var model = Path.Combine(local, "fixture.3dm");
    File.WriteAllText(model, "fixture");
    var previous = Directory.CreateDirectory(Path.Combine(local, ".almond")).FullName;
    File.WriteAllText(Path.Combine(previous, "scene.sqlite3"), "synthetic sentinel");
    foreach (bool create in new[] { false, true })
    {
        try
        {
            SessionFiles.Paths(model, "A", Guid.NewGuid().ToString("N"), create);
            throw new InvalidOperationException("Earlier project storage was shadowed.");
        }
        catch (IOException error) when (error.Message.Contains(previous)) { }
    }
    if (Directory.Exists(Path.Combine(local, ".rhinobeyond")))
        throw new InvalidOperationException("A rejected session created new project storage.");

    var incomplete = Directory.CreateDirectory(Path.Combine(local, "incomplete")).FullName;
    var incompleteModel = Path.Combine(incomplete, "fixture.3dm");
    File.WriteAllText(incompleteModel, "fixture");
    var storage = Directory.CreateDirectory(Path.Combine(incomplete, ".rhinobeyond")).FullName;
    foreach (var file in new[] { "scene.sqlite3-wal", "scene.sqlite3" })
    {
        File.WriteAllBytes(Path.Combine(storage, file), Array.Empty<byte>());
        try
        {
            SessionFiles.Paths(incompleteModel, "A", Guid.NewGuid().ToString("N"), create: true);
            throw new InvalidOperationException("An incomplete project was accepted.");
        }
        catch (IOException error) when (error.Message.Contains("offline recovery")) { }
        if (Directory.Exists(Path.Combine(storage, ".sessions")))
            throw new InvalidOperationException("A rejected project acquired a session.");
    }

    const string name = "DrawingAssetfiles", variable = "RHINO_MCP_DRAWING_ASSET_DIR";
    var current = Path.Combine(local, "RhinoBeyond", name);
    string Resolve(string? selected = null) => StorageTransition.Library(local, name, selected, variable);
    if (Resolve() != current) throw new InvalidOperationException("Unexpected fresh library root.");
    var source = Directory.CreateDirectory(Path.Combine(local, "Almond", name)).FullName;
    try { Resolve(); throw new InvalidOperationException("A linked source was silently redirected."); }
    catch (IOException error) when (error.Message.Contains(variable)) { }
    Directory.CreateDirectory(current);
    try { Resolve(); throw new InvalidOperationException("Ambiguous libraries were silently selected."); }
    catch (IOException error) when (error.Message.Contains(variable)) { }
    if (Resolve(source) != source || Resolve(current) != current)
        throw new InvalidOperationException("Explicit library selection was ignored.");

    var cached = new Dictionary<string, string> {
        ["RHINO_MCP_LIBRARY_DIR"] = local, ["RHINO_MCP_CAPSULE_DIR"] = local,
        ["RHINO_MCP_DRAWING_ASSET_DIR"] = source, ["RHINO_MCP_DIAGRAM_ASSET_DIR"] = source
    };
    var worker = new Dictionary<string, string>(cached) { ["RHINO_MCP_DIAGRAM_ASSET_DIR"] = current };
    try
    {
        NativeLibraryRoots.Validate(cached, JsonSerializer.SerializeToElement(worker));
        throw new InvalidOperationException("A diagram library mismatch was accepted.");
    }
    catch (IOException error) when (error.Message.Contains("RHINO_MCP_DIAGRAM_ASSET_DIR")) { }
}

static void CheckRuntimeLayout(string root)
{
    var src = Path.Combine(root, "src");
    foreach (var plugin in new[] { "RhinoBeyond", "RhinoBeyondBridge" })
    foreach (var bundle in new[] { "plugin-runtime", "plugin-build-test" })
    {
        var assembly = Path.Combine(src, "rhp", plugin, bundle, plugin + ".rhp");
        var runtime = RuntimeEnvironment.RuntimeDirectory(assembly);
        if (runtime != Path.Combine(src, "runtime") ||
            RuntimeEnvironment.SlotDirectory(runtime) != Path.Combine(src, "mcp", "runtime", "data") ||
            RuntimeEnvironment.PythonExecutable(runtime) != Path.Combine(src, "engine", ".venv", "Scripts", "python.exe"))
        {
            throw new InvalidOperationException($"Incorrect runtime or shared state for {assembly}");
        }
    }
    Console.WriteLine("PASS: installed and development RHP runtime paths");
}

static void CheckStorageLease(string root)
{
    var storage = Directory.CreateDirectory(Path.Combine(root, "lease")).FullName;
    var legacyLock = Path.Combine(storage, "mcp.lock");

    // Modern sessions can coexist. Exclusive legacy maintenance must wait until both release.
    using (SharedStorageLease.Acquire(storage))
    {
        using (SharedStorageLease.Acquire(storage))
        {
            ExpectConflict(() => File.Open(legacyLock, FileMode.Open, FileAccess.ReadWrite, FileShare.None));
        }

        ExpectConflict(() => File.Open(legacyLock, FileMode.Open, FileAccess.ReadWrite, FileShare.None));
    }

    using var exclusive = File.Open(legacyLock, FileMode.Open, FileAccess.ReadWrite, FileShare.None);
    ExpectConflict(() => SharedStorageLease.Acquire(storage));
    using var earlierLock = File.Open(Path.Combine(storage, "rhino.lock"), FileMode.Open,
        FileAccess.ReadWrite, FileShare.None);
    Console.WriteLine("PASS: shared Rhino storage and exclusive legacy maintenance");
}

static void ExpectConflict(Func<IDisposable> acquire)
{
    try
    {
        using var acquired = acquire();
    }
    catch (IOException)
    {
        return;
    }

    throw new InvalidOperationException("Exclusive storage acquisition overlapped an active lease.");
}

static async Task CheckNativeDispatch(string root, bool schedulingFailure = false)
{
    const uint documentSerial = 17;
    const int storageProtocol = 2;
    const string responsePayload = """{"changed":true}""";
    var model = Path.Combine(root, "fixture.3dm");
    File.WriteAllText(model, "Saved path for the session fixture.");
    var token = NewId();
    var operation = NewId();
    var paths = SessionFiles.Paths(model, "A", token, create: true);
    var operationTemp = Directory.CreateDirectory(Path.Combine(paths.CallRoot, operation)).FullName;
    var original = new RhinoDoc { Path = model, RuntimeSerialNumber = documentSerial };
    RhinoDoc.ActiveDoc = original;
    var plugin = new DocumentHandler(root, responsePayload);
    Rhino.PlugIns.PlugIn.Loaded = plugin;
    var callbacks = Channel.CreateUnbounded<Action>();
    using var process = Process.GetCurrentProcess();
    var ticks = process.StartTime.ToUniversalTime().Ticks.ToString();
    var port = GetLoopbackPort();

    SessionFiles.WriteJson(paths.ReadyPath, new
    {
        schema = "rhinobeyond-project", storage_protocol = storageProtocol, token, valid = true, pid = process.Id,
        process_start_ticks = ticks, document_serial = documentSerial, port, label = "A",
        model_path = model, document_path = model, storage = paths.Storage, temp = paths.Temp,
        session_dir = paths.SessionDir, ready_path = paths.ReadyPath
    });
    SessionFiles.WriteJson(paths.WorkerPath, new
    {
        schema = "rhinobeyond-worker", token, pid = process.Id, process_start_ticks = ticks,
        library_dirs = plugin.LibraryDirectories
    });
    SessionFiles.WriteJson(paths.OperationPath, new
    {
        schema = "rhinobeyond-operation", token, operation_id = operation, state = "running",
        worker_pid = process.Id, worker_start_ticks = ticks, temp = operationTemp
    });

    using var bridge = new BoundBridge(port, paths.ReadyPath, token, model, documentSerial,
        new RhinoBridgeTarget(), action =>
        {
            callbacks.Writer.TryWrite(action);
            if (schedulingFailure) throw new IOException("Queue outcome unknown.");
        });
    bridge.Start();
    using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(10));

    try
    {
        if (schedulingFailure)
        {
            using var client = new TcpClient();
            var reply = SendRequest(client, token, NewId());
            var queued = await callbacks.Reader.ReadAsync(timeout.Token);
            while (bridge.IsRunning) await Task.Delay(5, timeout.Token);
            Require(!bridge.IsDrained && bridge.Pending > 0 && !reply.IsCompleted, "Lost a possibly scheduled callback.");
            queued();
            try { Require((await reply).GetProperty("completion_status").GetString() == "rejected", "Faulted work succeeded."); }
            catch (IOException) { /* Stopping may close the response stream. */ }
            while (!bridge.IsDrained) await Task.Delay(5, timeout.Token);
            Require(plugin.Calls == 0, "Executed after ambiguous scheduling.");
            Console.WriteLine("PASS: scheduling failure waits for the outstanding UI callback without editing");
            return;
        }

        using (var foreign = new TcpClient())
        {
            var reply = await SendRequest(foreign, NewId(), NewId());
            Require(reply.GetProperty("completion_status").GetString() == "rejected", "Foreign token reached native work.");
            Require(!callbacks.Reader.TryRead(out _), "Foreign token queued work.");
        }

        using (var replaced = new TcpClient())
        {
            var requestId = NewId();
            var reply = SendRequest(replaced, token, requestId);
            var callback = await callbacks.Reader.ReadAsync(timeout.Token);
            using (var receipt = SessionFiles.ReadJson(paths.NativePath))
            {
                Require(receipt.RootElement.GetProperty("completion_status").GetString() == "running",
                    "Durable status marked queued work complete.");
            }

            // Reopening the same path produces a different Rhino document.
            var reopened = new RhinoDoc { Path = model, RuntimeSerialNumber = documentSerial + 1 };
            RhinoDoc.ActiveDoc = reopened;
            callback();
            Require((await reply).GetProperty("completion_status").GetString() == "rejected",
                "A request queued for the prior document instance succeeded.");
            Require(!original.Changed && !reopened.Changed, "A stale request modified a document.");
        }

        RhinoDoc.ActiveDoc = original;
        using var sameDocument = new TcpClient();
        var acceptedId = NewId();
        var accepted = SendRequest(sameDocument, token, acceptedId);
        var execute = await callbacks.Reader.ReadAsync(timeout.Token);
        using var duplicate = new TcpClient();
        Require((await SendRequest(duplicate, token, acceptedId)).GetProperty("completion_status").GetString() == "rejected",
            "An already queued ID was accepted twice.");
        execute();
        var completed = await accepted;
        Require(completed.GetProperty("completion_status").GetString() == "completed" &&
            completed.GetProperty("request_id").GetString() == acceptedId &&
            completed.GetProperty("payload").GetString() == responsePayload && original.Changed,
            "The authenticated requester did not receive the bound document's completed mutation.");
        Console.WriteLine("PASS: authenticated native work remains bound to its queued document");

        using var replay = new TcpClient();
        Require((await SendRequest(replay, token, acceptedId)).GetProperty("completion_status").GetString() == "rejected"
            && !callbacks.Reader.TryRead(out _) && plugin.Calls == 1, "Replayed a completed edit.");

        using var first = new TcpClient();
        using var second = new TcpClient();
        var outer = SendRequest(first, token, NewId());
        var enter = await callbacks.Reader.ReadAsync(timeout.Token);
        var inner = SendRequest(second, token, NewId());
        plugin.DuringEdit = await callbacks.Reader.ReadAsync(timeout.Token);
        enter();
        Require((await inner).GetProperty("completion_status").GetString() == "rejected" &&
            (await outer).GetProperty("completion_status").GetString() == "completed" && plugin.Calls == 2,
            "A reentrant request ran during another edit.");

        using var switched = new TcpClient();
        var after = SendRequest(switched, token, NewId());
        plugin.DuringEdit = () => RhinoDoc.ActiveDoc = new RhinoDoc { Path = model, RuntimeSerialNumber = documentSerial };
        (await callbacks.Reader.ReadAsync(timeout.Token))();
        Require((await after).GetProperty("completion_status").GetString() == "failed" &&
            plugin.Calls == 3 && !RhinoDoc.ActiveDoc!.Changed, "Lost document identity after the edit.");
        RhinoDoc.ActiveDoc = original;
        Console.WriteLine("PASS: replay, reentrancy and document replacement after dispatch");

        await CheckExternalDrain(bridge, paths, documentSerial, token, process, timeout.Token);
    }
    finally
    {
        bridge.Stop();
        var deadline = Stopwatch.StartNew();
        while (!bridge.IsDrained && deadline.Elapsed < TimeSpan.FromSeconds(10))
        {
            if (callbacks.Reader.TryRead(out var callback))
            {
                callback();
            }

            await Task.Delay(10);
        }
    }

    async Task<JsonElement> SendRequest(TcpClient client, string session, string request)
    {
        await client.ConnectAsync(IPAddress.Loopback, port, timeout.Token);
        var bytes = JsonSerializer.SerializeToUtf8Bytes(new
        {
            schema = "rhinobeyond-native-request", storage_protocol = storageProtocol, token = session,
            operation_id = operation, request_id = request, payload = """{"type":"fixture_change"}"""
        });
        using var stream = client.GetStream();
        var size = new byte[sizeof(int)];
        BinaryPrimitives.WriteInt32BigEndian(size, bytes.Length);
        await stream.WriteAsync(size, timeout.Token);
        await stream.WriteAsync(bytes, timeout.Token);
        await stream.ReadExactlyAsync(size, timeout.Token);
        var reply = new byte[BinaryPrimitives.ReadInt32BigEndian(size)];
        await stream.ReadExactlyAsync(reply, timeout.Token);
        using var json = JsonDocument.Parse(reply);
        return json.RootElement.Clone();
    }
}

static async Task CheckExternalDrain(BoundBridge bridge, SessionPaths paths, uint serial, string token,
    Process process, CancellationToken timeout)
{
    var startTicks = process.StartTime.ToUniversalTime().Ticks;
    var operation = NewId();
    var request = NewId();
    var nonce = NewId();
    var hash = new string('a', 64);
    var target = new
    {
        pid = process.Id, process_start_ticks = startTicks.ToString(),
        document_serial = serial, model_path = paths.ModelPath, pipe_id = "fixture"
    };
    var requestDirectory = Directory.CreateDirectory(Path.Combine(paths.CallRoot, operation, "rhinocode", request));
    var completion = Path.Combine(requestDirectory.FullName, "complete.json");
    SessionFiles.WriteJson(paths.RhinocodePath, new
    {
        schema = "rhinobeyond-rhinocode-execution", version = 1, token, operation_id = operation,
        request_id = request, nonce, source_hash = hash, language = "python", target,
        // The child process has exited. Its PID now identifies a different process.
        child = new { pid = process.Id, process_start_ticks = (startTicks - 1).ToString() }
    });
    try
    {
        bridge.Stop();

        // Both TCP and the supervisor have finished. Native execution still owns the session.
        Require(bridge.Pending > 0 && !bridge.IsDrained, "Stopping released native work without a completion receipt.");
        PublishReceipt(NewId());
        Require(bridge.Pending > 0 && !bridge.IsDrained, "A foreign completion receipt released native work.");

        PublishReceipt(nonce);
        while (!bridge.IsDrained)
        {
            await Task.Delay(10, timeout);
        }

        Console.WriteLine("PASS: native completion releases only the matching RhinoCode request");
    }
    finally
    {
        File.Delete(paths.RhinocodePath);
    }

    void PublishReceipt(string receiptNonce) => SessionFiles.WriteJson(completion, new
    {
        schema = "rhinobeyond-rhinocode-completion", version = 1, token, operation_id = operation,
        request_id = request, nonce = receiptNonce, source_hash = hash, target, execution_complete = true,
        status = "success", mutation_state = "completed"
    });
}

static int GetLoopbackPort()
{
    var listener = new TcpListener(IPAddress.Loopback, 0);
    listener.Start();
    try
    {
        return ((IPEndPoint)listener.LocalEndpoint).Port;
    }
    finally
    {
        listener.Stop();
    }
}

static string NewId() => Guid.NewGuid().ToString("N");

static void Require(bool condition, string detail)
{
    if (!condition)
    {
        throw new InvalidOperationException(detail);
    }
}

sealed class DocumentHandler(string root, string response) : Rhino.PlugIns.PlugIn, IBridgeProvider, IBridgeRequestHandler
{
    public IBridgeRequestHandler RequestHandler => this;

    public IReadOnlyDictionary<string, string> LibraryDirectories { get; } = new Dictionary<string, string>
    {
        ["RHINO_MCP_LIBRARY_DIR"] = root,
        ["RHINO_MCP_CAPSULE_DIR"] = root,
        ["RHINO_MCP_DRAWING_ASSET_DIR"] = root,
        ["RHINO_MCP_DIAGRAM_ASSET_DIR"] = root
    };

    public int Calls { get; private set; }
    public Action? DuringEdit { get; set; }

    public string HandleRequest(BridgeDispatchContext context, string request) =>
        RhinoBeyondBridge.DocumentDispatch.Run(context, request, (doc, _) =>
        {
            Calls++;
            doc.Changed = true;
            var callback = DuringEdit;
            DuringEdit = null;
            callback?.Invoke();
            return response;
        });
}
