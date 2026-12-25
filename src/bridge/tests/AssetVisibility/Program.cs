using System.Drawing;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;
using RhinoAlmondBridge;

string folder = Directory.CreateDirectory(args[0]).FullName;
string source = Path.Combine(folder, "source.3dm");
string output = Path.Combine(folder, "normalized.3dm");
var expected = new Dictionary<string, bool>
{
    ["visible"] = true, ["hidden"] = false, ["hidden-by-parent"] = false,
    ["original-target"] = false, ["model-off"] = false, ["hidden-object"] = false,
    ["visible-member"] = true, ["hidden-member"] = false,
    ["visible-instance"] = true, ["hidden-instance"] = false
};

static ObjectAttributes On(int layer, string name)
{
    return new ObjectAttributes { LayerIndex = layer, Name = name };
}

static void Write(File3dm model, string path)
{
    if (!model.Write(path, new File3dmWriteOptions()))
    {
        throw new Exception("Could not save " + path);
    }
}

static void Check(File3dm model, Dictionary<string, bool> expected, int? target)
{
    var actual = new Dictionary<string, bool>();
    var definition = model.AllInstanceDefinitions.Single();
    var memberIds = definition.GetObjectIds().ToHashSet();
    foreach (var item in model.Objects)
    {
        var attr = item.Attributes;
        var layer = model.AllLayers.FindIndex(attr.LayerIndex);
        bool visible = attr.Visible;
        if (target.HasValue && attr.LayerIndex != target.Value)
        {
            throw new Exception("Wrong asset layer for " + attr.Name);
        }
        while (layer != null)
        {
            visible &= layer.IsVisible && layer.ModelIsVisible;
            layer = model.AllLayers.FindId(layer.ParentLayerId);
        }
        actual.Add(attr.Name, visible);
        if (attr.IsInstanceDefinitionObject != attr.Name.EndsWith("-member") ||
            memberIds.Contains(item.Id) != attr.IsInstanceDefinitionObject)
        {
            throw new Exception("Incorrect definition membership for " + attr.Name);
        }
        if (item.Geometry is InstanceReferenceGeometry instance && instance.ParentIdefId != definition.Id)
        {
            throw new Exception("Lost the shared block reference for " + attr.Name);
        }
    }
    foreach (var (name, visible) in expected)
    {
        if (actual[name] != visible)
        {
            throw new Exception($"Incorrect visibility for {name}: expected {visible}, found {actual[name]}.");
        }
    }
    if (actual.Count != expected.Count)
    {
        throw new Exception("The 3DM object count changed.");
    }
}

using (var model = new File3dm())
{
    int on = model.AllLayers.AddLayer("On", Color.Black);
    int off = model.AllLayers.AddLayer("Off", Color.Black);
    var disabled = model.AllLayers.FindIndex(off);
    disabled.IsVisible = false;
    int child = model.AllLayers.AddLayer("Child", Color.Black, disabled.Id);
    int modelOff = model.AllLayers.AddLayer("ModelOff", Color.Black);
    model.AllLayers.FindIndex(modelOff).ModelIsVisible = false;
    var parent = model.AllLayers.FindIndex(model.AllLayers.AddLayer("ASSETS", Color.Black));
    int target = model.AllLayers.AddLayer("3D", Color.Black, parent.Id);
    parent.IsVisible = false;

    using var mesh = new Mesh();
    mesh.Vertices.Add(0, 0, 0);
    mesh.Vertices.Add(1, 0, 0);
    mesh.Vertices.Add(0, 1, 0);
    mesh.Faces.AddFace(0, 1, 2);
    model.Objects.AddMesh(mesh, On(on, "visible"));
    model.Objects.AddMesh(mesh, On(off, "hidden"));
    model.Objects.AddMesh(mesh, On(child, "hidden-by-parent"));
    model.Objects.AddMesh(mesh, On(modelOff, "model-off"));
    model.Objects.AddMesh(mesh, On(target, "original-target"));
    using var hidden = On(on, "hidden-object");
    hidden.Visible = false;
    model.Objects.AddMesh(mesh, hidden);

    int block = model.AllInstanceDefinitions.Add("Shared", "", Point3d.Origin,
        new[] { mesh, mesh }, new[] { On(on, "visible-member"), On(child, "hidden-member") });
    model.Objects.AddInstanceObject(block, Transform.Identity, On(on, "visible-instance"));
    model.Objects.AddInstanceObject(block, Transform.Translation(2, 0, 0), On(off, "hidden-instance"));
    Write(model, source);
}

AssetLayerVisibility original;
using (var model = File3dm.Read(source))
{
    Check(model, expected, null);
    var parent = model.AllLayers.FindName("ASSETS", Guid.Empty);
    var target = model.AllLayers.FindName("3D", parent.Id);
    original = new AssetLayerVisibility(model);
    original.MoveTo(model, parent, target);
    Write(model, output);
}

using (var model = File3dm.Read(output))
{
    var parent = model.AllLayers.FindName("ASSETS", Guid.Empty);
    var target = model.AllLayers.FindName("3D", parent.Id);
    Check(model, expected, target.Index);
    original.Verify(model);
    if (new AssetLayerVisibility(model).MoveTo(model, parent, target))
    {
        throw new Exception("Refreshing normalized visibility should preserve the source bytes.");
    }
}
Console.WriteLine("PASS: 3DM object, parent layer, Model On, shared definition and instance visibility.");

using (var model = new File3dm())
{
    var parent = model.AllLayers.FindIndex(model.AllLayers.AddLayer("ASSETS", Color.Black));
    var target = model.AllLayers.FindIndex(model.AllLayers.AddLayer("3D", Color.Black, parent.Id));
    var sourceLayer = model.AllLayers.FindIndex(model.AllLayers.AddLayer("Locked contents", Color.Black));
    sourceLayer.IsVisible = false;
    using var locked = On(sourceLayer.Index, "locked");
    locked.Mode = ObjectMode.Locked;
    var lockedId = model.Objects.AddPoint(Point3d.Origin, locked);

    var originalLock = new AssetLayerVisibility(model);
    originalLock.MoveTo(model, parent, target);
    var lockedPath = Path.Combine(folder, "locked.3dm");
    Write(model, lockedPath);
    using var restored = File3dm.Read(lockedPath);
    originalLock.Verify(restored);
    if (restored.Objects.FindId(lockedId).Attributes.Mode != ObjectMode.Locked)
    {
        throw new Exception("Lost the lock on a hidden object.");
    }
}

static void ExpectConflict(Action action, string reason)
{
    try
    {
        action();
    }
    catch (ArgumentException error) when (error.Message.Contains(reason))
    {
        return;
    }
    throw new Exception("Expected normalization to reject " + reason);
}

string viewsPath = Path.Combine(folder, "views.3dm");
Guid viewId = Guid.NewGuid();
using (var model = new File3dm())
{
    using var view = new ViewInfo { Name = "Perspective" };
    view.Viewport.Id = viewId;
    model.AllViews.Add(view);
    var parent = model.AllLayers.FindIndex(model.AllLayers.AddLayer("ASSETS", Color.Black));
    model.AllLayers.AddLayer("3D", Color.Black, parent.Id);
    foreach (string name in new[] { "first", "second" })
    {
        var layer = model.AllLayers.FindIndex(model.AllLayers.AddLayer(name, Color.Black));
        layer.SetPerViewportVisible(viewId, false);
        layer.SetPerViewportColor(viewId, name == "first" ? Color.Red : Color.Blue);
        model.Objects.AddPoint(Point3d.Origin, On(layer.Index, name));
    }
    Write(model, viewsPath);
}

using (var model = File3dm.Read(viewsPath))
{
    var parent = model.AllLayers.FindName("ASSETS", Guid.Empty);
    var target = model.AllLayers.FindName("3D", parent.Id);
    var originalViews = new AssetLayerVisibility(model);
    originalViews.MoveTo(model, parent, target);
    string saved = Path.Combine(folder, "normalized-views.3dm");
    Write(model, saved);
    using var restored = File3dm.Read(saved);
    originalViews.Verify(restored);
    var result = restored.AllLayers.FindId(target.Id);
    if (!result.ModelIsVisible || result.PerViewportIsVisible(viewId))
    {
        throw new Exception("Lost the common saved viewport override.");
    }
}

using (var model = File3dm.Read(viewsPath))
{
    var parent = model.AllLayers.FindName("ASSETS", Guid.Empty);
    var target = model.AllLayers.FindName("3D", parent.Id);
    model.AllLayers.FindName("second", Guid.Empty).SetPerViewportVisible(viewId, true);
    ExpectConflict(() => new AssetLayerVisibility(model).MoveTo(model, parent, target), "same saved viewport");
}

using (var model = File3dm.Read(source))
{
    var parent = model.AllLayers.FindName("ASSETS", Guid.Empty);
    var target = model.AllLayers.FindName("3D", parent.Id);
    var hidden = model.Objects.First(item => item.Attributes.Name == "hidden");
    hidden.Attributes.Mode = ObjectMode.Locked;
    ExpectConflict(() => new AssetLayerVisibility(model).MoveTo(model, parent, target), "locked object");
}
Console.WriteLine("PASS: compatible and conflicting saved viewport and lock settings.");
