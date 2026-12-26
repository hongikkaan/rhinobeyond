#nullable enable
using System.Drawing;
using Rhino.DocObjects;

namespace Rhino
{
    public sealed class RhinoDoc
    {
        public static RhinoDoc? ActiveDoc { get; set; }
        public LinetypeTable Linetypes { get; } = new();
        public LayerTable Layers { get; } = new();
        public ObjectTable Objects { get; } = new();
        public ViewTable Views { get; } = new();
    }

    public sealed class LinetypeTable : List<Linetype>
    {
        public Linetype? FindName(string name) =>
            this.FirstOrDefault(lt => !lt.IsDeleted && string.Equals(lt.Name, name, StringComparison.OrdinalIgnoreCase));

        public new int Add(Linetype lt)
        {
            var copy = lt.Clone();
            copy.Index = Count;
            base.Add(copy);
            return copy.Index;
        }

        public bool Modify(Linetype lt, int index, bool _quiet)
        {
            if (index < 0 || index >= Count) return false;
            var copy = lt.Clone();
            copy.Index = index;
            this[index] = copy;
            return true;
        }
    }

    public sealed class LayerTable : List<Layer>
    {
        public int AddLayer(Layer layer)
        {
            layer.Index = Count;
            Add(layer);
            return layer.Index;
        }

        public bool Modify(Layer layer, int index, bool _quiet)
        {
            if (index < 0 || index >= Count) return false;
            layer.Index = index;
            this[index] = layer;
            return true;
        }
    }

    public sealed class ObjectTable
    {
        private readonly Dictionary<int, List<RhinoObject>> _byLayer = new();
        public RhinoObject[] FindByLayer(Layer layer) =>
            _byLayer.TryGetValue(layer.Index, out var list) ? list.ToArray() : Array.Empty<RhinoObject>();
    }

    public sealed class ViewTable
    {
        public void Redraw() { }
    }
}

namespace Rhino.DocObjects
{
    public enum ObjectLinetypeSource
    {
        LinetypeFromLayer,
        LinetypeFromObject,
    }

    public sealed class ObjectAttributes
    {
        public ObjectLinetypeSource LinetypeSource { get; set; } = ObjectLinetypeSource.LinetypeFromLayer;
        public int LinetypeIndex { get; set; } = -1;
    }

    public sealed class RhinoObject
    {
        public ObjectAttributes Attributes { get; } = new();
    }

    public sealed class Layer
    {
        public Guid Id { get; set; } = Guid.NewGuid();
        public Guid ParentLayerId { get; set; } = Guid.Empty;
        public int Index { get; set; }
        public string Name { get; set; } = "";
        public bool IsDeleted { get; set; }
        public bool IsReference { get; set; }
        public Color Color { get; set; } = Color.Black;
        public Color PlotColor { get; set; } = Color.Black;
        public double PlotWeight { get; set; }
        public int LinetypeIndex { get; set; } = -1;
        public void EnsurePrivateCopy() { }
    }

    public sealed class Linetype
    {
        private readonly List<(double Length, bool Solid)> _segments = new();
        public int Index { get; set; }
        public string Name { get; set; } = "";
        public bool IsDeleted { get; set; }
        public int SegmentCount => _segments.Count;

        public void AppendSegment(double length, bool isSolid) => _segments.Add((length, isSolid));

        public void GetSegment(int index, out double length, out bool isSolid)
        {
            var seg = _segments[index];
            length = seg.Length;
            isSolid = seg.Solid;
        }

        internal Linetype Clone()
        {
            var copy = new Linetype { Index = Index, Name = Name, IsDeleted = IsDeleted };
            copy._segments.AddRange(_segments);
            return copy;
        }
    }
}

namespace RhinoBeyond.Engine
{
    public sealed record MutationOutcome(bool Success, string State, string? Error);

    public static class NativeUndoRecord
    {
        public static MutationOutcome Run(Rhino.RhinoDoc _doc, string _name, Action action)
        {
            action();
            return new MutationOutcome(true, "completed", null);
        }
    }
}

namespace RhinoBeyondBridge
{
    public static class DocumentLayers
    {
        public static int Ensure(Rhino.RhinoDoc doc, string path)
        {
            Guid parent = Guid.Empty;
            Layer? current = null;
            foreach (var part in path.Split("::", StringSplitOptions.None))
            {
                current = doc.Layers.FirstOrDefault(l =>
                    !l.IsDeleted && !l.IsReference && l.ParentLayerId == parent &&
                    string.Equals(l.Name, part, StringComparison.OrdinalIgnoreCase));
                if (current == null)
                {
                    current = new Layer { Name = part, ParentLayerId = parent };
                    doc.Layers.AddLayer(current);
                }
                parent = current.Id;
            }
            return current?.Index ?? -1;
        }
    }
}
