using System;
using System.Collections.Generic;
using System.Linq;
using Rhino.DocObjects;

namespace RhinoAlmondBridge
{
    // Parse the native assignment request before any document changes.
    internal sealed class MaterialAssignmentMetadata
    {
        private const string FloorKey = "Floor";
        private const string RoleKey = "structural_role";
        private const string DetailKey = "construction_detail";
        private const string SystemKey = "construction_system";
        private const string CategoryKey = "category";
        private const string MaterialIdKey = "material_id";
        private static readonly HashSet<string> Categories = new HashSet<string>(StringComparer.Ordinal)
        {
            "floor", "wall", "roof", "foundation"
        };

        private readonly string _role;
        private readonly string _detail;
        private readonly string _system;
        private readonly string _category;

        internal object Floor { get; }

        private MaterialAssignmentMetadata(object floor, string role, string detail, string system, string category)
        {
            Floor = floor;
            _role = role;
            _detail = detail;
            _system = system;
            _category = category;
        }

        internal static MaterialAssignmentMetadata Read(IDictionary<string, string> metadata, string[] floors = null)
        {
            if (metadata == null ||
                (floors == null && !metadata.ContainsKey(FloorKey)) ||
                !metadata.TryGetValue(RoleKey, out var role) || role == null)
            {
                throw new ArgumentException("Floor and structural_role are required.");
            }
            if (floors != null && (metadata.ContainsKey(FloorKey) || floors.Any(name => name == null)))
            {
                throw new ArgumentException("Floor requires one string or an array of strings.");
            }
            foreach (var pair in metadata)
            {
                if (pair.Value == null || pair.Key is not (FloorKey or RoleKey or DetailKey or SystemKey or CategoryKey))
                {
                    throw new ArgumentException("Unexpected assignment field: " + pair.Key);
                }
            }
            metadata.TryGetValue(DetailKey, out var detail);
            metadata.TryGetValue(SystemKey, out var system);
            if (metadata.TryGetValue(CategoryKey, out var category) && !Categories.Contains(category))
            {
                throw new ArgumentException("Invalid construction category: " + category);
            }
            metadata.TryGetValue(FloorKey, out var floor);
            object inputFloor = floors == null ? floor : floors.Length == 0 ? "" : floors;
            return new MaterialAssignmentMetadata(inputFloor, role, detail, system, category);
        }

        // Populate detached attributes and retain an independent expectation for re-reading Rhino.
        internal bool WriteText(ObjectAttributes attributes, string materialId, Dictionary<string, string> expected)
        {
            var writes = new Dictionary<string, string> { [MaterialIdKey] = materialId };
            if (_role.Length != 0 || !expected.ContainsKey(RoleKey))
            {
                writes.Add(RoleKey, _role);
            }
            if (_detail != null)
            {
                writes.Add(DetailKey, _detail);
            }
            if (!String.IsNullOrEmpty(_system))
            {
                writes.Add(SystemKey, _system);
            }
            if (_category != null)
            {
                writes.Add(CategoryKey, _category);
            }

            bool changed = AttributeUserText.Write(attributes, writes);
            foreach (var pair in writes)
            {
                expected[pair.Key] = pair.Value;
            }
            return changed;
        }
    }
}
