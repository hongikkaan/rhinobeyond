using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;
using Rhino.Runtime;
using RhinoAlmondBridge;

const string role = "structural_role";
const string detail = "construction_detail";
const string reference = "construction_reference";
const string control = "문자🌱";
Directory.CreateDirectory(args[0]);
string path = Path.GetFullPath(Path.Combine(args[0], "material-user-text.3dm"));

// Independent Rhino3dm attribute archive with a typed dictionary and a second opaque plug-in entry.
Guid opaqueId = new("4CC47615-76AA-437C-8862-31A112FF1245");
Guid dictionaryId = new("2544A64E-220D-4D65-B8D4-611BB57B46C7");
string fixture = File.ReadAllText(Path.Combine(AppContext.BaseDirectory, "ExistingUserData.json"));
using var source = (ObjectAttributes)CommonObject.FromJSON(fixture);
Check(source.UserData.Contains(opaqueId) && source.UserData.Contains(dictionaryId), "Invalid User Data fixture.");
source.Name = "Wall A";
source.DeleteUserString(role);
source.SetUserString(detail, "Existing detail");
source.SetUserString(reference, "Prior reference");
source.SetUserString(control, "Québec 한글 🌱");
source.MaterialSource = ObjectMaterialSource.MaterialFromObject;
using var attributes = source.Duplicate();
var writes = new Dictionary<string, string> { [role] = "", [detail] = "" };
Check(AttributeUserText.Write(attributes, writes), "Empty assignment did not change copied attributes.");
Check(!AttributeUserText.Write(attributes, writes), "Repeat assignment modified identical User Text.");
Check(source.GetUserString(detail) == "Existing detail" && source.UserStringCount == 3, "Source attributes changed.");
CheckValues(attributes);

using (var file = new File3dm())
{
    attributes.LayerIndex = file.AllLayers.AddLayer("Model", System.Drawing.Color.Black);
    Check(file.Objects.AddPoint(Point3d.Origin, attributes) != Guid.Empty, "Cannot add fixture object.");
    Check(file.Write(path, 8), "Cannot save the fixture.");
}
using (var file = File3dm.ReadWithLog(path, out string log))
{
    Check(file != null, "3DM reopen failed: " + log);
    var reopened = new List<File3dmObject>();
    foreach (var obj in file.Objects)
    {
        reopened.Add(obj);
    }
    var item = reopened.Single();
    CheckValues(item.Attributes);
    Check(item.TryReadUserData(opaqueId, true, (_, archive) => archive.ReadInt() == 62037), "Opaque custom User Data payload changed.");
    Check(item.TryReadUserData(dictionaryId, true, (_, archive) =>
    {
        var dictionary = archive.ReadDictionary();
        return dictionary.GetString("Floor") == "4F" && dictionary.GetInteger("storey") == 4;
    }), "A typed User Dictionary payload changed.");
}

using var newAttributes = new ObjectAttributes();
Check(AttributeUserText.Write(newAttributes, new Dictionary<string, string> { [reference] = "" }), "Cannot create the first empty key.");
Check(AttributeUserText.Read(newAttributes)[reference] == "" && newAttributes.UserStringCount == 1, "First blank key was lost.");
Check(AttributeUserText.Write(newAttributes, new Dictionary<string, string> { [reference] = " " }), "Cannot write a single space.");
Check(AttributeUserText.Read(newAttributes)[reference] == " ", "A single space was changed.");
Check(AttributeUserText.Write(newAttributes, new Dictionary<string, string> { [role] = "", [detail] = "d1" }), "Cannot add extra keys for removal test.");
var removedKeys = new List<string>();
Check(AttributeUserText.Remove(newAttributes, new[] { detail, "absent_key" }, removedKeys), "Remove did not report deleted key.");
Check(removedKeys.SequenceEqual(new[] { detail }), "Removed key list mismatch.");
var remainingText = AttributeUserText.Read(newAttributes);
Check(!remainingText.ContainsKey(detail) && remainingText[role] == "" && remainingText[reference] == " ",
    "Remove altered unrelated or empty-string User Text.");
MetadataQueryCases.Run(Path.Combine(Path.GetDirectoryName(path)!, "metadata-query.3dm"));
AssignmentCases.Run(Path.Combine(Path.GetDirectoryName(path)!, "material-assignment.3dm"));
DuplicateMetadataCases.Run();
Console.WriteLine("True blank User Text and unrelated attributes survive a Rhino3dm round trip.");

void CheckValues(ObjectAttributes a)
{
    Check(a.UserData.Contains(opaqueId) && a.UserData.Contains(dictionaryId), "Existing User Data was lost.");
    var text = AttributeUserText.Read(a);
    Check(a.Name == "Wall A" && a.MaterialSource == ObjectMaterialSource.MaterialFromObject, "Unrelated attributes were lost.");
    Check(text.Count == 4 && text[role] == "" && text[detail] == "", "Actual empty keys were lost.");
    Check(!text.ContainsKey("absent"), "An omitted key was mislabeled as empty.");
    Check(text[reference] == "Prior reference" && text[control] == "Québec 한글 🌱", "Unrelated User Text changed.");
    using var probe = a.Duplicate();
    int count = probe.UserStringCount;
    probe.DeleteUserString(role);
    probe.DeleteUserString(detail);
    Check(count == 4 && probe.UserStringCount == 2, "Native Rhino counts did not include the two empty entries.");
}

static void Check(bool passed, string message)
{
    if (!passed)
    {
        throw new InvalidOperationException(message);
    }
}
