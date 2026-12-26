using System.Drawing;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;
using RhinoBeyondBridge;

// A copied mode can have a built-in name. Menu order and IDs still control selection.
var wire = new DisplayModeDescription { Id = DisplayModeDescription.WireframeId, EnglishName = "선 보기" };
var custom = new DisplayModeDescription { EnglishName = "Wireframe",
    DisplayAttributes = new(Guid.Empty) { ShadingEnabled = true, ShowSurfaceEdges = true } };
DisplayModeDescription.Menu = [custom, new() { InMenu = false }, wire];
var menu = DisplayModeMenu.List(new JArray());
Require(menu.Select(row => (string)row["id"]).SequenceEqual(new[] { custom.Id.ToString(), wire.Id.ToString() })
    && (string)menu[0]["name"] == "Wireframe" && DisplayModeMenu.Resolve(custom.Id.ToString()) == custom,
    "menu identity and selection");
Require(((string)menu[0]["description"])?.Contains("면 음영 켬") == true
    && ((string)menu[0]["description"]).Contains("경계선 켬")
    && ((string)menu[1]["description"])?.Contains("와이어") == true,
    "custom shading flags and built-in wireframe guidance");

// The built-in ID has the same selection behavior after its settings change.
foreach (bool shading in new[] { false, true })
{
    var shaded = new DisplayModeDescription
    {
        Id = DisplayModeDescription.ShadedId, EnglishName = "Shaded", LocalName = "음영",
        DisplayAttributes = new(Guid.Empty) { ShadingEnabled = shading, ShowSurfaceEdges = true }
    };
    DisplayModeDescription.Menu = [shaded];
    var row = (JObject)DisplayModeMenu.List(new JArray()).Single();
    var text = (string)row["description"];
    Require(row.Properties().Select(prop => prop.Name).ToHashSet().SetEquals(new[] { "id", "name", "description" })
        && (string)row["id"] == shaded.Id.ToString() && (string)row["name"] == "Shaded"
        && DisplayModeMenu.Resolve(shaded.Id.ToString()) == shaded
        && DisplayModeMenu.Resolve("shaded") == shaded && DisplayModeMenu.Resolve("음영") == shaded,
        "Shaded row fields and selection");
    Require(text.Contains("기본값 기준")
        && text.Contains(shading ? "면 음영 켬" : "면 음영 끔")
        && text.Contains("면 경계선 켬") && text.Contains("곡선 끔"),
        "Shaded defaults and current flags: " + text);
}

// Each suggestion must be supported by the row's actual shading, edges and curves.
var styles = new (bool Shading, bool Edges, bool Curves, string Purpose)[]
{
    (true, true, true, "모서리"),
    (true, true, false, "모서리"),
    (true, false, true, "곡선의 위치"),
    (true, false, false, "덩어리"),
    (false, true, true, "곡선과 면 경계"),
    (false, true, false, "경계의 연결"),
    (false, false, true, "곡선의 연결"),
    (false, false, false, "다른 표시 효과")
};
DisplayModeDescription.Menu = styles.Select(style => new DisplayModeDescription
{
    EnglishName = "Wireframe",
    DisplayAttributes = new(Guid.Empty)
    {
        ShadingEnabled = style.Shading, ShowSurfaceEdges = style.Edges, ShowCurves = style.Curves
    }
}).ToArray();
var rows = DisplayModeMenu.List(new JArray());
for (int i = 0; i < styles.Length; i++)
{
    var guidance = (string)rows[i]["description"];
    Require(guidance.Contains(styles[i].Purpose), $"custom mode use for {styles[i]}: {guidance}");
}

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

// Verify FitBitmapAspect preserves 1:1 pixel scale (no stretching) for both wide-into-square and tall-into-wide frustums.
doc.Views.ActiveView.MainViewport.SetFrustumBounds(-3.0, 3.0, -1.0, 1.0);
var wideToSquare = Capture(new JArray(new JObject { ["direction"] = "current" }), tileWidth: 128, tileHeight: 128);
CheckFrustumAspect(wideToSquare, 128.0 / 100.0, expectedMinWidth: 6.0, expectedMinHeight: 2.0, "wide frustum into square tile");

doc.Views.ActiveView.MainViewport.SetFrustumBounds(-0.6, 0.6, -1.0, 1.0);
var tallToWide = Capture(new JArray(new JObject { ["direction"] = "current" }), tileWidth: 256, tileHeight: 128);
CheckFrustumAspect(tallToWide, 256.0 / 100.0, expectedMinWidth: 1.2, expectedMinHeight: 2.0, "tall frustum into wide tile");

Console.WriteLine("PASS: detached mixed inspection, nested frame, aspect preservation and ambiguous draw rejection");

static JArray Ids(params RhinoObject[] objects) => new(objects.Select(obj => obj.Id.ToString()));

JObject Capture(JArray views, JArray sharedIds = null, OccurrenceEvidence mode = OccurrenceEvidence.Available,
    int tileWidth = 128, int tileHeight = 128)
{
    DisplayPipeline.Ownership = mode;
    DisplayPipeline.Frames.Clear();
    var input = new JObject { ["type"] = "capture_rhino_inspection", ["expected_model_path"] = doc.Path,
        ["views"] = views, ["width"] = tileWidth, ["height"] = tileHeight, ["columns"] = views.Count };
    if (sharedIds != null) { input["object_ids"] = sharedIds; }
    return InspectionCapture.Handle(doc, input);
}

static void CheckFrustumAspect(JObject result, double expectedAspect, double expectedMinWidth, double expectedMinHeight, string label)
{
    Require((string)result["status"] == "success", $"{label}: {result}");
    var frustum = (JArray)result["tiles"][0]["camera"]["frustum_bounds"];
    double fw = (double)frustum[1] - (double)frustum[0];
    double fh = (double)frustum[3] - (double)frustum[2];
    double actualAspect = fw / fh;
    Require(Math.Abs(actualAspect - expectedAspect) < 1e-6,
        $"{label}: frustum aspect {actualAspect} != bitmap aspect {expectedAspect}");
    Require(fw >= expectedMinWidth - 1e-6 && fh >= expectedMinHeight - 1e-6,
        $"{label}: frustum shrank original framing ({fw}x{fh} < {expectedMinWidth}x{expectedMinHeight})");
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
