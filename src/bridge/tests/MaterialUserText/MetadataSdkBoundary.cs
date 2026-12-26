using System.Runtime.CompilerServices;
using Rhino.Collections;
using Rhino.Geometry;
using Rhino.Runtime;

namespace Rhino
{
    internal sealed class RhinoDoc
    {
        internal IEnumerable<DocObjects.Group> Groups { get; } = Array.Empty<DocObjects.Group>();
        internal DocObjects.LayerTable Layers { get; } = new();
        internal IEnumerable<DocObjects.InstanceDefinition> InstanceDefinitions { get; } = Array.Empty<DocObjects.InstanceDefinition>();
        internal IEnumerable<DocObjects.Material> Materials { get; } = Array.Empty<DocObjects.Material>();
        internal IEnumerable<Render.RenderMaterial> RenderMaterials { get; } = Array.Empty<Render.RenderMaterial>();
    }
}

namespace Rhino.Render
{
    internal sealed class RenderMaterial
    {
        internal Guid Id { get; init; }
        internal string Name { get; init; }
    }
}

namespace Rhino.DocObjects
{
    internal sealed class LayerTable : List<Layer>
    {
        internal Layer FindIndex(int _) => null;
    }

    internal sealed class Material
    {
        internal Guid Id { get; init; }
        internal string Name { get; init; }
        internal bool IsDeleted => false;
        internal Guid RenderMaterialInstanceId => Guid.Empty;
    }

    // Rhino3dm has attribute and geometry storage but lacks a document RhinoObject.
    internal class RhinoObject(ObjectAttributes Attributes, GeometryBase Geometry)
    {
        internal ObjectAttributes Attributes { get; } = Attributes;
        internal GeometryBase Geometry { get; } = Geometry;
        internal Guid Id { get; init; } = Guid.NewGuid();
        internal string Name => Attributes?.Name;
        internal bool IsDeleted => false;
        internal ObjectType ObjectType { get; init; } = ObjectType.Brep;
        internal Render.RenderMaterial GetRenderMaterial(bool _) => null;
        internal Material GetMaterial(bool _) => null;
    }

    internal sealed class InstanceDefinition
    {
        internal Guid Id { get; init; }
        internal string Name { get; init; }
        internal bool IsDeleted => false;
    }

    internal sealed class InstanceObject(ObjectAttributes attributes, GeometryBase geometry) : RhinoObject(attributes, geometry)
    {
        internal InstanceDefinition InstanceDefinition { get; init; }
    }
}

namespace RhinoBeyondBridge
{
    internal static class MetadataSdkBoundary
    {
        // Rhino3dm cannot attach managed RhinoCommon dictionaries to arbitrary owners.
        private static readonly ConditionalWeakTable<CommonObject, ArchivableDictionary> Dictionaries = new();

        internal static ArchivableDictionary DictionaryOf(CommonObject owner) => Dictionaries.GetOrCreateValue(owner);

        internal static ArchivableDictionary Read(CommonObject owner) =>
            Dictionaries.TryGetValue(owner, out var dictionary) ? dictionary : null;
    }

    public static partial class ObjectObservation
    {
        internal sealed class ObservedGroups
        {
            internal (bool Complete, Rhino.DocObjects.RhinoObject[] Members) Read(Rhino.DocObjects.Group _) =>
                (false, Array.Empty<Rhino.DocObjects.RhinoObject>());
        }

        private static ArchivableDictionary ExistingDictionary(CommonObject owner) => MetadataSdkBoundary.Read(owner);
    }
}
