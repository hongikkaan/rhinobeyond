using System;
using System.Collections.Generic;
using System.Drawing;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.DocObjects;
using Rhino.Render;

namespace RhinoBeyondBridge
{
    // MCP-owned modeling operations, compiled into the Bridge for Rhino's UI thread.
    // Recipes/paths/metadata are resolved by MCP; no library IO or implicit routing.
    // The caller owns the Undo record.
    public static class ModelingMaterials
    {
        internal const int AssignmentMetadataVersion = 5;
        internal const int LayerAssignmentVersion = 2;
        private const string MaterialIdKey = "material_id";
        private const string FloorKey = "Floor";

        private static Color ColorFor(JToken rgb) => Color.FromArgb((int)rgb[0], (int)rgb[1], (int)rgb[2]);

        private static RenderMaterial EnsureMaterial(RhinoDoc doc, JObject recipe, bool reuseLegacyMaterial = true)
        {
            string name = (string)recipe["name"], id = (string)recipe["material_id"];
            foreach (var tableMaterial in doc.Materials.Where(m => !m.IsDeleted &&
                (m.Name == name || (reuseLegacyMaterial && ModelKeyReader.Material(m.Name, id)))))
            {
                string existingId = tableMaterial.GetUserString(MaterialIdKey);
                if (!String.IsNullOrEmpty(existingId) && existingId != (string)recipe["material_id"])
                    throw new ArgumentException("The named Rhino material has a conflicting material_id: " + tableMaterial.Name);
            }
            var matches = doc.RenderMaterials.Where(m => m != null &&
                (m.Name == name || (reuseLegacyMaterial && ModelKeyReader.Material(m.Name, id)))).ToArray();
            if (matches.Length > 1)
                throw new InvalidOperationException("Ambiguous material identity: " + name);
            var existing = matches.SingleOrDefault();
            if (existing != null) return existing;
            var material = RenderContent.Create(doc, ContentUuids.PhysicallyBasedMaterialType) as RenderMaterial;
            if (material == null) throw new InvalidOperationException("Cannot create material: " + name);
            if (material.TypeId != ContentUuids.PhysicallyBasedMaterialType)
                material = Utilities.ChangeContentType(material, ContentUuids.PhysicallyBasedMaterialType, false) as RenderMaterial;
            if (material == null) throw new InvalidOperationException("Cannot convert material to PBR: " + name);
            material.BeginChange(RenderContent.ChangeContexts.Program);
            try
            {
                if (!material.SetParameter(Rhino.Render.ParameterNames.PhysicallyBased.BaseColor,
                        new Rhino.Display.Color4f(ColorFor(recipe["base_color"]))) ||
                    !material.SetParameter(Rhino.Render.ParameterNames.PhysicallyBased.Metallic, (double)recipe["metallic"]) ||
                    !material.SetParameter(Rhino.Render.ParameterNames.PhysicallyBased.Roughness, (double)recipe["roughness"]) ||
                    !material.SetParameter(Rhino.Render.ParameterNames.PhysicallyBased.Opacity, (double)recipe["opacity"]))
                    throw new InvalidOperationException("Cannot update PBR material: " + name);
                material.Name = name;
            }
            finally { material.EndChange(); }
            return material;
        }

        public static ObjectAttributes CreateAttributes(RhinoDoc doc, string recipeJson,
            IDictionary<string, string> metadata = null, ObjectAttributes source = null,
            bool applyRenderMaterial = true, bool attachMetadata = false, bool reuseLegacyMaterial = true)
        {
            if (doc == null) throw new ArgumentNullException(nameof(doc));
            ValidateMetadata(metadata);
            var recipe = JObject.Parse(recipeJson);
            var attributes = source?.Duplicate() ?? new ObjectAttributes { LayerIndex = doc.Layers.CurrentLayerIndex };
            if (applyRenderMaterial)
            {
                var render = EnsureMaterial(doc, recipe, reuseLegacyMaterial: reuseLegacyMaterial);
                var existing = doc.Materials.FirstOrDefault(m => !m.IsDeleted && m.RenderMaterialInstanceId == render.Id);
                int index = existing?.Index ?? -1;
                if (index < 0)
                {
                    using var material = render.ToMaterial(RenderTexture.TextureGeneration.Allow);
                    material.Name = render.Name;
                    material.RenderMaterialInstanceId = render.Id;
                    material.SetUserString(MaterialIdKey, (string)recipe["material_id"]);
                    index = doc.Materials.Add(material);
                }
                if (index < 0) throw new InvalidOperationException("Cannot assign material: " + render.Name);
                attributes.MaterialIndex = index;
                attributes.MaterialSource = ObjectMaterialSource.MaterialFromObject;
            }
            if (attachMetadata)
            {
                if (applyRenderMaterial) attributes.SetUserString(MaterialIdKey, (string)recipe["material_id"]);
                if (metadata != null)
                    foreach (var pair in metadata) attributes.SetUserString(pair.Key, pair.Value);
            }
            return attributes;
        }

        // CreateAttributes is also used by archive placement and existing batch scripts.
        private static readonly HashSet<string> AttributeTextKeys = new HashSet<string>(
            new[] { "floor", "structural_role", "construction_detail", "construction_reference" }, StringComparer.Ordinal);

        internal static void ValidateMetadata(IDictionary<string, string> metadata)
        {
            if (metadata == null) return;
            foreach (var pair in metadata)
                if (!AttributeTextKeys.Contains(pair.Key) || pair.Value == null)
                    throw new ArgumentException("Unexpected material metadata: " + pair.Key);
            if (metadata.TryGetValue("construction_reference", out string reference))
                ValidateReference(reference);
        }

        private static void ValidateReference(string reference)
        {
            var value = JObject.Parse(reference);
            if (value.Properties().Any(p => p.Name != "kind" && p.Name != "id") ||
                (string)value["kind"] != "construction_system" || value["id"]?.Type != JTokenType.String ||
                String.IsNullOrWhiteSpace((string)value["id"]))
                throw new ArgumentException("construction_reference requires kind=construction_system and a nonempty id.");
        }

        private sealed record PreparedAssignment(Guid Id, ObjectAttributes Attributes,
            IDictionary<string, string> Text, object ExpectedFloor, bool Changed);

        private static PreparedAssignment Prepare(RhinoObject obj, MaterialAssignmentMetadata fields, string materialId)
        {
            var previous = obj.Attributes;
            var attributes = previous.Duplicate();
            try
            {
                var text = AttributeUserText.Read(previous);
                bool floorChanged = MaterialFloor.Write(attributes, fields.Floor);
                bool textChanged = fields.WriteText(attributes, materialId, text);
                if (!AttributeUserText.Matches(AttributeUserText.Read(attributes), text))
                {
                    throw new InvalidOperationException("Cannot prepare assignment User Text for " + obj.Id);
                }

                object expectedFloor = fields.Floor;
                if (!floorChanged && fields.Floor is string { Length: 0 })
                {
                    // Check a preserved Floor against its prior value after assignment.
                    var dictionary = ObjectObservation.ExistingDictionary(previous);
                    dictionary.TryGetValue(FloorKey, out expectedFloor);
                }
                return new PreparedAssignment(obj.Id, attributes, text, expectedFloor, floorChanged || textChanged);
            }
            catch
            {
                attributes.Dispose();
                throw;
            }
        }

        private static string ParentPath(string path)
        {
            int separator = path.LastIndexOf("::", StringComparison.Ordinal);
            return separator >= 0 ? path.Substring(0, separator) : "";
        }

        internal sealed record LayerCandidate(int Index, string Path, string MaterialId, bool HasMaterial, bool Unavailable);

        internal static LayerCandidate SelectAssignmentLayer(string path, string id, IEnumerable<LayerCandidate> candidates)
        {
            string category = ParentPath(path);
            bool Equal(string a, string b) => String.Equals(a, b, StringComparison.OrdinalIgnoreCase);
            var matches = candidates.Where(l => Equal(l.Path, path)
                || Equal(l.MaterialId, id) || (l.HasMaterial && Equal(ParentPath(l.Path), category))).ToArray();
            if (matches.Length > 1)
                throw new InvalidOperationException("Multiple candidate layers for material: " + id);
            var match = matches.SingleOrDefault();
            if (match != null && (match.Unavailable || !Equal(ParentPath(match.Path), category)
                || (!String.IsNullOrEmpty(match.MaterialId) && !Equal(match.MaterialId, id)) || !match.HasMaterial))
                throw new InvalidOperationException("Layer is unavailable or has a conflicting material: " + match.Path);
            return match;
        }

        private static Layer AssignmentLayer(RhinoDoc doc, JObject recipe, out string action)
        {
            var settings = recipe["layer_settings"] as JObject
                ?? throw new ArgumentException("Missing material layer settings.");
            string path = (string)settings["path"];
            var parts = (path ?? "").Split(new[] { "::" }, StringSplitOptions.None);
            if (parts.Length != 3 || parts.Any(p => p != p.Trim() || !ModelComponent.IsValidComponentName(p)))
                throw new ArgumentException("Invalid material layer path: " + path);

            string id = (string)recipe["material_id"], name = (string)recipe["name"];
            bool Named(string value) => String.Equals(value, name, StringComparison.OrdinalIgnoreCase)
                || ModelKeyReader.Material(value, id);
            var tableMaterials = doc.Materials.Where(m => !m.IsDeleted && Named(m.Name)).ToArray();
            var named = doc.RenderMaterials.Where(m => m != null && Named(m.Name)).ToArray();
            if (named.Length > 1 || tableMaterials.Any(m =>
                (!String.IsNullOrEmpty(m.GetUserString(MaterialIdKey)) && m.GetUserString(MaterialIdKey) != id)
                || !named.Any(r => r.Id == m.RenderMaterialInstanceId)))
                throw new InvalidOperationException("Ambiguous or conflicting material identity: " + name);
            var render = named.SingleOrDefault();
            var layers = doc.Layers.Where(l => !l.IsDeleted).ToArray();
            string parentPath = ParentPath(path);
            bool Equal(string a, string b) => String.Equals(a, b, StringComparison.OrdinalIgnoreCase);
            if (layers.Any(l => (Equal(l.FullPath, parts[0]) || Equal(l.FullPath, parentPath))
                && (l.IsReference || l.IsLocked)))
                throw new InvalidOperationException("Material layer parent is unavailable: " + parentPath);
            var existing = SelectAssignmentLayer(path, id, layers.Select(l => new LayerCandidate(
                l.Index, l.FullPath, l.GetUserString(MaterialIdKey),
                render != null && Equal(ParentPath(l.FullPath), parentPath) && l.RenderMaterial?.Id == render.Id,
                l.IsReference || l.IsLocked)));
            if (existing != null)
            {
                action = "reused";
                return doc.Layers[existing.Index];
            }
            int? linetype = null;
            if (settings["linetype"] != null)
            {
                string value = (string)settings["linetype"];
                var match = doc.Linetypes.FindName(value);
                if (match != null && !match.IsDeleted && Equal(match.Name, value))
                    linetype = match.Index;
                else if (Equal(value, "Continuous"))
                    linetype = -1;
                else
                    throw new ArgumentException("Unknown layer linetype: " + value);
            }

            render = render ?? EnsureMaterial(doc, recipe);
            int parentIndex = DocumentLayers.Ensure(doc, parentPath);
            using var newLayer = new Layer { Name = parts[2], ParentLayerId = doc.Layers[parentIndex].Id };
            newLayer.SetUserString(MaterialIdKey, id);
            if (settings["color"] != null) newLayer.Color = ColorFor(settings["color"]);
            if (settings["plot_color"] != null) newLayer.PlotColor = ColorFor(settings["plot_color"]);
            if (settings["plot_weight_mm"] != null) newLayer.PlotWeight = (double)settings["plot_weight_mm"];
            if (linetype.HasValue) newLayer.LinetypeIndex = linetype.Value;
            int index = doc.Layers.Add(newLayer);
            if (index < 0) throw new InvalidOperationException("Cannot create material layer: " + path);
            doc.Layers[index].RenderMaterial = render;
            var created = doc.Layers[index];
            if (created.RenderMaterial?.Id != render.Id)
                throw new InvalidOperationException("Rhino did not bind the material to layer: " + path);
            action = "created";
            return created;
        }

        // Stale callers must fail before touching layers or objects.
        public static object Apply(RhinoDoc doc, string recipeJson, IEnumerable<Guid> ids,
            IDictionary<string, string> metadata, bool attachMetadata = false) =>
            throw new NotSupportedException("Update the material assignment client before using this Bridge.");

        public static object ApplyAssignment(RhinoDoc doc, string recipeJson, IEnumerable<Guid> ids,
            IDictionary<string, string> metadata, string[] floors = null)
        {
            if (doc == null)
            {
                throw new ArgumentNullException(nameof(doc));
            }
            var requested = ids?.Distinct().ToArray() ?? throw new ArgumentNullException(nameof(ids));
            if (requested.Length == 0)
            {
                throw new ArgumentException("At least one object GUID is required.");
            }
            var fields = MaterialAssignmentMetadata.Read(metadata, floors);
            var recipe = JObject.Parse(recipeJson);
            var objects = requested.Select(doc.Objects.FindId).ToArray();
            if (objects.Any(o => o == null || o.IsDeleted || o.IsReference || o.IsInstanceDefinitionGeometry))
            {
                throw new ArgumentException("Material targets must be existing editable document objects.");
            }
            if (objects.Any(o => o.IsLocked || doc.Layers[o.Attributes.LayerIndex].IsLocked))
            {
                throw new ArgumentException("Material targets and their source layers must not be locked.");
            }

            var applied = new List<string>();
            var changed = new List<string>();
            var layerChanged = new List<string>();
            var prepared = new List<PreparedAssignment>(objects.Length);
            string materialId = (string)recipe["material_id"];
            try
            {
                // Validate all detached metadata before changing a material layer or document object.
                foreach (var obj in objects)
                {
                    prepared.Add(Prepare(obj, fields, materialId));
                }

                var layer = AssignmentLayer(doc, recipe, out string layerAction);
                foreach (var item in prepared)
                {
                    var attributes = item.Attributes;
                    bool moved = attributes.LayerIndex != layer.Index;
                    bool materialChanged = attributes.MaterialIndex != -1 ||
                        attributes.MaterialSource != ObjectMaterialSource.MaterialFromLayer;
                    bool displayChanged = attributes.ColorSource != ObjectColorSource.ColorFromMaterial;
                    attributes.LayerIndex = layer.Index;
                    attributes.MaterialIndex = -1;
                    attributes.MaterialSource = ObjectMaterialSource.MaterialFromLayer;
                    attributes.ColorSource = ObjectColorSource.ColorFromMaterial;
                    if (item.Changed || moved || materialChanged || displayChanged)
                    {
                        if (!doc.Objects.ModifyAttributes(item.Id, attributes, true))
                        {
                            throw new InvalidOperationException("Rhino refused material attributes for object " + item.Id);
                        }
                        changed.Add(item.Id.ToString());
                        if (moved)
                        {
                            layerChanged.Add(item.Id.ToString());
                        }
                    }

                    var confirmed = doc.Objects.FindId(item.Id)?.Attributes;
                    if (confirmed == null || !MaterialFloor.Matches(confirmed, item.ExpectedFloor) ||
                        !AttributeUserText.Matches(AttributeUserText.Read(confirmed), item.Text))
                    {
                        throw new InvalidOperationException("Rhino did not retain assignment metadata for object " + item.Id);
                    }
                    if (confirmed.LayerIndex != layer.Index ||
                        confirmed.MaterialSource != ObjectMaterialSource.MaterialFromLayer)
                    {
                        throw new InvalidOperationException("Rhino did not retain ByLayer material for object " + item.Id);
                    }
                    if (confirmed.ColorSource != ObjectColorSource.ColorFromMaterial)
                    {
                        throw new InvalidOperationException("Rhino did not retain ByMaterial display color for object " + item.Id);
                    }
                    applied.Add(item.Id.ToString());
                }

                return new {
                    material_id = materialId, applied_guids = applied, changed_guids = changed,
                    layer_path = layer.FullPath, layer_action = layerAction, layer_changed_guids = layerChanged,
                    metadata_attached = applied.Count > 0, render_material_applied = true
                };
            }
            finally
            {
                foreach (var item in prepared)
                {
                    item.Attributes.Dispose();
                }
            }
        }
    }
}
