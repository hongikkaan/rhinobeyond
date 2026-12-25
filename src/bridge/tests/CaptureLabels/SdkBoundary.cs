using System.Drawing;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace Rhino
{
    public sealed class RhinoDoc
    {
        public ObjectTable Objects { get; } = new();
        public GroupTable Groups { get; } = new();
        public LayerTable Layers { get; } = new();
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
        public void Add(RhinoObject obj) => items.Add(obj);
        public IEnumerable<RhinoObject> GetObjectList(ObjectEnumeratorSettings _) => items.Where(o => o.Visible);
        public RhinoObject[] GetSelectedObjects(bool _lights, bool _grips) => items.ToArray();
        public RhinoObject FindId(Guid id) => items.FirstOrDefault(o => o.Id == id);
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
    public sealed class RhinoViewport
    {
        public Size Size { get; set; } = new(1024, 768);

        public bool IsVisible(BoundingBox bounds)
        {
            if (!bounds.IsValid) return false;
            return bounds.Max.X >= 0 && bounds.Min.X <= Size.Width && bounds.Max.Y >= 0 && bounds.Min.Y <= Size.Height;
        }

        public Point2d WorldToClient(Point3d point) => new(point.X, point.Y);
    }
}
