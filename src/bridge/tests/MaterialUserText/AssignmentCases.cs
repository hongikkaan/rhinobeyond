using Newtonsoft.Json.Linq;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;
using RhinoAlmondBridge;

internal static class AssignmentCases
{
    private const string Detail = "construction_detail";
    private const string SystemKey = "construction_system";
    private const string Category = "category";
    private const string Role = "structural_role";
    private const string Material = "material_id";
    private const string Legacy = "construction_reference";
    private const string FloorSystem = "wood-joist-floor";
    private const string LegacyReference = """{"kind":"construction_system","id":"wood-joist-floor"}""";

    internal static void Run(string path)
    {
        CheckLibraryCategories();
        var request = new Dictionary<string, string> { [Role] = "column" };
        var floors = MaterialAssignmentMetadata.Read(request, ["2F", "3F"]).Floor as string[];
        Check(floors != null && floors.SequenceEqual(["2F", "3F"]), "Native assignment lost one or more floors.");
        Check(MaterialAssignmentMetadata.Read(request, []).Floor is "", "Empty array did not select blank behavior.");

        using var first = new ObjectAttributes();
        Check(Write(first, "wood-oak"), "First assignment did not change attributes.");
        var firstText = AttributeUserText.Read(first);
        Check(!firstText.ContainsKey(Detail), "Omission created a detail key.");
        Check(firstText[Role] == "" && firstText[Material] == "wood-oak", "First assignment lost metadata.");
        Check(!firstText.ContainsKey(SystemKey) && !firstText.ContainsKey(Category), "Unexpected optional key.");
        Check(!Write(first, "wood-oak"), "An identical assignment changed an existing blank.");
        CheckRejected(first, (Category, ""));
        CheckRejected(first, (Category, "joist"));
        CheckRejected(first, (Legacy, LegacyReference));
        Check(AttributeUserText.Matches(AttributeUserText.Read(first), firstText), "Rejected request changed attributes.");
        Check(Write(first, "wood-oak", (Role, "beam")), "Explicit structure role did not change attributes.");

        using var changed = new ObjectAttributes { Name = "Joist" };
        changed.SetUserString(Detail, "Existing detail");
        changed.SetUserString(Legacy, LegacyReference);
        changed.SetUserString(Role, "joist");
        changed.SetUserString("floor", "old floor");
        Check(Write(changed, "wood-oak"), "Material ID was not assigned.");
        Check(AttributeUserText.Read(changed)[Detail] == "Existing detail", "Omission erased existing detail.");

        // Keep the omitted and cleared states for the file round trip.
        using var preserved = changed.Duplicate();
        using var cleared = changed.Duplicate();
        Check(Write(cleared, "wood-oak", (Detail, "")), "Explicit blank did not change existing detail.");
        Check(Write(changed, "wood-walnut", (Detail, "Exposed joist"), (SystemKey, FloorSystem), (Category, "floor")),
            "Explicit assignment values did not change the object.");
        Check(!Write(changed, "wood-walnut"), "Omission erased assigned metadata.");
        Check(AttributeUserText.Read(changed)[SystemKey] == FloorSystem, "Omission erased existing construction_system.");
        using var systemCleared = changed.Duplicate();
        Check(Write(systemCleared, "wood-walnut", (SystemKey, "")), "Explicit blank did not change existing construction_system.");
        Check(AttributeUserText.Read(systemCleared)[SystemKey] == "", "Explicit blank did not store empty construction_system.");

        using var legacyOnly = new ObjectAttributes();
        legacyOnly.SetUserString(Legacy, LegacyReference);

        Guid firstId, changedId, legacyId, preservedId, clearedId;
        using (var document = new File3dm())
        {
            int layer = document.AllLayers.AddLayer("Model", System.Drawing.Color.Black);
            first.LayerIndex = changed.LayerIndex = legacyOnly.LayerIndex = preserved.LayerIndex = cleared.LayerIndex = layer;
            firstId = document.Objects.AddPoint(Point3d.Origin, first);
            changedId = document.Objects.AddPoint(new Point3d(1, 0, 0), changed);
            legacyId = document.Objects.AddPoint(new Point3d(2, 0, 0), legacyOnly);
            preservedId = document.Objects.AddPoint(new Point3d(3, 0, 0), preserved);
            clearedId = document.Objects.AddPoint(new Point3d(4, 0, 0), cleared);
            Check(new[] { firstId, changedId, legacyId, preservedId, clearedId }.All(id => id != Guid.Empty) && document.Write(path, 8),
                "Could not write assignment fixture.");
        }

        using var reopened = File3dm.Read(path);
        var items = new Dictionary<Guid, File3dmObject>();
        foreach (var item in reopened.Objects)
        {
            items.Add(item.Id, item);
        }

        var firstArchived = AttributeUserText.Read(items[firstId].Attributes);
        Check(!firstArchived.ContainsKey(Detail), "Archived assignment created an omitted detail key.");
        Check(firstArchived[Role] == "beam", "Archived structure role was lost.");
        Check(!AttributeUserText.Read(items[legacyId].Attributes).ContainsKey(Detail), "Archive inserted an absent key.");
        Check(AttributeUserText.Read(items[preservedId].Attributes).GetValueOrDefault(Detail) == "Existing detail",
            "Archived assignment did not preserve the omitted detail.");
        Check(AttributeUserText.Read(items[clearedId].Attributes).GetValueOrDefault(Detail) == "",
            "Archived explicit blank was not stored as an empty key.");
        var assigned = AttributeUserText.Read(items[changedId].Attributes);
        Check(assigned[Detail] == "Exposed joist" && assigned[SystemKey] == FloorSystem && assigned[Category] == "floor" &&
            assigned[Role] == "joist" && assigned[Material] == "wood-walnut", "Archived assignment metadata changed.");
        Check(items[changedId].Attributes.Name == "Joist" && assigned["floor"] == "old floor" &&
            assigned[Legacy] == LegacyReference, "Reassignment changed an unrelated attribute.");

        Check(MatchingIds(SystemKey, assigned[SystemKey]).SetEquals([changedId]), "System query included the legacy reference.");
        Check(MatchingIds(Category, "floor").SetEquals([changedId]), "Category query found unexpected objects.");
        Check(MatchingIds(Legacy, LegacyReference).SetEquals([changedId, legacyId, preservedId, clearedId]), "Legacy key query changed.");

        HashSet<Guid> MatchingIds(string key, string value)
        {
            var query = new JArray(new JObject { ["key"] = key, ["any_of"] = new JArray(value) });
            return items.Values.Where(item => ObjectObservation.MatchesObjectMetadata(
                new RhinoObject(item.Attributes, item.Geometry), query, null)).Select(item => item.Id).ToHashSet();
        }
    }

    private static void CheckLibraryCategories()
    {
        var manifest = JObject.Parse(File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "ConstructionSystems.json")));
        var categories = manifest["systems"]!.Select(system => (string)system[Category]).Distinct().ToArray();
        Check(categories.Length > 0, "Construction library fixture has no categories.");
        using var attributes = new ObjectAttributes();
        foreach (string category in categories)
        {
            Write(attributes, "wood-oak", (Category, category));
            Check(AttributeUserText.Read(attributes)[Category] == category, "Native category differs from catalog: " + category);
        }
    }

    private static bool Write(ObjectAttributes attributes, string material, params (string Key, string Value)[] fields)
    {
        var request = new Dictionary<string, string> { ["Floor"] = "", [Role] = "" };
        foreach (var field in fields)
        {
            request[field.Key] = field.Value;
        }
        var metadata = MaterialAssignmentMetadata.Read(request);
        return metadata.WriteText(attributes, material, AttributeUserText.Read(attributes));
    }

    private static void CheckRejected(ObjectAttributes attributes, (string Key, string Value) field)
    {
        try
        {
            Write(attributes, "wood-walnut", field);
        }
        catch (ArgumentException)
        {
            return;
        }
        throw new InvalidOperationException("Accepted an invalid assignment field: " + field);
    }

    private static void Check(bool passed, string message)
    {
        if (!passed)
        {
            throw new InvalidOperationException(message);
        }
    }
}
