using System.Runtime.CompilerServices;
using Rhino.Collections;
using Rhino.Geometry;
using Rhino.Runtime;

namespace Rhino.DocObjects
{
    // Rhino3dm has attribute and geometry storage but lacks a document RhinoObject.
    internal sealed record RhinoObject(ObjectAttributes Attributes, GeometryBase Geometry);
}

namespace RhinoAlmondBridge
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
        private static ArchivableDictionary ExistingDictionary(CommonObject owner) => MetadataSdkBoundary.Read(owner);
    }
}
