using Newtonsoft.Json.Linq;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;
using RhinoBeyondBridge;

internal static class MetadataQueryCases
{
    internal static void Run(string path)
    {
        const string key = "construction_reference";
        string[] states = [null, "", " ", "A-12", " \t\r\n ", " 볼트 M16 "];
        var ids = new List<Guid>();
        using (var file = new File3dm())
        {
            int layer = file.AllLayers.AddLayer("Walls", System.Drawing.Color.Gray);
            foreach (string value in states)
            {
                using var attributes = new ObjectAttributes { LayerIndex = layer };
                if (value != null)
                {
                    AttributeUserText.Write(attributes, new Dictionary<string, string> { [key] = value });
                }
                if (value == " " || value == "A-12")
                {
                    attributes.SetUserString("construction_detail", "wall");
                }
                using var wall = new LineCurve(new Point3d(ids.Count, 0, 0), new Point3d(ids.Count, 1, 0));
                ids.Add(file.Objects.Add(wall, attributes));
            }
            if (ids.Contains(Guid.Empty) || !file.Write(path, 8))
            {
                throw new InvalidOperationException("Could not write metadata fixture.");
            }
        }

        using var reopened = File3dm.Read(path);
        var walls = new List<(Guid Id, RhinoObject Native)>();
        foreach (var item in reopened.Objects)
        {
            var wall = new RhinoObject(item.Attributes, item.Geometry);
            string value = states[ids.IndexOf(item.Id)];
            if (value == null)
            {
                // Neither a lowercase key nor a key on geometry is an attribute Floor.
                MetadataSdkBoundary.DictionaryOf(wall.Attributes).Set("floor", "legacy");
                MetadataSdkBoundary.DictionaryOf(wall.Geometry).Set("Floor", "geometry");
            }
            else if (value != states[4] && value != states[5])
            {
                var attributes = MetadataSdkBoundary.DictionaryOf(wall.Attributes);
                attributes.Set("Floor", value);
                attributes.Set("storey", 2);
            }
            if (value == " " || value == "A-12")
            {
                MetadataSdkBoundary.DictionaryOf(wall.Geometry).Set("Marker", true);
            }
            walls.Add((item.Id, wall));
        }
        CheckText("""[{"key":"construction_reference","any_of":[""]}]""", ids[1]);
        CheckText("""[{"key":"construction_reference","any_of":[" "]}]""", ids[2]);
        CheckText("""{"include":[{"key":"construction_reference","any_of":["A-12"]}]}""", ids[3]);
        CheckText("""{"exclude":[{"key":"construction_reference"}]}""", ids[0]);
        CheckText("""{"include":[{"key":"construction_reference"}]}""", ids[1], ids[2], ids[3], ids[4], ids[5]);
        CheckText("""{"include":[{"key":"construction_reference"},{"key":"construction_detail"}],"include_mode":"all"}""", ids[2], ids[3]);
        CheckText("""{"include":[{"key":"construction_reference"},{"key":"unknown"}],"include_mode":"any"}""", ids[1], ids[2], ids[3], ids[4], ids[5]);
        CheckText("""{"include":[{"key":"construction_reference"}],"include_mode":"all"}""", ids[1], ids[2], ids[3], ids[4], ids[5]);
        CheckText("""{"exclude":[{"key":"construction_reference"},{"key":"construction_detail"}],"exclude_mode":"all"}""", ids[0], ids[1], ids[4], ids[5]);
        CheckText("""{"exclude":[{"key":"construction_reference"},{"key":"construction_detail"}],"exclude_mode":"any"}""", ids[0]);
        CheckText("""{"exclude":[{"key":"construction_reference"}],"exclude_mode":"any"}""", ids[0]);
        CheckText("""[{"key":"construction_reference","value_state":"missing"}]""", ids[0]);
        CheckText("""[{"key":"construction_reference","value_state":"blank"}]""", ids[1], ids[2], ids[4]);
        CheckText("""{"include":[{"key":"construction_reference","value_state":"populated"}]}""", ids[3], ids[5]);
        CheckText("""[{"key":"construction_reference","any_of":[" 볼트 M16 "]}]""", ids[5]);
        CheckText("""[{"key":"construction_reference","any_of":["볼트 M16"]}]""");

        CheckDictionary("""[{"source":"attributes","key":"Floor","any_of":[""]}]""", ids[1]);
        CheckDictionary("""[{"source":"attributes","key":"Floor","any_of":[" "]}]""", ids[2]);
        CheckDictionary("""[{"source":"attributes","key":"Floor","any_of":["A-12"]}]""", ids[3]);
        CheckDictionary("""{"exclude":[{"source":"attributes","key":"Floor"}]}""", ids[0], ids[4], ids[5]);
        CheckDictionary("""{"include":[{"source":"geometry","key":"Floor"}]}""", ids[0]);
        CheckDictionary("""[{"source":"attributes","key":"floor","any_of":["legacy"]}]""", ids[0]);
        CheckDictionary("""{"include":[{"source":"attributes","key":"storey","any_of":[2]}]}""", ids[1], ids[2], ids[3]);
        CheckDictionary("""[{"source":"attributes","key":"storey","any_of":["2"]}]""");
        CheckDictionary("""{"include":[{"source":"attributes","key":"Floor"},{"source":"geometry","key":"Marker"}],"include_mode":"all"}""", ids[2], ids[3]);
        CheckDictionary("""{"include":[{"source":"attributes","key":"Floor"}],"include_mode":"all"}""", ids[1], ids[2], ids[3]);
        CheckDictionary("""{"exclude":[{"source":"attributes","key":"Floor"},{"source":"geometry","key":"Floor"}],"exclude_mode":"any"}""", ids[4], ids[5]);
        CheckDictionary("""{"exclude":[{"source":"attributes","key":"Floor"}],"exclude_mode":"any"}""", ids[0], ids[4], ids[5]);

        // The observation filter finds any member of a typed Floor array.
        var multiFloor = walls.Single(wall => wall.Id == ids[4]).Native;
        MetadataSdkBoundary.DictionaryOf(multiFloor.Attributes).Set("Floor", new[] { "2F", "3F" });
        CheckDictionary("""[{"source":"attributes","key":"Floor","any_of":["2F"]}]""", ids[4]);
        CheckDictionary("""[{"source":"attributes","key":"Floor","any_of":["3F"]}]""", ids[4]);
        CheckDictionary("""[{"source":"attributes","key":"Floor","any_of":["4F"]}]""");

        void CheckDictionary(string json, params Guid[] expected) => Check(null, JToken.Parse(json), expected);
        void CheckText(string json, params Guid[] expected) => Check(JToken.Parse(json), null, expected);

        void Check(JToken text, JToken dictionary, Guid[] expected)
        {
            var actual = walls.Where(wall => ObjectObservation.MatchesObjectMetadata(
                wall.Native, text, dictionary)).Select(wall => wall.Id);
            if (!actual.ToHashSet().SetEquals(expected))
            {
                throw new InvalidOperationException("Unexpected metadata matches for " + (text ?? dictionary));
            }
        }

        CheckObjectTypeAliases();
    }

    private static void CheckObjectTypeAliases()
    {
        var doc = new Rhino.RhinoDoc();
        var clipPlane = new RhinoObject(new ObjectAttributes(), new Point(Point3d.Origin)) { ObjectType = ObjectType.ClipPlane };
        var block = new RhinoObject(new ObjectAttributes(), new Point(Point3d.Origin)) { ObjectType = ObjectType.InstanceReference };
        var text = new RhinoObject(new ObjectAttributes(), new Point(Point3d.Origin)) { ObjectType = ObjectType.Annotation };
        var brep = new RhinoObject(new ObjectAttributes(), new Point(Point3d.Origin)) { ObjectType = ObjectType.Brep };
        var all = new[] { clipPlane, block, text, brep };

        bool Matches(JObject filters, RhinoObject obj) =>
            ObjectObservation.NamedFilters(doc, filters).All(pred => pred(obj));

        var clipFilter = JObject.Parse("""{"object_type":{"include":["ClippingPlane"]}}""");
        if (!Matches(clipFilter, clipPlane) || Matches(clipFilter, brep))
            throw new InvalidOperationException("ClippingPlane alias did not match ObjectType.ClipPlane.");

        var blockFilter = JObject.Parse("""{"object_type":{"include":["block"]}}""");
        if (!Matches(blockFilter, block) || Matches(blockFilter, brep))
            throw new InvalidOperationException("block alias did not match ObjectType.InstanceReference.");

        var textFilter = JObject.Parse("""{"object_type":{"include":["TEXT"],"exclude":["Brep"]}}""");
        if (!Matches(textFilter, text) || Matches(textFilter, brep))
            throw new InvalidOperationException("Text alias did not match ObjectType.Annotation.");

        if (!all.Where(o => Matches(JObject.Parse("""{"object_type":{"include":["ClipPlane","InstanceReference"]}}"""), o))
            .SequenceEqual(new[] { clipPlane, block }))
            throw new InvalidOperationException("Canonical ObjectType names stopped matching.");

        bool rejected = false;
        try
        {
            ObjectObservation.NamedFilters(doc, JObject.Parse("""{"object_type":{"include":["NotARealType"]}}"""));
        }
        catch (ArgumentException)
        {
            rejected = true;
        }
        if (!rejected)
            throw new InvalidOperationException("Unknown filters.object_type was not rejected.");
    }
}
