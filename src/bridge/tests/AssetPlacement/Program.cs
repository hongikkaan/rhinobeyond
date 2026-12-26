using System.Security.Cryptography;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;
using RhinoBeyondBridge;

var tags = new Dictionary<string, string> {
    ["Almond.AssetId"] = "marker", ["Almond.UniformScale"] = "2.0",
    ["Almond.Section"] = "rect 30x60", ["Almond.Release"] = "start"
};
string ReadTag(string key) => tags.GetValueOrDefault(key);
Require(ModelKeyReader.AssetId(ReadTag) == "marker" && ModelKeyReader.Scale(ReadTag) == 2 &&
    ModelKeyReader.Section(ReadTag) == "rect 30x60" && ModelKeyReader.Release(ReadTag) == "start" &&
    ModelKeyReader.Material("ALMOND::steel", "steel"), "Previous model tags were not readable.");
tags["asset_id"] = tags["rhinobeyond.asset_id"] = "marker";
tags["scale"] = "2";
Require(ModelKeyReader.AssetId(ReadTag) == "marker" && ModelKeyReader.Scale(ReadTag) == 2,
    "Equal aliases should resolve to one value.");
tags["asset_id"] = "other";
tags["scale"] = "3";
try { ModelKeyReader.AssetId(ReadTag); throw new InvalidOperationException("Conflicting IDs were accepted."); }
catch (ArgumentException) { }
try { ModelKeyReader.Scale(ReadTag); throw new InvalidOperationException("Conflicting scales were accepted."); }
catch (ArgumentException) { }

string root = Directory.CreateDirectory(args[0]).FullName;
string svg = Path.Combine(root, "marker.svg");
File.WriteAllText(svg, """
    <svg xmlns="http://www.w3.org/2000/svg" width="40mm" height="30mm" viewBox="0 0 40 30">
      <path d="M0 15 H40" stroke="black"/>
    </svg>
    """);
var doc = new RhinoDoc();
var manager = new FurnitureAssetManager(root, allowedExtensions: [".svg", ".3dm", ".png"]);
string target = doc.Views.Target.MainViewport.Id.ToString();

// An existing pattern must keep its document entry when the library is imported again.
string pat = Path.Combine(root, "approved.pat");
File.WriteAllText(pat, "*WALL, Section Hatch");
var hatches = new DrawingHatches(root);
var firstImport = hatches.Import(doc, pat);
var nextImport = hatches.Import(doc, pat);
Require(firstImport.Status == "success" && nextImport.Patterns.SequenceEqual(["WALL"]), nextImport.Message);
Require(doc.HatchPatterns.Count == 1, "Repeated import duplicated a pattern.");
var outside = hatches.Import(doc, Path.Combine(root, "..", "other.pat"));
Require(outside.Status == "error" && outside.Message.Contains("outside"), outside.Message);

FurniturePlacementRequest Request(string space = "PageSpace", string layout = null) => new()
{
    AssetId = "marker", FilePath = svg, Position = [12, 15, 2], RotationDegrees = 90,
    Scale = 0.5, Space = space, LayoutId = layout
};

CheckRejected(Request(null));
CheckRejected(Request());
CheckRejected(Request("ModelSpace", target));
CheckRejected(Request(layout: doc.Views.Target.ActiveViewport.Id.ToString()));
CheckRejected(Request(layout: Guid.NewGuid().ToString()));

var modelFile = Path.Combine(root, "model.3dm");
using (var source = new File3dm())
{
    source.Settings.ModelUnitSystem = UnitSystem.Millimeters;
    source.Objects.AddPoint(Point3d.Origin);
    Require(source.Write(modelFile, 8), "Could not write the source fixture.");
}
var modelRequest = Request(layout: target);
modelRequest.FilePath = modelFile;
modelRequest.AssetId = "model";
modelRequest.Floor = "2F";
modelRequest.Metadata = new JObject { ["sha256"] = Convert.ToHexString(SHA256.HashData(File.ReadAllBytes(modelFile))) };
CheckRejected(modelRequest);
Require(doc.Imports == 0 && doc.UndoRecords == 0 && doc.InstanceDefinitions.Count == 0 && doc.File.Objects.Count == 0,
    "Invalid destinations altered the document before placement.");

var first = manager.Place(doc, Request(layout: target));
var second = manager.Place(doc, Request("ModelSpace"));
var otherPage = doc.Views.OtherPage.MainViewport.Id;
var third = manager.Place(doc, Request(layout: otherPage.ToString()));
doc.Views.ActiveView = doc.Views.Target;
var modelFromPageTab = manager.Place(doc, Request("ModelSpace"));
Require(modelFromPageTab.Status == "success" && modelFromPageTab.Space == "ModelSpace" && doc.Views.ActiveView == doc.Views.Target,
    $"ModelSpace placement from active PageView failed or did not restore ActiveView: {modelFromPageTab.Message}");
doc.Views.ActiveView = doc.Views.Model;
Require(first.DefinitionCreated && !second.DefinitionCreated && !third.DefinitionCreated, "Block definition was not reused.");
Require(first.BlockDefinition == second.BlockDefinition && second.BlockDefinition == third.BlockDefinition, "Definitions differ.");
Require(doc.Imports == 1 && doc.Objects.FindId(doc.StagedId) == null, "Import must happen once and remove staging geometry.");

modelRequest.Space = "ModelSpace";
modelRequest.LayoutId = null;
var model = manager.Place(doc, modelRequest);
Require(model.Status == "success" && model.LinkType == "linked" && doc.Imports == 1, model.Message);
var modelObject = doc.Objects.FindId(Guid.Parse(model.ObjectGuid));
Require(modelObject.Attributes.GetUserString("asset_id") == "model" &&
    modelObject.Attributes.GetUserString("rhinobeyond.asset_source") == modelFile &&
    modelObject.Attributes.GetUserString("almond.asset_source") == null, "New writes used previous model tags.");
Require(MaterialFloor.Matches(modelObject.Attributes, "2F"), "Instance Floor was not retained.");

var linkedDefinition = doc.InstanceDefinitions.Single(definition => definition.Name == model.BlockDefinition);
linkedDefinition.ArchiveFileStatus = Enum.GetValues<InstanceDefinitionArchiveFileStatus>()
    .First(status => status != InstanceDefinitionArchiveFileStatus.LinkedFileIsUpToDate);
modelRequest.Floor = "3F";
var refreshed = manager.Place(doc, modelRequest);
Require(refreshed.Status == "success" && refreshed.DefinitionRefreshed && refreshed.AffectedExistingInstances == 1 &&
    refreshed.BlockDefinition == model.BlockDefinition && refreshed.ObjectGuid != model.ObjectGuid,
    $"Linked refresh result: {refreshed.Message}, {refreshed.AffectedExistingInstances} affected instances.");

string png = Path.Combine(root, "marker.png");
File.WriteAllBytes(png, Convert.FromBase64String(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGNgYGD4DwABBAEAX+XDSwAAAABJRU5ErkJggg=="));
var rasterPairs = new List<(FurniturePlacementResult Page, FurniturePlacementResult Model)>();
foreach (var firstSpace in new[] { ActiveSpace.PageSpace, ActiveSpace.ModelSpace })
{
    var paperRequest = Raster(Request(layout: target), firstSpace);
    var modelRaster = Raster(Request("ModelSpace"), firstSpace);
    var rasterFirst = manager.Place(doc, firstSpace == ActiveSpace.PageSpace ? paperRequest : modelRaster);
    var rasterNext = manager.Place(doc, firstSpace == ActiveSpace.PageSpace ? modelRaster : paperRequest);
    Require(rasterFirst.Status == "success" && rasterNext.Status == "success",
        $"{rasterFirst.Message} / {rasterNext.Message}");
    Require(rasterFirst.DefinitionCreated && !rasterNext.DefinitionCreated &&
        rasterFirst.BlockDefinition == rasterNext.BlockDefinition, "Raster must reuse one definition across spaces.");
    rasterPairs.Add(firstSpace == ActiveSpace.PageSpace ? (rasterFirst, rasterNext) : (rasterNext, rasterFirst));
}

var panelRequest = Raster(Request(null), ActiveSpace.PageSpace);
var panelRaster = doc.RunPanelCommand(() => manager.PlaceInCommand(doc, panelRequest));
Require(panelRaster.Status == "success" && !panelRaster.DefinitionCreated, panelRaster.Message);

var archive = Path.Combine(root, "placed.3dm");
Require(doc.File.Write(archive, 8), "Could not write placement fixture.");
using (var saved = File3dm.Read(archive))
{
    var placedDefinition = saved.AllInstanceDefinitions.Single(definition => definition.Name == first.BlockDefinition);
    var members = placedDefinition.GetObjectIds().ToHashSet();
    Require(saved.Objects.Where(item => members.Contains(item.Id)).All(item =>
        item.Attributes.Space == ActiveSpace.ModelSpace && item.Attributes.ViewportId == Guid.Empty), "Definition inherited a viewport.");
    CheckInstance(saved, first, ActiveSpace.PageSpace, Guid.Parse(target), placedDefinition.Id, 500);
    CheckSpan(saved, first, placedDefinition, 20);
    CheckInstance(saved, second, ActiveSpace.ModelSpace, Guid.Empty, placedDefinition.Id, 0.5);
    CheckInstance(saved, modelFromPageTab, ActiveSpace.ModelSpace, Guid.Empty, placedDefinition.Id, 0.5);
    CheckInstance(saved, third, ActiveSpace.PageSpace, otherPage, placedDefinition.Id, 500);
    var modelDefinition = saved.AllInstanceDefinitions.Single(definition => definition.Name == model.BlockDefinition);
    CheckInstance(saved, model, ActiveSpace.ModelSpace, Guid.Empty, modelDefinition.Id, 0.0005);
    CheckInstance(saved, refreshed, ActiveSpace.ModelSpace, Guid.Empty, modelDefinition.Id, 0.0005);
    Require(MaterialFloor.Matches(saved.Objects.FindId(Guid.Parse(model.ObjectGuid)).Attributes, "2F") &&
        MaterialFloor.Matches(saved.Objects.FindId(Guid.Parse(refreshed.ObjectGuid)).Attributes, "3F"),
        "A linked definition refresh changed the existing occurrence Floor.");
    foreach (var (page, upright) in rasterPairs)
    {
        var rasterDefinition = saved.AllInstanceDefinitions.Single(definition => definition.Name == page.BlockDefinition);
        CheckInstance(saved, page, ActiveSpace.PageSpace, Guid.Parse(target), rasterDefinition.Id, 0.5);
        CheckInstance(saved, upright, ActiveSpace.ModelSpace, Guid.Empty, rasterDefinition.Id, 0.5);
        var quad = (Mesh)saved.Objects.FindId(rasterDefinition.GetObjectIds().Single()).Geometry;
        // At 90°, the 40×30 quad scaled by 1/2 rises toward -X on paper and +Z in the model.
        CheckRaster(saved, page, quad, 300, [new(12, 5, 2), new(12, 25, 2), new(-3, 25, 2), new(-3, 5, 2)]);
        Point3d[] uprightPoints = [new(12, 5, 2), new(12, 25, 2), new(12, 25, 17), new(12, 5, 17)];
        CheckRaster(saved, upright, quad, 0, uprightPoints);
        if (panelRaster.BlockDefinition == rasterDefinition.Name)
        {
            CheckRaster(saved, panelRaster, quad, 0, uprightPoints);
        }
    }
    Require(panelRaster.BlockDefinition == rasterPairs[0].Page.BlockDefinition, "Panel failed to reuse the shared raster definition.");
}

// Diagram routing accepts the vector in the catalogue root and rejects a model file.
var diagram = DiagramPlacement.ForLibrary(root);
var diagramRequest = Request(layout: target);
diagramRequest.AssetId = "diagram-marker";
var diagramResult = diagram.Place(doc, diagramRequest);
Require(diagramResult.Status == "success" && diagramResult.LayoutId == target, diagramResult.Message);
var rejectedDiagram = diagram.Place(doc, modelRequest);
Require(rejectedDiagram.Status == "error" && rejectedDiagram.MutationState == "not_started",
    "Diagram placement accepted a 3DM.");
// A successful AddInstanceObject is not success if the same ID landed on the wrong tab.
doc.Objects.DropDestination = true;
var mismatch = diagram.Place(doc, diagramRequest);
Require(mismatch.Status == "error" && mismatch.RequiresReconciliation && mismatch.ObjectGuid != null && mismatch.Space == null,
    "A mismatched instance was acknowledged or lost its ID.");
Require(mismatch.BlockDefinition == diagramResult.BlockDefinition, "The failed destination receipt lost its block definition.");
Console.WriteLine("PASS: explicit asset destinations, first import, definition reuse, linked 3D Floor, persisted transform and same-ID readback.");
Console.WriteLine("PASS: raster Page/Model in both orders, one definition per asset, 300 square page units in XY, unchanged upright model/panel.");

foreach (var (pageUnit, svgScale, paperWidth) in new[] {
    (UnitSystem.Inches, 39.37007874015748, 1.574803149606299),
    (UnitSystem.Meters, 1.0, 0.04),
})
{
    var mixed = new RhinoDoc(pageUnit);
    var layout = mixed.Views.Target.MainViewport.Id;
    var vectorModel = manager.Place(mixed, AtFullSize(Request("ModelSpace")));
    var vectorPage = manager.Place(mixed, AtFullSize(Request(layout: layout.ToString())));
    var pngPage = manager.Place(mixed, AtFullSize(Raster(Request(layout: layout.ToString()), ActiveSpace.PageSpace)));
    var pngModel = manager.Place(mixed, AtFullSize(Raster(Request("ModelSpace"), ActiveSpace.PageSpace)));
    Require(vectorModel.DefinitionCreated && !vectorPage.DefinitionCreated && mixed.Imports == 1,
        "Model-first vector should import once and reuse the definition on paper.");
    Require(pngPage.DefinitionCreated && !pngModel.DefinitionCreated, "Page-first raster should reuse its definition in the model.");

    var path = Path.Combine(root, $"placed-{pageUnit}.3dm");
    Require(mixed.File.Write(path, 8), $"Could not write the {pageUnit} placement fixture.");
    using var saved = File3dm.Read(path);
    Require(saved.Settings.ModelUnitSystem == UnitSystem.Meters && saved.Settings.PageUnitSystem == pageUnit,
        "Fixture did not retain both unit systems.");
    var vector = saved.AllInstanceDefinitions.Single(item => item.Name == vectorModel.BlockDefinition);
    var image = saved.AllInstanceDefinitions.Single(item => item.Name == pngPage.BlockDefinition);
    CheckInstance(saved, vectorModel, ActiveSpace.ModelSpace, Guid.Empty, vector.Id, 1);
    CheckInstance(saved, vectorPage, ActiveSpace.PageSpace, layout, vector.Id, svgScale);
    CheckSpan(saved, vectorModel, vector, 0.04);
    CheckSpan(saved, vectorPage, vector, paperWidth);
    CheckInstance(saved, pngPage, ActiveSpace.PageSpace, layout, image.Id, paperWidth / 40);
    CheckInstance(saved, pngModel, ActiveSpace.ModelSpace, Guid.Empty, image.Id, 1);
    CheckSpan(saved, pngPage, image, paperWidth);
    CheckSpan(saved, pngModel, image, 40);
    Console.WriteLine($"PASS: 40 mm raster and vector on {pageUnit} paper: width {paperWidth:G10}, shared definitions, preserved anchors.");
}

static FurniturePlacementRequest AtFullSize(FurniturePlacementRequest request)
{
    request.Scale = 1;
    return request;
}

FurniturePlacementRequest Raster(FurniturePlacementRequest request, ActiveSpace firstSpace)
{
    request.AssetId = $"raster-{firstSpace}";
    request.FilePath = png;
    request.Metadata = new JObject { ["dimensions_mm"] = new JObject { ["width"] = 40, ["height"] = 30 } };
    return request;
}

void CheckRejected(FurniturePlacementRequest request)
{
    var result = manager.Place(doc, request);
    Require(result.Status == "error" && result.MutationState == "not_started" && result.ErrorCode == "invalid_placement_destination",
        result.Message);
}

static void CheckInstance(File3dm file, FurniturePlacementResult reply, ActiveSpace space, Guid layout, Guid? definition, double scale)
{
    Require(reply.Status == "success", reply.Message);
    Require(reply.Space == space.ToString() && reply.LayoutId == (layout == Guid.Empty ? null : layout.ToString()),
        "Wrong acknowledged space or Layout ID.");
    var item = file.Objects.Single(item => item.Id == Guid.Parse(reply.ObjectGuid));
    Require(item.Attributes.Space == space && item.Attributes.ViewportId == layout, "Wrong persisted space or Layout ID.");
    var instance = (InstanceReferenceGeometry)item.Geometry;
    Require(definition == null || instance.ParentIdefId == definition, "Instance uses the wrong definition.");
    var origin = instance.Xform * Point3d.Origin;
    var x = instance.Xform * new Point3d(1, 0, 0);
    const double tolerance = 1e-9;
    Require(origin.DistanceTo(new Point3d(12, 15, 2)) < tolerance && x.DistanceTo(new Point3d(12, 15 + scale, 2)) < tolerance,
        "Placement changed the input point, rotation or scale.");
}

static void Require(bool passed, string message)
{
    if (!passed) { throw new InvalidOperationException(message); }
}

static void CheckSpan(File3dm file, FurniturePlacementResult reply, InstanceDefinitionGeometry definition, double width)
{
    var placed = (InstanceReferenceGeometry)file.Objects.FindId(Guid.Parse(reply.ObjectGuid)).Geometry;
    using var shape = file.Objects.FindId(definition.GetObjectIds().Single()).Geometry.Duplicate();
    Require(shape.Transform(placed.Xform), "Could not transform the persisted definition geometry.");
    var bounds = shape.GetBoundingBox(true);
    double actual = bounds.Max.Y - bounds.Min.Y;
    Require(Math.Abs(actual - width) < 1e-8, $"{reply.Space} width: {actual}, expected {width}.");
}

static void CheckRaster(File3dm file, FurniturePlacementResult reply, Mesh quad, double paperArea, Point3d[] expected)
{
    var geometry = (InstanceReferenceGeometry)file.Objects.FindId(Guid.Parse(reply.ObjectGuid)).Geometry;
    var points = quad.Vertices.Select(point => geometry.Xform * new Point3d(point)).ToArray();
    var edges = Vector3d.CrossProduct(points[1] - points[0], points[3] - points[0]);

    const double tolerance = 1e-9;
    Require(Math.Abs(edges.Z - paperArea) < tolerance, $"{reply.Space} raster XY area: {edges.Z}, expected {paperArea}.");
    Require(points.Length == expected.Length && points.Zip(expected).All(pair => pair.First.DistanceTo(pair.Second) < tolerance),
        $"{reply.Space} raster has the wrong anchor, size or orientation.");
}
