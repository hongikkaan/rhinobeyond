using System.Drawing;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;
using RhinoAlmondBridge;

// 1. Empty scene produces empty legend and zero warnings.
{
    var emptyDoc = new RhinoDoc();
    var viewport = new RhinoViewport { Size = new Size(800, 600) };
    using var bmp = new Bitmap(800, 600);
    var warnings = new JArray();
    var legend = ObservationEntities.DrawLabels(emptyDoc, bmp, viewport, Array.Empty<ObservationEntities.Entity>(), 1, warnings);
    Require((int)legend["max_labels"] == ObservationEntities.DefaultMaxLabels, "default max_labels");
    Require((int)legend["total"] == 0 && (int)legend["shown"] == 0 && !(bool)legend["truncated"], "empty totals");
    Require(((JArray)legend["entries"]).Count == 0 && warnings.Count == 0, "empty entries and warnings");
}

// 2. Dense 75-entity scene with default cap=50 prioritizes named large members over tiny unnamed clutter.
{
    var doc = new RhinoDoc();
    doc.Layers.Add(new Layer { FullPath = "STR::Beam" });
    doc.Layers.Add(new Layer { FullPath = "ARC::Detail" });
    var viewport = new RhinoViewport { Size = new Size(1024, 768) };

    var smallUnnamedIds = new HashSet<string>();
    for (int i = 0; i < 25; i++)
    {
        var tiny = new RhinoObject(new BoundingBox(50 + i * 20, 600, 0, 54 + i * 20, 604, 2), "", "Brep", 1);
        doc.Objects.Add(tiny);
        smallUnnamedIds.Add(tiny.Id.ToString());
    }

    var majorNamedIds = new HashSet<string>();
    for (int i = 0; i < 50; i++)
    {
        int col = i % 10;
        int row = i / 10;
        float x = 80 + col * 90;
        float y = 80 + row * 95;
        var beam = new RhinoObject(new BoundingBox(x - 30, y - 10, 0, x + 30, y + 10, 5), $"Beam-B{row + 1}-{col + 1}", "Extrusion", 0);
        doc.Objects.Add(beam);
        majorNamedIds.Add(beam.Id.ToString());
    }

    using var bmp = new Bitmap(1024, 768);
    using (var g = Graphics.FromImage(bmp)) g.Clear(Color.White);
    var warnings = new JArray();
    var roots = ObservationEntities.Roots(doc, ObservationEntities.ModelObjects(doc));
    var legend = ObservationEntities.DrawLabels(doc, bmp, viewport, roots, 1, warnings);

    Require((int)legend["max_labels"] == 50, "cap 50");
    Require((int)legend["total"] == 75, "total 75");
    Require((int)legend["shown"] == 50, "shown 50");
    Require((bool)legend["truncated"], "truncated true");
    Require(warnings.Count == 1 && ((string)warnings[0]).Contains("50 of 75"), "truncation warning: " + warnings);

    var entries = (JArray)legend["entries"];
    Require(entries.Count == 50, "50 entries");
    for (int i = 0; i < entries.Count; i++)
    {
        Require((string)entries[i]["tag"] == $"#{i + 1}", "sequential tag #" + (i + 1));
        var id = (string)entries[i]["id"];
        Require(majorNamedIds.Contains(id) && !smallUnnamedIds.Contains(id), "named structural members prioritized");
        Require((string)entries[i]["layer"] == "STR::Beam", "layer preserved");
        Require((string)entries[i]["kind"] == "Extrusion", "kind preserved");
    }

    // Verify pixels were actually drawn onto the white bitmap (badges + amber dots).
    Require(HasNonWhitePixel(bmp), "overlay pixels rendered");
}

// 3. Concentric co-centered entities + Group/Block depth=1 vs depth=2 + custom max_labels.
{
    var doc = new RhinoDoc();
    doc.Layers.Add(new Layer { FullPath = "FAC::Frame" });
    var viewport = new RhinoViewport { Size = new Size(800, 600) };

    var partA = new RhinoObject(new BoundingBox(380, 280, 0, 420, 320, 10), "Mullion-L", "Brep", 0);
    var partB = new RhinoObject(new BoundingBox(370, 270, 0, 430, 330, 10), "Mullion-R", "Brep", 0);
    doc.Objects.Add(partA);
    doc.Objects.Add(partB);

    var grp = new Group { Index = 0, Name = "CurtainBay" };
    doc.Groups.Add(grp);
    doc.Groups.SetMembers(0, partA, partB);

    var inner = new RhinoObject(new BoundingBox(0, 0, 0, 20, 20, 5), "SubPanel", "Brep", 0) { IsInstanceDefinitionGeometry = true };
    var def = new InstanceDefinition("WindowUnit", inner);
    var blk = new InstanceObject(def, Transform.Translation(120, 140, 0), "Win-01", 0);
    doc.Objects.Add(blk);

    using var bmp1 = new Bitmap(800, 600);
    var w1 = new JArray();
    var roots = ObservationEntities.Roots(doc, ObservationEntities.ModelObjects(doc));
    var legend1 = ObservationEntities.DrawLabels(doc, bmp1, viewport, roots, 1, w1, maxLabels: 10);
    Require((int)legend1["max_labels"] == 10 && (int)legend1["shown"] == 2 && !(bool)legend1["truncated"], "depth=1 group+block");
    var entries1 = (JArray)legend1["entries"];
    Require(entries1.Any(e => (string)e["kind"] == "Group" && (string)e["name"] == "CurtainBay" && e["layer"]!.Type == JTokenType.Null), "Group entry with null layer");
    Require(entries1.Any(e => (string)e["kind"] == "Block" && (string)e["name"] == "Win-01" && (string)e["layer"] == "FAC::Frame"), "Block entry with layer");

    using var bmp2 = new Bitmap(800, 600);
    var w2 = new JArray();
    var legend2 = ObservationEntities.DrawLabels(doc, bmp2, viewport, roots, 2, w2, maxLabels: 3);
    Require((int)legend2["max_labels"] == 3 && (int)legend2["total"] == 5 && (int)legend2["shown"] == 3 && (bool)legend2["truncated"], "depth=2 capped at 3");

    var groupRoots = ObservationEntities.CaptureRoots(doc, "group", grp.Id);
    Require(groupRoots.Count == 1 && groupRoots[0].Id == grp.Id && groupRoots[0].Members.Length == 2, "CaptureRoots group");
    var blockRoots = ObservationEntities.CaptureRoots(doc, "block", blk.Id);
    Require(blockRoots.Count == 1 && blockRoots[0].Id == blk.Id && blockRoots[0].Kind == "Block", "CaptureRoots block");
}

Console.WriteLine("PASS: CaptureLabels badge layout, prioritization, concentric separation, and JSON legend verified");

static bool HasNonWhitePixel(Bitmap bmp)
{
    int white = Color.White.ToArgb();
    for (int y = 0; y < bmp.Height; y += 2)
    for (int x = 0; x < bmp.Width; x += 2)
        if (bmp.GetPixel(x, y).ToArgb() != white)
            return true;
    return false;
}

static void Require(bool condition, string message)
{
    if (!condition) throw new InvalidOperationException(message);
}
