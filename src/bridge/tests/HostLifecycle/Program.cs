using System.Text.Json;
using RhinoBeyond.Engine;
using RhinoBeyond;
using Rhino;

var root = RuntimeEnvironment.Root = Directory.CreateDirectory(args.Single()).FullName;
File.WriteAllText(Path.Combine(root, "mcp_server.py"), "");
RhinoApp.FailIdle = true;
try { using var failed = new RhinoHost(); throw new Exception("Expected startup failure."); }
catch (IOException) { }
RhinoApp.FailIdle = false;
using (var host = new RhinoHost()) host.Dispose();
Require(ControlPipe.Open == 0 && RhinoApp.Subscriptions == 0 &&
    !Directory.EnumerateFiles(root, "*.json", SearchOption.AllDirectories).Any(), "Discovery resources leaked.");

var model = Path.Combine(root, "host.3dm");
File.WriteAllText(model, "synthetic");
var doc = RhinoDoc.ActiveDoc = new RhinoDoc { Path = model };
var storage = Path.Combine(root, ".rhinobeyond");
var active = Path.Combine(root, "A", "active.json");
var token = Guid.NewGuid().ToString("N");
var owner = new HostSession();
Dictionary<string, object?> Attach() => owner.Attach(storage, model, token, doc, root, root, 1, "1",
    slot => slot == 'A', _ => new Mutex(false));

BoundBridge.FailStart = BoundBridge.Drained = true;
try { Attach(); throw new Exception("Expected attach failure."); }
catch (IOException) { }
Require(!owner.Attached && !File.Exists(active), "Failed acquisition retained the locator.");
using (File.Open(Path.Combine(storage, "rhino.lock"), FileMode.Open, FileAccess.ReadWrite, FileShare.None)) { }

BoundBridge.FailStart = BoundBridge.Drained = false;
owner = new HostSession();
token = Guid.NewGuid().ToString("N");
var binding = Attach();
var worker = Process.Candidate;
Process? ended = null;
owner.RegisterWorker(JsonSerializer.SerializeToElement(new { pid = worker.Id,
    process_start_ticks = worker.StartTime.Ticks.ToString() }), 1, p => ended = p);
Require(!owner.Owns(Guid.NewGuid().ToString("N")) && owner.Owns(token), "Owner token mismatch.");
BoundBridge.Drained = true;
owner.DisconnectFromRhino();
Require(owner.Attached && File.Exists(active), "Released a live worker.");
BoundBridge.Drained = false;
worker.Exit();
Require(owner.IsWorker(ended!) && !owner.Release() && owner.NeedsCleanup, "Released before native drain.");
BoundBridge.Drained = true;
using (File.Open(SessionFiles.Paths(model, "A", token).McpLock, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
    Require(!owner.Release(), "Released through another worker's gate.");
var otherToken = Guid.NewGuid().ToString("N");
SessionFiles.WriteJson(active, new { token = otherToken });
Require(!owner.Release() && File.ReadAllText(active).Contains(otherToken), "Foreign locator removed.");
SessionFiles.WriteJson(active, binding);
Require(owner.Release() && owner.Release() && !File.Exists(active) && RhinoApp.Notifications == 1 &&
    BoundBridge.Disposals == 2, "Release was not idempotent.");
owner = new HostSession();
token = Guid.NewGuid().ToString("N");
Attach();
Require(!owner.IsWorker(ended!) && owner.Release(), "Late worker matched the next attachment.");
Console.WriteLine("PASS: partial startup, worker, drain, gate, foreign token and deferred release");
static void Require(bool ok, string message) { if (!ok) throw new Exception(message); }
