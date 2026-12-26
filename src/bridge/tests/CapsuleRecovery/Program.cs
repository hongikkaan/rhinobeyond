using Grasshopper.Kernel;
using Grasshopper.Kernel.Types;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Geometry;
using RhinoBeyondBridge;

var root = Directory.CreateDirectory(Path.GetFullPath(args.Single())).FullName;
var manifestPath = Path.Combine(root, "stairs.capsule.json");
File.WriteAllText(Path.Combine(root, "stairs.ghx"), "Fixture with two curve outputs.");
var manifest = new CapsuleManifest
{
    CapsuleId = "stairs",
    DefinitionFile = "stairs.ghx",
    Audited = true,
    Outputs = new()
    {
        new() { Name = "ALMOND_OUT_STRINGER", Type = "curve[]" },
        new() { Name = "ALMOND_OUT_HANDRAIL", Type = "curve[]" }
    }
};
File.WriteAllText(manifestPath, JsonConvert.SerializeObject(manifest));
var runner = new GhDefinitionRunner(root, root);
var successDoc = new RhinoDoc();
RhinoDoc.ActiveDoc = successDoc;
GH_DocumentIO.Next = MakeDefinition();
var completed = JObject.Parse(runner.HandleRequest(successDoc, new JObject { ["capsule_id"] = "stairs" }));
Require(completed.Value<string>("status") == "ok" &&
    completed.Value<string>("mutation_state") == "completed" &&
    completed.Value<string>("analysis_method") == "template" &&
    completed.Value<string>("confidence") == "medium" && successDoc.Objects.Count == 2 &&
    completed["baked_guids"].Values<string>().SequenceEqual(successDoc.Objects.Select(id => id.ToString())),
    "The capsule request did not report the objects baked in its bound document.");

var ambiguousSeed = MakeDefinition();
ambiguousSeed.Objects.Add(new Output("RHINOBEYOND_IN_SEED"));
ambiguousSeed.Objects.Add(new Output("ALMOND_IN_SEED"));
GH_DocumentIO.Next = ambiguousSeed;
var rejectedSeed = runner.Run(manifestPath, new JObject(), 60, 17);
Require(rejectedSeed.Error?.Contains("Conflicting seed ports") == true && successDoc.Objects.Count == 2,
    "Ambiguous seed ports must not trigger a bake.");

// The handrail fails to bake after the stringer has been added. The user's model already has a curve.
var (original, existing, rolledBack) = RunFailedBake(Recovery.Available);
Require(rolledBack.Status == "error" && rolledBack.MutationState == "rolled_back" &&
    rolledBack.BakedGuids.Count == 0 && original.Objects.SequenceEqual(new[] { existing }),
    "Failed capsule bake did not restore the model's original geometry.");

var (repair, prior, uncertain) = RunFailedBake(Recovery.Unavailable);
var retained = repair.Objects.Where(id => id != prior).Select(id => id.ToString());
Require(uncertain.Status == "error" && uncertain.MutationState == "unknown" &&
    uncertain.RequiresReconciliation && repair.Objects.Contains(prior) &&
    uncertain.BakedGuids.Count == 1 && uncertain.BakedGuids.SequenceEqual(retained),
    "A failed recovery did not identify the exact geometry retained in the document.");
Require(original.Undos == 1 && original.RedoClears == 1 && repair.Undos == 1 && repair.RedoClears == 0,
    "Only a successful nonempty recovery may clear Redo.");
var empty = new RhinoDoc { UndoSucceeds = true };
empty.Objects.Add(Guid.NewGuid());
var failure = RhinoBeyond.Engine.NativeUndoRecord.Run(empty, "empty", () => throw new InvalidOperationException());
Require(!failure.Success && empty.Undos == 0 && empty.RedoClears == 0 && empty.Objects.Count == 1,
    "An empty failure consumed prior history.");
var changedOwner = RhinoBeyond.Engine.NativeUndoRecord.Run(empty, "ours", () =>
{
    empty.EndUndoRecord(empty.CurrentUndoRecordSerialNumber);
    empty.BeginUndoRecord("someone else");
});
Require(changedOwner.State == "unknown" && empty.UndoRecordingIsActive && empty.Undos == 0 && empty.RedoClears == 0,
    "Recovery closed someone else's record.");
Console.WriteLine("PASS: empty failure, foreign record and failed Undo preserve history");
Console.WriteLine("PASS: partial Grasshopper bake preserves prior geometry and reports retained additions");

(RhinoDoc Doc, Guid Existing, DefinitionRunResult Result) RunFailedBake(Recovery recovery)
{
    GH_DocumentIO.Next = MakeDefinition();
    var doc = new RhinoDoc { UndoSucceeds = recovery == Recovery.Available };
    RhinoDoc.ActiveDoc = doc;
    var existing = doc.Objects.AddCurve(new Curve());
    doc.Objects.FailOnAdd = 3;
    return (doc, existing, runner.Run(manifestPath, new JObject(), 60, null));
}

static GH_Document MakeDefinition() => new()
{
    Objects = new() { new Output("ALMOND_OUT_STRINGER"), new Output("ALMOND_OUT_HANDRAIL") }
};

static void Require(bool condition, string detail)
{
    if (!condition)
    {
        throw new InvalidOperationException(detail);
    }
}

enum Recovery { Available, Unavailable }

sealed class Output(string name) : IGH_Param
{
    public string NickName => name;
    public VolatileTree VolatileData { get; } = new() { Items = new() { new GH_Curve(new Curve()) } };

    public void ExpireSolution(bool recompute) { }
    public void ClearData() { }
    public void AddVolatileDataList(Grasshopper.Kernel.Data.GH_Path path, List<IGH_Goo> goos) { }
}
