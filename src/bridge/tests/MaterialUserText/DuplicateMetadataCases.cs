using Rhino.DocObjects;
using Rhino.Geometry;
using RhinoAlmondBridge;

internal static class DuplicateMetadataCases
{
    internal static void Run()
    {
        using var attributes = new ObjectAttributes();
        using var geometry = new Point(Point3d.Origin);
        var obj = new RhinoObject(attributes, geometry);
        string Read() => ObjectObservation.IntersectionMetadataDigest(obj);

        var original = Read();
        Require(original != null && original == Read(), "Unchanged metadata lacks stable evidence.");
        attributes.SetUserString("note", "one");
        var before = Read();
        attributes.SetUserString("note", "two");
        Require(before != null && Read() != null && Read() != before, "Short User Text change was missed.");

        const int HiddenKeyIndex = 65; // The comparison displays at most 64 keys.
        for (int i = 0; i < HiddenKeyIndex; i++)
        {
            attributes.SetUserString($"key_{i}", "unchanged");
        }
        attributes.SetUserString("hidden_note", "first");
        before = Read();
        attributes.SetUserString("hidden_note", "other");
        Require(before != null && Read() != null && Read() != before, "Hidden User Text value change was missed.");
        before = Read();
        attributes.DeleteUserString("hidden_note");
        attributes.SetUserString("hidden_name", "other");
        Require(before != null && Read() != null && Read() != before, "Hidden User Text key change was missed.");

        var prefix = new string('x', 17000); // Exceeds the 16,000-character display budget.
        attributes.SetUserString("note", prefix + "one");
        before = Read();
        attributes.SetUserString("note", prefix + "two");
        Require(before != null && Read() != null && Read() != before, "Long User Text change was missed.");
        before = Read();
        AttributeUserText.Write(attributes, new Dictionary<string, string> { ["blank"] = "" });
        Require(before != null && Read() != null && Read() != before, "An empty User Text value was treated as absent.");

        var dictionary = MetadataSdkBoundary.DictionaryOf(attributes);
        for (int i = 0; i < HiddenKeyIndex; i++)
        {
            dictionary.Set($"key_{i}", "unchanged");
        }
        dictionary.Set("hidden_note", prefix + "one");
        before = Read();
        dictionary.Set("hidden_note", prefix + "two");
        Require(before != null && Read() != null && Read() != before, "Hidden long dictionary value change was missed.");
        before = Read();
        dictionary.Remove("hidden_note");
        dictionary.Set("hidden_name", prefix + "two");
        Require(before != null && Read() != null && Read() != before, "Hidden dictionary key change was missed.");

        var nested = new Rhino.Collections.ArchivableDictionary();
        MetadataSdkBoundary.DictionaryOf(geometry).Set("nested", nested);
        var bytes = new byte[300]; // Exceeds the comparison's sequence limit.
        nested.Set("bytes", bytes);
        before = Read();
        bytes[^1] = 1;
        nested.Set("bytes", bytes);
        Require(before != null && Read() != null && Read() != before, "Nested geometry dictionary change was missed.");
        before = Read();
        Require(before != null && before == Read(), "Unchanged hidden values lack stable evidence.");
        nested.Set("unverified", new Line(Point3d.Origin, new Point3d(1, 0, 0)));
        Require(Read() == null, "An unsupported value authorized deletion.");
        Console.WriteLine("PASS: duplicate metadata uses full User Text and dictionaries, or refuses verification.");
    }

    private static void Require(bool condition, string message)
    {
        if (!condition)
        {
            throw new InvalidOperationException(message);
        }
    }
}
