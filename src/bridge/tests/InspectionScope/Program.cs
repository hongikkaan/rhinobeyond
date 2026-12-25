using System.Drawing;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;
using RhinoAlmondBridge;

var leaf = new RhinoObject(new BoundingBox(0, 0, 0, 2, 1, 1), Color.Blue);
var nested = new InstanceObject(leaf, Transform.Translation(3, 1, 0));
var first = new InstanceObject(nested, Transform.Translation(5, 2, 0) * Transform.Scale(Point3d.Origin, 2));
var second = new InstanceObject(nested, Transform.Translation(30, 2, 0));
var loose = new RhinoObject(new BoundingBox(4, 1, 0, 5, 2, 1), Color.Red);
var unrelated = new RhinoObject(new BoundingBox(0, 7, 0, 1, 8, 1), Color.Green);
var doc = new RhinoDoc(first, second, loose, unrelated);
RhinoDoc.ActiveDoc = doc;

var shared = Capture(new JArray(new JObject { ["direction"] = "top" }, new JObject { ["direction"] = "front" }),
    Ids(first, loose));
CheckSheet(shared, 15, 35);
Require(shared["shared_scope"]["object_ids"].Values<string>().Select(Guid.Parse).SequenceEqual(new[] { first.Id, loose.Id }), "shared scope");
Require(shared["tiles"].All(tile => (int)tile["scope"]["eligible_count"] == 2), "shared tile eligibility");
Require(DisplayPipeline.Frames.Count == 2 && DisplayPipeline.Frames.All(box =>
    box.Min.X < 4 && box.Min.X > 3 && box.Max.X > 15 && box.Max.X < 16), "nested world framing");

var perTile = Capture(new JArray(
    new JObject { ["direction"] = "top", ["object_ids"] = Ids(first, loose) },
    new JObject { ["direction"] = "front", ["object_ids"] = Ids(second, loose) }));
CheckSheet(perTile, 35, 15);
Require(perTile["tiles"][1]["scope"]["eligible_object_ids"].Values<string>().Select(Guid.Parse).ToHashSet()
    .SetEquals(new[] { second.Id, loose.Id }), "per-tile scope");

foreach (var evidence in new[] { OccurrenceEvidence.Missing, OccurrenceEvidence.Foreign })
{
    var wrongOwner = Capture(new JArray(new JObject { ["object_ids"] = Ids(first, loose) }),
        mode: evidence);
    Require((string)wrongOwner["tiles"]?[0]?["error_code"] == "scope_filter_unverified" && wrongOwner["image"] == null,
        "unverified render occurrence: " + evidence);
}

var definition = Capture(new JArray(new JObject { ["object_ids"] = Ids(nested, loose) }));
Require((string)definition["tiles"]?[0]?["error_code"] == "scope_unavailable" && definition["image"] == null,
    "definition member accepted as an occurrence");

var unscoped = Capture(new JArray(new JObject { ["direction"] = "top" }));
Require((string)unscoped["status"] == "success" && unscoped["image"] != null, "visible-document fallback");
Console.WriteLine("PASS: detached mixed inspection, nested frame and ambiguous draw rejection");

static JArray Ids(params RhinoObject[] objects) => new(objects.Select(obj => obj.Id.ToString()));

JObject Capture(JArray views, JArray sharedIds = null, OccurrenceEvidence mode = OccurrenceEvidence.Available)
{
    DisplayPipeline.Ownership = mode;
    DisplayPipeline.Frames.Clear();
    var input = new JObject { ["type"] = "capture_rhino_inspection", ["expected_model_path"] = doc.Path,
        ["views"] = views, ["width"] = 128, ["height"] = 128, ["columns"] = views.Count };
    if (sharedIds != null) { input["object_ids"] = sharedIds; }
    return InspectionCapture.Handle(doc, input);
}

static void CheckSheet(JObject result, int secondSpot, int excludedSpot)
{
    Require((string)result["status"] == "success" && (bool)result["complete"], result.ToString());
    using var bytes = new MemoryStream(Convert.FromBase64String((string)result["image"]["data"]));
    using var bitmap = new Bitmap(bytes);
    int secondTile = bitmap.Width / 2;
    Require(HasColor(15, Color.Blue) && !HasColor(35, Color.Blue), "first tile occurrence mismatch");
    Require(HasColor(secondTile + secondSpot, Color.Blue) &&
        !HasColor(secondTile + excludedSpot, Color.Blue), "second tile occurrence mismatch");
    Require(HasColor(5, Color.Red) && HasColor(secondTile + 5, Color.Red), "loose object missing");
    Require(!HasColor(1, Color.Green) && !HasColor(secondTile + 1, Color.Green), "loose object leaked");

    bool HasColor(int x, Color color) => Enumerable.Range(0, bitmap.Height)
        .Any(y => bitmap.GetPixel(x, y).ToArgb() == color.ToArgb());
}

static void Require(bool condition, string message)
{
    if (!condition) { throw new InvalidOperationException(message); }
}
