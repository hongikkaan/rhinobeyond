using System;
using System.Collections.Generic;
using System.Linq;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoBeyondBridge
{
    public static partial class ObjectObservation
    {
        // Share live group reads only within one request and editor observation.
        sealed class ObservedGroups
        {
            private readonly RhinoDoc doc;
            private readonly EditingContext.ObjectScope editing;
            private readonly Dictionary<int, (RhinoObject[] Members, bool Complete, string Basis)> members = new();
            private readonly Dictionary<int, ObservationEntities.Entity> entities = new();

            public ObservedGroups(RhinoDoc doc, EditingContext.ObjectScope editing)
            {
                this.doc = doc;
                this.editing = editing;
            }

            public (RhinoObject[] Members, bool Complete, string Basis) Read(Group group)
            {
                if (members.TryGetValue(group.Index, out var observed)) { return observed; }
                var objects = EditingContext.GroupObjects(doc, group, editing, out bool complete, out string basis);
                observed = (objects, complete, basis);
                members.Add(group.Index, observed);
                return observed;
            }

            public ObservationEntities.Entity Entity(Group group)
            {
                if (entities.TryGetValue(group.Index, out var entity)) { return entity; }
                var observed = Read(group);
                var objects = observed.Members.Where(o => o != null && !o.IsDeleted && !o.IsInstanceDefinitionGeometry &&
                    o.Attributes.Space != ActiveSpace.PageSpace).ToArray();
                var bounds = BoundingBox.Empty;
                foreach (var member in objects) { bounds.Union(member.Geometry.GetBoundingBox(true)); }
                entity = new ObservationEntities.Entity { Id = group.Id, Name = group.Name ?? "", Kind = "Group",
                    Members = objects, Bounds = bounds, Path = Array.Empty<Guid>(),
                    MembershipComplete = observed.Complete, MembershipBasis = observed.Basis };
                entities.Add(group.Index, entity);
                return entity;
            }

            public List<ObservationEntities.Entity> Requested(Guid[] ids)
            {
                var result = new List<ObservationEntities.Entity>();
                foreach (var id in ids.OrderBy(value => value))
                {
                    var group = doc.Groups.FirstOrDefault(g => g != null && !g.IsDeleted && g.Id == id);
                    if (group == null) { throw new ArgumentException("Unknown group GUID: " + id); }
                    result.Add(Entity(group));
                }
                return result;
            }
        }

        static Func<Group, JObject> GroupMembership(ObservedGroups observed, HashSet<Guid> matched, HashSet<Guid> visible)
        {
            var rows = new Dictionary<int, JObject>();
            return group => {
                if (!rows.TryGetValue(group.Index, out var row))
                {
                    // Metadata keeps the full group's namespace, including definition members.
                    var (members, complete, basis) = observed.Read(group);
                    int outsideCount = 0, visibleCount = 0;
                    foreach (var member in members)
                    {
                        if (!matched.Contains(member.Id)) { outsideCount++; }
                        if (visible.Contains(member.Id)) { visibleCount++; }
                    }
                    row = new JObject {
                        ["id"] = group.Id.ToString(), ["name"] = group.Name,
                        ["member_count"] = complete ? new JValue(members.Length) : JValue.CreateNull(),
                        ["members_outside_match_count"] = complete ? new JValue(outsideCount) : JValue.CreateNull(),
                        ["visible_member_count"] = complete ? new JValue(visibleCount) : JValue.CreateNull(),
                        ["membership_complete"] = complete, ["membership_basis"] = basis,
                        ["observed_member_count"] = members.Length,
                        ["observed_members_outside_match_count"] = outsideCount,
                        ["observed_visible_member_count"] = visibleCount,
                        ["member_ids"] = new JArray(members.Take(64).Select(o => o.Id.ToString())),
                        ["members_truncated"] = members.Length > 64 };
                    rows.Add(group.Index, row);
                }
                return (JObject)row.DeepClone();
            };
        }

        static JObject Hierarchy(RhinoDoc doc, string scope, List<ObservationEntities.Entity> requestedGroups, RhinoObject[] candidates,
            RhinoObject[] matched, HashSet<Guid> visible, HashSet<string> fields,
            bool expandGroups, bool expandBlocks, int depth, int offset, int limit, ObservedGroups groups, Func<RhinoObject, uint> readCrc)
        {
            var matchedIds = new HashSet<Guid>(matched.Select(o => o.Id));
            (ObservationEntities.Entity Group, BoundingBox? Bounds) ReadGroup(Group group)
            {
                var observed = groups.Entity(group);
                return (observed, observed.Bounds);
            }
            var describeGroup = GroupMembership(groups, matchedIds, visible);
            var roots = requestedGroups ??
                ObservationEntities.Roots(doc, matched, occurrence: null, groupSource: ReadGroup,
                    includePartial: scope == "current" || scope == "document");
            // Explicit group roots retain their identity even when filtering selects only some members.
            // The traversal below sees only matched members, so it cannot widen the requested scope.
            var rows = new JArray();
            var budget = new ValueBudget();
            int count = 0, bytes = 0;
            bool depthLimited = false, cycleLimited = false, membershipIncomplete = false;
            Action<ObservationEntities.Entity, int?, int, HashSet<Guid>> visit = null;
            visit = (entity, parent, level, ancestors) =>
            {
                if (++count > 100000) throw new ArgumentException("Hierarchy exceeds 100000 occurrences; narrow scope or depth.");
                int number = count;
                bool group = entity.Kind == "Group";
                var block = entity.Object as InstanceObject;
                var members = group ? entity.Members.Where(o => matchedIds.Contains(o.Id)).ToArray() : null;
                if (group && entity.DefinitionOccurrence)
                    members = entity.Members; // Definition members are already scoped by their root occurrence.
                membershipIncomplete |= group && !entity.MembershipComplete;
                bool hasChildren = group ? members.Length > 0 : block != null && block.InstanceDefinition.ObjectCount > 0;
                bool expand = group ? expandGroups : block != null && expandBlocks;
                string state = group && !entity.MembershipComplete && !hasChildren ? "unavailable" :
                    !hasChildren ? "leaf" : !expand ? "collapsed" : level >= depth ? "depth_limit" :
                    ancestors.Contains(entity.Id) ? "cycle" : "expanded";
                depthLimited |= state == "depth_limit";
                cycleLimited |= state == "cycle";
                if (number > offset && rows.Count < limit)
                {
                    JObject row;
                    if (group)
                    {
                        row = new JObject { ["member_count"] = entity.MembershipComplete ? new JValue(entity.Members.Length) : JValue.CreateNull(),
                            ["observed_member_count"] = entity.Members.Length, ["matched_member_count"] = members.Length,
                            ["membership_complete"] = entity.MembershipComplete,
                            ["all_members_in_scope"] = entity.MembershipComplete ? new JValue(members.Length == entity.Members.Length) : JValue.CreateNull(),
                            ["membership_basis"] = entity.MembershipBasis };
                        if (fields == null || fields.Contains("id")) row["id"] = entity.Id.ToString();
                        if (fields == null || fields.Contains("name")) row["name"] = entity.Name;
                        if (fields == null || fields.Contains("bounds")) row["bounds"] = Bounds(entity.Bounds);
                        if (entity.DefinitionOccurrence)
                        {
                            row["root_object_id"] = entity.Path[0].ToString();
                            row["block_path_ids"] = new JArray(entity.Path.Skip(1).Select(id => id.ToString()));
                            row["document_object"] = false;
                        }
                    }
                    else
                    {
                        row = Describe(doc, entity.Object, visible, false, budget, fields, 0, 128, describeGroup, readCrc, entity.Bounds);
                        if (fields == null || fields.Contains("name")) row["name"] = entity.Name;
                        bool definitionMember = entity.Path.Length > 1;
                        row["root_object_id"] = entity.Path[0].ToString();
                        row["block_path_ids"] = new JArray(entity.Path.Skip(1).Select(id => id.ToString()));
                        row["document_object"] = !definitionMember;
                        if (definitionMember)
                        {
                            // Definition attributes are not effective inherited occurrence visibility/selection.
                            if (row.ContainsKey("visible")) row["visible"] = JValue.CreateNull();
                            if (row.ContainsKey("selected")) row["selected"] = JValue.CreateNull();
                            row["state_basis"] = "definition attributes; effective occurrence visibility/selection is not evaluated";
                        }
                    }
                    row["entity_kind"] = group ? "group" : block == null ? "object" : "block";
                    row["number"] = number;
                    row["parent_number"] = parent.HasValue ? new JValue(parent.Value) : JValue.CreateNull();
                    row["depth"] = level;
                    row["children_state"] = state;
                    bytes += Encoding.UTF8.GetByteCount(row.ToString(Formatting.None));
                    if (bytes > MaxBytes - 4096) throw new ArgumentException("Hierarchy response exceeds 256 KiB; reduce limit or fields.");
                    rows.Add(row);
                }
                if (state != "expanded") return;
                var next = new HashSet<Guid>(ancestors) { entity.Id };
                IEnumerable<ObservationEntities.Entity> children;
                if (group)
                {
                    children = ObservationEntities.Roots(doc, members, entity.DefinitionOccurrence ? entity : null,
                        entity.Id, entity.DefinitionOccurrence ? null : ReadGroup,
                        includePartial: !entity.DefinitionOccurrence && (scope == "current" || scope == "document"),
                        parentMembers: entity.Members);
                }
                else { children = ObservationEntities.Roots(doc, block.InstanceDefinition.GetObjects(), entity); }
                foreach (var child in children) visit(child, number, level + 1, next);
            };
            foreach (var root in roots) visit(root, null, 1, new HashSet<Guid>());
            var answer = new JObject {
                ["status"] = "success", ["schema"] = "rhinobeyond-object-hierarchy/v1", ["scope"] = scope,
                ["result_mode"] = "hierarchy", ["source_count"] = candidates.Length, ["matched_count"] = matched.Length,
                ["root_count"] = roots.Count, ["hierarchy_count"] = count, ["nodes"] = rows,
                ["offset"] = offset, ["limit"] = limit, ["depth"] = depth,
                ["next_offset"] = offset + rows.Count < count ? new JValue(offset + rows.Count) : JValue.CreateNull(),
                ["complete"] = offset == 0 && rows.Count == count && !membershipIncomplete,
                ["page_complete"] = offset == 0 && rows.Count == count,
                ["membership_complete"] = !membershipIncomplete, ["depth_limited"] = depthLimited,
                ["cycle_limited"] = cycleLimited,
                ["limitations"] = new JArray(
                    "Filters select top-level model objects before grouping or block traversal. Expanded block members retain definition metadata and world bounds.",
                    "Group containment uses strict member-set inclusion. Overlapping/equal-member groups remain separate; an object can appear under several groups.",
                    "number/parent_number describe this traversal, including parents on earlier pages; they are not persistent object handles. Repeat pages with unchanged scope, options and model.",
                    "complete describes pagination at the requested expansion depth; collapsed/depth_limit/cycle nodes do not describe all descendants.",
                    "Only document_object=true rows supply directly editable document object IDs. Block members require root_object_id plus block_path_ids; they are not standalone edit targets.")
            };
            if (Encoding.UTF8.GetByteCount(answer.ToString(Formatting.None)) > MaxBytes)
                return Error("observation_too_large", "Hierarchy response exceeds 256 KiB; reduce limit or fields.");
            return answer;
        }

    }
}
