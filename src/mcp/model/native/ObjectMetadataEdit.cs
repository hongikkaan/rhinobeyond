using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.DocObjects;

namespace RhinoAlmondBridge
{
    /// <summary>
    /// Updates or strips object metadata (Name, Floor UserDictionary, UserText)
    /// without altering render material, display color, or layer assignments.
    /// </summary>
    public static class ObjectMetadataEdit
    {
        private const int MaxGuids = 4096;
        private const string FloorKey = "Floor";
        private const string RoleKey = "structural_role";
        private const string CategoryKey = "category";
        private const string SystemKey = "construction_system";
        private const string DetailKey = "construction_detail";

        private static readonly HashSet<string> AllowedFields = new HashSet<string>(StringComparer.Ordinal)
        {
            "type", "expected_model_path", "guids", "name", "floor",
            RoleKey, CategoryKey, SystemKey, DetailKey, "clear_keys"
        };

        internal sealed class UpdateSpec
        {
            internal Guid[] Guids { get; init; }
            internal string Name { get; init; }
            internal bool HasFloor { get; init; }
            internal object Floor { get; init; }
            internal Dictionary<string, string> UserTextWrites { get; init; }
            internal string[] ClearKeys { get; init; }
        }

        private sealed class PreparedObject : IDisposable
        {
            internal Guid Id;
            internal ObjectAttributes Attributes;
            internal bool Changed;
            public void Dispose() => Attributes?.Dispose();
        }

        internal static UpdateSpec ParseSpec(JObject request, out bool requireTargetDoc)
        {
            requireTargetDoc = true;
            if (request == null || request.Properties().Any(p => !AllowedFields.Contains(p.Name)))
                throw new ArgumentException("Unexpected field in metadata update request.");

            var guids = ObjectObservation.ReadIds(request["guids"], MaxGuids, required: true);

            string name = ReadOptionalString(request, "name");
            bool hasFloor = TryReadFloor(request["floor"], out object floor);
            var writes = new Dictionary<string, string>(StringComparer.Ordinal);
            foreach (var key in new[] { RoleKey, CategoryKey, SystemKey, DetailKey })
            {
                var value = ReadOptionalString(request, key);
                if (value != null)
                    writes[key] = value;
            }

            var clearKeys = ReadClearKeys(request["clear_keys"]);
            if (name == null && !hasFloor && writes.Count == 0 && clearKeys.Length == 0)
                throw new ArgumentException("Provide at least one metadata field to update or clear_keys.");

            if (hasFloor && clearKeys.Contains(FloorKey, StringComparer.Ordinal))
                throw new ArgumentException("Cannot both set floor and include Floor in clear_keys.");
            foreach (var key in writes.Keys)
            {
                if (clearKeys.Contains(key, StringComparer.OrdinalIgnoreCase))
                    throw new ArgumentException($"Cannot both set {key} and include it in clear_keys.");
            }

            return new UpdateSpec
            {
                Guids = guids,
                Name = name,
                HasFloor = hasFloor,
                Floor = floor,
                UserTextWrites = writes,
                ClearKeys = clearKeys
            };
        }

        private static string ReadOptionalString(JObject request, string key)
        {
            var token = request[key];
            if (token == null || token.Type == JTokenType.Null)
                return null;
            if (token.Type != JTokenType.String)
                throw new ArgumentException($"{key} must be a string.");
            return (string)token;
        }

        private static bool TryReadFloor(JToken token, out object floor)
        {
            floor = null;
            if (token == null || token.Type == JTokenType.Null)
                return false;
            if (token.Type == JTokenType.String)
            {
                floor = (string)token;
                return true;
            }
            if (token is JArray array)
            {
                if (array.Any(item => item.Type != JTokenType.String))
                    throw new ArgumentException("floor array must contain strings only.");
                var values = array.Values<string>().ToArray();
                floor = values.Length == 0 ? "" : values;
                return true;
            }
            throw new ArgumentException("floor must be a string or an array of strings.");
        }

        private static string[] ReadClearKeys(JToken token)
        {
            if (token == null || token.Type == JTokenType.Null)
                return Array.Empty<string>();
            if (!(token is JArray array) || array.Any(item => item.Type != JTokenType.String || String.IsNullOrWhiteSpace((string)item)))
                throw new ArgumentException("clear_keys must be an array of nonempty strings.");
            return array.Values<string>().Distinct(StringComparer.Ordinal).ToArray();
        }

        private static void ValidateTarget(RhinoDoc doc, JObject request)
        {
            string expected = (string)request["expected_model_path"];
            if (doc == null || String.IsNullOrWhiteSpace(doc.Path) || String.IsNullOrWhiteSpace(expected) ||
                !Path.IsPathRooted(expected) || !String.Equals(Path.GetFullPath(doc.Path),
                    Path.GetFullPath(expected), StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("The metadata update target differs from the bound model.");
            if (doc.IsReadOnly)
                throw new ArgumentException("The bound document is read-only.");
            if (RhinoDoc.ActiveDoc == null || RhinoDoc.ActiveDoc.RuntimeSerialNumber != doc.RuntimeSerialNumber)
                throw new ArgumentException("The bound document is no longer active.");
            var editor = EditingContext.Observe(doc);
            if (editor["stable"]?.Type != JTokenType.Boolean || !(bool)editor["stable"] || (string)editor["mode"] != "model")
                throw new ArgumentException("Finish active commands or editing contexts before updating metadata.");
        }

        internal static bool ApplyToAttributes(ObjectAttributes attributes, UpdateSpec spec, ISet<string> clearedKeys)
        {
            bool changed = false;

            if (spec.Name != null)
            {
                string currentName = attributes.Name ?? "";
                if (!String.Equals(currentName, spec.Name, StringComparison.Ordinal))
                {
                    attributes.Name = spec.Name;
                    changed = true;
                }
            }

            if (spec.HasFloor)
            {
                changed |= SetExactFloor(attributes, spec.Floor);
            }

            if (spec.UserTextWrites.Count > 0)
            {
                changed |= AttributeUserText.Write(attributes, spec.UserTextWrites);
            }

            if (spec.ClearKeys.Length > 0)
            {
                if (spec.ClearKeys.Contains(FloorKey, StringComparer.Ordinal))
                {
                    var dict = ObjectObservation.ExistingDictionary(attributes);
                    if (dict != null && dict.ContainsKey(FloorKey))
                    {
                        if (!attributes.UserDictionary.Remove(FloorKey))
                            throw new InvalidOperationException("Rhino refused removing Floor from UserDictionary.");
                        clearedKeys?.Add(FloorKey);
                        changed = true;
                    }
                }
                changed |= AttributeUserText.Remove(attributes, spec.ClearKeys, clearedKeys);
            }

            return changed;
        }

        private static bool SetExactFloor(ObjectAttributes attributes, object floor)
        {
            var current = ObjectObservation.ExistingDictionary(attributes);
            if (current != null && MaterialFloor.Matches(attributes, floor))
                return false;

            bool written = floor switch
            {
                string name => attributes.UserDictionary.Set(FloorKey, name),
                string[] names => attributes.UserDictionary.Set(FloorKey, names),
                _ => throw new ArgumentException("Floor must be a string or string array.", nameof(floor))
            };
            if (!written || !MaterialFloor.Matches(attributes, floor))
                throw new InvalidOperationException("Rhino did not retain the Floor value.");
            return true;
        }

        public static JObject Handle(RhinoDoc doc, JObject request)
        {
            bool started = false;
            try
            {
                ValidateTarget(doc, request);
                var spec = ParseSpec(request, out _);

                var missingGuids = new List<string>();
                var editable = new List<RhinoObject>();
                foreach (var guid in spec.Guids)
                {
                    var obj = doc.Objects.FindId(guid);
                    if (obj == null || obj.IsDeleted)
                    {
                        missingGuids.Add(guid.ToString());
                        continue;
                    }
                    if (obj.IsReference || obj.IsInstanceDefinitionGeometry)
                        throw new ArgumentException("Metadata targets must be editable document objects, not references or block definitions.");
                    if (obj.IsLocked || doc.Layers[obj.Attributes.LayerIndex].IsLocked)
                        throw new ArgumentException("Metadata targets and their layers must not be locked.");
                    editable.Add(obj);
                }

                var response = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                {
                    started = true;
                    return ApplyBatch(doc, editable, missingGuids, spec);
                }));
                if ((string)response["status"] != "success" || response["result_error"] != null)
                {
                    response["mutation_state"] = started ? "unknown" : "not_started";
                }
                return response;
            }
            catch (Exception error)
            {
                return new JObject
                {
                    ["status"] = "error",
                    ["error_code"] = "object_metadata_edit_error",
                    ["message"] = error.Message,
                    ["mutation_state"] = started ? "unknown" : "not_started"
                };
            }
        }

        private static object ApplyBatch(RhinoDoc doc, List<RhinoObject> editable, List<string> missingGuids, UpdateSpec spec)
        {
            var prepared = new List<PreparedObject>(editable.Count);
            var clearedSet = new HashSet<string>(StringComparer.Ordinal);
            try
            {
                foreach (var obj in editable)
                {
                    var copy = obj.Attributes.Duplicate();
                    try
                    {
                        bool changed = ApplyToAttributes(copy, spec, clearedSet);
                        prepared.Add(new PreparedObject { Id = obj.Id, Attributes = copy, Changed = changed });
                    }
                    catch
                    {
                        copy.Dispose();
                        throw;
                    }
                }

                var appliedGuids = new List<string>(prepared.Count);
                var changedGuids = new List<string>();
                foreach (var item in prepared)
                {
                    if (item.Changed)
                    {
                        if (!doc.Objects.ModifyAttributes(item.Id, item.Attributes, true))
                            throw new InvalidOperationException("Rhino refused metadata attributes for object " + item.Id);
                        changedGuids.Add(item.Id.ToString());
                    }
                    appliedGuids.Add(item.Id.ToString());
                }

                var orderedCleared = spec.ClearKeys.Where(k => clearedSet.Contains(k)).ToArray();
                return new
                {
                    applied_guids = appliedGuids,
                    changed_guids = changedGuids,
                    cleared_keys = orderedCleared,
                    missing_guids = missingGuids
                };
            }
            finally
            {
                foreach (var item in prepared)
                    item.Dispose();
            }
        }
    }
}
