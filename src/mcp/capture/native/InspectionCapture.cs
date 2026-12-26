using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using System.Text;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoBeyondBridge
{
    // Fixed UI-thread observation. Detached viewports only; no document visibility or selection edits.
    public static class InspectionCapture
    {
        const int MaxPixels = 16 * 1024 * 1024;
        const int HeaderHeight = 28;
        static readonly HashSet<string> Directions = new HashSet<string> {
            "current", "top", "bottom", "front", "back", "left", "right",
            "iso_ne", "iso_nw", "iso_se", "iso_sw", "below_ne", "below_nw", "below_se", "below_sw"
        };

        public static JObject Handle(RhinoDoc doc, JObject request)
        {
            try
            {
                if (request == null) throw new ArgumentException("A capture request is required.");
                ObjectObservation.ValidateDocument(doc, request);
                if ((string)request["type"] != "capture_rhino_inspection" ||
                    request.Properties().Any(p => !new[] { "type", "expected_model_path", "views", "width", "height", "columns", "model_view_id", "object_ids" }.Contains(p.Name)))
                    throw new ArgumentException("Unsupported inspection capture fields.");
                var views = request["views"] as JArray;
                if (views == null || views.Count < 1 || views.Count > 16)
                    throw new ArgumentException("views must contain 1..16 explicitly chosen tiles.");
                int width = Integer(request, "width", 640, 128, 2048);
                int height = Integer(request, "height", 480, 128, 2048);
                int columns = Integer(request, "columns", (int)Math.Ceiling(Math.Sqrt(views.Count)), 1, views.Count);
                int rows = (views.Count + columns - 1) / columns;
                if ((long)width * columns * height * rows > MaxPixels)
                    throw new ArgumentException("The contact sheet exceeds 16 megapixels; reduce tile dimensions.");
                bool sharedScope = request["object_ids"] != null;
                // Reuse the ordinary object query's 4096-object bound, sending the set once.
                // An explicitly empty shared set is never the legacy visible-document fallback.
                var sharedIds = sharedScope ? ObjectObservation.ReadIds(request["object_ids"], 4096, true) : Array.Empty<Guid>();
                var idsByTile = new Guid[views.Count][];
                for (int index = 0; index < views.Count; index++)
                {
                    var tile = views[index] as JObject;
                    if (tile == null || tile.Properties().Any(p => !new[] { "object_ids", "direction", "display_mode", "label", "frame_objects" }.Contains(p.Name)))
                        throw new ArgumentException("Each tile accepts object_ids, direction, display_mode, label and frame_objects.");
                    var tileIds = ObjectObservation.ReadIds(tile["object_ids"], 512, false);
                    idsByTile[index] = tileIds;
                    if (sharedScope && tileIds.Length != 0)
                        throw new ArgumentException("Use either shared object_ids or per-tile object_ids, not both.");
                    string direction = Text(tile, "direction", "current", 32);
                    if (!Directions.Contains(direction))
                        throw new ArgumentException("Unknown capture direction.");
                    var frameObjects = tile["frame_objects"];
                    if (frameObjects != null && (frameObjects.Type != JTokenType.Boolean ||
                        ((bool)frameObjects && (direction != "current" || (!sharedScope && tileIds.Length == 0)))))
                        throw new ArgumentException("frame_objects must be a boolean; true requires current direction and object_ids.");
                    Text(tile, "display_mode", "", 512);
                    Text(tile, "label", "", 120);
                }
                if (doc.IsHeadless || doc.Views.ActiveView == null)
                    return Error("no_viewport", "A live model viewport is required.");
                if (RhinoDoc.ActiveDoc == null || RhinoDoc.ActiveDoc.RuntimeSerialNumber != doc.RuntimeSerialNumber)
                    return Error("document_mismatch", "The requested document is not active.");
                var activeView = doc.Views.ActiveView;
                var source = activeView;
                string modelView = Text(request, "model_view_id", "", 36);
                if (modelView.Length != 0)
                {
                    if (!Guid.TryParse(modelView, out var modelViewId) || modelViewId == Guid.Empty)
                        throw new ArgumentException("model_view_id must be a nonempty model viewport GUID.");
                    source = doc.Views.GetViewList(ViewTypeFilter.Model)
                        .FirstOrDefault(view => !(view is RhinoPageView) && view.MainViewport.Id == modelViewId);
                    if (source == null)
                        return Error("model_view_not_found", "model_view_id is not an existing model viewport in this document.");
                }
                if (source is RhinoPageView)
                    return Error("layout_not_supported", "Specify model_view_id to inspect the model without leaving the active Layout; use the Layout capture tool for paper.");
                var editor = EditingContext.ObserveObjects(doc).State;
                if (!EditingContext.CanObserve(editor))
                    return Error("editing_context_unverified", "Detached inspection requires a verified model or supported group/block editor context.");
                var modelObjects = ObjectObservation.ModelObjects(doc);
                var baseline = modelObjects.Where(o => o.Visible).ToArray();
                var baselineIds = new HashSet<Guid>(baseline.Select(o => o.Id));
                string beforeContent = ObjectObservation.SnapshotToken(doc, new JObject(), modelObjects, editor);
                var beforeView = ViewState(source.ActiveViewport);
                var beforeActiveMain = ViewState(activeView.MainViewport);
                var beforeActiveViewport = ViewState(activeView.ActiveViewport);
                var beforeSpace = doc.ActiveSpace;
                var beforeSelection = Selected(doc);
                bool beforeModified = doc.Modified;
                var tiles = new JArray();
                int captured = 0;
                using (var sheet = new Bitmap(width * columns, height * rows, PixelFormat.Format24bppRgb))
                using (var graphics = Graphics.FromImage(sheet))
                {
                    graphics.Clear(Color.White);
                    for (int index = 0; index < views.Count; index++)
                    {
                        if (!JToken.DeepEquals(editor, EditingContext.ObserveObjects(doc).State))
                            return Error("editing_context_changed", "The editor changed during inspection; no combined image was returned.", tiles);
                        var tileRequest = (JObject)views[index];
                        var rectangle = new Rectangle(index % columns * width, index / columns * height, width, height);
                        var tile = new JObject { ["index"] = index, ["direction"] = (string)tileRequest["direction"] ?? "current",
                            ["label"] = (string)tileRequest["label"] ?? "", ["rectangle"] = new JArray(rectangle.X, rectangle.Y, width, height) };
                        tiles.Add(tile);
                        try
                        {
                            var requested = sharedScope ? sharedIds : idsByTile[index];
                            bool explicitFilter = requested.Length != 0;
                            var scopeKind = explicitFilter ? ScopeKind.Explicit : ScopeKind.Visible;
                            var filter = new HashSet<Guid>(requested);
                            var objects = explicitFilter ? baseline.Where(o => filter.Contains(o.Id)).ToArray() : baseline;
                            var actualIds = new HashSet<Guid>(objects.Select(o => o.Id));
                            var excluded = requested.Where(id => !actualIds.Contains(id)).ToArray();
                            tile["scope"] = new JObject {
                                ["kind"] = explicitFilter ? "explicit_ids_within_document_visible" : "document_visible_baseline",
                                ["filter_ids"] = new JArray(requested.Select(id => id.ToString())),
                                ["eligible_count"] = objects.Length,
                                ["eligible_object_ids"] = new JArray(objects.Take(512).Select(o => o.Id.ToString())),
                                ["eligible_ids_truncated"] = objects.Length > 512,
                                ["excluded_requested_ids"] = new JArray(excluded.Select(id => id.ToString())),
                                ["group_expansion"] = false,
                                ["block_definition_filtering"] = explicitFilter ? "top_level_occurrence" : "document_visible_baseline",
                                ["visibility_evidence"] = "document visibility eligibility, not frustum, occlusion or pixel visibility",
                                ["complete"] = excluded.Length == 0
                            };
                            if (sharedScope)
                            {
                                // Every complete tile refers to the one full set in the response.
                                // Do not repeat thousands of GUIDs for every camera.
                                var scope = (JObject)tile["scope"];
                                scope.Remove("filter_ids");
                                scope.Remove("eligible_object_ids");
                                scope.Remove("eligible_ids_truncated");
                                scope["shared_scope_ref"] = "shared_scope.object_ids";
                            }
                            if (excluded.Length != 0)
                                throw new CaptureException("scope_unavailable", "Some requested IDs are hidden, missing, or not top-level model objects; the tile was not rendered.");
                            if (objects.Length == 0)
                                throw new CaptureException("empty_scope", "The chosen scope has no document-visible model objects.");
                            string modeName = (string)tileRequest["display_mode"] ?? "";
                            var mode = modeName.Length == 0 ? source.ActiveViewport.DisplayMode : DisplayModeMenu.Resolve(modeName);
                            if (mode == null)
                                throw new CaptureException("display_mode_not_found", "The display mode is missing from the View Display Mode Menu or ambiguous. Use a GUID from display_modes.");
                            if (mode.DisplayAttributes.RealtimeDisplayId != Guid.Empty)
                                throw new CaptureException("unsupported_display_mode", "Realtime display modes are unsupported by detached inspection capture.");
                            var bounds = ScopeBounds(objects, scopeKind);
                            using (var bitmap = Capture(doc, source.ActiveViewport, objects, bounds, (string)tile["direction"],
                                mode, new Size(width, height - HeaderHeight), scopeKind,
                                (bool?)tileRequest["frame_objects"] ?? false, tile))
                                graphics.DrawImageUnscaled(bitmap, rectangle.X, rectangle.Y + HeaderHeight);
                            tile["status"] = "success";
                            captured++;
                        }
                        catch (CaptureException ex) { TileError(tile, ex.Code, ex.Message); }
                        catch (Exception ex) { TileError(tile, "capture_failed", ex.Message); }
                        DrawCaption(graphics, rectangle, tile);
                    }
                    ObjectObservation.ValidateDocument(doc, request);
                    bool stateChanged = RhinoDoc.ActiveDoc == null || RhinoDoc.ActiveDoc.RuntimeSerialNumber != doc.RuntimeSerialNumber ||
                        doc.Views.ActiveView?.RuntimeSerialNumber != activeView.RuntimeSerialNumber ||
                        doc.ActiveSpace != beforeSpace ||
                        !JToken.DeepEquals(beforeActiveMain, ViewState(activeView.MainViewport)) ||
                        !JToken.DeepEquals(beforeActiveViewport, ViewState(activeView.ActiveViewport)) ||
                        !JToken.DeepEquals(beforeView, ViewState(source.ActiveViewport)) ||
                        !beforeSelection.SetEquals(Selected(doc)) || doc.Modified != beforeModified;
                    if (!stateChanged)
                    {
                        // Check visibility and content against the same fresh object table.
                        var afterObjects = ObjectObservation.ModelObjects(doc);
                        stateChanged = !baselineIds.SetEquals(afterObjects.Where(o => o.Visible).Select(o => o.Id)) ||
                            !JToken.DeepEquals(editor, EditingContext.ObserveObjects(doc).State) ||
                            beforeContent != ObjectObservation.SnapshotToken(doc, new JObject(), afterObjects, editor);
                    }
                    if (stateChanged)
                    {
                        return Error("observation_state_changed", "Document, camera, selection or visibility changed during capture; no image was returned.", tiles);
                    }
                    if (captured == 0)
                        return Error("all_tiles_failed", "No requested inspection tile could be captured.", tiles);
                    using (var stream = new MemoryStream())
                    {
                        sheet.Save(stream, ImageFormat.Png);
                        if (stream.Length == 0 || stream.Length > DocumentObservation.MaxImageBytes)
                            return Error("image_too_large", "The contact-sheet PNG exceeds 4 MiB; reduce tile dimensions or the number of tiles.", tiles);
                        var result = new JObject {
                            ["status"] = "success", ["schema"] = "rhinobeyond-inspection-capture/v1", ["complete"] = captured == views.Count,
                            ["columns"] = columns, ["rows"] = rows, ["tiles"] = tiles,
                            ["baseline"] = new JObject { ["document_path"] = doc.Path, ["viewport_id"] = source.ActiveViewport.Id.ToString(),
                                ["active_viewport_id"] = activeView.ActiveViewport.Id.ToString(),
                                ["active_main_viewport_id"] = activeView.MainViewport.Id.ToString(),
                                ["active_space"] = beforeSpace.ToString(),
                                ["document_visible_count"] = baseline.Length, ["live_state_preserved"] = true,
                                ["editing_context"] = editor.DeepClone() },
                            ["limitations"] = new JArray("Scopes describe document-visible eligible objects, not proof that every object produced visible pixels.",
                                "Groups do not expand supplied IDs. Scoped block members belong to the selected top-level occurrences.",
                                "Existing non-object display conduits may draw overlays; clipping participation belongs to the detached viewport.",
                                "Captures do not establish geometric or architectural correctness.")
                        };
                        if (sharedScope)
                            result["shared_scope"] = new JObject {
                                ["object_count"] = sharedIds.Length,
                                ["object_ids"] = new JArray(sharedIds.Select(id => id.ToString()))
                            };
                        if (Encoding.UTF8.GetByteCount(result.ToString(Formatting.None)) > 512 * 1024)
                            return Error("metadata_too_large", "Capture metadata exceeds 512 KiB; narrow the scopes.");
                        result["image"] = new JObject { ["mime_type"] = "image/png", ["data"] = Convert.ToBase64String(stream.ToArray()),
                            ["width"] = sheet.Width, ["height"] = sheet.Height };
                        return result;
                    }
                }
            }
            catch (ArgumentException ex) { return Error("invalid_arguments", ex.Message); }
            catch (InvalidOperationException ex) { return Error("document_mismatch", ex.Message); }
            catch (Exception ex) { return Error("inspection_capture_failed", ex.Message); }
        }

        enum ScopeKind { Visible, Explicit }

        static BoundingBox ScopeBounds(RhinoObject[] objects, ScopeKind scope)
        {
            var bounds = BoundingBox.Empty;
            if (scope == ScopeKind.Explicit && objects.Any(o => o is InstanceObject))
            {
                // Rhino's object bounds resolve the full nested placement in world space.
                if (!RhinoObject.GetTightBoundingBox(objects, out bounds))
                {
                    throw new CaptureException("invalid_bounds", "Could not resolve the scoped block occurrence bounds.");
                }
            }
            else
            {
                foreach (var obj in objects) { bounds.Union(obj.Geometry.GetBoundingBox(true)); }
            }
            if (!bounds.IsValid)
            {
                throw new CaptureException("invalid_bounds", "The scope has no frameable bounds.");
            }
            return bounds;
        }

        static Bitmap Capture(RhinoDoc doc, RhinoViewport source, RhinoObject[] objects, BoundingBox bounds,
            string direction, DisplayModeDescription mode, Size size, ScopeKind scope, bool frameObjects, JObject metadata)
        {
            using (var control = new DocumentObservation.CaptureViewportControl { Visible = false, Size = size })
            {
                var handle = control.Handle;
                var viewport = control.Viewport;
                using (var projection = new ViewportInfo(source))
                    if (!viewport.SetViewProjection(projection, true))
                        throw new InvalidOperationException("Could not copy the source camera to the detached viewport.");
                viewport.DisplayMode = mode;
                if (direction != "current")
                {
                    viewport.ChangeToParallelProjection(true);
                    var offset = Direction(direction);
                    offset.Unitize();
                    viewport.SetCameraLocations(bounds.Center, bounds.Center + offset * Math.Max(bounds.Diagonal.Length * 3.0, 1.0));
                    viewport.CameraUp = direction == "top" || direction == "bottom" ? Vector3d.YAxis : Vector3d.ZAxis;
                }
                if (direction != "current" || frameObjects)
                {
                    bounds.Inflate(Math.Max(bounds.Diagonal.Length * .025, doc.ModelAbsoluteTolerance));
                    if (!viewport.ZoomBoundingBox(bounds))
                        throw new InvalidOperationException("Could not frame the chosen scope.");
                }
                var conduit = new ScopeConduit(doc.RuntimeSerialNumber, viewport.Id, objects, scope);
                DisplayPipeline pipeline = null;
                try
                {
                    conduit.Enabled = true;
                    control.InitializeCapturePipeline();
                    pipeline = control.Display;
                    if (pipeline == null || (!pipeline.IsOpen && !pipeline.Open()))
                        throw new InvalidOperationException("Could not initialize the detached capture pipeline.");
                    var appliedMode = viewport.DisplayMode;
                    if (appliedMode?.Id != mode.Id)
                        throw new CaptureException("display_mode_not_applied", "The detached viewport did not apply the requested display mode.");
                    FitBitmapAspect(viewport, size);
                    metadata["camera"] = ViewState(viewport);
                    // Initialization paints do not prove that the exported bitmap used this scope or mode.
                    conduit.ResetObservation();
                    var bitmap = DisplayPipeline.DrawToBitmap(viewport, size.Width, size.Height);
                    if (bitmap == null || bitmap.Width != size.Width || bitmap.Height != size.Height)
                    {
                        bitmap?.Dispose();
                        throw new InvalidOperationException("Rhino did not return the requested bitmap dimensions.");
                    }
                    if (conduit.Observed == 0)
                    {
                        bitmap.Dispose();
                        throw new CaptureException("scope_filter_unverified", "No scoped culling callback was observed; no unverified image was returned.");
                    }
                    if (conduit.UnverifiedMember)
                    {
                        bitmap.Dispose();
                        throw new CaptureException("scope_filter_unverified", "A block draw could not be attributed to a selected top-level occurrence.");
                    }
                    if (conduit.RenderedModeId != appliedMode.Id)
                    {
                        bitmap.Dispose();
                        throw new CaptureException("display_mode_not_applied", "The bitmap draw did not report the requested display mode.");
                    }
                    metadata["display_mode"] = new JObject { ["name"] = appliedMode.EnglishName, ["id"] = appliedMode.Id.ToString() };
                    metadata["scope"]["culling_candidates_observed"] = conduit.Observed;
                    metadata["scope"]["culling_candidates_excluded"] = conduit.Excluded;
                    return bitmap;
                }
                finally
                {
                    conduit.Enabled = false;
                    if (pipeline != null) pipeline.Close();
                }
            }
        }

        static void FitBitmapAspect(RhinoViewport viewport, Size size)
        {
            if (size.Width <= 0 || size.Height <= 0)
                throw new InvalidOperationException("Detached capture tile size must be positive.");
            using var projection = new ViewportInfo(viewport);
            if (!projection.GetFrustum(out double left, out double right, out double bottom, out double top,
                out double near, out double far))
                throw new InvalidOperationException("Could not read the detached capture frustum.");

            double width = right - left;
            double height = top - bottom;
            if (!Double.IsFinite(width) || !Double.IsFinite(height) || width <= 0 || height <= 0)
                throw new InvalidOperationException("The detached capture frustum has invalid dimensions.");
            double aspect = (double)size.Width / size.Height;
            // Pad the shorter dimension to keep the requested framing and equal pixel scale.
            double horizontalPadding = Math.Max(0, height * aspect - width) * 0.5;
            double verticalPadding = Math.Max(0, width / aspect - height) * 0.5;
            if (!projection.SetFrustum(left - horizontalPadding, right + horizontalPadding,
                bottom - verticalPadding, top + verticalPadding, near, far) ||
                !viewport.SetViewProjection(projection, false))
                throw new InvalidOperationException("Could not fit the detached capture frustum to the bitmap aspect ratio.");
        }

        sealed class ScopeConduit : DisplayConduit
        {
            readonly uint documentSerial;
            readonly Guid viewportId;
            readonly HashSet<Guid> ids;
            readonly bool explicitFilter;
            readonly HashSet<Guid> blockIds;
            public int Observed { get; private set; }
            public int Excluded { get; private set; }
            public Guid RenderedModeId { get; private set; }
            public bool UnverifiedMember { get; private set; }
            public ScopeConduit(uint serial, Guid viewport, RhinoObject[] objects, ScopeKind scope)
            {
                documentSerial = serial;
                viewportId = viewport;
                ids = objects.Select(o => o.Id).ToHashSet();
                explicitFilter = scope == ScopeKind.Explicit;
                blockIds = explicitFilter ? objects.OfType<InstanceObject>().Select(o => o.Id).ToHashSet() : new HashSet<Guid>();
            }
            public void ResetObservation()
            {
                Observed = 0;
                Excluded = 0;
                RenderedModeId = Guid.Empty;
                UnverifiedMember = false;
            }
            protected override void ObjectCulling(CullObjectEventArgs e)
            {
                if (!AppliesTo(e)) { return; }
                var obj = e.RhinoObject;
                if (obj == null) return;
                if (Observed == 0)
                    RenderedModeId = e.Display.DisplayPipelineAttributes?.Id ?? Guid.Empty;
                Observed++;
                // Cull roots by occurrence ID. Shared definition members are checked in their draw context.
                bool keep = obj.IsInstanceDefinitionGeometry ? !explicitFilter || blockIds.Count != 0 : ids.Contains(obj.Id);
                if (!keep) { e.CullObject = true; Excluded++; }
            }

            protected override void PreDrawObject(DrawObjectEventArgs e)
            {
                if (!explicitFilter || !AppliesTo(e) || e.RhinoObject?.IsInstanceDefinitionGeometry != true) { return; }
                var root = e.Display.ActiveTopLevelObject;
                if (root is InstanceObject && !root.IsInstanceDefinitionGeometry && blockIds.Contains(root.Id)) { return; }

                // Reject the bitmap if Rhino could not prove which placement owns the draw.
                e.DrawObject = false;
                UnverifiedMember = true;
            }

            bool AppliesTo(DrawEventArgs e) =>
                e.RhinoDoc?.RuntimeSerialNumber == documentSerial && e.Viewport.Id == viewportId;
        }

        static Vector3d Direction(string value)
        {
            switch (value)
            {
                case "top": return new Vector3d(0, 0, 1);
                case "bottom": return new Vector3d(0, 0, -1);
                case "front": return new Vector3d(0, -1, 0);
                case "back": return new Vector3d(0, 1, 0);
                case "left": return new Vector3d(-1, 0, 0);
                case "right": return new Vector3d(1, 0, 0);
                default: return new Vector3d(value.EndsWith("ne") || value.EndsWith("se") ? 1 : -1,
                    value.EndsWith("ne") || value.EndsWith("nw") ? 1 : -1, value.StartsWith("below_") ? -1 : 1);
            }
        }

        static JObject ViewState(RhinoViewport viewport)
        {
            var frustum = viewport.GetFrustum(out double left, out double right, out double bottom, out double top,
                out _, out _) ? new JArray(left, right, bottom, top) : null;
            return new JObject { ["id"] = viewport.Id.ToString(), ["camera"] = GeometryJson.Point(viewport.CameraLocation),
                ["frustum_bounds"] = frustum,
                ["target"] = GeometryJson.Point(viewport.CameraTarget), ["up"] = GeometryJson.Point((Point3d)viewport.CameraUp),
                ["direction"] = GeometryJson.Point((Point3d)viewport.CameraDirection), ["lens"] = viewport.Camera35mmLensLength,
                ["projection"] = viewport.IsParallelProjection ? "parallel" : viewport.IsTwoPointPerspectiveProjection ? "two_point" : "perspective",
                ["display_mode_id"] = viewport.DisplayMode.Id.ToString(), ["size"] = new JArray(viewport.Size.Width, viewport.Size.Height) };
        }
        static HashSet<Guid> Selected(RhinoDoc doc) => new HashSet<Guid>(doc.Objects.GetSelectedObjects(false, false).Select(o => o.Id));
        static string Text(JObject value, string key, string fallback, int maximum)
        {
            var token = value[key];
            if (token == null) return fallback;
            if (token.Type != JTokenType.String || ((string)token).Length > maximum)
                throw new ArgumentException(key + " must be a string of at most " + maximum + " characters.");
            return (string)token;
        }
        static int Integer(JObject value, string key, int fallback, int minimum, int maximum)
        {
            var token = value[key];
            if (token == null) return fallback;
            if (token.Type != JTokenType.Integer || (long)token < minimum || (long)token > maximum)
                throw new ArgumentException(key + " must be an integer from " + minimum + " through " + maximum + ".");
            return (int)token;
        }
        static void DrawCaption(Graphics graphics, Rectangle rectangle, JObject tile)
        {
            bool ok = (string)tile["status"] == "success";
            string caption = ((int)tile["index"] + 1) + ". " + ((string)tile["label"] == "" ? (string)tile["direction"] : (string)tile["label"]);
            if (!ok) caption += " | " + (string)tile["error_code"];
            using (var background = new SolidBrush(ok ? Color.FromArgb(238, 242, 246) : Color.FromArgb(255, 229, 229)))
                graphics.FillRectangle(background, rectangle.X, rectangle.Y, rectangle.Width, HeaderHeight);
            using (var format = new StringFormat { Trimming = StringTrimming.EllipsisCharacter, FormatFlags = StringFormatFlags.NoWrap, LineAlignment = StringAlignment.Center })
                graphics.DrawString(caption, SystemFonts.MessageBoxFont, Brushes.Black,
                    new RectangleF(rectangle.X + 6, rectangle.Y, rectangle.Width - 12, HeaderHeight), format);
            graphics.DrawRectangle(Pens.LightGray, rectangle.X, rectangle.Y, rectangle.Width - 1, rectangle.Height - 1);
        }
        static void TileError(JObject tile, string code, string message)
        { tile["status"] = "error"; tile["error_code"] = code; tile["message"] = message; }
        static JObject Error(string code, string message, JArray tiles = null)
        {
            var result = new JObject { ["status"] = "error", ["error_code"] = code, ["message"] = message };
            if (tiles != null) result["tiles"] = tiles;
            return result;
        }
        sealed class CaptureException : Exception
        {
            public string Code { get; }
            public CaptureException(string code, string message) : base(message) { Code = code; }
        }
    }
}
