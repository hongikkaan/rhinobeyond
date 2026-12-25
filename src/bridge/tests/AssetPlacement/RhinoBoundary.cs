using Rhino.Display;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;

namespace Rhino.Display
{
    [Flags]
    internal enum ViewTypeFilter { Model = 1, Page = 2 }

    internal class RhinoView(Viewport mainViewport)
    {
        internal Viewport MainViewport { get; } = mainViewport;
        internal Viewport ActiveViewport { get; } = new(Guid.NewGuid());
    }

    internal sealed class RhinoPageView(Viewport mainViewport) : RhinoView(mainViewport);
}

namespace Rhino
{
    public sealed class RhinoDoc
    {
        private static RhinoDoc _commandDocument;
        internal static RhinoDoc ActiveDoc => _commandDocument ?? throw new InvalidOperationException("Placement used the active document.");
        internal bool IsReadOnly => false;
        internal bool UndoRecordingIsActive => false;
        internal bool UndoActive => false;
        internal bool RedoActive => false;
        internal uint RuntimeSerialNumber => 1;
        internal int InCommand(bool _) => _commandDocument == this ? 1 : 0;
        internal int UndoRecords { get; private set; }
        internal uint BeginUndoRecord(string _) => (uint)++UndoRecords;
        internal void EndUndoRecord(uint _) { }
        internal UnitSystem ModelUnitSystem => File.Settings.ModelUnitSystem;
        internal UnitSystem PageUnitSystem => File.Settings.PageUnitSystem;
        internal File3dm File { get; } = new();
        internal ViewTable Views { get; } = new();
        internal DefinitionTable InstanceDefinitions { get; }
        internal ObjectTable Objects { get; }
        internal HatchTable HatchPatterns { get; } = new();
        internal MaterialTable Materials => new(File);
        internal int Imports { get; private set; }
        internal Guid StagedId { get; private set; }
        internal int Layer { get; }

        internal RhinoDoc(UnitSystem pageUnits = UnitSystem.Millimeters)
        {
            File.Settings.ModelUnitSystem = UnitSystem.Meters;
            File.Settings.PageUnitSystem = pageUnits;
            Layer = File.AllLayers.AddLayer("Assets", System.Drawing.Color.Black);
            InstanceDefinitions = new(File);
            Objects = new(File, InstanceDefinitions, Views);
        }

        internal bool Import(string _)
        {
            Imports++;
            // A 40 mm SVG span arrives as 0.04 model m; staging attributes are not reused.
            using var line = new LineCurve(Point3d.Origin, new Point3d(0.04, 0, 0));
            using var attr = new ObjectAttributes { LayerIndex = Layer, Space = ActiveSpace.PageSpace,
                ViewportId = Views.OtherPage.MainViewport.Id };
            StagedId = File.Objects.Add(line, attr);
            return StagedId != Guid.Empty;
        }

        internal T RunPanelCommand<T>(Func<T> action)
        {
            _commandDocument = this;
            try { return action(); }
            finally { _commandDocument = null; }
        }
    }

    internal static class RhinoApp
    {
        internal static bool RunScript(string _, bool __) => throw new InvalidOperationException("Used global import.");
        internal static void WriteLine(string _) { }
    }

    internal sealed class ViewTable
    {
        internal RhinoView Model { get; } = new(new(Guid.NewGuid()));
        internal RhinoPageView Target { get; } = new(new(Guid.NewGuid()));
        internal RhinoPageView OtherPage { get; } = new(new(Guid.NewGuid()));
        internal RhinoView ActiveView { get; set; }
        internal ViewTable() => ActiveView = Model;
        internal RhinoPageView[] GetPageViews() => [Target, OtherPage];
        internal RhinoView[] GetStandardRhinoViews() => [Model];
        internal RhinoView[] GetViewList(ViewTypeFilter filter)
        {
            var views = new List<RhinoView>();
            if (filter.HasFlag(ViewTypeFilter.Model)) views.Add(Model);
            if (filter.HasFlag(ViewTypeFilter.Page)) { views.Add(Target); views.Add(OtherPage); }
            return views.ToArray();
        }
        internal void Redraw() { }
    }

    internal record Viewport(Guid Id);

    internal sealed class ObjectTable(File3dm file, DefinitionTable definitions, ViewTable views) : IEnumerable<RhinoObject>
    {
        internal bool DropDestination { get; set; }
        public IEnumerator<RhinoObject> GetEnumerator() => GetObjectList(null).GetEnumerator();
        System.Collections.IEnumerator System.Collections.IEnumerable.GetEnumerator() => GetEnumerator();
        internal IEnumerable<RhinoObject> GetObjectList(ObjectEnumeratorSettings _) =>
            file.Objects.Where(item => !item.Attributes.IsInstanceDefinitionObject).Select(item => new RhinoObject(item));
        internal Guid AddInstanceObject(int index, Transform transform, ObjectAttributes attr)
        {
            if (DropDestination)
            {
                attr = attr.Duplicate();
                attr.Space = ActiveSpace.ModelSpace;
                attr.ViewportId = Guid.Empty;
            }
            else if (views.ActiveView is RhinoPageView activePage)
            {
                attr = attr.Duplicate();
                attr.Space = ActiveSpace.PageSpace;
                attr.ViewportId = activePage.MainViewport.Id;
            }
            return file.Objects.AddInstanceObject(definitions[index].FileIndex, transform, attr);
        }
        internal RhinoObject FindId(Guid id) => file.Objects.FindId(id) is { } item ? new(item) : null;
        internal bool Delete(Guid id, bool _) => file.Objects.Delete(id);
    }

    internal sealed class DefinitionTable(File3dm file) : List<InstanceDefinition>
    {
        internal int Add(string name, string description, Point3d origin, IEnumerable<GeometryBase> geometry,
            IEnumerable<ObjectAttributes> attributes)
        {
            int fileIndex = file.AllInstanceDefinitions.Add(name, description, origin, geometry, attributes);
            if (fileIndex < 0) { return -1; }
            int index = Count;
            Add(new InstanceDefinition(file) { Name = name, Index = index, FileIndex = fileIndex,
                ObjectCount = geometry.Count(), UnitSystem = file.Settings.ModelUnitSystem });
            return index;
        }
        internal int Add(string name, string description, Point3d origin, GeometryBase geometry, ObjectAttributes attributes) =>
            Add(name, description, origin, [geometry], [attributes]);
        internal bool ModifySourceArchive(int index, FileReference source, InstanceDefinitionUpdateType type, bool _)
        {
            this[index].SourceArchive = source.FullPath;
            this[index].UpdateType = type;
            return true;
        }
        internal bool UpdateLinkedInstanceDefinition(int index, string _, bool __, bool ___)
        {
            this[index].ArchiveFileStatus = InstanceDefinitionArchiveFileStatus.LinkedFileIsUpToDate;
            return true;
        }
        internal bool Delete(int _, bool __, bool ___) => throw new NotSupportedException();
    }

    internal sealed class MaterialTable(File3dm file)
    {
        internal int Add() => file.AllMaterials.AddMaterial(new Material());
        internal Material this[int index] => file.AllMaterials.FindIndex(index);
    }

    internal sealed class HatchTable
    {
        private readonly List<HatchPattern> _patterns = [];
        internal int Count => _patterns.Count;
        internal int Add(HatchPattern pattern)
        {
            _patterns.Add(pattern);
            return _patterns.Count - 1;
        }
        internal HatchPattern FindName(string name) => _patterns.Find(pattern => pattern.Name == name);
    }
}

namespace Rhino.DocObjects
{
    internal sealed class ObjectEnumeratorSettings { internal bool HiddenObjects { get; set; } }
    internal sealed class RhinoObject(File3dmObject item)
    {
        internal Guid Id => item.Id;
        internal bool IsDeleted => false;
        internal ObjectAttributes Attributes => item.Attributes;
        internal GeometryBase Geometry => item.Geometry;
    }
    internal sealed class InstanceDefinition(File3dm file)
    {
        internal string Name { get; init; }
        internal int Index { get; init; }
        internal int FileIndex { get; init; }
        internal int ObjectCount { get; init; }
        internal bool IsDeleted => false;
        internal string SourceArchive { get; set; }
        internal UnitSystem UnitSystem { get; set; }
        internal InstanceDefinitionUpdateType UpdateType { get; set; }
        internal InstanceDefinitionLayerStyle LayerStyle { get; set; }
        internal InstanceDefinitionArchiveFileStatus ArchiveFileStatus { get; set; }
        internal Guid[] GetReferences(int _)
        {
            var definition = file.AllInstanceDefinitions.Single(item => item.Name == Name);
            return file.Objects.Where(item => item.Geometry is InstanceReferenceGeometry occurrence &&
                    occurrence.ParentIdefId == definition.Id)
                .Select(item => item.Id).ToArray();
        }
    }

    // Rhino3dm has the type but not RhinoCommon's file importer.
    internal sealed class HatchPattern(string name)
    {
        internal string Name { get; } = name;
        internal static HatchPattern[] ReadFromFile(string path, bool _) =>
            [new(File.ReadAllText(path).Split(',')[0].TrimStart('*'))];
    }
}

namespace RhinoAlmondBridge
{
    internal static class DrawingAssetGeometry
    {
        internal sealed class AssetDependencyException : Exception { }
        internal static void RequireSelfContainedDefinitions(File3dm _) { }
    }
    internal static class MaterialFloor
    {
        internal static void Write(ObjectAttributes attr, string floor) => attr.SetUserString("fixture-floor", floor);
        internal static bool Matches(ObjectAttributes attr, string floor) => attr.GetUserString("fixture-floor") == floor;
    }
    internal static class DocumentLayers
    {
        internal static int Ensure(Rhino.RhinoDoc doc, string _) => doc.Layer;
    }
    internal static class RenderDialogGuard
    {
        internal static void SuppressMissingSupportPrompts() { }
    }
}

namespace System.Drawing
{
    internal sealed class Bitmap : IDisposable
    {
        // Exercise placement, not bitmap decoding or texture drawing.
        internal Bitmap(string _) { }
        internal int Width => 1;
        internal int Height => 1;
        public void Dispose() { }
    }
}
