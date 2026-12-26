using System;
using System.Collections.Generic;
using System.Drawing;
using System.IO;
using System.Linq;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;

namespace RhinoBeyondBridge
{
    /// <summary>Normalize and measure a staged 3DM without changing the active document.</summary>
    public static class DrawingAssetGeometry
    {
        private const int MaxTriangles = 250000;
        private const long MaxSourceBytes = 100000000;
        private const string AssetLayer = "ASSETS";
        private const string Asset3dLayer = "3D";
        private const int DefaultMaterialIndex = -1;

        public static JObject Handle(JObject request)
        {
            string output = null;
            bool created = false;
            try
            {
                string source = AbsoluteFile(request, "source_path", ".3dm");
                string normalized = AbsoluteFile(request, "normalized_path", ".3dm");
                output = AbsoluteFile(request, "output_path", ".json");
                string directory = Path.GetDirectoryName(source);
                if (!File.Exists(source) || new FileInfo(source).Length > MaxSourceBytes)
                    throw new ArgumentException("Use an existing 3DM of at most 100 MB.");
                if (File.Exists(normalized) || File.Exists(output) ||
                    !String.Equals(Path.GetDirectoryName(normalized), directory, StringComparison.OrdinalIgnoreCase) ||
                    !String.Equals(Path.GetDirectoryName(output), directory, StringComparison.OrdinalIgnoreCase))
                {
                    throw new ArgumentException("Normalized and triangle paths must be new files beside the staged source.");
                }

                string inputHash = AssetFileHash.Compute(source);
                var materialBindings = Normalize(source, normalized, out var visibility);
                string sourceHash = AssetFileHash.Compute(normalized);
                var triangles = new List<Point3d[]>();
                BoundingBox bounds = BoundingBox.Empty;
                string sourceUnits;
                using (var model = File3dm.Read(normalized))
                {
                    if (model == null)
                    {
                        throw new ArgumentException("Rhino could not reopen the normalized 3DM.");
                    }
                    VerifyNormalization(model, materialBindings);
                    visibility.Verify(model);
                    RequireSelfContainedDefinitions(model);
                    var units = model.Settings.ModelUnitSystem;
                    if (units == UnitSystem.None || units == UnitSystem.CustomUnits)
                        throw new ArgumentException("The source 3DM needs standard model units for measured registration.");
                    double scaleToMm = RhinoMath.UnitScale(units, UnitSystem.Millimeters);
                    if (!Double.IsFinite(scaleToMm) || scaleToMm <= 0)
                        throw new ArgumentException("The source unit scale is invalid.");
                    sourceUnits = units.ToString();
                    var measuredWorld = Transform.Scale(Point3d.Origin, scaleToMm);
                    var objects = model.Objects.ToDictionary(obj => obj.Id);
                    var definitions = model.AllInstanceDefinitions.ToDictionary(definition => definition.Id);
                    int occurrences = 0;

                    void AddTriangle(Point3d a, Point3d b, Point3d c)
                    {
                        if (triangles.Count >= MaxTriangles)
                            throw new ArgumentException("Asset exceeds the 250,000 derived triangle limit; simplify the source first.");
                        foreach (var point in new[] { a, b, c })
                        {
                            if (!point.IsValid || Math.Abs(point.X) > 1e9 || Math.Abs(point.Y) > 1e9 || Math.Abs(point.Z) > 1e9)
                                throw new ArgumentException("Asset coordinates must be finite millimetres within +/-1e9.");
                            bounds.Union(point);
                        }
                        triangles.Add(new[] { a, b, c });
                    }

                    void Append(Mesh mesh, Transform world)
                    {
                        if (mesh == null || !mesh.IsValid || mesh.Faces.Count == 0)
                            throw new ArgumentException("A source object could not produce valid mesh geometry.");
                        Point3d Vertex(int index)
                        {
                            Point3d point = mesh.Vertices.Point3dAt(index);
                            point.Transform(world);
                            return point;
                        }
                        foreach (var face in mesh.Faces)
                        {
                            AddTriangle(Vertex(face.A), Vertex(face.B), Vertex(face.C));
                            if (face.IsQuad) AddTriangle(Vertex(face.A), Vertex(face.C), Vertex(face.D));
                        }
                    }

                    void BrepMeshes(Brep brep, Transform world)
                    {
                        var meshes = Mesh.CreateFromBrep(brep, MeshingParameters.Default);
                        if (meshes == null || meshes.Length == 0)
                            throw new ArgumentException("A source Brep could not be meshed.");
                        try { foreach (var mesh in meshes) Append(mesh, world); }
                        finally { foreach (var mesh in meshes) mesh?.Dispose(); }
                    }

                    void Visit(File3dmObject item, Transform world, HashSet<Guid> ancestors)
                    {
                        if (++occurrences > 10000 || ancestors.Count > 64)
                            throw new ArgumentException("Asset has too many objects or nested block levels.");
                        if (item.Attributes.Space != ActiveSpace.ModelSpace)
                            throw new ArgumentException("Prepare a model-space-only asset; Layout geometry is not a 3D drawing asset.");
                        var geometry = item.Geometry;
                        if (geometry == null || !geometry.IsValid)
                            throw new ArgumentException("Source asset contains invalid geometry: " + item.Id);
                        if (geometry is InstanceReferenceGeometry instance)
                        {
                            if (!ancestors.Add(instance.ParentIdefId) || !definitions.TryGetValue(instance.ParentIdefId, out var definition))
                                throw new ArgumentException("Asset has a missing or cyclic block definition.");
                            Transform transform = world * instance.Xform;
                            if (!transform.IsValid || !transform.IsAffine)
                                throw new ArgumentException("Asset block has an invalid transform.");
                            foreach (Guid id in definition.GetObjectIds())
                            {
                                if (!objects.TryGetValue(id, out File3dmObject child))
                                    throw new ArgumentException("Block definition geometry is missing: " + id);
                                Visit(child, transform, ancestors);
                            }
                            ancestors.Remove(instance.ParentIdefId);
                        }
                        else if (geometry is Mesh mesh) Append(mesh, world);
                        else if (geometry is Brep brep) BrepMeshes(brep, world);
                        else if (geometry is Extrusion extrusion)
                        {
                            using (var converted = extrusion.ToBrep()) BrepMeshes(converted, world);
                        }
                        else if (geometry is SubD subd)
                        {
                            using (var limitMesh = Mesh.CreateFromSubD(subd, 3)) Append(limitMesh, world);
                        }
                        else if (geometry is Surface surface)
                        {
                            using (var converted = surface.ToBrep()) BrepMeshes(converted, world);
                        }
                        else throw new ArgumentException("Unsupported 3DM geometry " + geometry.ObjectType + ": " + item.Id +
                            "; prepare a mesh, surface, solid or block asset before registration.");
                    }

                    foreach (var item in model.Objects.Where(item => !item.Attributes.IsInstanceDefinitionObject))
                        Visit(item, measuredWorld, new HashSet<Guid>());
                }
                if (triangles.Count == 0 || !bounds.IsValid)
                    throw new ArgumentException("The asset contains no model-space triangle geometry.");
                if (AssetFileHash.Compute(source) != inputHash || AssetFileHash.Compute(normalized) != sourceHash)
                    throw new IOException("The source 3DM changed during extraction; registration was not published.");
                var metadata = new JObject {
                    ["schema"] = "rhinobeyond-triangles/v1", ["units"] = "mm", ["up_axis"] = "z", ["origin"] = "preserved",
                    ["source_units"] = sourceUnits,
                    ["input_sha256"] = inputHash, ["source_sha256"] = sourceHash, ["triangle_count"] = triangles.Count,
                    ["bounds_mm"] = new JArray(bounds.Min.X, bounds.Min.Y, bounds.Min.Z, bounds.Max.X, bounds.Max.Y, bounds.Max.Z)
                };
                using (var stream = new FileStream(output, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    created = true;
                    using (var writer = new JsonTextWriter(new StreamWriter(stream, new UTF8Encoding(false))))
                    {
                        writer.WriteStartObject();
                        foreach (var property in metadata.Properties()) property.WriteTo(writer);
                        writer.WritePropertyName("triangles_mm");
                        writer.WriteStartArray();
                        foreach (var triangle in triangles)
                        {
                            writer.WriteStartArray();
                            foreach (var point in triangle)
                            {
                                writer.WriteStartArray();
                                writer.WriteValue(point.X); writer.WriteValue(point.Y); writer.WriteValue(point.Z);
                                writer.WriteEndArray();
                            }
                            writer.WriteEndArray();
                        }
                        writer.WriteEndArray(); writer.WriteEndObject();
                    }
                }
                metadata["status"] = "success";
                metadata["complete"] = true;
                metadata["source_path"] = source;
                metadata["normalized_path"] = normalized;
                metadata["output_path"] = output;
                metadata["triangles_sha256"] = AssetFileHash.Compute(output);
                return metadata;
            }
            catch (Exception error)
            {
                if (created && output != null && File.Exists(output)) File.Delete(output);
                return new JObject { ["status"] = "error", ["error_code"] = error is AssetDependencyException ? "asset_dependencies_unverified" : "drawing_asset_extract_error",
                    ["message"] = error.Message, ["mutation_applied"] = false,
                    ["needs_dependency_support"] = error is AssetDependencyException };
            }
        }

        private static Dictionary<Guid, MaterialBinding> Normalize(string source, string output, out AssetLayerVisibility visibility)
        {
            using var model = File3dm.Read(source);
            if (model == null)
            {
                throw new ArgumentException("Rhino could not read the staged 3DM.");
            }

            RequireSelfContainedDefinitions(model);
            var parent = EnsureLayer(model, AssetLayer, Guid.Empty);
            var target = EnsureLayer(model, Asset3dLayer, parent.Id);
            var bindings = new Dictionary<Guid, MaterialBinding>();
            var renderIds = model.RenderMaterials.Select(material => material.Id).ToHashSet();
            bool changed = false;
            foreach (var item in model.Objects)
            {
                var attributes = item.Attributes;
                if (attributes.Space != ActiveSpace.ModelSpace)
                {
                    throw new ArgumentException("Prepare a model-space-only asset; Layout geometry is not a 3D drawing asset.");
                }

                // By Parent members must inherit from each occurrence of the shared block.
                if (attributes.MaterialSource == ObjectMaterialSource.MaterialFromLayer)
                {
                    var layer = model.AllLayers.FindIndex(attributes.LayerIndex);
                    if (layer == null)
                    {
                        throw new ArgumentException("Missing source layer for object " + item.Id);
                    }

                    if (layer.RenderMaterialIndex >= 0 || target.RenderMaterialIndex >= 0)
                    {
                        // The default index also shields unassigned objects from a material on the destination layer.
                        attributes.MaterialIndex = layer.RenderMaterialIndex;
                        attributes.MaterialSource = ObjectMaterialSource.MaterialFromObject;
                        changed = true;
                    }
                }

                bindings.Add(item.Id, GetBinding(model, attributes, renderIds));
            }

            visibility = new AssetLayerVisibility(model);
            changed |= visibility.MoveTo(model, parent, target);
            if (!changed)
            {
                File.Copy(source, output);
            }
            else if (!model.Write(output, new File3dmWriteOptions { SaveUserData = true }))
            {
                throw new IOException("Rhino could not save the normalized 3DM.");
            }
            if (new FileInfo(output).Length > MaxSourceBytes)
            {
                throw new IOException("The normalized 3DM exceeds 100 MB.");
            }
            return bindings;
        }

        private static Layer EnsureLayer(File3dm model, string name, Guid parentId)
        {
            var layer = model.AllLayers.FindName(name, parentId);
            if (layer != null)
            {
                return layer;
            }

            int index = model.AllLayers.AddLayer(name, Color.Black, parentId);
            layer = model.AllLayers.FindIndex(index);
            if (layer == null || !String.Equals(layer.Name, name, StringComparison.OrdinalIgnoreCase) || layer.ParentLayerId != parentId)
            {
                throw new IOException("Rhino could not create the asset layer " + name);
            }
            return layer;
        }

        private sealed record MaterialBinding(ObjectMaterialSource Source, Guid MaterialId, Guid RenderId);

        private static MaterialBinding GetBinding(File3dm model, ObjectAttributes attributes, HashSet<Guid> renderIds)
        {
            var source = attributes.MaterialSource;
            if (source != ObjectMaterialSource.MaterialFromObject || attributes.MaterialIndex == DefaultMaterialIndex)
            {
                return new MaterialBinding(source, Guid.Empty, Guid.Empty);
            }

            // The file material index points to the same render content, including its texture tree.
            var material = model.AllMaterials.FindIndex(attributes.MaterialIndex);
            if (material == null)
            {
                throw new ArgumentException("Missing material for object " + attributes.ObjectId);
            }
            var renderId = material.RenderMaterialInstanceId;
            return new MaterialBinding(source, material.Id, renderIds.Contains(renderId) ? renderId : Guid.Empty);
        }

        private static void VerifyNormalization(File3dm model, Dictionary<Guid, MaterialBinding> bindings)
        {
            var parent = model.AllLayers.FindName(AssetLayer, Guid.Empty);
            var target = parent == null ? null : model.AllLayers.FindName(Asset3dLayer, parent.Id);
            if (target == null || model.Objects.Count != bindings.Count)
            {
                throw new IOException("The normalized 3DM lost the asset layer or object count.");
            }

            var renderIds = model.RenderMaterials.Select(material => material.Id).ToHashSet();
            foreach (var item in model.Objects)
            {
                var attributes = item.Attributes;
                if (attributes.LayerIndex != target.Index ||
                    !bindings.TryGetValue(item.Id, out var expected) || GetBinding(model, attributes, renderIds) != expected)
                {
                    throw new IOException("The normalized 3DM lost the layer or material for object " + item.Id);
                }
            }
        }

        internal sealed class AssetDependencyException : Exception
        {
            internal AssetDependencyException(string message) : base(message) { }
        }

        internal static void RequireSelfContainedDefinitions(File3dm model)
        {
            var objects = model.Objects.ToDictionary(item => item.Id);
            var definitions = model.AllInstanceDefinitions.ToDictionary(item => item.Id);
            var seen = new HashSet<Guid>();
            void Visit(GeometryBase geometry, int depth)
            {
                if (!(geometry is InstanceReferenceGeometry instance)) return;
                if (depth > 64 || !definitions.TryGetValue(instance.ParentIdefId, out var definition))
                    throw new ArgumentException("Asset has an unresolved or excessively nested block definition.");
                if (!seen.Add(definition.Id)) return;
                // File3dm in Rhino 8 exposes SourceArchive but not the definition's
                // update type. A source-bearing definition cannot be certified as
                // self-contained without reading its dependency contract.
                if (!String.IsNullOrWhiteSpace(definition.SourceArchive))
                    throw new AssetDependencyException("Nested block '" + definition.Name +
                        "' records an external source archive. Its dependencies are not verified; ordinary embedded blocks are supported. " +
                        "Preserve the source and resolve its linked dependencies before registration or placement.");
                foreach (var id in definition.GetObjectIds())
                {
                    if (!objects.TryGetValue(id, out var child))
                        throw new ArgumentException("Nested asset block geometry is missing: " + id);
                    Visit(child.Geometry, depth + 1);
                }
            }
            foreach (var item in model.Objects.Where(item => !item.Attributes.IsInstanceDefinitionObject && item.Attributes.Space == ActiveSpace.ModelSpace))
                Visit(item.Geometry, 0);
        }

        private static string AbsoluteFile(JObject request, string field, string extension)
        {
            if (request?[field]?.Type != JTokenType.String || !Path.IsPathRooted((string)request[field]))
                throw new ArgumentException(field + " must be an absolute path.");
            string path = Path.GetFullPath((string)request[field]);
            if (!String.Equals(Path.GetExtension(path), extension, StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException(field + " must end in " + extension);
            return path;
        }
    }
}
