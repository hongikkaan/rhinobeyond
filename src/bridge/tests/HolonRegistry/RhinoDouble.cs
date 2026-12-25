using System.Collections;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace Rhino
{
    public enum UnitSystem { Millimeters }

    public static class RhinoMath
    {
        public static double UnitScale(UnitSystem from, UnitSystem to) => 1;
    }

    public sealed class RhinoDoc
    {
        private sealed record UndoEvent(EventHandler<CustomUndoEventArgs> Handler, CustomUndoEventArgs Args);
        private readonly Stack<UndoEvent> undo = new();
        private readonly Stack<UndoEvent> redo = new();
        private Stack<UndoEvent> inverse;
        public RhinoDoc(string path)
        {
            Path = path;
            Objects = new ObjectTable();
            Groups = new GroupTable(Objects);
        }

        public string Path { get; }
        public ObjectTable Objects { get; private set; }
        public GroupTable Groups { get; private set; }
        public UnitSystem ModelUnitSystem => UnitSystem.Millimeters;
        public RuntimeDataTable RuntimeData { get; } = new();
        public bool Modified { get; set; }
        public uint RuntimeSerialNumber { get; } = 1;
        public int UndoEvents => undo.Count;
        public bool FailUndoRegistration { get; set; }

        public bool AddCustomUndoEvent(string name, EventHandler<CustomUndoEventArgs> callback, object tag)
        {
            if (FailUndoRegistration)
            {
                return false;
            }

            if (inverse == null)
            {
                redo.Clear();
            }
            (inverse ?? undo).Push(new UndoEvent(callback, new CustomUndoEventArgs(this, name, tag)));
            return true;
        }

        public void Undo() => Restore(undo, redo);
        public void Redo() => Restore(redo, undo);

        private void Restore(Stack<UndoEvent> from, Stack<UndoEvent> to)
        {
            // Rhino captures the inverse action registered by the callback.
            var change = from.Pop();
            inverse = to;
            try { change.Handler(this, change.Args); }
            finally { inverse = null; }
        }

        public RhinoDoc ReopenGeometry() => new RhinoDoc(Path) { Objects = Objects, Groups = Groups };
    }

    public sealed class RuntimeDataTable
    {
        private readonly Dictionary<string, object> data = new();

        public T GetValue<T>(string key, Func<string, T> makeValue)
        {
            if (!data.TryGetValue(key, out var value))
            {
                data.Add(key, value = makeValue(key));
            }
            return (T)value;
        }
    }
}

namespace Rhino.Commands { }

namespace Rhino.DocObjects
{
    public sealed record CustomUndoEventArgs(RhinoDoc Document, string ActionDescription, object Tag);

    public enum ActiveSpace { ModelSpace }

    public sealed class ObjectAttributes
    {
        private readonly Dictionary<string, string> strings = new();
        public ActiveSpace Space => ActiveSpace.ModelSpace;
        public string Name => "Stair";
        internal HashSet<int> Groups { get; } = new();
        public bool IsInGroup(int index) => Groups.Contains(index);
        public string GetUserString(string key) => strings.GetValueOrDefault(key);
        public void SetUserString(string key, string value)
        {
            if (value == null) { strings.Remove(key); }
            else { strings[key] = value; }
        }
        public ObjectAttributes Duplicate()
        {
            var copy = new ObjectAttributes();
            copy.Groups.UnionWith(Groups);
            foreach (var pair in strings) { copy.strings.Add(pair.Key, pair.Value); }
            return copy;
        }
    }

    public sealed class RhinoObject
    {
        public Guid Id { get; } = Guid.NewGuid();
        public ObjectAttributes Attributes { get; set; } = new();
        public GeometryBase Geometry { get; } = new();
        public string ObjectType => "Point";
        public bool IsDeleted => false;
        public bool IsReference => false;
        public bool IsInstanceDefinitionGeometry => false;
    }

    public sealed class ObjectEnumeratorSettings
    {
        public bool NormalObjects { get; set; }
        public bool HiddenObjects { get; set; }
        public bool LockedObjects { get; set; }
        public bool ReferenceObjects { get; set; }
        public bool IdefObjects { get; set; }
        public bool DeletedObjects { get; set; }
    }

    public sealed class ObjectTable
    {
        private readonly Dictionary<Guid, RhinoObject> objects = new();

        public Guid Add()
        {
            var obj = new RhinoObject();
            objects.Add(obj.Id, obj);
            return obj.Id;
        }

        public RhinoObject FindId(Guid id) => objects.GetValueOrDefault(id);
        public IEnumerable<RhinoObject> GetObjectList(ObjectEnumeratorSettings settings) => objects.Values;
        public bool ModifyAttributes(Guid id, ObjectAttributes attributes, bool quiet)
        {
            if (!objects.TryGetValue(id, out var obj)) { return false; }
            obj.Attributes = attributes;
            return true;
        }
    }

    public sealed record Group(int Index, string Name, RhinoObject[] Members)
    {
        private readonly Dictionary<string, string> strings = new();
        public Guid Id { get; } = Guid.NewGuid();
        public bool IsDeleted { get; set; }
        public bool IsReference => false;
        public string GetUserString(string key) => strings.GetValueOrDefault(key);
        public bool SetUserString(string key, string value) { strings[key] = value; return true; }
        public bool DeleteUserString(string key) => strings.Remove(key);
    }

    public sealed class GroupTable(ObjectTable objects) : IEnumerable<Group>
    {
        private readonly List<Group> groups = new();
        public Group this[int index] => groups[index];
        public int Count => groups.Count;
        public Group FindId(Guid id) => groups.Find(group => group.Id == id);
        public bool IsDeleted(int index) => groups[index].IsDeleted;
        public RhinoObject[] GroupMembers(int index) => groups[index].Members;
        public IEnumerator<Group> GetEnumerator() => groups.GetEnumerator();
        IEnumerator IEnumerable.GetEnumerator() => GetEnumerator();

        public int Add(string name, IEnumerable<Guid> ids)
        {
            var index = groups.Count;
            var members = ids.Select(objects.FindId).ToArray();
            groups.Add(new Group(index, name, members));
            foreach (var member in members)
            {
                member.Attributes.Groups.Add(index);
            }
            return index;
        }

        public void RemoveFromGroup(int index, Guid id)
        {
            var group = groups[index];
            groups[index] = group with { Members = group.Members.Where(member => member.Id != id).ToArray() };
            objects.FindId(id).Attributes.Groups.Remove(index);
        }
    }
}

namespace Rhino.Geometry
{
    public readonly record struct Point3d(double X, double Y, double Z);

    public readonly record struct BoundingBox(Point3d Min, Point3d Max)
    {
        public bool IsValid => true;
    }

    public sealed class GeometryBase
    {
        public BoundingBox GetBoundingBox(bool accurate) => new(new Point3d(0, 0, 0), new Point3d(1, 1, 1));
    }
}

namespace Rhino.FileIO
{
    public sealed class FileReadOptions
    {
        public bool OpenMode { get; init; }
        public bool ImportMode { get; init; }
        public bool InsertMode { get; init; }
        public bool NewMode { get; init; }
        public bool ImportReferenceMode { get; init; }
    }

    public sealed class BinaryArchiveWriter
    {
        private readonly MemoryStream stream = new();
        private readonly BinaryWriter writer;

        public BinaryArchiveWriter() => writer = new BinaryWriter(stream);

        public void Write3dmChunkVersion(int major, int minor)
        {
            writer.Write(major);
            writer.Write(minor);
        }

        public void WriteString(string value) => writer.Write(value);
        public BinaryArchiveReader Reader() => new BinaryArchiveReader(new MemoryStream(stream.ToArray()));
    }

    public sealed class BinaryArchiveReader(Stream stream)
    {
        private readonly BinaryReader reader = new(stream);

        public void Read3dmChunkVersion(out int major, out int minor)
        {
            major = reader.ReadInt32();
            minor = reader.ReadInt32();
        }

        public string ReadString() => reader.ReadString();
    }
}

namespace RhinoAlmondBridge
{
    internal static class EditingContext
    {
        internal static (JObject State, object Objects) ObserveObjects(RhinoDoc doc) =>
            (new JObject { ["stable"] = true }, null);
    }

    internal sealed record ScriptResult(string Status, string Message);

    internal sealed class ScriptExecutor
    {
        internal ScriptResult ExecuteAction(RhinoDoc doc, Func<object> action)
        {
            try
            {
                action();
                return new ScriptResult("success", "");
            }
            catch (Exception error)
            {
                return new ScriptResult("error", error.Message);
            }
        }
    }
}
