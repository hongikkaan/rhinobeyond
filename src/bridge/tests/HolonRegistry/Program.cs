using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.FileIO;
using RhinoAlmondBridge;

var model = Path.GetFullPath("holon-registry.3dm");
var doc = new RhinoDoc(model);
var item = doc.Objects.Add();
var parentItem = doc.Objects.Add();
var childGroup = doc.Groups.Add("Existing stair", new[] { item });
var parentGroup = doc.Groups.Add("Existing gallery", new[] { item, parentItem });
var childGuid = doc.Groups[childGroup].Id.ToString("D");
var parentGuid = doc.Groups[parentGroup].Id.ToString("D");

var child = Call(doc, "upsert", "stair", ("rhino_group_id", childGuid), ("expected_scene_ids", new JArray()),
    ("expected_related", new JObject()));
Check(HasValues(child["component"]["scene_ids"]), "Register a group without a Scene");
Check((string)child["component"]["name"] == "Existing stair", "Use the existing group name");
Check((string)child["component"]["rhino_group_id"] == childGuid && doc.Groups.Count == 2, "Preserve the existing group");
Check(HasValues(child["component"]["object_ids"], item.ToString("D")), "Preserve the existing members");

var parent = Call(doc, "upsert", "gallery", ("rhino_group_id", parentGuid), ("expected_scene_ids", new JArray()),
    ("expected_related", Proof(doc, "stair")), ("child_component_ids", new JArray("stair")));
Check(HasValues(parent["component"]["scene_ids"]), "Register a standalone parent");
Check((string)Call(doc, "sync", "stair")["component"]["parent_component_id"] == "gallery", "Sync a standalone child and its parent");

doc = Reopen(doc);
var reopened = Call(doc, "inspect_many", null)["components"].ToDictionary(row => (string)row["component_id"]);
Check(reopened.Count == 2 && reopened.Values.All(item => HasValues(item["scene_ids"])), "Discover standalone parent and child after reopening");
Check((string)reopened["stair"]["rhino_group_id"] == childGuid && (string)reopened["gallery"]["rhino_group_id"] == parentGuid,
    "Read the original bindings from the archive");

var staleBinding = Proof(doc, "gallery", "stair");
staleBinding["gallery"]["rhino_group_id"] = childGuid;
var bindingRequest = MembershipRequest(doc, "stair", childGuid, "add", "hall", Array.Empty<string>(), staleBinding);
var bindingRejected = ComponentRegistry.Handle(doc, bindingRequest);
Check((string)bindingRejected["error_code"] == "component_scene_membership_mismatch"
    && HasValues(bindingRejected["component_ids"], "gallery") && !(bool)bindingRejected["mutation_applied"],
    "Reject a link edit when the parent's stored group binding disagrees");

Link(doc, "gallery", parentGuid, "add", "hall");
Link(doc, "stair", childGuid, "add", "hall");
Link(doc, "stair", childGuid, "add", "landscape", "hall");
Link(doc, "stair", childGuid, "add", "foyer", "hall", "landscape");
var afterAdds = doc.UndoEvents;
var duplicate = Link(doc, "stair", childGuid, "add", "foyer", "hall", "landscape", "foyer");
Check(!(bool)duplicate["changed"] && doc.UndoEvents == afterAdds, "Repeating an add records no Undo");
var removed = Link(doc, "stair", childGuid, "remove", "landscape", "foyer", "landscape", "hall");
Check((bool)removed["changed"] && HasValues(removed["scene_ids"], "hall", "foyer"), "Remove only the requested link");
var edits = doc.UndoEvents;
var repeated = Link(doc, "stair", childGuid, "remove", "landscape", "hall", "foyer");
Check(!(bool)repeated["changed"] && doc.UndoEvents == edits, "Repeating a removal records no Undo");
Link(doc, "stair", childGuid, "remove", "hall", "hall", "foyer");
Link(doc, "stair", childGuid, "remove", "foyer", "foyer");
var detached = Call(doc, "inspect", "stair")["component"];
Check(HasValues(detached["scene_ids"]) && HasValues(detached["object_ids"], item.ToString("D"))
    && (string)detached["parent_component_id"] == "gallery", "Preserve geometry and hierarchy when removing the last link");
Check(HasValues(Call(doc, "inspect", "gallery")["component"]["scene_ids"], "hall"), "Preserve the parent's direct link");
var reviewDoc = Reopen(doc);
Check(HasValues(Call(reviewDoc, "inspect", "stair")["component"]["scene_ids"]), "Persist a last-link removal");
var reviewRecords = ComponentSemanticRegistry.Snapshot(reviewDoc, null, out bool complete);
var direct = ComponentRegistry.DirectHolons(reviewDoc, reviewRecords, reviewDoc.Objects.FindId(item));
Check(complete && direct.Count == 1 && (string)direct[0]["holon_id"] == "stair",
    "Duplicate review finds the direct Holon after its last Scene link is removed and reopened");

doc.Undo();
var staleRequest = MembershipRequest(doc, "stair", childGuid, "add", "terrace",
    Array.Empty<string>(), Proof(doc, "gallery", "stair"));
var stale = ComponentRegistry.Handle(doc, staleRequest);
Check((string)stale["error_code"] == "component_scene_membership_mismatch"
    && (bool)stale["requires_reconciliation"] && !(bool)stale["mutation_applied"], "Reject a write based on stale Scene links after Undo");
Check(HasValues(Call(doc, "sync", "stair")["component"]["scene_ids"], "foyer"), "Reconcile the existing Holon after Undo");
doc.Redo();
Check(HasValues(Call(doc, "sync", "stair")["component"]["scene_ids"]), "Redo the last-link removal");
doc.Undo();
var updated = Call(doc, "upsert", "stair", ("expected_scene_ids", new JArray("foyer")),
    ("expected_related", Proof(doc, "gallery", "stair")));
Check(HasValues(updated["component"]["scene_ids"], "foyer"), "Upsert preserves existing links");

Link(doc, "gallery", parentGuid, "add", "terrace", "hall");
var staleParent = Proof(doc, "gallery", "stair");
doc.Undo();
var childEdit = MembershipRequest(doc, "stair", childGuid, "add", "terrace", new[] { "foyer" }, staleParent);
var childRejected = ComponentRegistry.Handle(doc, childEdit);
Check((string)childRejected["error_code"] == "component_scene_membership_mismatch"
    && HasValues(childRejected["component_ids"], "gallery") && !(bool)childRejected["mutation_applied"],
    "Reject a child link edit when the ancestor's Scene links changed after Undo");
Check(HasValues(Call(doc, "sync", "stair")["component"]["scene_ids"], "foyer"), "Preserve all links in a rejected child edit");

Link(doc, "stair", childGuid, "add", "terrace", "foyer");
var staleChild = Proof(doc, "gallery", "stair");
doc.Undo();
var parentEdit = Request(doc, "upsert", "gallery");
parentEdit["expected_scene_ids"] = new JArray("hall");
parentEdit["expected_related"] = staleChild;
parentEdit["child_component_ids"] = new JArray();
var parentRejected = ComponentRegistry.Handle(doc, parentEdit);
Check((string)parentRejected["error_code"] == "component_scene_membership_mismatch"
    && HasValues(parentRejected["component_ids"], "stair") && !(bool)parentRejected["mutation_applied"],
    "Reject a parent edit when a removed child has stale Scene links");
Check(HasValues(Call(doc, "sync", "gallery")["component"]["child_component_ids"], "stair"), "Preserve hierarchy in a rejected parent edit");

doc.FailUndoRegistration = true;
var failureRequest = MembershipRequest(doc, "stair", childGuid, "remove", "foyer",
    new[] { "foyer" }, Proof(doc, "gallery", "stair"));
var failed = ComponentRegistry.Handle(doc, failureRequest);
Check((string)failed["status"] == "error" && (bool)failed["requires_reconciliation"]
    && failed["mutation_applied"].Type == JTokenType.Null, "Flag a failed registry write as uncertain");
Check(HasValues(Call(doc, "sync", "stair")["component"]["scene_ids"], "foyer"), "Preserve links when registry write fails");
doc.FailUndoRegistration = false;

var presentProof = Proof(doc, "gallery", "stair");
doc.Groups[childGroup].IsDeleted = true;
var staleAvailability = MembershipRequest(doc, "stair", childGuid, "remove", "foyer", new[] { "foyer" }, presentProof);
Check((string)ComponentRegistry.Handle(doc, staleAvailability)["error_code"] == "component_scene_membership_mismatch",
    "Require alignment when the group availability changes");
Link(doc, "stair", childGuid, "remove", "foyer", "foyer");
var missingGroup = Call(doc, "inspect", "stair")["component"];
Check(HasValues(missingGroup["scene_ids"]) && (string)missingGroup["availability"] == "missing_group",
    "Remove the last link of a still-registered Holon with a known missing group");

var legacy = doc.ReopenGeometry();
var legacyArchive = new BinaryArchiveWriter();
legacyArchive.Write3dmChunkVersion(1, 0);
legacyArchive.WriteString($$$"""
    {"version":1,"records":{"stair":{"component_id":"stair","rhino_group_id":"{{{childGuid}}}",
     "name":"Existing stair","scene_ids":["old-hall"]}},"legacy_initialized":true}
    """);
ComponentSemanticRegistry.Read(legacy, legacyArchive.Reader(), new FileReadOptions { OpenMode = true });
Check(HasValues(Call(legacy, "sync", "stair")["component"]["scene_ids"], "old-hall"), "Keep legacy linked registrations readable");

// Malformed archive metadata must leave the previously opened registry intact.
var beforeRejectedOpen = ComponentSemanticRegistry.Export(legacy);
var malformed = new BinaryArchiveWriter();
malformed.Write3dmChunkVersion(1, 0);
malformed.WriteString("""{"version":1,"records":{},"legacy_initialized":{}}""");
try
{
    ComponentSemanticRegistry.Read(legacy, malformed.Reader(), new FileReadOptions { OpenMode = true });
    throw new InvalidOperationException("Expected invalid archive metadata to be rejected.");
}
catch (ArgumentException)
{
    Check(ComponentSemanticRegistry.Export(legacy) == beforeRejectedOpen, "Keep the previous registry after a failed open");
}

doc.Groups[childGroup].IsDeleted = false;
Link(doc, "stair", childGuid, "add", "foyer");
var detachProof = Proof(doc, "gallery", "stair");
doc.Groups.RemoveFromGroup(parentGroup, item);
var detachResult = Call(doc, "upsert", "gallery", ("expected_scene_ids", new JArray("hall")),
    ("expected_related", detachProof), ("child_component_ids", new JArray()));
var detachedChild = detachResult["affected_components"].SingleOrDefault(row => (string)row["component_id"] == "stair");
Check(detachedChild?["parent_component_id"] != null && (string)detachedChild["parent_component_id"] == null
    && HasValues(detachedChild["scene_ids"], "foyer"), $"Expected detached child and preserved links. Got {detachResult}.");

Console.WriteLine("PASS: standalone registration, legacy and current archives, link edits and failure recovery");

static RhinoDoc Reopen(RhinoDoc doc)
{
    var archive = new BinaryArchiveWriter();
    ComponentSemanticRegistry.Write(doc, archive);
    var reopened = doc.ReopenGeometry();
    ComponentSemanticRegistry.Read(reopened, archive.Reader(), new FileReadOptions { OpenMode = true });
    return reopened;
}

static bool HasValues(JToken actual, params string[] expected) =>
    actual is JArray values && values.Values<string>().SequenceEqual(expected);

static void Check(bool condition, string message)
{
    if (!condition)
    {
        throw new Exception(message);
    }
}

static JObject Link(RhinoDoc doc, string holon, string group, string operation, string scene, params string[] expected)
{
    var request = MembershipRequest(doc, holon, group, operation, scene, expected, Proof(doc, "gallery", "stair"));
    var response = ComponentRegistry.Handle(doc, request);
    Check((string)response["status"] == "success", response.ToString());
    return response;
}

static JObject MembershipRequest(RhinoDoc doc, string holon, string group, string operation, string scene,
    IEnumerable<string> expected, JObject related)
{
    var request = Request(doc, "change_membership", holon);
    request["rhino_group_id"] = group;
    request["operation"] = operation;
    request["scene_id"] = scene;
    request["expected_scene_ids"] = new JArray(expected);
    request["expected_related"] = related;
    return request;
}

static JObject Proof(RhinoDoc doc, params string[] ids)
{
    var related = new JObject();
    foreach (var id in ids)
    {
        var current = Call(doc, "inspect", id)["component"];
        related[id] = new JObject
        {
            ["scene_ids"] = current["scene_ids"].DeepClone(),
            ["rhino_group_id"] = current["rhino_group_id"].DeepClone(),
            ["parent_component_id"] = current["parent_component_id"].DeepClone(),
            ["availability"] = current["availability"].DeepClone()
        };
    }
    return related;
}

static JObject Request(RhinoDoc doc, string action, string id) => new JObject
{
    ["action"] = action, ["expected_model_path"] = doc.Path, ["component_id"] = id
};

static JObject Call(RhinoDoc doc, string action, string id, params (string Name, JToken Value)[] arguments)
{
    var request = Request(doc, action, id);
    foreach (var (name, value) in arguments)
    {
        request[name] = value;
    }
    var response = ComponentRegistry.Handle(doc, request);
    Check((string)response["status"] == "success", response.ToString());
    return response;
}
