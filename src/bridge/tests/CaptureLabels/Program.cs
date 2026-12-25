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

// 4. Defect 1: >1000 entities clustered in one half must not starve the opposite half (spatial balance + high scanLimit).
{
    var doc = new RhinoDoc();
    doc.Layers.Add(new Layer { FullPath = "STR::Beam" });
    var viewport = new RhinoViewport { Size = new Size(1000, 600) };

    var rightIds = new HashSet<string>();
    var leftIds = new HashSet<string>();
    // Put 1100 objects with alphabetically earlier names on the right half (X=600..950)
    for (int i = 0; i < 1100; i++)
    {
        float x = 620 + (i % 15) * 20;
        float y = 60 + ((i / 15) % 24) * 20;
        var obj = new RhinoObject(new BoundingBox(x - 10, y - 8, 0, x + 10, y + 8, 5), $"A-Core-{i:D4}", "Extrusion", 0);
        doc.Objects.Add(obj);
        rightIds.Add(obj.Id.ToString());
    }
    // Put 40 objects with alphabetically later names on the left half (X=60..380)
    for (int i = 0; i < 40; i++)
    {
        float x = 80 + (i % 8) * 40;
        float y = 80 + (i / 8) * 90;
        var obj = new RhinoObject(new BoundingBox(x - 15, y - 10, 0, x + 15, y + 10, 5), $"Z-West-{i:D2}", "Extrusion", 0);
        doc.Objects.Add(obj);
        leftIds.Add(obj.Id.ToString());
    }

    using var bmp = new Bitmap(1000, 600);
    var warnings = new JArray();
    var roots = ObservationEntities.Roots(doc, ObservationEntities.ModelObjects(doc));
    var legend = ObservationEntities.DrawLabels(doc, bmp, viewport, roots, 1, warnings, maxLabels: 24);
    var entries = (JArray)legend["entries"];
    Require((int)legend["total"] == 1140, "all 1140 scanned without 1000 cap truncation: " + legend["total"]);
    int leftShown = entries.Count(e => leftIds.Contains((string)e["id"]));
    int rightShown = entries.Count(e => rightIds.Contains((string)e["id"]));
    Require(leftShown >= 6 && rightShown >= 6, $"spatially balanced across both halves (left={leftShown}, right={rightShown})");
}

// 5. Defect 2: Near-plane behind-camera entities must be excluded rather than inverted onto empty background.
{
    var doc = new RhinoDoc();
    doc.Layers.Add(new Layer { FullPath = "STR::Beam" });
    var viewport = new RhinoViewport
    {
        Size = new Size(800, 600),
        CameraLocation = new Point3d(0, 0, 100),
        CameraDirection = new Vector3d(0, 0, -1),
        NearPlaneOverride = new Plane(new Point3d(0, 0, 90), new Vector3d(0, 0, 1))
    };

    var inFront = new RhinoObject(new BoundingBox(300, 250, 0, 380, 310, 20), "VisibleBeam", "Brep", 0);
    var behindCamera = new RhinoObject(new BoundingBox(300, 250, 120, 380, 310, 150), "BehindCameraBeam", "Brep", 0);
    doc.Objects.Add(inFront);
    doc.Objects.Add(behindCamera);

    using var bmp = new Bitmap(800, 600);
    var warnings = new JArray();
    var roots = ObservationEntities.Roots(doc, ObservationEntities.ModelObjects(doc));
    var legend = ObservationEntities.DrawLabels(doc, bmp, viewport, roots, 1, warnings, maxLabels: 10);
    var entries = (JArray)legend["entries"];
    Require(entries.Count == 1 && (string)entries[0]["id"] == inFront.Id.ToString(), "behind-camera object excluded");
}

// 6. Defect 3: Z-Buffer occlusion hides back members in Shaded mode, but keeps them visible in X-Ray mode.
{
    var doc = new RhinoDoc();
    doc.Layers.Add(new Layer { FullPath = "STR::Wall" });
    var frontWall = new RhinoObject(new BoundingBox(300, 250, 50, 500, 350, 60), "FrontWall", "Brep", 0);
    var backBeam = new RhinoObject(new BoundingBox(350, 280, 0, 450, 320, 10), "HiddenBackBeam", "Brep", 0);
    doc.Objects.Add(frontWall);
    doc.Objects.Add(backBeam);

    // Z-buffer reports FrontWall surface at z=60 across the wall footprint.
    Func<int, int, Point3d> zLookup = (x, y) =>
        (x >= 295 && x <= 505 && y >= 245 && y <= 355) ? new Point3d(x, y, 60) : Point3d.Unset;

    var shadedVp = new RhinoViewport
    {
        Size = new Size(800, 600),
        CameraLocation = new Point3d(400, 300, 200),
        CameraDirection = new Vector3d(0, 0, -1),
        DisplayMode = new DisplayModeDescription { EnglishName = "Shaded" },
        MockZBufferLookup = zLookup
    };
    using var bmpShaded = new Bitmap(800, 600);
    var roots = ObservationEntities.Roots(doc, ObservationEntities.ModelObjects(doc));
    var legendShaded = ObservationEntities.DrawLabels(doc, bmpShaded, shadedVp, roots, 1, new JArray(), maxLabels: 10);
    var shadedEntries = (JArray)legendShaded["entries"];
    Require(shadedEntries.Count == 1 && (string)shadedEntries[0]["id"] == frontWall.Id.ToString(), "shaded z-buffer excludes occluded back beam");

    var xrayVp = new RhinoViewport
    {
        Size = new Size(800, 600),
        CameraLocation = new Point3d(400, 300, 200),
        CameraDirection = new Vector3d(0, 0, -1),
        DisplayMode = new DisplayModeDescription
        {
            EnglishName = "X-Ray",
            DisplayAttributes = new DisplayPipelineAttributes { ShadingEnabled = true, XrayAllObjects = true }
        },
        MockZBufferLookup = zLookup
    };
    using var bmpXray = new Bitmap(800, 600);
    var legendXray = ObservationEntities.DrawLabels(doc, bmpXray, xrayVp, roots, 1, new JArray(), maxLabels: 10);
    Require(((JArray)legendXray["entries"]).Count == 2, "x-ray mode skips z-buffer occlusion");
}

// 7. Defect 4: Active ClippingPlane excludes objects on the positive normal (clipped) side.
{
    var doc = new RhinoDoc();
    doc.Layers.Add(new Layer { FullPath = "STR::Slab" });
    var vp = new RhinoViewport { Size = new Size(800, 600) };

    var kept = new RhinoObject(new BoundingBox(100, 100, -30, 200, 200, -10), "BelowCutSlab", "Brep", 0);
    var clipped = new RhinoObject(new BoundingBox(300, 100, 10, 400, 200, 30), "AboveCutSlab", "Brep", 0);
    // Clipping plane at Z=0 with normal +Z clips everything with Z > 0.
    var clipObj = new ClippingPlaneObject(new Plane(new Point3d(0, 0, 0), new Vector3d(0, 0, 1)), vp.Id);
    doc.Objects.Add(kept);
    doc.Objects.Add(clipped);
    doc.Objects.Add(clipObj);

    using var bmp = new Bitmap(800, 600);
    var roots = ObservationEntities.Roots(doc, ObservationEntities.ModelObjects(doc));
    var legend = ObservationEntities.DrawLabels(doc, bmp, vp, roots, 1, new JArray(), maxLabels: 10);
    var entries = (JArray)legend["entries"];
    Require(entries.Any(e => (string)e["id"] == kept.Id.ToString()), "unclipped object kept");
    Require(!entries.Any(e => (string)e["id"] == clipped.Id.ToString()), "clipped object excluded");
}

// 8. Defect 5: Non-solid Grid curves lose to structural solids, and focused priorityObjectIds are guaranteed slots.
{
    var doc = new RhinoDoc();
    doc.Layers.Add(new Layer { FullPath = "STR::Column" });
    doc.Layers.Add(new Layer { FullPath = "D::Grid" });
    var vp = new RhinoViewport { Size = new Size(800, 600) };

    var gridCurve = new RhinoObject(new BoundingBox(20, 20, 0, 780, 580, 1), "GRID Y5", "Curve", 1);
    var solidCol = new RhinoObject(new BoundingBox(100, 100, 0, 160, 160, 50), "Col-1", "Extrusion", 0);
    var smallTarget = new RhinoObject(new BoundingBox(600, 400, 0, 610, 410, 5), "", "Brep", 0);
    doc.Objects.Add(gridCurve);
    doc.Objects.Add(solidCol);
    doc.Objects.Add(smallTarget);

    using var bmp = new Bitmap(800, 600);
    var roots = ObservationEntities.Roots(doc, ObservationEntities.ModelObjects(doc));
    var legend = ObservationEntities.DrawLabels(doc, bmp, vp, roots, 1, new JArray(), maxLabels: 2,
        priorityObjectIds: new HashSet<Guid> { smallTarget.Id });
    var entries = (JArray)legend["entries"];
    Require(entries.Count == 2, "2 entries shown");
    Require(entries.Any(e => (string)e["id"] == smallTarget.Id.ToString()), "focused priority target guaranteed");
    Require(entries.Any(e => (string)e["id"] == solidCol.Id.ToString()), "solid column beats giant Grid curve");
    Require(!entries.Any(e => (string)e["id"] == gridCurve.Id.ToString()), "Grid curve demoted below solid");
}

Console.WriteLine("PASS: CaptureLabels badge layout, prioritization, spatial balance, near-plane, z-buffer, clipping, and focus verified");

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
