using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.FileIO;
using RhinoBeyondBridge;

var model = Path.GetFullPath("holon-registry.3dm");
var doc = new RhinoDoc(model);
var item = doc.Objects.Add();
var parentItem = doc.Objects.Add();
var childGroup = doc.Groups.Add("Existing stair", new[] { item });
var parentGroup = doc.Groups.Add("Existing gallery", new[] { item, parentItem });
var childGuid = doc.Groups[childGroup].Id.ToString("D");
var parentGuid = doc.Groups[parentGroup].Id.ToString("D");

// Two document fixtures share Scene names, never each other's updates.
const string namesKey = "RhinoBeyond.SceneNames";
var secondDoc = new RhinoDoc(Path.GetFullPath("scene-second.3dm"));
var secondItem = secondDoc.Objects.Add();
var secondGroup = secondDoc.Groups.Add("Other group", new[] { secondItem });
var secondGuid = secondDoc.Groups[secondGroup].Id.ToString("D");
doc.Groups[childGroup].SetUserString("custom", "group value");
doc.Objects.FindId(item).Attributes.SetUserString("custom", "object value");
Project(doc, childGuid, "Hall", "Keep A");
Project(secondDoc, secondGuid, "Hall", "Keep B");
Project(doc, childGuid, "Renamed hall", "Keep A");
Check(HasValues(JArray.Parse(doc.Groups[childGroup].GetUserString(namesKey)), "Keep A", "Renamed hall") &&
    HasValues(JArray.Parse(secondDoc.Groups[secondGroup].GetUserString(namesKey)), "Hall", "Keep B"), "Rename only the bound document");
Project(secondDoc, secondGuid, "Renamed hall", "Keep B");
Check(HasValues(JArray.Parse(secondDoc.Objects.FindId(secondItem).Attributes.GetUserString(namesKey)), "Keep B", "Renamed hall"), "Update the second document on explicit sync");
Project(doc, childGuid, "Keep A");
Check(HasValues(JArray.Parse(doc.Objects.FindId(item).Attributes.GetUserString(namesKey)), "Keep A") &&
    doc.Groups[childGroup].GetUserString("custom") == "group value" &&
    doc.Objects.FindId(item).Attributes.GetUserString("custom") == "object value" &&
    doc.Groups.GroupMembers(childGroup).Single().Id == item && doc.Groups[childGroup].Name == "Existing stair",
    "Remove only one name without changing group identity, geometry membership or user text");
Project(doc, childGuid);
Check(doc.Groups[childGroup].GetUserString(namesKey) == null && doc.Objects.FindId(item).Attributes.GetUserString(namesKey) == null,
    "Removing the last displayed Scene clears only the reserved key");

var oldDisplay = new RhinoDoc(Path.GetFullPath("previous-display.3dm"));
var oldGroup = oldDisplay.Groups.Add("Original group", new[] { oldDisplay.Objects.Add() });
oldDisplay.Groups[oldGroup].SetUserString("Almond.SceneNames", "[\"Hall\"]");
var conflict = Request(oldDisplay, "project_scene_names", null);
conflict["scenes"] = new JArray();
var rejectedDisplay = ComponentRegistry.Handle(oldDisplay, conflict);
Check((string)rejectedDisplay["status"] == "error" &&
    oldDisplay.Groups[oldGroup].GetUserString("Almond.SceneNames") == "[\"Hall\"]" &&
    oldDisplay.Groups[oldGroup].GetUserString(namesKey) == null, "Preserve earlier Scene tags on conflict");

// Registry registration and Scene transfer share the existing native Undo record.
var transferDoc = new RhinoDoc(Path.GetFullPath("scene-transfer.3dm"));
var transferIndex = transferDoc.Groups.Add("Transfer", new[] { transferDoc.Objects.Add() });
var transferGroup = transferDoc.Groups[transferIndex].Id.ToString("D");
var converted = Call(transferDoc, "upsert", "transfer", ("rhino_group_id", transferGroup),
    ("expected_scene_ids", new JArray()), ("expected_related", new JObject()),
    ("ordinary_scene_links", new JObject { [transferGroup] = new JArray("hall", "entry") }))["component"];
string token = (string)converted["scene_transfer_tokens"]["hall"];
Check(Guid.TryParse(token, out _) && transferDoc.UndoEvents == 1, "Transfer records one Undo and exact Scene evidence");
transferDoc.Undo();
var undone = Call(transferDoc, "sync", "transfer")["component"];
Check((bool)undone["ordinary_group"] && (string)undone["undone_scene_transfers"]["hall"] == token,
    "Registration Undo observes the same token and the surviving ordinary group");
var savedUndo = Reopen(transferDoc);
Check((string)Call(savedUndo, "sync", "transfer")["component"]["undone_scene_transfers"]["hall"] == token,
    "Archive preserves the exact Undo witness");
transferDoc.Redo();
Check((string)Call(transferDoc, "sync", "transfer")["component"]["scene_transfer_tokens"]["hall"] == token,
     "Registration Redo restores the same transfer");
var transferProof = new JObject { ["transfer"] = new JObject { ["rhino_group_id"] = transferGroup,
    ["scene_ids"] = new JArray("entry", "hall"), ["parent_component_id"] = JValue.CreateNull(), ["availability"] = "present" } };
var unlink = Call(transferDoc, "change_membership", "transfer", ("rhino_group_id", transferGroup),
    ("scene_id", "hall"), ("operation", "remove"), ("expected_scene_ids", new JArray("entry", "hall")),
    ("expected_related", transferProof));
Check((bool)unlink["changed"] && HasValues(unlink["scene_ids"], "entry"), "Unlink only the requested Scene");
var savedUnlink = Call(Reopen(transferDoc), "sync", "transfer")["component"];
Check(HasValues(savedUnlink["scene_ids"], "entry") && (string)savedUnlink["scene_transfer_tokens"]?["hall"] == token,
    "An effective unlink keeps private provenance but does not expose a Scene link");
transferDoc.Undo();
Check(HasValues(Call(transferDoc, "sync", "transfer")["component"]["scene_ids"], "entry", "hall"),
    "One Undo reverses the unlink, not the registration");
transferDoc.Undo();
Check((string)Call(transferDoc, "sync", "transfer")["component"]["undone_scene_transfers"]?["hall"] == token,
    "Registration Undo still proves the original Scene transfer after unlink Undo");
transferDoc.Redo();
transferDoc.Redo();
var redoneUnlink = Call(transferDoc, "sync", "transfer")["component"];
Check(HasValues(redoneUnlink["scene_ids"], "entry") && (string)redoneUnlink["scene_transfer_tokens"]?["hall"] == token,
    "The second Redo reapplies the unlink without losing provenance");
Call(transferDoc, "unregister", "transfer", ("rhino_group_id", transferGroup));
transferDoc.Undo();
transferDoc.Redo();
Check(Call(transferDoc, "sync", "transfer")["component"]["undone_scene_transfers"] == null,
    "Redo of explicit unregister never claims registration Undo");

// Sync moves only the missing link, with separate registration and transfer Undo records.
var repairDoc = new RhinoDoc(Path.GetFullPath("scene-repair.3dm"));
var repairGroup = repairDoc.Groups[repairDoc.Groups.Add("Repair", new[] { repairDoc.Objects.Add() })].Id.ToString("D");
Call(repairDoc, "upsert", "repair", ("rhino_group_id", repairGroup), ("expected_scene_ids", new JArray()),
    ("expected_related", new JObject()));
var stalePromotion = Request(repairDoc, "promote_scene_group", "repair");
stalePromotion["rhino_group_id"] = repairGroup;
stalePromotion["expected_scene_ids"] = new JArray();
stalePromotion["add_scene_ids"] = new JArray("hall");
stalePromotion["expected_promotion_witness"] = "stale";
var rejectedPromotion = ComponentRegistry.Handle(repairDoc, stalePromotion);
Check((bool)rejectedPromotion["mutation_applied"] == false && repairDoc.UndoEvents == 1,
    "Stale promotion proof opens no Undo record");
var source = Call(repairDoc, "inspect_many", null, ("component_ids", new JArray("repair")), ("observe_transfer", true));
var repaired = Call(repairDoc, "promote_scene_group", "repair", ("rhino_group_id", repairGroup),
    ("expected_scene_ids", new JArray()), ("add_scene_ids", new JArray("hall")),
    ("expected_promotion_witness", source["components"].Single()["promotion_witness"]))["component"];
string repairToken = (string)repaired["scene_transfer_tokens"]?["hall"];
Check(Guid.TryParse(repairToken, out _) && repairDoc.UndoEvents == 2, "Sync proves exactly the link it moved");
repairDoc.Undo();
var reverted = Call(repairDoc, "sync", "repair")["component"];
Check(!reverted["scene_ids"].HasValues && (string)reverted["reverted_scene_transfers"]?["hall"] == repairToken,
    "First Undo removes the link but retains evidence of the transfer");
repairDoc.Undo();
var unregistered = Call(repairDoc, "sync", "repair")["component"];
Check((bool)unregistered["ordinary_group"] && (string)unregistered["undone_scene_transfers"]?["hall"] == repairToken,
    "Second Undo carries the exact sync witness to the ordinary group");
string beforePages = ComponentSemanticRegistry.Export(repairDoc);
var discovered = Call(repairDoc, "inspect_many", null, ("component_ids", new JArray()),
    ("scene_id", "hall"), ("discover_scene", true), ("verify_transfer_history", true),
    ("registrations", new JArray(new JObject { ["component_id"] = "cached-only",
        ["rhino_group_id"] = Guid.NewGuid().ToString("D"), ["scene_ids"] = new JArray() })));
var history = Call(repairDoc, "inspect_many", null, ("component_ids", new JArray("repair")), ("history_only", true));
var undoWins = Call(repairDoc, "inspect_many", null, ("component_ids", new JArray("repair")),
    ("verify_transfer_history", true), ("observe_transfer", true), ("registrations", new JArray(new JObject {
        ["component_id"] = "repair", ["rhino_group_id"] = repairGroup, ["scene_ids"] = new JArray("hall") })));
Check((string)undoWins["components"].Single()["availability"] == "unregistered" &&
    undoWins["components"].Single()["recovered_binding"] == null &&
    (string)undoWins["components"].Single()["undone_scene_transfers"]?["hall"] == repairToken,
    "Actual registration Undo cannot be replaced by its DB binding");
Check(!discovered["components"].HasValues && JToken.DeepEquals(history["components"].Single(), unregistered) &&
    JToken.DeepEquals(discovered["document_serial"], history["document_serial"]) &&
    JToken.DeepEquals(discovered["registry_digest"], history["registry_digest"]) &&
    beforePages == ComponentSemanticRegistry.Export(repairDoc),
    "A history page proves the exact retired identity outside active discovery");
repairDoc.Redo();
Check((string)Call(repairDoc, "sync", "repair")["component"]["reverted_scene_transfers"]?["hall"] == repairToken,
    "Registration Redo is not a link Redo");
repairDoc.Redo();
var repairedAgain = Call(repairDoc, "sync", "repair")["component"];
Check(HasValues(repairedAgain["scene_ids"], "hall") &&
    (string)repairedAgain["scene_transfer_tokens"]?["hall"] == repairToken && repairedAgain["reverted_scene_transfers"] == null,
    "Link Redo uses the original witness without opening another Undo record");
Check(!JToken.DeepEquals(history["registry_digest"], Call(repairDoc, "inspect_many", null,
    ("component_ids", new JArray("repair")), ("history_only", true))["registry_digest"]),
    "Redo changes the registry witness even in the same document");

// An active update after registration Redo moves Hall in its own Undo record.
var activeDoc = new RhinoDoc(Path.GetFullPath("active-transfer.3dm"));
var activeGroup = activeDoc.Groups[activeDoc.Groups.Add("Active", new[] { activeDoc.Objects.Add() })].Id.ToString("D");
Call(activeDoc, "upsert", "active", ("rhino_group_id", activeGroup), ("expected_scene_ids", new JArray()),
    ("expected_related", new JObject()));
activeDoc.Undo();
activeDoc.Redo();
JObject ActiveUpdate(params string[] scenes) => Call(activeDoc, "upsert", "active", ("rhino_group_id", activeGroup),
    ("expected_scene_ids", new JArray(scenes)), ("expected_related", new JObject { ["active"] = new JObject {
        ["rhino_group_id"] = activeGroup, ["scene_ids"] = new JArray(scenes),
        ["parent_component_id"] = JValue.CreateNull(), ["availability"] = "present" } }),
    ("ordinary_scene_links", new JObject { [activeGroup] = new JArray("hall") }));
var activeReply = ActiveUpdate();
var activeMoved = activeReply["component"];
string activeToken = (string)activeMoved["scene_transfer_tokens"]?["hall"];
Check(Guid.TryParse(activeToken, out _) && activeReply["prior_scene_transfer_tokens"] is JObject { HasValues: false } &&
    HasValues(activeMoved["scene_ids"], "hall") && activeDoc.UndoEvents == 2,
    "Active upsert proves the moved link in a single Undo record");
var activeDuplicate = ActiveUpdate("hall");
Check((string)activeDuplicate["prior_scene_transfer_tokens"]?["hall"] == activeToken &&
    (string)activeDuplicate["component"]["scene_transfer_tokens"]?["hall"] == activeToken && activeDoc.UndoEvents == 2,
    "An already-linked Scene adds neither a token nor an Undo record");
activeDoc.Undo();
Check((string)Call(activeDoc, "sync", "active")["component"]["reverted_scene_transfers"]?["hall"] == activeToken,
    "Active update Undo retains the exact link evidence");
activeDoc.Undo();
Check((string)Call(activeDoc, "sync", "active")["component"]["undone_scene_transfers"]?["hall"] == activeToken,
    "Earlier registration Undo finds the active-update transfer");
activeDoc.Redo();
activeDoc.Redo();
Check((string)Call(activeDoc, "sync", "active")["component"]["scene_transfer_tokens"]?["hall"] == activeToken,
    "Both Redos restore the same transfer");

// A saved model can predate alignment while SQLite already knows the binding.
var seedDoc = new RhinoDoc(Path.GetFullPath("scene-db-seed.3dm"));
var seedGroup = seedDoc.Groups[seedDoc.Groups.Add("Cached", new[] { seedDoc.Objects.Add() })].Id.ToString("D");
var dbSeeds = new JArray(new JObject { ["component_id"] = "cached", ["rhino_group_id"] = seedGroup,
    ["name"] = "Cached", ["scene_ids"] = new JArray("entry"), ["child_component_ids"] = new JArray() });
var originalArchive = ComponentSemanticRegistry.Export(seedDoc);
var seeded = Call(seedDoc, "inspect_many", null, ("component_ids", new JArray()), ("scene_id", "hall"),
    ("discover_scene", true), ("discover_group_ids", new JArray(seedGroup)), ("verify_transfer_history", true),
    ("observe_transfer", true), ("registrations", dbSeeds));
var seedSnapshot = seeded["components"].Single();
var seedGroups = Call(seedDoc, "inspect_scene_groups", null, ("group_ids", new JArray(seedGroup)),
    ("member_offset", 0), ("member_limit", 1), ("registrations", dbSeeds));
Check((string)seedGroups["groups"][seedGroup]["kind"] == "holon" &&
    JToken.DeepEquals(seedSnapshot["effective_object_ids"], seedGroups["groups"][seedGroup]["member_ids"]) &&
    JToken.DeepEquals(seeded["registry_digest"], seedGroups["registry_digest"]) &&
    originalArchive == ComponentSemanticRegistry.Export(seedDoc) && seedDoc.UndoEvents == 0 && !seedDoc.Modified,
    "A recovered binding agrees across detached reads without writing to the archive");
var seedHistory = Call(seedDoc, "inspect_many", null, ("component_ids", new JArray("cached")), ("history_only", true));
Check(!seedHistory["components"].HasValues, "A cached Scene link is not native link evidence");
var wrongSession = Request(seedDoc, "promote_scene_group", "cached");
wrongSession["registrations"] = dbSeeds.DeepClone();
wrongSession["rhino_group_id"] = seedGroup;
wrongSession["expected_document_serial"] = seedDoc.RuntimeSerialNumber + 1;
wrongSession["expected_scene_ids"] = new JArray("entry");
wrongSession["add_scene_ids"] = new JArray("hall");
wrongSession["expected_promotion_witness"] = seedSnapshot["promotion_witness"].DeepClone();
Check((bool)ComponentRegistry.Handle(seedDoc, wrongSession)["mutation_applied"] == false && seedDoc.UndoEvents == 0 &&
    originalArchive == ComponentSemanticRegistry.Export(seedDoc), "Wrong open document cannot persist a cached binding");
var movedSeed = Call(seedDoc, "promote_scene_group", "cached", ("rhino_group_id", seedGroup),
    ("expected_scene_ids", new JArray("entry")), ("add_scene_ids", new JArray("hall")), ("registrations", dbSeeds),
    ("expected_document_serial", seedDoc.RuntimeSerialNumber),
    ("expected_promotion_witness", seedSnapshot["promotion_witness"]))["component"];
string seedToken = (string)movedSeed["scene_transfer_tokens"]?["hall"];
Check(Guid.TryParse(seedToken, out _) && HasValues(movedSeed["scene_ids"], "entry", "hall") && seedDoc.UndoEvents == 1,
    "Explicit recovery moves the missing link with exact proof and a single Undo");
seedDoc.Undo();
var previousSeed = Call(seedDoc, "inspect_many", null, ("component_ids", new JArray("cached")),
    ("verify_transfer_history", true), ("registrations", new JArray(new JObject { ["component_id"] = "cached",
    ["rhino_group_id"] = seedGroup, ["scene_ids"] = new JArray("entry", "hall") })))["components"].Single();
Check(HasValues(previousSeed["scene_ids"], "entry") &&
    (string)previousSeed["reverted_scene_transfers"]?["hall"] == seedToken,
    "The actual link Undo overrides even a cached Hall link");
seedDoc.Redo();
Check((string)Call(seedDoc, "sync", "cached")["component"]["scene_transfer_tokens"]?["hall"] == seedToken,
    "Redo restores the same recovered link");

var largeDoc = new RhinoDoc(Path.GetFullPath("large-group.3dm"));
var many = Enumerable.Range(0, 55000).Select(_ => largeDoc.Objects.Add()).ToArray();
var largeId = largeDoc.Groups[largeDoc.Groups.Add("Large", many)].Id.ToString("D");
var seen = new List<Guid>();
string largeDigest = null;
const int memberPage = 24000;
for (int offset = 0; offset < many.Length; offset += memberPage)
{
    var reply = Call(largeDoc, "inspect_scene_groups", null, ("group_ids", new JArray(largeId)),
        ("member_offset", offset), ("member_limit", memberPage));
    Check(System.Text.Encoding.UTF8.GetByteCount(reply.ToString()) < 2 * 1024 * 1024, "Each page stays under the byte budget");
    var row = reply["groups"][largeId];
    largeDigest ??= (string)row["membership_digest"];
    Check((int)row["member_count"] == many.Length && (string)row["membership_digest"] == largeDigest,
        "Every page proves the entire group membership");
    seen.AddRange(row["member_ids"].Values<string>().Select(Guid.Parse));
}
Check(seen.Count == many.Length && seen.ToHashSet().SetEquals(many) && largeDoc.UndoEvents == 0,
    "A large group is paged completely without mutation");

var rejectedParent = Request(doc, "upsert", "reject-parent");
rejectedParent["rhino_group_id"] = parentGuid;
rejectedParent["expected_scene_ids"] = new JArray();
rejectedParent["ordinary_scene_links"] = new JObject { [childGuid] = new JArray("hall") };
var nestedConflict = ComponentRegistry.Handle(doc, rejectedParent);
Check((string)nestedConflict["status"] == "error" && !(bool)nestedConflict["mutation_applied"] && doc.Groups.Count == 2,
    "Registering a parent must not absorb a different group's ordinary Scene links");

static void Project(RhinoDoc target, string groupId, params string[] names)
{
    var scenes = new JArray(names.Select(name => new JObject { ["name"] = name, ["group_ids"] = new JArray(groupId),
        ["object_ids"] = new JArray(), ["excluded_ids"] = new JArray() }));
    Call(target, "project_scene_names", null, ("scenes", scenes));
}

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

var nested = doc.Groups.Add("Ordinary subset", new[] { parentItem });
var nestedGuid = doc.Groups[nested].Id.ToString("D");
var candidates = Call(doc, "inspect_scene_groups", null, ("group_ids", new JArray(nestedGuid, childGuid)),
    ("member_offset", 0), ("member_limit", 1))["groups"];
Check((string)candidates[nestedGuid]["kind"] == "nested" && (string)candidates[childGuid]["kind"] == "holon",
    "Both a nested ordinary group and a registered Holon are ineligible for ordinary Scene registration");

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
