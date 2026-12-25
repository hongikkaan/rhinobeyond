using System;
using System.Collections.Generic;
using System.Linq;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoAlmondBridge
{
    public static partial class DocumentObservation
    {
        public const int MaxImageBytes = 4 * 1024 * 1024;
        private const double RasterCaptureDpi = 144.0;
        public static string HandleViewportImage(JObject request) => HandleViewportImage(RhinoDoc.ActiveDoc, request);

        internal static string HandleViewportImage(RhinoDoc doc, JObject request)
        {
            int scalePercent, depth, maxLabels;
            bool labels;
            if (request["width"] != null || request["height"] != null)
                return Error("invalid_arguments", "Explicit width and height are not supported for viewport captures to prevent aspect-ratio distortion; use scale_percent instead.").ToString(Formatting.None);
            if (!ReadInteger(request, "scale_percent", 75, 1, 100, out scalePercent) ||
                !ReadInteger(request, "depth", 1, 1, 8, out depth) ||
                !ReadInteger(request, "max_labels", ObservationEntities.DefaultMaxLabels, 1, ObservationEntities.MaxAllowedLabels, out maxLabels) ||
                !ReadBoolean(request, "labels", true, out labels) ||
                (request["view"] != null && request["view"].Type != JTokenType.String) ||
                new[] { "display_mode", "target_kind", "target_id" }.Any(key => request[key] != null && request[key].Type != JTokenType.String) ||
                request["max_width"] != null || request["max_height"] != null)
                return Error("invalid_arguments", "Use view (empty, 'a', or a GUID) and integer scale_percent from 1 through 100.").ToString(Formatting.None);
            return GetViewportImage(doc, (string)request["view"] ?? "", scalePercent,
                (string)request["display_mode"] ?? "", labels, depth,
                (string)request["target_kind"] ?? "view", (string)request["target_id"] ?? "", 0, 0, "", maxLabels).ToString(Formatting.None);
        }

        /// <summary>
        /// Lists or captures model viewports, saved named views and layout paper.
        /// Named views render through a detached viewport; no view is activated/restored.
        /// All bitmaps and encoded bytes stay in memory, without temporary files.
        /// </summary>
        public static JObject GetViewportImage(RhinoDoc doc, string selector = "", int scalePercent = 75,
            string displayMode = "", bool labels = true, int depth = 1,
            string targetKind = "view", string target = "", int width = 0, int height = 0, string definedKind = "",
            int maxLabels = ObservationEntities.DefaultMaxLabels, ISet<Guid> priorityObjectIds = null)
        {
            selector = (selector ?? "").Trim().ToLowerInvariant();
            Guid targetId = Guid.Empty;
            Guid entityId;
            if (scalePercent < 1 || scalePercent > 100 || depth < 1 || depth > 8 ||
                maxLabels < 1 || maxLabels > ObservationEntities.MaxAllowedLabels ||
                displayMode == null || displayMode.Length > 512 ||
                (targetKind != "view" && targetKind != "group" && targetKind != "block") ||
                (targetKind == "view" ? !String.IsNullOrEmpty(target) : selector != "" || !Guid.TryParse(target, out entityId)) ||
                (selector != "" && selector != "a" && !Guid.TryParse(selector, out targetId)))
                return Error("invalid_arguments", "Use view (empty, 'a', or a GUID) and integer scale_percent from 1 through 100.");
            if (doc == null)
                return Error("no_document", "No Rhino document is available.");
            if (width != 0 || height != 0)
                return Error("invalid_arguments", "Explicit width and height are not supported for viewport captures to prevent aspect-ratio distortion; use scale_percent instead.");

            var stage = "observation_failed";
            try
            {
                if (selector == "a")
                    return ListImageViews(doc);
                if (doc.IsHeadless)
                    return Error("no_viewport", "A headless document has no view to capture.");
                var activeView = doc.Views.ActiveView;
                if (activeView == null)
                    return Error("no_viewport", "This document has no active view.");
                if (RhinoDoc.ActiveDoc == null || RhinoDoc.ActiveDoc.RuntimeSerialNumber != doc.RuntimeSerialNumber)
                    return Error("document_changed", "The requested document is not active.");
                RhinoView view = selector == "" && targetKind == "view" ? activeView : null;
                ViewInfo namedView = null;
                List<ObservationEntities.Entity> entities = null;
                if (targetKind != "view") entities = ObservationEntities.CaptureRoots(doc, targetKind, Guid.Parse(target));
                if (selector != "")
                {
                    if (definedKind != "named_view")
                        foreach (var candidate in doc.Views.GetViewList(definedKind == "layout" ? ViewTypeFilter.Page : ViewTypeFilter.Model | ViewTypeFilter.Page))
                            if (candidate.MainViewport.Id == targetId)
                                view = candidate;
                    if (view == null && definedKind != "layout")
                        foreach (var candidate in doc.NamedViews)
                            if (candidate.NamedViewId == targetId)
                                namedView = candidate;
                    if (view == null && namedView == null)
                        return Error("view_not_found", "This ID is not an available view of the requested kind. Use get_rhino_context to list views.");
                }
                var documentInfo = ReadIdentity(doc);
                var activeState = ImageViewState(activeView);
                var targetState = view == null ? null : ImageViewState(view);
                var page = view as RhinoPageView;
                if (page != null && displayMode != "")
                    return Error("unsupported_display_mode", "Layout captures preserve each detail's display mode; capture a model viewport or Named View to override it.");
                DisplayModeDescription mode = null;
                if (displayMode != "" || namedView != null || targetKind != "view")
                {
                    mode = DisplayModeMenu.Resolve(displayMode == "" ? "Shaded" : displayMode);
                    if (mode == null)
                    {
                        var error = Error("display_mode_not_found", "The display mode is missing from the View Display Mode Menu or ambiguous. Use a GUID from display_modes.");
                        error["display_modes"] = DisplayModeMenu.List((JArray)error["warnings"]);
                        return error;
                    }
                }
                // Explicit overrides and independent captures require synchronous raster output.
                if (mode != null && mode.DisplayAttributes.RealtimeDisplayId != Guid.Empty)
                    return Error("unsupported_display_mode", "Realtime display modes require an asynchronous render; choose a raster mode from the View Display Mode Menu.");
                Size sourceSize;
                if (page != null)
                {
                    // Paper dimensions at the default Layout DPI define 100%, independent of layout zoom.
                    using (var settings = new ViewCaptureSettings(page, RasterCaptureDpi))
                        sourceSize = settings.MediaSize;
                    if ((sourceSize.Width <= 0 || sourceSize.Height <= 0) &&
                        Double.IsFinite(page.PageWidth) && Double.IsFinite(page.PageHeight) &&
                        page.PageWidth > 0 && page.PageHeight > 0)
                    {
                        double toInches = (doc.PageUnitSystem == UnitSystem.None || doc.PageUnitSystem == UnitSystem.Unset || doc.PageUnitSystem == UnitSystem.CustomUnits)
                            ? (1.0 / 25.4) : RhinoMath.UnitScale(doc.PageUnitSystem, UnitSystem.Inches);
                        sourceSize = new Size(
                            Math.Max(1, (int)Math.Round(page.PageWidth * toInches * RasterCaptureDpi)),
                            Math.Max(1, (int)Math.Round(page.PageHeight * toInches * RasterCaptureDpi)));
                    }
                }
                else if (namedView != null)
                {
                    sourceSize = ResolveNamedViewSourceSize(namedView.Viewport, activeView.ActiveViewport.Size);
                }
                else
                    sourceSize = view == null ? activeView.ActiveViewport.Size : view.MainViewport.Size;
                if (sourceSize.Width <= 0 || sourceSize.Height <= 0)
                    return Error("invalid_viewport_size", "The requested view has no positive pixel size.");
                var size = new Size(Math.Max(1, (int)((long)sourceSize.Width * scalePercent / 100)),
                                    Math.Max(1, (int)((long)sourceSize.Height * scalePercent / 100)));
                if ((long)size.Width * size.Height > 16 * 1024 * 1024)
                    return Error("image_too_large", "The requested image exceeds 16 megapixels. Use a lower scale_percent.");
                stage = "capture_failed";
                var warnings = new JArray();
                JObject labelsLegend;
                using (var bitmap = CaptureImage(doc, view, namedView, size, scalePercent,
                    mode, labels, depth, maxLabels, entities, warnings, out labelsLegend, priorityObjectIds))
                {
                    if (bitmap == null)
                        return Error("capture_failed", "Rhino did not produce a viewport bitmap.");
                    if (bitmap.Width != size.Width || bitmap.Height != size.Height)
                        return Error("unexpected_image_size", "The captured bitmap dimensions differ from the requested dimensions.");

                    var activeDocument = RhinoDoc.ActiveDoc;
                    if (activeDocument == null || activeDocument.RuntimeSerialNumber != doc.RuntimeSerialNumber ||
                        !JToken.DeepEquals(documentInfo, ReadIdentity(doc)))
                        return Error("document_changed", "The active document or its identity changed during capture.");
                    var currentView = doc.Views.ActiveView;
                    if (namedView == null && targetKind == "view" && (currentView == null ||
                        !JToken.DeepEquals(activeState, ImageViewState(currentView)) ||
                        (view != null && !JToken.DeepEquals(targetState, ImageViewState(view)))))
                        return Error("viewport_changed", "The viewport changed during capture; no image was returned.");

                    stage = "image_encode_failed";
                    using (var stream = new MemoryStream())
                    {
                        if (page != null)
                        {
                            var dpi = (float)(RasterCaptureDpi * scalePercent / 100.0);
                            bitmap.SetResolution(dpi, dpi);
                        }
                        bitmap.Save(stream, ImageFormat.Png);
                        if (stream.Length == 0)
                            return Error("image_encode_failed", "PNG encoding produced no bytes.");
                        if (stream.Length > MaxImageBytes)
                            return Error("image_too_large", "The PNG exceeds the 4 MiB limit. Use a lower scale_percent.");
                        byte[] bytes = stream.ToArray();
                        var response = new JObject
                        {
                            ["status"] = "success",
                            ["image"] = new JObject
                            {
                                ["mime_type"] = "image/png",
                                ["data"] = Convert.ToBase64String(bytes),
                                ["width"] = bitmap.Width,
                                ["height"] = bitmap.Height,
                                ["source_width"] = sourceSize.Width,
                                ["source_height"] = sourceSize.Height
                            },
                            ["warnings"] = warnings
                        };
                        if (labelsLegend != null)
                            response["labels_legend"] = labelsLegend;
                        return response;
                    }
                }
            }
            catch (Exception ex)
            {
                return Error(stage, ex.Message);
            }
        }

        private static JObject ListImageViews(RhinoDoc doc)
        {
            var viewports = new JArray();
            var layouts = new JArray();
            var namedViews = new JArray();
            foreach (var view in doc.Views.GetViewList(ViewTypeFilter.Model | ViewTypeFilter.Page))
                (view is RhinoPageView ? layouts : viewports).Add(new JObject
                {
                    ["name"] = view.MainViewport.Name,
                    ["guid"] = view.MainViewport.Id.ToString()
                });
            foreach (var view in doc.NamedViews)
                namedViews.Add(new JObject { ["name"] = view.Name, ["guid"] = view.NamedViewId.ToString() });
            return new JObject
            {
                ["status"] = "success",
                ["views"] = new JObject { ["viewports"] = viewports, ["named_views"] = namedViews, ["layouts"] = layouts },
                ["warnings"] = new JArray()
            };
        }

        internal static JObject ImageViewState(RhinoView view)
        {
            var main = view.MainViewport;
            var active = view.ActiveViewport;
            // Paper space can have no display mode; a Layout's active Detail still must have one.
            var paper = view is RhinoPageView;
            return new JObject
            {
                ["main"] = ReadViewport(main, paper),
                ["active"] = ReadViewport(active, paper && main != null && active != null && active.Id == main.Id)
            };
        }

        private static Bitmap CaptureImage(RhinoDoc doc, RhinoView view, ViewInfo namedView,
            Size size, int scalePercent, DisplayModeDescription mode,
            bool labels, int depth, int maxLabels, List<ObservationEntities.Entity> entities,
            JArray warnings, out JObject labelsLegend, ISet<Guid> priorityObjectIds = null)
        {
            labelsLegend = null;
            var page = view as RhinoPageView;
            if (page != null)
            {
                if (labels) warnings.Add("labels: Layout detail overlays are unavailable; capture its model viewport or a Named View for entity labels.");
                return CaptureLayoutImage(doc, page, size, scalePercent);
            }
            if (namedView == null && entities == null)
            {
                var bitmap = mode == null ? CaptureModelImage(doc, view, size) : view.CaptureToBitmap(size, mode);
                if (bitmap != null && labels)
                    labelsLegend = ObservationEntities.DrawLabels(doc, bitmap, view.MainViewport,
                        ObservationEntities.Roots(doc, ObservationEntities.ModelObjects(doc)), depth, warnings, maxLabels, priorityObjectIds);
                return bitmap;
            }
            if (RhinoDoc.ActiveDoc == null || RhinoDoc.ActiveDoc.RuntimeSerialNumber != doc.RuntimeSerialNumber)
                throw new InvalidOperationException("The capture document is no longer active.");
            // A never-shown SDK control initializes its own display pipeline. Printing settings
            // accept a detached camera but silently render Wireframe on the supported Rhino SDK.
            using (var control = new CaptureViewportControl { Visible = false, Size = size })
            {
                var handle = control.Handle;
                var viewport = control.Viewport;
                if (namedView != null)
                {
                    if (!viewport.SetViewProjection(namedView.Viewport, true))
                        throw new InvalidOperationException("Could not apply the named view to a detached viewport.");
                }
                else
                    using (var projection = new ViewportInfo(view == null ? doc.Views.ActiveView.ActiveViewport : view.MainViewport))
                        if (!viewport.SetViewProjection(projection, true))
                            throw new InvalidOperationException("Could not copy the capture projection.");
                if (mode != null) viewport.DisplayMode = mode;
                if (entities != null)
                {
                    var bounds = BoundingBox.Empty;
                    foreach (var entity in entities) bounds.Union(entity.Bounds);
                    if (!bounds.IsValid || !viewport.ZoomBoundingBox(bounds))
                        throw new InvalidOperationException("The capture target has no frameable bounds.");
                }
                DisplayPipeline pipeline = null;
                try
                {
                    control.InitializeCapturePipeline();
                    pipeline = control.Display;
                    if (pipeline == null || (!pipeline.IsOpen && !pipeline.Open()))
                        throw new InvalidOperationException("Could not initialize the independent capture pipeline.");
                    if (mode != null) DisplayModeMenu.VerifyApplied(viewport, mode);
                    FitBitmapAspect(viewport, size);
                    var bitmap = DisplayPipeline.DrawToBitmap(viewport, size.Width, size.Height);
                    if (bitmap != null && labels)
                        labelsLegend = ObservationEntities.DrawLabels(doc, bitmap, viewport,
                            entities ?? ObservationEntities.Roots(doc, ObservationEntities.ModelObjects(doc)), depth, warnings, maxLabels,
                            priorityObjectIds, namedView?.Viewport.Id);
                    return bitmap;
                }
                finally { if (pipeline != null) pipeline.Close(); }
            }
        }

        private static Bitmap CaptureModelImage(RhinoDoc doc, RhinoView view, Size size)
        {
            var viewport = view.MainViewport;
            var display = viewport.DisplayMode.DisplayAttributes;
            using (var settings = new ViewCaptureSettings(view, size, RasterCaptureDpi))
            {
                settings.Document = doc;
                settings.RasterMode = true;
                settings.ViewArea = ViewCaptureSettings.ViewAreaMapping.View;
                settings.HorizontalScale = 1.0;
                settings.VerticalScale = 1.0;
                settings.OutputColor = ViewCaptureSettings.ColorMode.DisplayColor;
                settings.UsePrintWidths = false;
                settings.ApplyDisplayModeThicknessScales = true;
                settings.MatchLinetypePatternDefinition = false;
                settings.DrawLockedObjects = true;
                settings.DrawSelectedObjectsOnly = false;
                settings.DrawBackground = true;
                settings.DrawGrid = viewport.ConstructionGridVisible;
                settings.DrawAxis = viewport.ConstructionAxesVisible;
                settings.DrawClippingPlanes = display.ShowClippingPlanes;
                settings.DrawLights = display.ShowLights;
                return CaptureRasterImage(settings);
            }
        }

        private static Bitmap CaptureLayoutImage(RhinoDoc doc, RhinoPageView page, Size size, int scalePercent)
        {
            using (var settings = new ViewCaptureSettings(page, RasterCaptureDpi * scalePercent / 100.0))
            {
                settings.Document = doc;
                settings.RasterMode = true;
                // Capture the paper's print appearance without changing PrintDisplay
                // or the individual details' physical model-to-paper scales.
                settings.OutputColor = ViewCaptureSettings.ColorMode.PrintColor;
                settings.UsePrintWidths = true;
                // Locking prevents edits. Visibility and print participation stay with Rhino.
                settings.DrawLockedObjects = true;
                settings.DrawSelectedObjectsOnly = false;
                settings.DrawBackground = true;
                settings.HeaderText = "";
                settings.FooterText = "";
                settings.SetLayout(size, new Rectangle(System.Drawing.Point.Empty, size));
                return CaptureRasterImage(settings);
            }
        }

        private static Bitmap CaptureRasterImage(ViewCaptureSettings settings)
        {
            // The public overload uses forPrinting=false. The settings-based print
            // raster path receives the explicit output color and width choices.
            var capture = typeof(ViewCapture).GetMethod("CaptureToBitmap",
                System.Reflection.BindingFlags.Static | System.Reflection.BindingFlags.NonPublic,
                null, new[] { typeof(ViewCaptureSettings), typeof(bool), typeof(bool) }, null);
            if (capture == null)
                throw new NotSupportedException("This RhinoCommon version does not support raster capture with explicit output appearance.");
            return (Bitmap)capture.Invoke(null, new object[] { settings, true, false });
        }

        internal static Size ResolveNamedViewSourceSize(ViewportInfo namedViewport, Size fallbackSize)
        {
            var port = namedViewport.GetScreenPort();
            var baseSize = new Size(Math.Abs(port.Width), Math.Abs(port.Height));
            if (baseSize.Width <= 0 || baseSize.Height <= 0)
                baseSize = fallbackSize;
            if (baseSize.Width <= 0 || baseSize.Height <= 0)
                return baseSize;

            double frustumAspect = Double.NaN;
            if (namedViewport.GetFrustum(out double left, out double right, out double bottom, out double top,
                out _, out _) && right > left && top > bottom)
            {
                frustumAspect = (right - left) / (top - bottom);
            }
            else if (Double.IsFinite(namedViewport.FrustumAspect) && namedViewport.FrustumAspect > 0)
            {
                frustumAspect = namedViewport.FrustumAspect;
            }

            return FitSizeToAspect(baseSize, frustumAspect);
        }

        internal static Size FitSizeToAspect(Size baseSize, double targetAspect)
        {
            if (baseSize.Width <= 0 || baseSize.Height <= 0 ||
                !Double.IsFinite(targetAspect) || targetAspect <= 0)
                return baseSize;

            double baseAspect = (double)baseSize.Width / baseSize.Height;
            if (Math.Abs(baseAspect - targetAspect) / targetAspect <= 1e-3)
                return baseSize;

            int longSide = Math.Max(baseSize.Width, baseSize.Height);
            if (targetAspect >= 1.0)
                return new Size(longSide, Math.Max(1, (int)Math.Round(longSide / targetAspect)));
            return new Size(Math.Max(1, (int)Math.Round(longSide * targetAspect)), longSide);
        }

        internal static void FitBitmapAspect(RhinoViewport viewport, Size size)
        {
            if (size.Width <= 0 || size.Height <= 0)
                throw new InvalidOperationException("Capture bitmap size must be positive.");
            using (var projection = new ViewportInfo(viewport))
            {
                if (!projection.GetFrustum(out double left, out double right, out double bottom, out double top,
                    out double near, out double far))
                    throw new InvalidOperationException("Could not read the detached capture frustum.");

                double width = right - left;
                double height = top - bottom;
                if (!Double.IsFinite(width) || !Double.IsFinite(height) || width <= 0 || height <= 0)
                    throw new InvalidOperationException("The detached capture frustum has invalid dimensions.");

                double aspect = (double)size.Width / size.Height;
                // Pad the shorter dimension symmetrically to preserve framing and 1:1 pixel scale without stretching.
                double horizontalPadding = Math.Max(0, height * aspect - width) * 0.5;
                double verticalPadding = Math.Max(0, width / aspect - height) * 0.5;
                if (!projection.SetFrustum(left - horizontalPadding, right + horizontalPadding,
                    bottom - verticalPadding, top + verticalPadding, near, far) ||
                    !viewport.SetViewProjection(projection, false))
                    throw new InvalidOperationException("Could not fit the detached capture frustum to the bitmap aspect ratio.");
            }
        }

        internal sealed class CaptureViewportControl : RhinoWindows.Forms.Controls.ViewportControl
        {
            internal void InitializeCapturePipeline()
            {
                // Use the supported protected painting extension point to initialize OpenGL.
                // No Form, Show, view activation, registered display-mode edits or screen capture.
                for (int attempt = 0; attempt < 2; attempt++)
                    using (var bitmap = new Bitmap(ClientSize.Width, ClientSize.Height))
                    using (var graphics = Graphics.FromImage(bitmap))
                    using (var args = new System.Windows.Forms.PaintEventArgs(graphics, ClientRectangle))
                        base.OnPaint(args);
            }
        }
    }
}
