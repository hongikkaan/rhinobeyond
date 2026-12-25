using System.Drawing;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace Rhino
{
    public sealed class RhinoDoc
    {
        public ObjectTable Objects { get; } = new();
        public GroupTable Groups { get; } = new();
        public LayerTable Layers { get; } = new();
        public UnitSystem ModelUnitSystem { get; set; } = UnitSystem.Meters;
        public double ModelAbsoluteTolerance { get; set; } = 0.001;
    }

    public sealed class LayerTable : List<Layer>
    {
        public Layer FindIndex(int index) => index >= 0 && index < Count ? this[index] : null;
    }

    public sealed class GroupTable : List<Group>
    {
        private readonly Dictionary<int, RhinoObject[]> membersByIndex = new();
        public void SetMembers(int index, params RhinoObject[] members) => membersByIndex[index] = members;
        public RhinoObject[] GroupMembers(int index) => membersByIndex.TryGetValue(index, out var m) ? m : Array.Empty<RhinoObject>();
    }

    public sealed class ObjectTable
    {
        private readonly List<RhinoObject> items = new();
        private readonly List<ClippingPlaneObject> clippingPlanes = new();
        public void Add(RhinoObject obj)
        {
            items.Add(obj);
            if (obj is ClippingPlaneObject cp) clippingPlanes.Add(cp);
        }
        public IEnumerable<RhinoObject> GetObjectList(ObjectEnumeratorSettings _) => items.Where(o => o.Visible);
        public RhinoObject[] GetSelectedObjects(bool _lights, bool _grips) => items.ToArray();
        public RhinoObject FindId(Guid id) => items.FirstOrDefault(o => o.Id == id);
        public ClippingPlaneObject[] FindClippingPlanesForViewport(RhinoViewport viewport) =>
            clippingPlanes.Where(cp => !cp.IsDeleted && cp.ActiveViewportIds.Contains(viewport.Id)).ToArray();
    }
}

namespace Rhino.DocObjects
{
    public enum ActiveSpace { None, ModelSpace, PageSpace }

    public sealed class Layer
    {
        public string FullPath { get; set; } = "Default";
    }

    public sealed class Group
    {
        public Guid Id { get; set; } = Guid.NewGuid();
        public int Index { get; set; }
        public string Name { get; set; } = "";
        public bool IsDeleted { get; set; }
    }

    public sealed class ObjectAttributes
    {
        public ActiveSpace Space { get; set; } = ActiveSpace.ModelSpace;
        public int LayerIndex { get; set; }
    }

    public sealed class ObjectEnumeratorSettings
    {
        public bool NormalObjects { get; set; }
        public bool HiddenObjects { get; set; }
        public bool LockedObjects { get; set; }
        public bool ReferenceObjects { get; set; }
        public bool DeletedObjects { get; set; }
        public bool IdefObjects { get; set; }
        public bool VisibleFilter { get; set; }
    }

    public class RhinoObject
    {
        public RhinoObject(BoundingBox bounds, string name = "", string typeLabel = "Brep", int layerIndex = 0)
        {
            Bounds = bounds;
            Name = name;
            ObjectType = typeLabel;
            Attributes = new ObjectAttributes { LayerIndex = layerIndex };
            Geometry = new GeometryProxy(bounds);
        }

        public Guid Id { get; } = Guid.NewGuid();
        public string Name { get; set; }
        public string ObjectType { get; }
        public bool Visible { get; set; } = true;
        public bool IsDeleted { get; set; }
        public bool IsInstanceDefinitionGeometry { get; set; }
        public ObjectAttributes Attributes { get; }
        public BoundingBox Bounds { get; }
        public GeometryProxy Geometry { get; }
    }

    public sealed class ClippingPlaneSurfaceProxy
    {
        public Plane Plane { get; set; }
        public Guid[] BoundViewports { get; set; } = Array.Empty<Guid>();
        public Guid[] ViewportIds() => BoundViewports;
    }

    public sealed class ClippingPlaneObject : RhinoObject
    {
        public ClippingPlaneObject(Plane plane, params Guid[] viewportIds)
            : base(new BoundingBox(plane.Origin - new Vector3d(1, 1, 1), plane.Origin + new Vector3d(1, 1, 1)), "ClipPlane", "ClipPlane", 0)
        {
            ActiveViewportIds = new HashSet<Guid>(viewportIds);
            ClippingPlaneGeometry = new ClippingPlaneSurfaceProxy { Plane = plane, BoundViewports = viewportIds };
        }

        public HashSet<Guid> ActiveViewportIds { get; }
        public ClippingPlaneSurfaceProxy ClippingPlaneGeometry { get; }
    }

    public sealed class GeometryProxy
    {
        private readonly BoundingBox bounds;
        public GeometryProxy(BoundingBox bounds) => this.bounds = bounds;
        public BoundingBox GetBoundingBox(bool _) => bounds;
    }

    public sealed class InstanceDefinition
    {
        private readonly RhinoObject[] objects;
        public InstanceDefinition(string name, params RhinoObject[] objects)
        {
            Name = name;
            this.objects = objects;
        }
        public string Name { get; }
        public int ObjectCount => objects.Length;
        public RhinoObject[] GetObjects() => objects;
    }

    public sealed class InstanceObject : RhinoObject
    {
        public InstanceObject(InstanceDefinition definition, Transform xform, string name = "", int layerIndex = 0)
            : base(TransformBounds(definition.GetObjects(), xform), name, "InstanceReference", layerIndex)
        {
            InstanceDefinition = definition;
            InstanceXform = xform;
        }

        public InstanceDefinition InstanceDefinition { get; }
        public Transform InstanceXform { get; }

        private static BoundingBox TransformBounds(RhinoObject[] objects, Transform xform)
        {
            var box = BoundingBox.Empty;
            foreach (var obj in objects)
                box.Union(obj.Bounds);
            box.Transform(xform);
            return box;
        }
    }
}

namespace Rhino.Display
{
    public sealed class DisplayPipelineAttributes
    {
        public bool ShadingEnabled { get; set; } = true;
        public bool XrayAllObjects { get; set; } = false;
    }

    public sealed class DisplayModeDescription
    {
        public string EnglishName { get; set; } = "Shaded";
        public DisplayPipelineAttributes DisplayAttributes { get; set; } = new();
    }

    public sealed class RhinoViewport
    {
        public Guid Id { get; set; } = Guid.NewGuid();
        public Size Size { get; set; } = new(1024, 768);
        public Point3d CameraLocation { get; set; } = new(0, 0, 1000);
        public Vector3d CameraDirection { get; set; } = new(0, 0, -1);
        public Plane? NearPlaneOverride { get; set; }
        public DisplayModeDescription DisplayMode { get; set; }
        public Func<Point3d, Point2d> CustomProjector { get; set; }
        public Func<int, int, Point3d> MockZBufferLookup { get; set; }

        public bool GetFrustumNearPlane(out Plane plane)
        {
            if (NearPlaneOverride.HasValue)
            {
                plane = NearPlaneOverride.Value;
                return true;
            }
            plane = new Plane(CameraLocation + CameraDirection * 1.0, -CameraDirection);
            return true;
        }

        public bool IsVisible(BoundingBox bounds)
        {
            if (!bounds.IsValid) return false;
            if (CustomProjector != null) return true;
            return bounds.Max.X >= 0 && bounds.Min.X <= Size.Width && bounds.Max.Y >= 0 && bounds.Min.Y <= Size.Height;
        }

        public Point2d WorldToClient(Point3d point) =>
            CustomProjector != null ? CustomProjector(point) : new Point2d(point.X, point.Y);
    }

    public sealed class ZBufferCapture : IDisposable
    {
        private readonly RhinoViewport viewport;
        public ZBufferCapture(RhinoViewport viewport) => this.viewport = viewport;
        public int HitCount() => viewport?.MockZBufferLookup != null ? 1 : 0;
        public Point3d WorldPointAt(int x, int y) =>
            viewport?.MockZBufferLookup != null ? viewport.MockZBufferLookup(x, y) : Point3d.Unset;
        public void Dispose() { }
    }
}
