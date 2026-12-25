using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoAlmondBridge
{
    /// <summary>
    /// Fixed observations dispatched on Rhino's UI thread through the existing bridge.
    /// Does not execute scripts, open Undo records, change views, or create document data.
    /// </summary>
    public static partial class DocumentObservation
    {
        public const int MaxSelectionLimit = 200;
        private const int DrawingAssetExtractVersion = 4;

        public static string HandleContext(JObject request) => HandleContext(RhinoDoc.ActiveDoc, request);

        internal static string HandleContext(RhinoDoc doc, JObject request)
        {
            int selectionLimit, depth;
            bool recursive, includeImage, selectionEntities, publicContext;
            if (!ReadInteger(request, "selection_limit", 50, 0, MaxSelectionLimit, out selectionLimit) ||
                !ReadInteger(request, "depth", 1, 1, 8, out depth) ||
                !ReadBoolean(request, "recursive", false, out recursive) ||
                !ReadBoolean(request, "selection_entities", false, out selectionEntities) ||
                !ReadBoolean(request, "public_context", false, out publicContext) ||
                !ReadBoolean(request, "include_image", false, out includeImage))
                return Error("invalid_arguments", "Use selection_limit 0..200, depth 1..8 and boolean recursive/include_image.").ToString(Formatting.None);
            string[] sections = null;
            if (request["sections"] != null)
            {
                var requested = request["sections"] as JArray;
                if (requested == null || requested.Any(item => item.Type != JTokenType.String))
                    return Error("invalid_arguments", "sections must be an array of strings.").ToString(Formatting.None);
                sections = requested.Values<string>().ToArray();
            }
            return GetContext(doc, selectionLimit, sections, recursive, depth, includeImage, selectionEntities, publicContext).ToString(Formatting.None);
        }

        /// <summary>
        /// Counts live normal, hidden, locked and reference objects, including lights;
        /// excludes deleted objects, instance-definition members and grips.
        /// Failed fields or sections are null and identified in warnings, never fake zeroes.
        /// </summary>
        public static JObject GetContext(RhinoDoc doc, int selectionLimit = 50, string[] sections = null,
            bool recursive = false, int depth = 1, bool includeImage = false, bool selectionEntities = false, bool publicContext = false)
        {
            var requested = new HashSet<string>(sections ?? new[] { "document" });
            if (requested.Except(new[] { "document", "selection", "viewport", "editor", "display_modes", "named_views", "layouts", "layout_details", "viewports", "worksession_files", "layer_tree", "clipping_planes" }).Any())
                return Error("invalid_arguments", "Unknown context section.");
            if (selectionLimit < 0 || selectionLimit > MaxSelectionLimit || depth < 1 || depth > 8)
                return Error("invalid_arguments", "selection_limit must be 0..200 and depth 1..8.");
            if (doc == null)
                return Error("no_document", "No Rhino document is available.");

            var warnings = new JArray();
            var result = new JObject
            {
                ["status"] = "success",
                ["capabilities"] = new JObject { ["block_analysis"] = 1, ["modeling_materials"] = 2, ["design_components"] = 1, ["component_registry"] = 2, ["component_group_inference"] = 1, ["scene_groups"] = 1,
                    ["component_operations"] = 1, ["component_scene_membership"] = 1, ["drawing_asset_extract"] = DrawingAssetExtractVersion, ["context_sections"] = 2, ["document_save"] = 1, ["editing_context"] = 1, ["capture_options"] = 1,
                    ["object_observation"] = ObjectObservation.TextValueStateVersion, ["object_metadata_edit"] = 1, ["layout_management"] = 1,
                    ["inspection_capture"] = 1, ["inspection_model_view"] = 1,
                    ["inspection_shared_scope"] = 1, ["inspection_editing_context"] = 1,
                    ["capture_output_size"] = 1, ["display_mode_menu"] = 1,
                    ["face_edit_batch"] = 2, ["intersection_queries"] = 2, ["intersection_tools"] = 1,
                    ["intersection_review"] = 3, ["intersection_user_text"] = 1, ["intersection_user_dictionary"] = 1,
                    ["intersection_duplicate_metadata"] = 1,
                    ["view_manipulation"] = 1, ["drawing_style_protection"] = 1,
                    ["drawing_asset_linked"] = 1, [FurnitureAssetManager.FloorCapability] = 1, ["asset_placement_space"] = 1,
                    ["material_layer_assignment"] = ModelingMaterials.LayerAssignmentVersion, ["material_assignment_metadata"] = ModelingMaterials.AssignmentMetadataVersion, ["view_capture"] = 1, ["plan_section"] = 5,
                    ["layout_pdf_export"] = 1, ["plan_section_sources"] = 1, ["named_view_management"] = 1,
                    ["temp_cleanup"] = 1, ["step_temp_cleanup"] = 1 },
                ["warnings"] = warnings
            };
            if (requested.Contains("document")) result["document"] = new JObject
            {
                ["runtime_serial_number"] = Observe("document.runtime_serial_number", () => new JValue(doc.RuntimeSerialNumber), warnings),
                ["path"] = Observe("document.path", () => new JValue(doc.Path), warnings),
                ["name"] = Observe("document.name", () => new JValue(doc.Name), warnings),
                ["units"] = Observe("document.units", () => new JValue(doc.ModelUnitSystem.ToString()), warnings),
                ["absolute_tolerance"] = Observe("document.absolute_tolerance", () => Number(doc.ModelAbsoluteTolerance), warnings),
                ["angle_tolerance_radians"] = Observe("document.angle_tolerance_radians", () => Number(doc.ModelAngleToleranceRadians), warnings),
                ["modified"] = Observe("document.modified", () => new JValue(doc.Modified), warnings),
                ["object_count"] = Observe("document.object_count", () => new JValue(CountObjects(doc)), warnings),
                ["layer_count"] = Observe("document.layer_count", () => new JValue(doc.Layers.ActiveCount), warnings)
            };
            if (requested.Contains("layer_tree"))
                result["layer_tree"] = Observe("layer_tree", () => new JArray(
                    doc.Layers.Where(layer => layer != null && !layer.IsDeleted).Select(layer => new JObject
                    {
                        ["id"] = layer.Id.ToString(),
                        ["parent_id"] = layer.ParentLayerId == Guid.Empty ? JValue.CreateNull() : new JValue(layer.ParentLayerId.ToString()),
                        ["name"] = layer.Name
                    })), warnings);
            if (requested.Contains("worksession_files"))
                result["worksession_files"] = WorksessionObservation.Read(doc, warnings);
            if (requested.Contains("selection"))
                result["selection"] = Observe("selection", () => ObservationEntities.Selection(doc, selectionLimit, recursive, depth, selectionEntities), warnings);
            if (requested.Contains("editor") || (!publicContext && requested.Overlaps(new[] { "document", "selection", "viewport" })))
            {
                var editor = EditingContext.Observe(doc);
                if (!requested.Contains("editor"))
                {
                    editor.Remove("evidence");
                    editor.Remove("warnings");
                }
                result["editor"] = editor;
            }
            if (requested.Contains("display_modes"))
                result["display_modes"] = Observe("display_modes", () => DisplayModeMenu.List(warnings), warnings);
            foreach (var section in new[] { "named_views", "layouts", "layout_details", "viewports" })
                if (requested.Contains(section)) result[section] = Observe(section, () => ListContextViews(doc, section), warnings);
            if (requested.Contains("clipping_planes"))
                result["clipping_planes"] = Observe("clipping_planes", () => ListLocalClippingPlanes(doc), warnings);
            if (requested.Contains("viewport")) result["viewport"] = Observe("viewport", () =>
            {
                var view = doc.Views.ActiveView;
                if (view == null)
                {
                    warnings.Add("viewport: This document has no active view.");
                    return JValue.CreateNull();
                }
                return ReadViewport(view.ActiveViewport);
            }, warnings);

            if (includeImage)
            {
                var capture = GetViewportImage(doc);
                if ((string)capture["status"] == "success")
                {
                    result["image"] = capture["image"];
                    foreach (var warning in (JArray)capture["warnings"]) warnings.Add(warning.DeepClone());
                }
                else result["image_error"] = capture;
            }

            return result;
        }

        private static JArray ListContextViews(RhinoDoc doc, string section)
        {
            var entries = new JArray();
            if (section == "named_views")
            {
                foreach (var view in doc.NamedViews)
                    entries.Add(new JObject { ["name"] = view.Name, ["id"] = view.NamedViewId.ToString() });
            }
            else if (section == "layouts" || section == "layout_details")
            {
                CollectLayoutMetadata(doc, out var clippingPlanes, out var annotationCounts);
                double pageMm = RhinoMath.UnitScale(doc.PageUnitSystem, UnitSystem.Millimeters);
                if (!Double.IsFinite(pageMm) || pageMm <= 0) pageMm = Double.NaN;
                foreach (var view in doc.Views.GetViewList(ViewTypeFilter.Page))
                {
                    var entry = new JObject { ["name"] = view.MainViewport.Name, ["id"] = view.MainViewport.Id.ToString() };
                    if (view is RhinoPageView page)
                    {
                        bool includeClippingIds = section == "layout_details";
                        var details = new JArray();
                        foreach (var detail in page.GetDetailViews() ?? Array.Empty<DetailViewObject>())
                        {
                            details.Add(DescribeDetail(detail, pageMm, clippingPlanes, includeClippingIds));
                        }
                        entry["details"] = details;
                        annotationCounts.TryGetValue(page.MainViewport.Id, out var counts);
                        entry["page_annotation_counts"] = new JObject
                        {
                            ["text_count"] = counts.Text,
                            ["dimension_count"] = counts.Dimension,
                            ["curve_count"] = counts.Curve
                        };
                    }
                    entries.Add(entry);
                }
            }
            else
            {
                foreach (var view in doc.Views.GetViewList(ViewTypeFilter.Model))
                    entries.Add(new JObject { ["name"] = view.MainViewport.Name, ["id"] = view.MainViewport.Id.ToString() });
            }
            return entries;
        }

        private static JArray ListLocalClippingPlanes(RhinoDoc doc)
        {
            var entries = new JArray();
            var settings = new ObjectEnumeratorSettings
            {
                NormalObjects = true,
                HiddenObjects = true,
                LockedObjects = true,
                ReferenceObjects = false,
                DeletedObjects = false,
                IdefObjects = false
            };
            foreach (var obj in doc.Objects.GetObjectList(settings))
            {
                if (!(obj is ClippingPlaneObject clip) || clip.IsDeleted) continue;
                var layer = doc.Layers.FindIndex(clip.Attributes.LayerIndex);
                string layerPath = (layer != null && !layer.IsDeleted) ? layer.FullPath : string.Empty;
                var vpIds = new JArray();
                var rawVpIds = clip.ClippingPlaneGeometry?.ViewportIds();
                if (rawVpIds != null)
                {
                    foreach (var vpId in rawVpIds)
                        vpIds.Add(vpId.ToString("D"));
                }
                entries.Add(new JObject
                {
                    ["id"] = clip.Id.ToString("D"),
                    ["name"] = clip.Name ?? string.Empty,
                    ["layer_path"] = layerPath,
                    ["clipped_viewport_ids"] = vpIds
                });
            }
            return entries;
        }

        private static void CollectLayoutMetadata(
            RhinoDoc doc,
            out List<ClippingPlaneObject> clippingPlanes,
            out Dictionary<Guid, (int Text, int Dimension, int Curve)> annotationCounts)
        {
            clippingPlanes = new List<ClippingPlaneObject>();
            annotationCounts = new Dictionary<Guid, (int Text, int Dimension, int Curve)>();
            var settings = new ObjectEnumeratorSettings
            {
                NormalObjects = true,
                HiddenObjects = true,
                LockedObjects = true,
                ReferenceObjects = true,
                DeletedObjects = false,
                IdefObjects = false
            };
            foreach (var obj in doc.Objects.GetObjectList(settings))
            {
                if (obj == null || obj.IsDeleted) continue;
                if (obj is ClippingPlaneObject clip)
                    clippingPlanes.Add(clip);
                if (obj.Attributes.Space != ActiveSpace.PageSpace) continue;
                var vpId = obj.Attributes.ViewportId;
                annotationCounts.TryGetValue(vpId, out var counts);
                if (obj is TextObject)
                    counts.Text++;
                else if (obj is DimensionObject)
                    counts.Dimension++;
                else if (obj is CurveObject)
                    counts.Curve++;
                annotationCounts[vpId] = counts;
            }
        }

        internal static bool ClipsViewport(ClippingPlaneObject clip, RhinoViewport vp)
        {
            if (clip == null || clip.IsDeleted || vp == null)
                return false;
            var vpIds = clip.ClippingPlaneGeometry?.ViewportIds();
            return vpIds != null && vpIds.Contains(vp.Id);
        }

        internal static JObject DescribeDetail(
            DetailViewObject detail,
            double pageMm,
            IReadOnlyList<ClippingPlaneObject> clippingPlanes,
            bool includeClippingIds = true)
        {
            var vp = detail.Viewport;
            var dg = detail.DetailGeometry;
            JToken scaleToken = JValue.CreateNull();
            if (dg != null && dg.IsParallelProjection && Double.IsFinite(dg.PageToModelRatio) && dg.PageToModelRatio > 0)
            {
                scaleToken = Number(1.0 / dg.PageToModelRatio);
            }
            string projection = vp == null ? "unknown"
                : vp.IsTwoPointPerspectiveProjection ? "two-point-perspective"
                : vp.IsPerspectiveProjection ? "perspective"
                : vp.IsParallelProjection ? "parallel"
                : "unknown";
            string displayMode = vp?.DisplayMode?.EnglishName;
            bool locked = dg?.IsProjectionLocked ?? false;
            var clipIds = new JArray();
            if (vp != null && clippingPlanes != null)
            {
                foreach (var clip in clippingPlanes)
                {
                    if (ClipsViewport(clip, vp))
                        clipIds.Add(clip.Id.ToString());
                }
            }
            JToken boundsToken = JValue.CreateNull();
            if (dg != null && Double.IsFinite(pageMm))
            {
                var box = dg.GetBoundingBox(true);
                if (box.IsValid)
                {
                    boundsToken = new JArray(
                        Number(box.Min.X * pageMm),
                        Number(box.Min.Y * pageMm),
                        Number(box.Max.X * pageMm),
                        Number(box.Max.Y * pageMm));
                }
            }
            JToken targetToken = vp != null && vp.CameraTarget.IsValid ? Coordinates(vp.CameraTarget) : JValue.CreateNull();
            JToken dirToken = vp != null && vp.CameraDirection.IsValid ? Coordinates((Point3d)vp.CameraDirection) : JValue.CreateNull();
            var obj = new JObject
            {
                ["detail_id"] = detail.Id.ToString(),
                ["scale"] = scaleToken,
                ["projection"] = projection,
                ["display_mode"] = displayMode == null ? JValue.CreateNull() : new JValue(displayMode),
                ["locked"] = locked,
                ["bounds_mm"] = boundsToken,
                ["camera_target"] = targetToken,
                ["camera_direction"] = dirToken
            };
            if (includeClippingIds)
                obj["clipping_plane_ids"] = clipIds;
            else
                obj["clipping_plane_count"] = clipIds.Count;
            return obj;
        }

        private static bool ReadBoolean(JObject request, string name, bool fallback, out bool value)
        {
            value = fallback;
            if (request[name] == null) return true;
            if (request[name].Type != JTokenType.Boolean) return false;
            value = (bool)request[name];
            return true;
        }

        private static JObject ReadIdentity(RhinoDoc doc)
        {
            return new JObject
            {
                ["runtime_serial_number"] = doc.RuntimeSerialNumber,
                ["path"] = doc.Path,
                ["name"] = doc.Name
            };
        }

        private static long CountObjects(RhinoDoc doc)
        {
            var settings = new ObjectEnumeratorSettings
            {
                ActiveObjects = true, ReferenceObjects = true, NormalObjects = true,
                HiddenObjects = true, LockedObjects = true, DeletedObjects = false,
                IncludeLights = true, IncludeGrips = false, IdefObjects = false
            };
            long count = 0;
            foreach (var obj in doc.Objects.GetObjectList(settings))
                count = checked(count + 1);
            return count;
        }

        private static JObject ReadViewport(RhinoViewport viewport, bool allowMissingDisplayMode = false)
        {
            if (viewport == null)
                throw new InvalidOperationException("The active viewport is unavailable.");
            var size = viewport.Size;
            var mode = viewport.DisplayMode;
            if (mode == null && !allowMissingDisplayMode)
                throw new InvalidOperationException("The viewport display mode is unavailable.");
            return new JObject
            {
                ["id"] = viewport.Id.ToString(),
                ["name"] = viewport.Name,
                ["width"] = size.Width,
                ["height"] = size.Height,
                ["display_mode"] = mode == null ? JValue.CreateNull() : new JValue(mode.EnglishName),
                ["projection"] = viewport.IsTwoPointPerspectiveProjection ? "two-point-perspective" :
                    viewport.IsPerspectiveProjection ? "perspective" : viewport.IsParallelProjection ? "parallel" : "unknown",
                ["camera_location"] = Coordinates(viewport.CameraLocation),
                ["target"] = Coordinates(viewport.CameraTarget),
                ["up"] = Coordinates((Point3d)viewport.CameraUp),
                ["lens_length"] = Number(viewport.Camera35mmLensLength)
            };
        }

        private static JArray Coordinates(Point3d value)
        {
            return new JArray(Number(value.X), Number(value.Y), Number(value.Z));
        }

        private static JValue Number(double value)
        {
            if (!RhinoMath.IsValidDouble(value))
                throw new InvalidOperationException("Rhino returned an unset or non-finite numeric value.");
            return new JValue(value);
        }

        private static JToken Observe(string name, Func<JToken> read, JArray warnings)
        {
            try { return read() ?? JValue.CreateNull(); }
            catch (Exception ex)
            {
                warnings.Add(name + ": " + ex.Message);
                return JValue.CreateNull();
            }
        }

        private static bool ReadInteger(JObject request, string name, int fallback, int minimum, int maximum, out int value)
        {
            value = fallback;
            var token = request == null ? null : request[name];
            if (token == null)
                return true;
            if (token.Type != JTokenType.Integer)
                return false;
            try { value = token.Value<int>(); }
            catch (Exception) { return false; }
            return value >= minimum && value <= maximum;
        }

        private static JObject Error(string code, string message)
        {
            return new JObject
            {
                ["status"] = "error",
                ["error_code"] = code,
                ["message"] = message,
                ["warnings"] = new JArray()
            };
        }
    }
}
