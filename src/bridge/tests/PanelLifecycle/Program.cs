using RhinoBeyond.Engine;
using Eto.Forms;
using Rhino;
using RhinoBeyondBridge;

var root = Directory.CreateDirectory(args.Single()).FullName;
var runtime = Directory.CreateDirectory(Path.Combine(root, "runtime")).FullName;
File.WriteAllText(Path.Combine(runtime, "launcher-marker.txt"), "mock");
Directory.CreateDirectory(Path.Combine(runtime, "dashboard"));
File.WriteAllText(Path.Combine(runtime, "dashboard", "__main__.py"), "# mock");
const string origin = "http://127.0.0.1:49152";
const string encoded = "/?file=%EB%A1%9C%EB%B9%84%20A%2B%23%26%3D.3dm";
var first = Guid.NewGuid().ToString("N");
var second = Guid.NewGuid().ToString("N");
var a = new RhinoDoc { Path = Path.Combine(root, "로비 A+#&=.3dm"), RuntimeSerialNumber = 10 };
var b = new RhinoDoc { Path = Path.Combine(root, "B.3dm"), RuntimeSerialNumber = 11 };
File.WriteAllText(a.Path, "fixture");
Require(DashboardDocumentContext.Resolve(a.Path, 10).DatabasePath == null &&
    !Directory.Exists(Path.Combine(root, ".rhinobeyond")), "Missing DB lookup created storage.");

var children = new List<Child>();
int resolves = 0;
var session = new DashboardDocumentSession(database => new DashboardRuntime(runtime, start =>
{
    Require(start.FileName == RuntimeEnvironment.PythonExecutable(runtime) && start.ArgumentList.Last() == database &&
        start.ArgumentList.Contains("--no-browser"), "Unexpected dashboard launch.");
    var child = new Child();
    children.Add(child);
    return child;
}, database), (path, serial) =>
{
    resolves++;
    return new(path, serial, string.IsNullOrEmpty(path) ? null : "shared.sqlite3", "missing");
});
var ui = new UiQueue();
SynchronizationContext.SetSynchronizationContext(ui);
var coordinator = new DashboardCoordinator(session);
RhinoDoc.Select(a);
using var p1 = new BeyondDashboardPanel(coordinator);
using var p2 = new BeyondDashboardPanel(coordinator);
Require(children.Count == 1, "Panels did not share a launch.");
children[0].Ready.SetResult(origin + "/#" + first);
ui.Drain();
var views = WebView.Created;
Require(views.Count == 2 && views.All(v => v.Url!.AbsoluteUri == origin + encoded + "#" + first),
    "File selection was not encoded once.");
var old = views[0];
var clean = new Uri(origin + encoded);
old.Complete(clean);
views[1].Complete(views[1].Url!);
Require(views.All(v => v.Visible), "Fragment removal invalidated the current page.");
old.Filters = "B / F / lobby / expanded";
int before = resolves;
RhinoDoc.Save();
Require(resolves == before + 1, "Each panel resolved the same save independently.");
p1.PanelHidden(10, default);
p1.PanelShown(10, default);
Require(children.Count == 1 && views.Count == 2 && old.Navigations == 1 &&
    old.Filters == "B / F / lobby / expanded", "Redisplay reset manual selection.");

RhinoDoc.Select(b);
Require(children[0].Stops == 1 && old.Disposed && !old.Visible, "Previous project remained visible.");
RhinoDoc.Select(a);
children[2].Ready.SetResult(origin + "/#" + second);
ui.Drain(remaining: 2); // Both B callbacks are still waiting.
Require(views.Count == 4 && children[1].Stops == 1, "A-B-A did not replace navigation owners.");
var current = views[2];
old.Complete(clean);
children[1].Ready.SetException(new IOException("late B failure"));
ui.Drain();
current.Complete(new Uri(origin + "/?file=B.3dm"));
current.Complete(new Uri(origin + "/other"));
current.Complete(new Uri(origin + encoded + "#" + first));
Require(!current.Visible && !old.Visible && !old.Allows(clean) && current.Allows(clean) &&
    !current.Allows(new Uri("http://127.0.0.1:49153/")), "Accepted an unrelated completion or origin.");
current.Complete(clean);
Require(current.Visible, "The current navigation did not complete.");
p1.Open(reselect: true);
Require(children.Count == 4 && children[2].Stops == 1, "Explicit reselect did not replace the server.");
children[3].Ready.SetResult(origin + "/#" + first);
ui.Drain();
var pair = views.Skip(4).ToArray();
p1.PanelClosing(10, false);
var closing = pair.Single(v => v.Disposed);
closing.Complete(clean);
p1.Dispose();
Require(!closing.Visible && children[3].Stops == 0, "Closing P1 affected P2 or revived P1.");
RhinoDoc.Close();
Require(children[3].Stops == 1 && pair.All(v => v.Disposed), "Closing the active document retained its page.");
RhinoDoc.Select(b);
children[4].Ready.SetResult(origin + "/#" + second);
ui.Drain();
Require(views[^1].Url!.Query == "?file=B.3dm", "Wrong document after close.");
p2.PanelClosing(11, false);
p2.Dispose();
coordinator.Stop();
before = resolves;
RhinoDoc.Save();
Require(resolves == before && children.All(child => child.Stops == 1), "Repeated shutdown or leaked subscription.");

var placement = new PlacementRequest(a, "asset", false, true);
Require(!placement.TryConsume(b) && placement.TryConsume(a) && !placement.TryConsume(a),
    "Placement was consumed in another document or twice.");
Console.WriteLine("PASS: shared dashboard selection, encoded file, A-B-A, late callbacks, close and single placement");

static void Require(bool ok, string message) { if (!ok) throw new Exception(message); }
sealed class Child : IDashboardProcess
{
    internal int Stops;
    internal TaskCompletionSource<string> Ready = new();
    public bool Running => Stops == 0;
    public Task<string> ReadAddressAsync(CancellationToken cancellation) => Ready.Task;
    public void Dispose() => Stops++;
}

// Run Eto-style continuations on one thread. A shared Task may post one waiter
// asynchronously even when another waiter completed inside SetResult.
sealed class UiQueue : SynchronizationContext
{
    readonly System.Collections.Concurrent.BlockingCollection<Action> pending = new();
    int operations;
    public override void OperationStarted() => operations++;
    public override void OperationCompleted() => operations--;
    public override void Post(SendOrPostCallback callback, object? state) => pending.Add(() => callback(state));
    internal void Drain(int remaining = 0)
    {
        while (operations > remaining || pending.Count != 0)
        {
            if (!pending.TryTake(out var action, 5000)) throw new TimeoutException("Missing panel continuation.");
            action();
        }
    }
}
