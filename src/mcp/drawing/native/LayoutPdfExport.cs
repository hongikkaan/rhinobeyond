using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.FileIO;
using Rhino.Geometry;

namespace RhinoAlmondBridge
{
    public static class LayoutPdfExport
    {
        private const double DefaultPdfDpi = 300.0;

        public static JObject Handle(RhinoDoc doc, JObject request)
        {
            string tempPath = null;
            RhinoView previousView = null;
            try
            {
                if (request == null)
                    throw new ArgumentException("A layout PDF export request is required.");
                ObjectObservation.ValidateDocument(doc, request);

                bool rasterMode = true;
                var rasterToken = request["raster_mode"];
                if (rasterToken != null && rasterToken.Type != JTokenType.Null)
                {
                    if (rasterToken.Type != JTokenType.Boolean)
                        throw new ArgumentException("raster_mode must be a boolean.");
                    rasterMode = (bool)rasterToken;
                }

                string rawOutput = (string)request["output_path"];
                if (string.IsNullOrWhiteSpace(rawOutput) || !Path.IsPathRooted(rawOutput))
                    throw new ArgumentException("output_path must be an absolute path.");
                if (rawOutput.IndexOf('"') >= 0 || rawOutput.IndexOf('\0') >= 0)
                    throw new ArgumentException("output_path contains unsupported characters.");
                string outputPath = Path.GetFullPath(rawOutput);
                if (!string.Equals(Path.GetExtension(outputPath), ".pdf", StringComparison.OrdinalIgnoreCase))
                    throw new ArgumentException("output_path must end in .pdf.");
                ValidateNoReparsePoints(outputPath);

                bool hasNames = request["layout_names"] != null && request["layout_names"].Type != JTokenType.Null;
                bool hasIds = request["layout_ids"] != null && request["layout_ids"].Type != JTokenType.Null;
                if (hasNames && hasIds)
                    throw new ArgumentException("Specify either layout_names or layout_ids, not both.");

                var allPages = (doc.Views.GetPageViews() ?? Array.Empty<RhinoPageView>())
                    .Select((page, index) => (Page: page, Index: index))
                    .OrderBy(item => item.Page.PageNumber)
                    .ThenBy(item => item.Index)
                    .Select(item => item.Page)
                    .ToArray();
                if (allPages.Length == 0)
                    return Error("no_layouts", "The bound Rhino document contains no Layouts to export.");

                RhinoPageView[] targetPages;
                if (hasIds)
                    targetPages = SelectByIds(allPages, request["layout_ids"]);
                else if (hasNames)
                    targetPages = SelectByNames(allPages, request["layout_names"]);
                else
                    targetPages = allPages;

                string outputDir = Path.GetDirectoryName(outputPath);
                if (string.IsNullOrWhiteSpace(outputDir))
                    throw new ArgumentException("output_path must include a parent directory.");
                Directory.CreateDirectory(outputDir);
                ValidateNoReparsePoints(outputPath);

                double toMm = (doc.PageUnitSystem == UnitSystem.None || doc.PageUnitSystem == UnitSystem.Unset || doc.PageUnitSystem == UnitSystem.CustomUnits)
                    ? 1.0
                    : RhinoMath.UnitScale(doc.PageUnitSystem, UnitSystem.Millimeters);

                var visibleModels = BuildVisibleModelBoxes(doc, out bool visibleModelsTruncated);
                var pagesMetadata = new JArray();

                var pdf = FilePdf.Create();
                if (pdf == null)
                    throw new InvalidOperationException("Rhino FilePdf exporter could not be initialized.");

                previousView = doc.Views.ActiveView;
                foreach (var page in targetPages)
                {
                    double widthMm = Math.Round(page.PageWidth * toMm, 3);
                    double heightMm = Math.Round(page.PageHeight * toMm, 3);
                    string orientation = widthMm >= heightMm ? "landscape" : "portrait";

                    doc.Views.ActiveView = page;
                    page.Redraw();
                    RhinoApp.Wait();

                    var details = page.GetDetailViews() ?? Array.Empty<DetailViewObject>();
                    var detailWarnings = InspectDetailViews(page, details, visibleModels);

                    using (var settings = new ViewCaptureSettings(page, DefaultPdfDpi))
                    {
                        settings.Document = doc;
                        settings.RasterMode = rasterMode;
                        settings.OutputColor = ViewCaptureSettings.ColorMode.PrintColor;
                        settings.UsePrintWidths = true;
                        settings.DrawLockedObjects = true;
                        settings.DrawSelectedObjectsOnly = false;
                        settings.DrawGrid = false;
                        settings.DrawAxis = false;
                        settings.DrawBackground = false;
                        settings.DrawMargins = false;
                        settings.HeaderText = string.Empty;
                        settings.FooterText = string.Empty;
                        if (!settings.IsValid)
                            throw new InvalidOperationException($"Invalid PDF capture settings for Layout '{page.PageName}'.");
                        int added = pdf.AddPage(settings);
                        if (added < 0)
                            throw new InvalidOperationException($"Rhino failed to add PDF page for Layout '{page.PageName}'.");
                    }

                    pagesMetadata.Add(new JObject
                    {
                        ["layout_id"] = page.MainViewport.Id.ToString("D"),
                        ["layout_name"] = page.PageName ?? page.MainViewport.Name ?? string.Empty,
                        ["width_mm"] = widthMm,
                        ["height_mm"] = heightMm,
                        ["orientation"] = orientation,
                        ["detail_count"] = details.Length,
                        ["empty_detail_warnings"] = detailWarnings,
                    });
                }

                tempPath = Path.Combine(outputDir, ".layout-pdf-" + Guid.NewGuid().ToString("N") + ".tmp");
                pdf.Write(tempPath);

                if (!File.Exists(tempPath) || new FileInfo(tempPath).Length == 0)
                    throw new IOException("Rhino did not write a non-empty PDF file.");

                File.Move(tempPath, outputPath, overwrite: true);
                tempPath = null;

                byte[] written = File.ReadAllBytes(outputPath);
                string sha256;
                using (var hasher = SHA256.Create())
                    sha256 = BitConverter.ToString(hasher.ComputeHash(written)).Replace("-", "").ToLowerInvariant();

                var response = new JObject
                {
                    ["status"] = "success",
                    ["output_path"] = outputPath,
                    ["sha256"] = sha256,
                    ["byte_size"] = written.LongLength,
                    ["raster_mode"] = rasterMode,
                    ["page_count"] = pagesMetadata.Count,
                    ["pages"] = pagesMetadata,
                };
                var warnings = new JArray();
                if (visibleModelsTruncated)
                {
                    warnings.Add(
                        "Visible model scan exceeded 100000 objects (likely due to attached Worksession references); empty_detail_warnings inspection was truncated cleanly.");
                }
                if (!hasNames && !hasIds && targetPages.Length > 10)
                {
                    warnings.Add(
                        $"Exported all {targetPages.Length} Layouts without filtering. Clean up outdated Layouts or pass explicit layout_names/layout_ids to include only sheets needed for this submission.");
                }
                if (warnings.Count > 0)
                    response["warnings"] = warnings;
                return response;
            }
            catch (ArgumentException ex)
            {
                return Error("invalid_arguments", ex.Message);
            }
            catch (InvalidOperationException ex)
            {
                return Error("layout_pdf_export_failed", ex.Message);
            }
            catch (Exception ex)
            {
                return Error("layout_pdf_export_failed", ex.Message);
            }
            finally
            {
                if (previousView != null)
                {
                    try
                    {
                        if (doc.Views.GetViewList(ViewTypeFilter.Model | ViewTypeFilter.Page)
                            .Any(v => v.MainViewport.Id == previousView.MainViewport.Id))
                        {
                            doc.Views.ActiveView = previousView;
                        }
                    }
                    catch { /* Best-effort restore of previous active view. */ }
                }
                if (tempPath != null && File.Exists(tempPath))
                {
                    try { File.Delete(tempPath); }
                    catch { /* Best-effort cleanup of temp PDF. */ }
                }
            }
        }

        private static RhinoPageView[] SelectByIds(RhinoPageView[] allPages, JToken token)
        {
            if (!(token is JArray array) || array.Count == 0 ||
                array.Any(t => t.Type != JTokenType.String || !Guid.TryParse((string)t, out var g) || g == Guid.Empty))
                throw new ArgumentException("layout_ids must be a non-empty array of valid GUIDs.");
            var ids = array.Values<string>().Select(Guid.Parse).ToArray();
            if (ids.Distinct().Count() != ids.Length)
                throw new ArgumentException("layout_ids must not contain duplicates.");

            var byId = allPages.ToDictionary(p => p.MainViewport.Id);
            var selected = new List<RhinoPageView>(ids.Length);
            foreach (var id in ids)
            {
                if (!byId.TryGetValue(id, out var page))
                    throw new ArgumentException($"Layout ID not found in document: {id:D}");
                selected.Add(page);
            }
            return selected.ToArray();
        }

        private static RhinoPageView[] SelectByNames(RhinoPageView[] allPages, JToken token)
        {
            if (!(token is JArray array) || array.Count == 0 ||
                array.Any(t => t.Type != JTokenType.String || string.IsNullOrWhiteSpace((string)t)))
                throw new ArgumentException("layout_names must be a non-empty array of non-empty Layout names.");
            var names = array.Values<string>().Select(s => s.Trim()).ToArray();
            if (names.Select(n => n.ToLowerInvariant()).Distinct().Count() != names.Length)
                throw new ArgumentException("layout_names must not contain duplicates.");

            var selected = new List<RhinoPageView>(names.Length);
            foreach (var name in names)
            {
                var matches = allPages.Where(p =>
                    string.Equals(p.PageName, name, StringComparison.OrdinalIgnoreCase) ||
                    string.Equals(p.MainViewport.Name, name, StringComparison.OrdinalIgnoreCase)).ToArray();
                if (matches.Length == 0)
                    throw new ArgumentException($"Layout name not found in document: {name}");
                if (matches.Length > 1)
                    throw new ArgumentException($"Layout name is ambiguous; use layout_ids instead: {name}");
                selected.Add(matches[0]);
            }
            return selected.ToArray();
        }

        private static void ValidateNoReparsePoints(string fullPath)
        {
            string root = Path.GetPathRoot(fullPath);
            for (string current = fullPath; !string.IsNullOrEmpty(current); current = Path.GetDirectoryName(current))
            {
                if ((File.Exists(current) || Directory.Exists(current)) &&
                    (File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                    throw new ArgumentException("output_path cannot traverse filesystem links.");
                if (string.Equals(current, root, StringComparison.OrdinalIgnoreCase))
                    break;
            }
        }

        private static List<(BoundingBox Box, Layer Layer)> BuildVisibleModelBoxes(RhinoDoc doc, out bool truncated)
        {
            var result = new List<(BoundingBox, Layer)>();
            foreach (var obj in ObjectObservation.BoundedVisibleModelObjects(doc, 100000, out truncated))
            {
                if (!obj.Visible || obj.Geometry == null)
                    continue;
                var layer = doc.Layers.FindIndex(obj.Attributes.LayerIndex);
                if (layer == null || layer.IsDeleted || !layer.IsVisible)
                    continue;
                var box = obj.Geometry.GetBoundingBox(true);
                if (box.IsValid)
                    result.Add((box, layer));
            }
            return result;
        }

        private static JArray InspectDetailViews(
            RhinoPageView page,
            DetailViewObject[] details,
            List<(BoundingBox Box, Layer Layer)> visibleModels)
        {
            var warnings = new JArray();
            string layoutLabel = page.PageName ?? page.MainViewport.Name ?? page.MainViewport.Id.ToString("D");
            foreach (var detail in details)
            {
                if (detail == null || detail.IsDeleted || detail.Viewport == null)
                {
                    warnings.Add($"Layout '{layoutLabel}': detail {detail?.Id.ToString("D") ?? "unknown"} is unavailable.");
                    continue;
                }
                var vp = detail.Viewport;
                string detailLabel = string.IsNullOrWhiteSpace(detail.Name)
                    ? detail.Id.ToString("D")
                    : $"{detail.Name} ({detail.Id:D})";
                if (!vp.GetFrustum(out double left, out double right, out double bottom, out double top, out _, out _) ||
                    right <= left || top <= bottom)
                {
                    warnings.Add($"Layout '{layoutLabel}': detail {detailLabel} has an invalid frustum.");
                    continue;
                }

                bool hasVisibleObject = false;
                if (vp.IsParallelProjection)
                {
                    Point3d origin = vp.CameraLocation;
                    Vector3d camX = vp.CameraX;
                    Vector3d camY = vp.CameraY;
                    foreach (var (box, layer) in visibleModels)
                    {
                        if (!layer.PerViewportIsVisible(vp.Id))
                            continue;
                        if (BoxOverlapsParallelFrustum(box, origin, camX, camY, left, right, bottom, top))
                        {
                            hasVisibleObject = true;
                            break;
                        }
                    }
                }
                else
                {
                    var frustumBox = vp.GetFrustumBoundingBox();
                    foreach (var (box, layer) in visibleModels)
                    {
                        if (!layer.PerViewportIsVisible(vp.Id))
                            continue;
                        if (!frustumBox.IsValid || BoundingBox.Intersection(box, frustumBox).IsValid)
                        {
                            hasVisibleObject = true;
                            break;
                        }
                    }
                }

                if (!hasVisibleObject)
                    warnings.Add($"Layout '{layoutLabel}': detail {detailLabel} has no visible model objects in view.");
            }
            return warnings;
        }

        private static bool BoxOverlapsParallelFrustum(
            BoundingBox box, Point3d origin, Vector3d camX, Vector3d camY,
            double left, double right, double bottom, double top)
        {
            double minX = double.PositiveInfinity, maxX = double.NegativeInfinity;
            double minY = double.PositiveInfinity, maxY = double.NegativeInfinity;
            foreach (var corner in box.GetCorners())
            {
                Vector3d delta = corner - origin;
                double x = delta * camX;
                double y = delta * camY;
                if (x < minX) minX = x;
                if (x > maxX) maxX = x;
                if (y < minY) minY = y;
                if (y > maxY) maxY = y;
            }
            return maxX >= left && minX <= right && maxY >= bottom && minY <= top;
        }

        private static JObject Error(string code, string message) => new JObject
        {
            ["status"] = "error",
            ["error_code"] = code,
            ["message"] = message,
        };
    }
}
