using System;
using System.Collections.Generic;
using System.Globalization;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoBeyondBridge
{
    /// <summary>
    /// Native CRUD handlers for Rhino Page Views (Layouts) and Detail Viewports.
    /// </summary>
    public static class LayoutManagement
    {
        private const double DefaultMarginMm = 10.0;
        private static readonly Dictionary<string, (double ShortMm, double LongMm)> PaperPresets =
            new Dictionary<string, (double, double)>(StringComparer.OrdinalIgnoreCase)
            {
                ["A4"] = (210.0, 297.0),
                ["A3"] = (297.0, 420.0),
                ["A2"] = (420.0, 594.0),
                ["A1"] = (594.0, 841.0),
                ["A0"] = (841.0, 1189.0)
            };

        private static readonly HashSet<string> LayoutFields = new HashSet<string>(StringComparer.Ordinal)
        {
            "type", "operation", "layout_id", "layout_name", "new_name",
            "paper_preset", "orientation", "width_mm", "height_mm", "expected_model_path"
        };

        private static readonly HashSet<string> DetailFields = new HashSet<string>(StringComparer.Ordinal)
        {
            "type", "operation", "layout_target", "detail_id", "bounds_mm",
            "scale", "named_view", "display_mode", "clipping_plane_ids", "locked", "expected_model_path"
        };

        private static void ValidateDocument(RhinoDoc doc, JObject request, HashSet<string> allowedFields)
        {
            if (request == null || request.Properties().Any(p => !allowedFields.Contains(p.Name)))
                throw new ArgumentException("Unexpected field in layout/detail management request.");
            string expected = (string)request["expected_model_path"];
            if (doc == null || doc.IsHeadless || String.IsNullOrWhiteSpace(doc.Path) || String.IsNullOrWhiteSpace(expected) ||
                !Path.IsPathRooted(expected) || !String.Equals(Path.GetFullPath(doc.Path),
                    Path.GetFullPath(expected), StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("Layout management requires the active bound saved document.");
            if (doc.IsReadOnly)
                throw new ArgumentException("The bound document is read-only.");
            if (RhinoDoc.ActiveDoc == null || RhinoDoc.ActiveDoc.RuntimeSerialNumber != doc.RuntimeSerialNumber)
                throw new ArgumentException("The bound document is no longer active.");
            var editor = EditingContext.Observe(doc);
            if (editor["stable"]?.Type != JTokenType.Boolean || !(bool)editor["stable"] || (string)editor["mode"] != "model")
                throw new ArgumentException("Finish active commands or editing contexts before managing layouts or details.");
        }

        private static double UnitMm(UnitSystem unit)
        {
            double scale = RhinoMath.UnitScale(unit, UnitSystem.Millimeters);
            if (unit == UnitSystem.None || unit == UnitSystem.CustomUnits || !Double.IsFinite(scale) || scale <= 0)
                throw new ArgumentException("Set supported model and page units before managing layouts or details.");
            return scale;
        }

        private static RhinoPageView[] Pages(RhinoDoc doc) => doc.Views.GetPageViews() ?? Array.Empty<RhinoPageView>();

        private static string OptionalText(JObject request, string key)
        {
            var token = request[key];
            if (token == null || token.Type == JTokenType.Null) return "";
            if (token.Type != JTokenType.String) throw new ArgumentException($"{key} must be a string.");
            string value = (string)token;
            if (value.Length > 1024 || value.Any(c => c < 32))
                throw new ArgumentException($"{key} is too long or contains control characters.");
            return value;
        }

        private static double? OptionalPositiveNumber(JObject request, string key)
        {
            var token = request[key];
            if (token == null || token.Type == JTokenType.Null) return null;
            if (token.Type != JTokenType.Float && token.Type != JTokenType.Integer)
                throw new ArgumentException($"{key} must be a finite number.");
            double value = (double)token;
            if (!Double.IsFinite(value) || value <= 0)
                throw new ArgumentException($"{key} must be a positive finite number.");
            return value;
        }

        private static bool? OptionalBoolean(JObject request, string key)
        {
            var token = request[key];
            if (token == null || token.Type == JTokenType.Null) return null;
            if (token.Type != JTokenType.Boolean)
                throw new ArgumentException($"{key} must be a boolean.");
            return (bool)token;
        }

        private static RhinoPageView ResolveLayout(RhinoDoc doc, string layoutIdText, string layoutName)
        {
            var pages = Pages(doc);
            RhinoPageView byId = null;
            if (!String.IsNullOrWhiteSpace(layoutIdText))
            {
                if (!Guid.TryParse(layoutIdText, out var id) || id == Guid.Empty)
                    throw new ArgumentException("layout_id must be a valid nonempty GUID.");
                byId = pages.FirstOrDefault(p => p.MainViewport.Id == id);
                if (byId == null)
                    throw new ArgumentException("No layout found with layout_id: " + layoutIdText);
            }
            RhinoPageView byName = null;
            if (!String.IsNullOrWhiteSpace(layoutName))
            {
                var matches = pages.Where(p => String.Equals(p.PageName, layoutName, StringComparison.OrdinalIgnoreCase)).ToArray();
                if (matches.Length == 0)
                    throw new ArgumentException("No layout found with layout_name: " + layoutName);
                if (matches.Length > 1)
                    throw new ArgumentException("Multiple layouts match that name; specify layout_id.");
                byName = matches[0];
            }
            if (byId != null && byName != null && byId.MainViewport.Id != byName.MainViewport.Id)
                throw new ArgumentException("layout_id and layout_name refer to different layouts.");
            return byId ?? byName ?? throw new ArgumentException("Specify layout_id or layout_name.");
        }

        private static RhinoPageView ResolveLayoutTarget(RhinoDoc doc, string target)
        {
            if (String.IsNullOrWhiteSpace(target))
                throw new ArgumentException("layout_target must be a nonempty layout ID or name.");
            var pages = Pages(doc);
            if (Guid.TryParse(target, out var id) && id != Guid.Empty)
            {
                var byId = pages.FirstOrDefault(p => p.MainViewport.Id == id);
                if (byId != null) return byId;
            }
            var matches = pages.Where(p => String.Equals(p.PageName, target, StringComparison.OrdinalIgnoreCase)).ToArray();
            if (matches.Length == 1) return matches[0];
            if (matches.Length > 1)
                throw new ArgumentException("Multiple layouts match layout_target; pass a unique layout ID.");
            throw new ArgumentException("No layout found matching layout_target: " + target);
        }

        private static (double WidthMm, double HeightMm) ResolvePaperSize(
            string preset, string orientation, double? widthMm, double? heightMm, double? fallbackWidthMm, double? fallbackHeightMm)
        {
            if (!String.IsNullOrEmpty(preset) && (widthMm.HasValue || heightMm.HasValue))
                throw new ArgumentException("Specify either paper_preset or explicit width_mm/height_mm, not both.");
            if (widthMm.HasValue != heightMm.HasValue)
                throw new ArgumentException("Specify both width_mm and height_mm together.");
            if (!String.IsNullOrEmpty(orientation) && orientation != "landscape" && orientation != "portrait")
                throw new ArgumentException("orientation must be landscape or portrait.");

            if (!String.IsNullOrEmpty(preset))
            {
                if (!PaperPresets.TryGetValue(preset, out var dims))
                    throw new ArgumentException("paper_preset must be A4, A3, A2, A1 or A0.");
                string effectiveOrientation = String.IsNullOrEmpty(orientation)
                    ? (fallbackWidthMm.HasValue && fallbackHeightMm.HasValue && fallbackHeightMm.Value > fallbackWidthMm.Value
                        ? "portrait" : "landscape")
                    : orientation;
                return effectiveOrientation == "portrait" ? (dims.ShortMm, dims.LongMm) : (dims.LongMm, dims.ShortMm);
            }

            if (widthMm.HasValue)
            {
                if (orientation == "landscape" && heightMm.Value > widthMm.Value)
                    throw new ArgumentException("width_mm must be >= height_mm when orientation is landscape.");
                if (orientation == "portrait" && widthMm.Value > heightMm.Value)
                    throw new ArgumentException("height_mm must be >= width_mm when orientation is portrait.");
                return (widthMm.Value, heightMm.Value);
            }

            if (fallbackWidthMm.HasValue && fallbackHeightMm.HasValue)
            {
                double w = fallbackWidthMm.Value, h = fallbackHeightMm.Value;
                if (orientation == "landscape" && h > w) return (h, w);
                if (orientation == "portrait" && w > h) return (h, w);
                return (w, h);
            }

            // Default for create when no preset/dimensions specified: A4 landscape or portrait.
            var a4 = PaperPresets["A4"];
            return orientation == "portrait" ? (a4.ShortMm, a4.LongMm) : (a4.LongMm, a4.ShortMm);
        }

        private static bool PageSizeMatches(RhinoPageView page, double targetWMm, double targetHMm, double pageMm)
        {
            double actualWMm = page.PageWidth * pageMm;
            double actualHMm = page.PageHeight * pageMm;
            return Double.IsFinite(actualWMm) && Double.IsFinite(actualHMm) &&
                Math.Abs(actualWMm - targetWMm) <= 0.5 &&
                Math.Abs(actualHMm - targetHMm) <= 0.5;
        }

        private static bool TrySetPageSize(
            RhinoDoc doc, RhinoPageView page, double targetWMm, double targetHMm, double pageMm, bool applyDirectFirst)
        {
            double targetWidth = targetWMm / pageMm;
            double targetHeight = targetHMm / pageMm;
            if (applyDirectFirst)
            {
                page.PageWidth = targetWidth;
                page.PageHeight = targetHeight;
            }
            if (PageSizeMatches(page, targetWMm, targetHMm, pageMm))
                return true;

            if (!applyDirectFirst)
            {
                page.PageWidth = targetWidth;
                page.PageHeight = targetHeight;
                if (PageSizeMatches(page, targetWMm, targetHMm, pageMm))
                    return true;
            }

            doc.Views.ActiveView = page;
            page.SetPageAsActive();
            page.PageWidth = targetWidth;
            page.PageHeight = targetHeight;
            doc.Views.Redraw();
            if (PageSizeMatches(page, targetWMm, targetHMm, pageMm))
                return true;

            // Some printer-backed Rhino 8 layouts accept PageWidth/PageHeight only after an active redraw.
            page.PageWidth = targetWidth;
            page.PageHeight = targetHeight;
            doc.Views.Redraw();
            return PageSizeMatches(page, targetWMm, targetHMm, pageMm);
        }

        private static void ApplyAndVerifyPageSize(
            RhinoDoc doc, RhinoPageView page, double targetWMm, double targetHMm, double pageMm, bool applyDirectFirst)
        {
            if (!TrySetPageSize(doc, page, targetWMm, targetHMm, pageMm, applyDirectFirst))
            {
                double actualWMm = page.PageWidth * pageMm;
                double actualHMm = page.PageHeight * pageMm;
                throw new InvalidOperationException(
                    $"Rhino did not apply the requested layout dimensions (expected {targetWMm:0.###}x{targetHMm:0.###} mm, got {actualWMm:0.###}x{actualHMm:0.###} mm).");
            }
        }

        private static RhinoPageView TryCreateLayoutDirectOrDuplicate(
            RhinoDoc doc, RhinoView previousView, string targetName, double wMm, double hMm, double pageMm,
            ref RhinoPageView createdPage, out double mismatchedWMm, out double mismatchedHMm)
        {
            var page = doc.Views.AddPageView(targetName, wMm / pageMm, hMm / pageMm);
            if (page == null)
                throw new InvalidOperationException("Rhino could not create the layout.");
            createdPage = page;
            if (TrySetPageSize(doc, page, wMm, hMm, pageMm, applyDirectFirst: false))
            {
                mismatchedWMm = page.PageWidth * pageMm;
                mismatchedHMm = page.PageHeight * pageMm;
                return page;
            }

            mismatchedWMm = page.PageWidth * pageMm;
            mismatchedHMm = page.PageHeight * pageMm;
            ActivateFallbackViewBeforeClose(doc, page, previousView);
            if (!page.Close())
                throw new InvalidOperationException("Rhino created a layout with mismatched dimensions and could not close it.");
            createdPage = null;

            // (a) Duplicate an existing layout in this document that already has the target paper size.
            var matchingExisting = Pages(doc).FirstOrDefault(p => PageSizeMatches(p, wMm, hMm, pageMm));
            if (matchingExisting != null)
            {
                var duplicated = matchingExisting.Duplicate(false);
                if (duplicated != null)
                {
                    createdPage = duplicated;
                    duplicated.PageName = targetName;
                    if (PageSizeMatches(duplicated, wMm, hMm, pageMm) ||
                        TrySetPageSize(doc, duplicated, wMm, hMm, pageMm, applyDirectFirst: false))
                    {
                        return duplicated;
                    }
                    mismatchedWMm = duplicated.PageWidth * pageMm;
                    mismatchedHMm = duplicated.PageHeight * pageMm;
                    ActivateFallbackViewBeforeClose(doc, duplicated, previousView);
                    if (!duplicated.Close())
                        throw new InvalidOperationException("Rhino duplicated a layout with mismatched dimensions and could not close it.");
                    createdPage = null;
                }
            }
            return null;
        }

        private static RhinoPageView TryImportCleanSeedLayout(
            RhinoDoc doc, RhinoView previousView, string targetName, double wMm, double hMm, double pageMm,
            ref RhinoPageView createdPage, ref double mismatchedWMm, ref double mismatchedHMm, out string diagnostic)
        {
            // Must run OUTSIDE an active BeginUndoRecord so RhinoApp.RunScript("_-ImportLayout") is never blocked by Undo scope.
            // Never fall back to interactive _-Layout macro (which can hang Rhino at Width/Height prompt).
            // Generate a clean temporary seed .3dm via RhinoDoc.CreateHeadless(null) at runtime so no static .3dm is embedded.
            diagnostic = null;
            string seedPath = null;
            try
            {
                seedPath = Path.Combine(Path.GetTempPath(), $"rb-layout-seed-{Guid.NewGuid():N}.3dm");
                using (var headless = RhinoDoc.CreateHeadless(null))
                {
                    if (headless == null)
                    {
                        diagnostic = "RhinoDoc.CreateHeadless(null) returned null.";
                        return null;
                    }
                    headless.PageUnitSystem = doc.PageUnitSystem;
                    var seedPage = headless.Views.AddPageView("_RhinoBeyondSeedLayout", wMm / pageMm, hMm / pageMm);
                    if (seedPage == null)
                    {
                        diagnostic = "Could not add seed layout page to headless document.";
                        return null;
                    }
                    var writeOptions = new Rhino.FileIO.FileWriteOptions
                    {
                        SuppressDialogBoxes = true,
                        SuppressAllInput = true,
                        UpdateDocumentPath = false
                    };
                    if (!headless.Write3dmFile(seedPath, writeOptions) || !File.Exists(seedPath))
                    {
                        diagnostic = "Failed to write temporary headless seed layout .3dm.";
                        return null;
                    }
                }

                var beforeIds = new HashSet<Guid>(Pages(doc).Select(p => p.MainViewport.Id));
                string escapedPath = seedPath.Replace("\"", "\"\"");
                bool scriptOk = RhinoApp.RunScript($"_-ImportLayout \"{escapedPath}\" 1 _EnterEnd", false);

                var newPages = Pages(doc).Where(p => !beforeIds.Contains(p.MainViewport.Id)).ToArray();
                var importedPage = newPages.FirstOrDefault(
                        p => String.Equals(p.PageName, "_RhinoBeyondSeedLayout", StringComparison.OrdinalIgnoreCase))
                    ?? (newPages.Length == 1 ? newPages[0] : null);
                if (importedPage != null)
                {
                    createdPage = importedPage;
                    importedPage.PageName = targetName;
                    if (PageSizeMatches(importedPage, wMm, hMm, pageMm) ||
                        TrySetPageSize(doc, importedPage, wMm, hMm, pageMm, applyDirectFirst: true))
                    {
                        return importedPage;
                    }
                    mismatchedWMm = importedPage.PageWidth * pageMm;
                    mismatchedHMm = importedPage.PageHeight * pageMm;
                    diagnostic = $"Imported seed layout remained {mismatchedWMm:0.###}x{mismatchedHMm:0.###} mm (scriptOk={scriptOk}).";
                }
                else
                {
                    diagnostic = $"_-ImportLayout produced {newPages.Length} new pages (scriptOk={scriptOk}).";
                }

                foreach (var leftover in newPages)
                {
                    ActivateFallbackViewBeforeClose(doc, leftover, previousView);
                    leftover.Close();
                }
                createdPage = null;
                return null;
            }
            catch (Exception ex)
            {
                diagnostic = $"Clean seed layout import failed: {ex.Message}";
                return null;
            }
            finally
            {
                if (seedPath != null && File.Exists(seedPath))
                {
                    try { File.Delete(seedPath); }
                    catch { /* Best-effort cleanup of temp seed file. */ }
                }
            }
        }

        private static int MigratePageElementsToNewLayout(
            RhinoDoc doc, RhinoPageView oldPage, RhinoPageView newPage, double pageMm)
        {
            var oldPageVpId = oldPage.MainViewport.Id;
            var newPageVpId = newPage.MainViewport.Id;
            var allClips = AllClippingPlanes(doc);
            int migrated = 0;

            foreach (var oldDetail in (oldPage.GetDetailViews() ?? Array.Empty<DetailViewObject>()).ToArray())
            {
                if (oldDetail == null || oldDetail.IsDeleted || oldDetail.DetailGeometry == null || oldDetail.Viewport == null)
                    continue;
                var box = oldDetail.DetailGeometry.GetBoundingBox(true);
                if (!box.IsValid || box.Max.X <= box.Min.X || box.Max.Y <= box.Min.Y)
                    continue;
                var newDetail = newPage.AddDetailView(
                    oldDetail.Name ?? "",
                    new Point2d(box.Min.X, box.Min.Y),
                    new Point2d(box.Max.X, box.Max.Y),
                    DefinedViewportProjection.Top);
                if (newDetail == null)
                    throw new InvalidOperationException($"Could not migrate detail '{oldDetail.Name ?? oldDetail.Id.ToString("D")}' to resized layout.");
                var newDetailId = newDetail.Id;
                var oldVp = oldDetail.Viewport;
                var oldGeom = oldDetail.DetailGeometry;

                newDetail.Viewport.SetViewProjection(new ViewportInfo(oldVp), true);
                if (oldVp.DisplayMode != null)
                    newDetail.Viewport.DisplayMode = oldVp.DisplayMode;
                newDetail.CommitViewportChanges();
                newDetail = doc.Objects.FindId(newDetailId) as DetailViewObject ?? newDetail;

                if (oldGeom.IsParallelProjection && Double.IsFinite(oldGeom.PageToModelRatio) && oldGeom.PageToModelRatio > 0)
                {
                    newDetail.DetailGeometry.SetScale(1.0 / oldGeom.PageToModelRatio, doc.ModelUnitSystem, 1.0, doc.PageUnitSystem);
                }
                newDetail.DetailGeometry.IsProjectionLocked = oldGeom.IsProjectionLocked;
                newDetail.Attributes.LayerIndex = oldDetail.Attributes.LayerIndex;
                newDetail.CommitChanges();
                newDetail = doc.Objects.FindId(newDetailId) as DetailViewObject ?? newDetail;

                var clipIds = new HashSet<Guid>(
                    allClips.Where(c => !c.IsReference && DocumentObservation.ClipsViewport(c, oldVp)).Select(c => c.Id));
                if (clipIds.Count > 0)
                    ApplyClippingPlanes(doc, newDetail, clipIds);
                migrated++;
            }

            var pageSettings = new ObjectEnumeratorSettings
            {
                NormalObjects = true,
                HiddenObjects = true,
                LockedObjects = true,
                ReferenceObjects = false,
                DeletedObjects = false,
                IdefObjects = false
            };
            foreach (var obj in doc.Objects.GetObjectList(pageSettings).ToArray())
            {
                if (obj == null || obj.IsDeleted || obj is DetailViewObject)
                    continue;
                if (obj.Attributes.Space != ActiveSpace.PageSpace || obj.Attributes.ViewportId != oldPageVpId)
                    continue;
                var copy = obj.DuplicateGeometry();
                if (copy == null)
                    continue;
                var attrs = obj.Attributes.Duplicate();
                attrs.ViewportId = newPageVpId;
                doc.Objects.Add(copy, attrs);
                migrated++;
            }
            return migrated;
        }

        private static void ActivateFallbackViewBeforeClose(RhinoDoc doc, RhinoPageView closingPage, RhinoView preferredView = null)
        {
            if (doc.Views.ActiveView?.MainViewport?.Id != closingPage.MainViewport.Id)
                return;
            RhinoView fallback = null;
            if (preferredView != null && preferredView.MainViewport?.Id != closingPage.MainViewport.Id &&
                doc.Views.GetViewList(ViewTypeFilter.Model | ViewTypeFilter.Page)
                    .Any(v => v.MainViewport.Id == preferredView.MainViewport.Id))
            {
                fallback = preferredView;
            }
            fallback ??= doc.Views.GetViewList(ViewTypeFilter.Model).FirstOrDefault()
                ?? (RhinoView)Pages(doc).FirstOrDefault(p => p.MainViewport.Id != closingPage.MainViewport.Id);
            if (fallback != null)
                doc.Views.ActiveView = fallback;
        }

        private static string RollbackLayoutMutation(
            RhinoDoc doc, RhinoView previousView, RhinoPageView createdPage, RhinoPageView targetPage,
            string oldName, double oldWidth, double oldHeight)
        {
            try
            {
                if (createdPage != null)
                {
                    ActivateFallbackViewBeforeClose(doc, createdPage, previousView);
                    if (!createdPage.Close())
                        return "Layout rollback could not close the newly created page.";
                }
                else if (targetPage != null && oldName != null)
                {
                    targetPage.PageName = oldName;
                    targetPage.PageWidth = oldWidth;
                    targetPage.PageHeight = oldHeight;
                }
                return null;
            }
            catch (Exception recovery)
            {
                RhinoApp.WriteLine("LayoutManagement recovery error: " + recovery.Message);
                return "Layout rollback failed: " + recovery.Message;
            }
        }

        private static JObject LayoutSummary(Guid id, string name, double widthMm, double heightMm) => new JObject
        {
            ["layout_id"] = id.ToString(),
            ["layout_name"] = name,
            ["width_mm"] = widthMm,
            ["height_mm"] = heightMm,
            ["orientation"] = widthMm >= heightMm ? "landscape" : "portrait"
        };

        public static JObject ManageLayout(RhinoDoc doc, JObject request)
        {
            bool started = false;
            RhinoView previousView = null;
            RhinoPageView createdPage = null;
            RhinoPageView targetPage = null;
            string oldName = null;
            double oldWidth = 0, oldHeight = 0;
            try
            {
                ValidateDocument(doc, request, LayoutFields);
                double pageMm = UnitMm(doc.PageUnitSystem);
                string operation = OptionalText(request, "operation");
                if (operation != "create" && operation != "update" && operation != "delete")
                    throw new ArgumentException("operation must be create, update or delete.");

                string layoutIdText = OptionalText(request, "layout_id");
                string layoutName = OptionalText(request, "layout_name");
                string newName = OptionalText(request, "new_name");
                string preset = OptionalText(request, "paper_preset");
                string orientation = OptionalText(request, "orientation");
                double? widthMm = OptionalPositiveNumber(request, "width_mm");
                double? heightMm = OptionalPositiveNumber(request, "height_mm");

                previousView = doc.Views.ActiveView;

                if (operation == "create")
                {
                    if (!String.IsNullOrWhiteSpace(layoutIdText))
                        throw new ArgumentException("Do not pass layout_id when creating a layout.");
                    string targetName = !String.IsNullOrWhiteSpace(newName) ? newName : layoutName;
                    if (String.IsNullOrWhiteSpace(targetName))
                        throw new ArgumentException("layout_name is required when creating a layout.");
                    if (Pages(doc).Any(p => String.Equals(p.PageName, targetName, StringComparison.OrdinalIgnoreCase)))
                        throw new ArgumentException("Another layout already uses this name: " + targetName);
                    var (wMm, hMm) = ResolvePaperSize(preset, orientation, widthMm, heightMm, null, null);
                    if (!Double.IsFinite(wMm / pageMm) || !Double.IsFinite(hMm / pageMm))
                        throw new ArgumentException("Paper dimensions exceed the document's coordinate range.");

                    double mismatchedWMm = 0, mismatchedHMm = 0;
                    var response = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                    {
                        started = true;
                        var page = TryCreateLayoutDirectOrDuplicate(
                            doc, previousView, targetName, wMm, hMm, pageMm, ref createdPage,
                            out mismatchedWMm, out mismatchedHMm);
                        if (page == null)
                            return new JObject { ["_needs_seed_import"] = true };
                        return LayoutSummary(page.MainViewport.Id, page.PageName, page.PageWidth * pageMm, page.PageHeight * pageMm);
                    }));
                    bool needsSeedImport = (string)response["status"] == "success"
                        && response["result_error"] == null
                        && response["result"] is JObject resObj
                        && resObj["_needs_seed_import"]?.Type == JTokenType.Boolean
                        && (bool)resObj["_needs_seed_import"];
                    if (needsSeedImport)
                    {
                        // Run _-ImportLayout outside BeginUndoRecord so Rhino 8 does not block or break Undo ownership.
                        var imported = TryImportCleanSeedLayout(
                            doc, previousView, targetName, wMm, hMm, pageMm,
                            ref createdPage, ref mismatchedWMm, ref mismatchedHMm, out string seedDiagnostic);
                        if (imported != null)
                        {
                            doc.Views.Redraw();
                            return new JObject
                            {
                                ["status"] = "success",
                                ["result"] = LayoutSummary(
                                    imported.MainViewport.Id, imported.PageName,
                                    imported.PageWidth * pageMm, imported.PageHeight * pageMm)
                            };
                        }
                        string detail = String.IsNullOrEmpty(seedDiagnostic) ? "" : $" ({seedDiagnostic})";
                        return new JObject
                        {
                            ["status"] = "error",
                            ["error_code"] = "layout_management_error",
                            ["message"] = $"Rhino did not apply the requested layout dimensions (expected {wMm:0.###}x{hMm:0.###} mm, got {mismatchedWMm:0.###}x{mismatchedHMm:0.###} mm).{detail}",
                            ["mutation_state"] = "not_started"
                        };
                    }
                    if ((string)response["status"] != "success" || response["result_error"] != null)
                    {
                        string rollbackError = started
                            ? RollbackLayoutMutation(doc, previousView, createdPage, targetPage, oldName, oldWidth, oldHeight)
                            : null;
                        if (!String.IsNullOrEmpty(rollbackError))
                            response["message"] = (((string)response["message"] ?? "") + " " + rollbackError).Trim();
                        response["mutation_state"] = started ? "unknown" : "not_started";
                    }
                    return response;
                }

                targetPage = ResolveLayout(doc, layoutIdText, layoutName);
                if (operation == "delete")
                {
                    var captured = LayoutSummary(
                        targetPage.MainViewport.Id,
                        targetPage.PageName,
                        targetPage.PageWidth * pageMm,
                        targetPage.PageHeight * pageMm);
                    if (previousView?.MainViewport?.Id == targetPage.MainViewport.Id)
                    {
                        previousView = doc.Views.GetViewList(ViewTypeFilter.Model).FirstOrDefault();
                    }
                    var response = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                    {
                        started = true;
                        ActivateFallbackViewBeforeClose(doc, targetPage);
                        if (!targetPage.Close())
                            throw new InvalidOperationException("Rhino could not close the layout.");
                        return captured;
                    }));
                    if ((string)response["status"] != "success" || response["result_error"] != null)
                    {
                        response["mutation_state"] = started ? "unknown" : "not_started";
                    }
                    return response;
                }

                // operation == "update"
                if (String.IsNullOrWhiteSpace(newName) && String.IsNullOrEmpty(preset) &&
                    String.IsNullOrEmpty(orientation) && !widthMm.HasValue && !heightMm.HasValue)
                    throw new ArgumentException("Specify at least one property to update on the layout.");
                if (!String.IsNullOrWhiteSpace(newName) && Pages(doc).Any(p =>
                    p.MainViewport.Id != targetPage.MainViewport.Id &&
                    String.Equals(p.PageName, newName, StringComparison.OrdinalIgnoreCase)))
                    throw new ArgumentException("Another layout already uses this name: " + newName);

                oldName = targetPage.PageName;
                oldWidth = targetPage.PageWidth;
                oldHeight = targetPage.PageHeight;
                var (newWMm, newHMm) = ResolvePaperSize(
                    preset, orientation, widthMm, heightMm,
                    oldWidth * pageMm, oldHeight * pageMm);
                if (!Double.IsFinite(newWMm / pageMm) || !Double.IsFinite(newHMm / pageMm))
                    throw new ArgumentException("Paper dimensions exceed the document's coordinate range.");

                string targetFinalName = !String.IsNullOrWhiteSpace(newName) ? newName : oldName;
                bool sizeChanged = Math.Abs(newWMm - oldWidth * pageMm) > 0.5 || Math.Abs(newHMm - oldHeight * pageMm) > 0.5;
                var updateResponse = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                {
                    started = true;
                    if (!String.IsNullOrWhiteSpace(newName))
                        targetPage.PageName = newName;
                    if (sizeChanged && !TrySetPageSize(doc, targetPage, newWMm, newHMm, pageMm, applyDirectFirst: true))
                        return new JObject { ["_needs_seed_replace"] = true };
                    return LayoutSummary(
                        targetPage.MainViewport.Id,
                        targetPage.PageName,
                        targetPage.PageWidth * pageMm,
                        targetPage.PageHeight * pageMm);
                }));
                bool needsSeedReplace = (string)updateResponse["status"] == "success"
                    && updateResponse["result_error"] == null
                    && updateResponse["result"] is JObject updObj
                    && updObj["_needs_seed_replace"]?.Type == JTokenType.Boolean
                    && (bool)updObj["_needs_seed_replace"];
                if (needsSeedReplace)
                {
                    double mismatchedWMm = targetPage.PageWidth * pageMm;
                    double mismatchedHMm = targetPage.PageHeight * pageMm;
                    string tempSeedName = $"__rb_resize_{Guid.NewGuid():N}";
                    var replacement = TryImportCleanSeedLayout(
                        doc, previousView, tempSeedName, newWMm, newHMm, pageMm,
                        ref createdPage, ref mismatchedWMm, ref mismatchedHMm, out string seedDiagnostic);
                    if (replacement == null)
                    {
                        targetPage.PageName = oldName;
                        string detail = String.IsNullOrEmpty(seedDiagnostic) ? "" : $" ({seedDiagnostic})";
                        return new JObject
                        {
                            ["status"] = "error",
                            ["error_code"] = "layout_management_error",
                            ["message"] = $"Rhino did not apply the requested layout dimensions (expected {newWMm:0.###}x{newHMm:0.###} mm, got {mismatchedWMm:0.###}x{mismatchedHMm:0.###} mm).{detail}",
                            ["mutation_state"] = "not_started"
                        };
                    }
                    try
                    {
                        MigratePageElementsToNewLayout(doc, targetPage, replacement, pageMm);
                        ActivateFallbackViewBeforeClose(doc, targetPage, replacement);
                        if (!targetPage.Close())
                            throw new InvalidOperationException("Could not close old locked layout after migrating elements.");
                        replacement.PageName = targetFinalName;
                        doc.Views.Redraw();
                        return new JObject
                        {
                            ["status"] = "success",
                            ["result"] = LayoutSummary(
                                replacement.MainViewport.Id, replacement.PageName,
                                replacement.PageWidth * pageMm, replacement.PageHeight * pageMm)
                        };
                    }
                    catch (Exception migrateEx)
                    {
                        ActivateFallbackViewBeforeClose(doc, replacement, previousView);
                        try { replacement.Close(); } catch { }
                        createdPage = null;
                        try { targetPage.PageName = oldName; } catch { }
                        return new JObject
                        {
                            ["status"] = "error",
                            ["error_code"] = "layout_management_error",
                            ["message"] = $"Layout resize seed replacement failed cleanly without closing the original layout: {migrateEx.Message}",
                            ["mutation_state"] = "not_started"
                        };
                    }
                }
                if ((string)updateResponse["status"] != "success" || updateResponse["result_error"] != null)
                {
                    string rollbackError = started
                        ? RollbackLayoutMutation(doc, previousView, createdPage, targetPage, oldName, oldWidth, oldHeight)
                        : null;
                    if (!String.IsNullOrEmpty(rollbackError))
                        updateResponse["message"] = (((string)updateResponse["message"] ?? "") + " " + rollbackError).Trim();
                    updateResponse["mutation_state"] = started ? "unknown" : "not_started";
                }
                return updateResponse;
            }
            catch (Exception error)
            {
                if (started)
                {
                    RollbackLayoutMutation(doc, previousView, createdPage, targetPage, oldName, oldWidth, oldHeight);
                }
                return new JObject
                {
                    ["status"] = "error",
                    ["error_code"] = "layout_management_error",
                    ["message"] = error.Message,
                    ["mutation_state"] = started ? "unknown" : "not_started"
                };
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
                    catch (Exception error)
                    {
                        RhinoApp.WriteLine("LayoutManagement view restoration: " + error.Message);
                    }
                }
            }
        }

        private static double[] ParseBoundsMm(JObject request)
        {
            var token = request["bounds_mm"];
            if (token == null || token.Type == JTokenType.Null) return null;
            if (!(token is JArray array) || array.Count != 4)
                throw new ArgumentException("bounds_mm must be [x_min, y_min, x_max, y_max].");
            var values = new double[4];
            for (int i = 0; i < 4; i++)
            {
                var item = array[i];
                if (item.Type != JTokenType.Float && item.Type != JTokenType.Integer)
                    throw new ArgumentException("bounds_mm must contain finite numbers.");
                values[i] = (double)item;
                if (!Double.IsFinite(values[i]))
                    throw new ArgumentException("bounds_mm must contain finite numbers.");
            }
            if (values[2] <= values[0] || values[3] <= values[1])
                throw new ArgumentException("bounds_mm requires x_max > x_min and y_max > y_min.");
            return values;
        }

        private static ViewInfo ResolveNamedView(RhinoDoc doc, string namedView)
        {
            if (String.IsNullOrWhiteSpace(namedView)) return null;
            var views = doc.NamedViews.ToArray();
            if (Guid.TryParse(namedView, out var id) && id != Guid.Empty)
            {
                var byId = views.FirstOrDefault(v => v.NamedViewId == id);
                if (byId != null) return byId;
            }
            var matches = views.Where(v => String.Equals(v.Name, namedView, StringComparison.OrdinalIgnoreCase)).ToArray();
            if (matches.Length == 1) return matches[0];
            if (matches.Length > 1)
                throw new ArgumentException("Multiple named views match that name; use its ID from inspect_03.");
            throw new ArgumentException("Named view not found: " + namedView);
        }

        private static DisplayModeDescription ResolveDisplayMode(string name)
        {
            if (String.IsNullOrWhiteSpace(name)) return null;
            var mode = DisplayModeMenu.Resolve(name);
            if (mode == null)
                throw new ArgumentException("Display mode is missing or ambiguous; use a GUID or name from display_modes.");
            if (mode.DisplayAttributes.RealtimeDisplayId != Guid.Empty)
                throw new ArgumentException("Realtime display mode changes require asynchronous rendering; choose a raster mode.");
            return mode;
        }

        private static HashSet<Guid> ResolveClippingPlanes(RhinoDoc doc, JObject request, out bool hasClippingArg)
        {
            var token = request["clipping_plane_ids"];
            if (token == null || token.Type == JTokenType.Null)
            {
                hasClippingArg = false;
                return null;
            }
            if (!(token is JArray array))
                throw new ArgumentException("clipping_plane_ids must be an array of GUID strings.");
            hasClippingArg = true;
            var ids = new HashSet<Guid>();
            foreach (var item in array)
            {
                if (item.Type != JTokenType.String || !Guid.TryParse((string)item, out var guid) || guid == Guid.Empty)
                    throw new ArgumentException("Each clipping_plane_id must be a nonempty GUID string.");
                var obj = doc.Objects.FindId(guid);
                if (!(obj is ClippingPlaneObject) || obj.IsDeleted || obj.Attributes.IsInstanceDefinitionObject)
                    throw new ArgumentException("Clipping plane GUID does not identify a live clipping plane: " + guid);
                ids.Add(guid);
            }
            return ids;
        }

        private static List<ClippingPlaneObject> AllClippingPlanes(RhinoDoc doc)
        {
            var settings = new ObjectEnumeratorSettings
            {
                NormalObjects = true,
                HiddenObjects = true,
                LockedObjects = true,
                ReferenceObjects = true,
                DeletedObjects = false,
                IdefObjects = false
            };
            return doc.Objects.GetObjectList(settings).OfType<ClippingPlaneObject>()
                .Where(c => c != null && !c.IsDeleted).ToList();
        }

        private static List<Guid> ApplyClippingPlanes(RhinoDoc doc, DetailViewObject detail, HashSet<Guid> desiredIds)
        {
            var vp = detail.Viewport;
            var skippedReferenceIds = new List<Guid>();
            foreach (var clip in AllClippingPlanes(doc))
            {
                bool want = desiredIds.Contains(clip.Id);
                bool has = DocumentObservation.ClipsViewport(clip, vp);
                if (want == has)
                    continue;
                if (clip.IsReference)
                {
                    skippedReferenceIds.Add(clip.Id);
                    continue;
                }
                if (want)
                {
                    if (!clip.AddClipViewport(vp, true) && !DocumentObservation.ClipsViewport(clip, vp))
                        throw new InvalidOperationException("Could not add clipping plane " + clip.Id + " to detail.");
                }
                else
                {
                    if (!clip.RemoveClipViewport(vp, true) && DocumentObservation.ClipsViewport(clip, vp))
                        throw new InvalidOperationException("Could not remove clipping plane " + clip.Id + " from detail.");
                }
            }
            return skippedReferenceIds;
        }

        private static DetailViewObject ApplyDetailLockState(
            RhinoDoc doc, DetailViewObject detail, Guid detailId, bool targetLocked)
        {
            if (detail.DetailGeometry.IsProjectionLocked == targetLocked)
                return detail;
            detail.DetailGeometry.IsProjectionLocked = targetLocked;
            bool committed = detail.CommitChanges();
            var refreshed = doc.Objects.FindId(detailId) as DetailViewObject;
            if (!committed && (refreshed == null || refreshed.DetailGeometry.IsProjectionLocked != targetLocked))
                throw new InvalidOperationException("Could not commit detail lock state.");
            return refreshed ?? detail;
        }

        private static DetailViewObject RequireDetail(RhinoDoc doc, RhinoPageView page, string detailIdText)
        {
            if (String.IsNullOrWhiteSpace(detailIdText) || !Guid.TryParse(detailIdText, out var detailId) || detailId == Guid.Empty)
                throw new ArgumentException("detail_id must be a valid nonempty GUID.");
            var detail = doc.Objects.FindId(detailId) as DetailViewObject;
            if (detail == null || detail.IsDeleted || detail.IsReference ||
                !page.GetDetailViews().Any(d => d.Id == detailId))
                throw new ArgumentException("The requested detail_id was not found on layout " + page.PageName);
            return detail;
        }

        private static JObject DetailResult(
            RhinoDoc doc, RhinoPageView page, DetailViewObject detail, double pageMm,
            IReadOnlyList<Guid> skippedClippingPlaneIds = null)
        {
            var info = DocumentObservation.DescribeDetail(detail, pageMm, AllClippingPlanes(doc));
            info["layout_id"] = page.MainViewport.Id.ToString();
            info["layout_name"] = page.PageName;
            if (skippedClippingPlaneIds != null && skippedClippingPlaneIds.Count > 0)
            {
                info["warnings"] = new JArray(skippedClippingPlaneIds.Select(id =>
                    $"Skipped worksession reference clipping plane {id} because reference objects cannot be modified in the host document."));
            }
            return info;
        }

        public static JObject ManageDetail(RhinoDoc doc, JObject request)
        {
            bool started = false;
            RhinoView previousView = null;
            try
            {
                ValidateDocument(doc, request, DetailFields);
                double modelMm = UnitMm(doc.ModelUnitSystem);
                double pageMm = UnitMm(doc.PageUnitSystem);
                string operation = OptionalText(request, "operation");
                if (operation != "create" && operation != "update" && operation != "delete")
                    throw new ArgumentException("operation must be create, update or delete.");

                var page = ResolveLayoutTarget(doc, OptionalText(request, "layout_target"));
                string detailIdText = OptionalText(request, "detail_id");
                double[] boundsMm = ParseBoundsMm(request);
                double? scale = OptionalPositiveNumber(request, "scale");
                string namedViewText = OptionalText(request, "named_view");
                string displayModeText = OptionalText(request, "display_mode");
                var desiredClips = ResolveClippingPlanes(doc, request, out bool hasClips);
                bool? locked = OptionalBoolean(request, "locked");

                var viewInfo = ResolveNamedView(doc, namedViewText);
                var displayMode = ResolveDisplayMode(displayModeText);
                string defaultDisplayModeApplied = null;
                string defaultDisplayModeWarning = null;
                if (operation == "create" && displayMode == null && String.IsNullOrWhiteSpace(displayModeText) && hasClips && desiredClips.Count > 0)
                {
                    var agentSection = DisplayModeMenu.Resolve("AGENT_Section");
                    if (agentSection != null && agentSection.DisplayAttributes.RealtimeDisplayId == Guid.Empty)
                    {
                        displayMode = agentSection;
                        defaultDisplayModeApplied = "AGENT_Section";
                    }
                    else
                    {
                        defaultDisplayModeWarning = "AGENT_Section display mode is not installed in this Rhino; clipping detail kept Rhino default display mode.";
                    }
                }
                previousView = doc.Views.ActiveView;

                if (operation == "create")
                {
                    if (!String.IsNullOrWhiteSpace(detailIdText))
                        throw new ArgumentException("Do not pass detail_id when creating a detail.");
                    double pageW = page.PageWidth * pageMm;
                    double pageH = page.PageHeight * pageMm;
                    double[] targetBounds = boundsMm ?? (pageW > 2 * DefaultMarginMm && pageH > 2 * DefaultMarginMm
                        ? new[] { DefaultMarginMm, DefaultMarginMm, pageW - DefaultMarginMm, pageH - DefaultMarginMm }
                        : new[] { 0.0, 0.0, pageW, pageH });

                    var response = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                    {
                        started = true;
                        var detail = page.AddDetailView(
                            "",
                            new Point2d(targetBounds[0] / pageMm, targetBounds[1] / pageMm),
                            new Point2d(targetBounds[2] / pageMm, targetBounds[3] / pageMm),
                            DefinedViewportProjection.Top);
                        if (detail == null)
                            throw new InvalidOperationException("Rhino could not create the detail view.");
                        Guid detailId = detail.Id;

                        if (viewInfo != null)
                        {
                            if (!detail.Viewport.SetViewProjection(viewInfo.Viewport, true) || !detail.CommitViewportChanges())
                                throw new InvalidOperationException("Could not apply named view to detail.");
                            detail = doc.Objects.FindId(detailId) as DetailViewObject;
                        }
                        if (displayMode != null)
                        {
                            detail.Viewport.DisplayMode = displayMode;
                            if (!detail.CommitViewportChanges())
                                throw new InvalidOperationException("Could not commit detail display mode.");
                            DisplayModeMenu.VerifyApplied(detail.Viewport, displayMode);
                            detail = doc.Objects.FindId(detailId) as DetailViewObject;
                        }
                        if (scale.HasValue)
                        {
                            if (!detail.DetailGeometry.IsParallelProjection)
                                throw new ArgumentException("scale requires a parallel projection detail.");
                            if (!detail.DetailGeometry.SetScale(scale.Value / modelMm, doc.ModelUnitSystem, 1.0 / pageMm, doc.PageUnitSystem) ||
                                !detail.CommitChanges())
                                throw new InvalidOperationException("Could not set detail scale.");
                            detail = doc.Objects.FindId(detailId) as DetailViewObject;
                        }
                        IReadOnlyList<Guid> skippedClips = null;
                        if (hasClips)
                        {
                            skippedClips = ApplyClippingPlanes(doc, detail, desiredClips);
                            detail = doc.Objects.FindId(detailId) as DetailViewObject;
                        }
                        if (locked.HasValue)
                        {
                            detail = ApplyDetailLockState(doc, detail, detailId, locked.Value);
                        }
                        var detailRes = DetailResult(doc, page, detail, pageMm, skippedClips);
                        if (defaultDisplayModeApplied != null)
                            detailRes["default_display_mode_applied"] = defaultDisplayModeApplied;
                        if (defaultDisplayModeWarning != null)
                        {
                            var w = detailRes["warnings"] as JArray ?? new JArray();
                            w.Add(defaultDisplayModeWarning);
                            detailRes["warnings"] = w;
                        }
                        return detailRes;
                    }));
                    if ((string)response["status"] != "success" || response["result_error"] != null)
                    {
                        response["mutation_state"] = started ? "unknown" : "not_started";
                    }
                    return response;
                }

                var existing = RequireDetail(doc, page, detailIdText);
                if (operation == "delete")
                {
                    var captured = DetailResult(doc, page, existing, pageMm);
                    var response = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                    {
                        started = true;
                        if (!doc.Objects.Delete(existing, true))
                            throw new InvalidOperationException("Rhino could not delete the detail view.");
                        return captured;
                    }));
                    if ((string)response["status"] != "success" || response["result_error"] != null)
                    {
                        response["mutation_state"] = started ? "unknown" : "not_started";
                    }
                    return response;
                }

                // operation == "update"
                if (boundsMm == null && !scale.HasValue && viewInfo == null &&
                    displayMode == null && !hasClips && !locked.HasValue)
                    throw new ArgumentException("Specify at least one property to update on the detail.");

                var updateResponse = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                {
                    started = true;
                    Guid detailId = existing.Id;
                    var detail = existing;
                    bool wasLocked = detail.DetailGeometry.IsProjectionLocked;
                    bool needsGeometryUnlock = wasLocked && (boundsMm != null || viewInfo != null || scale.HasValue);
                    if (needsGeometryUnlock)
                    {
                        detail.DetailGeometry.IsProjectionLocked = false;
                        if (!detail.CommitChanges())
                            throw new InvalidOperationException("Could not temporarily unlock detail for update.");
                        detail = doc.Objects.FindId(detailId) as DetailViewObject;
                    }
                    if (boundsMm != null)
                    {
                        var geometry = detail.DetailGeometry;
                        var oldBox = geometry.GetBoundingBox(true);
                        if (!oldBox.IsValid || oldBox.Max.X <= oldBox.Min.X || oldBox.Max.Y <= oldBox.Min.Y)
                            throw new InvalidOperationException("Detail has no valid paper boundary.");
                        double targetMinX = boundsMm[0] / pageMm;
                        double targetMinY = boundsMm[1] / pageMm;
                        double targetMaxX = boundsMm[2] / pageMm;
                        double targetMaxY = boundsMm[3] / pageMm;
                        const double boundaryTol = 1e-4;
                        bool sameBounds =
                            Math.Abs(oldBox.Min.X - targetMinX) <= boundaryTol &&
                            Math.Abs(oldBox.Min.Y - targetMinY) <= boundaryTol &&
                            Math.Abs(oldBox.Max.X - targetMaxX) <= boundaryTol &&
                            Math.Abs(oldBox.Max.Y - targetMaxY) <= boundaryTol;
                        if (!sameBounds)
                        {
                            var anchor = new Plane(oldBox.Min, Vector3d.ZAxis);
                            var size = Transform.Scale(anchor,
                                (targetMaxX - targetMinX) / (oldBox.Max.X - oldBox.Min.X),
                                (targetMaxY - targetMinY) / (oldBox.Max.Y - oldBox.Min.Y), 1.0);
                            var move = Transform.Translation(
                                targetMinX - oldBox.Min.X,
                                targetMinY - oldBox.Min.Y, -oldBox.Min.Z);
                            var xform = move * size;
                            Guid transformedId = doc.Objects.Transform(detailId, xform, true);
                            if (transformedId == Guid.Empty)
                            {
                                detail = doc.Objects.FindId(detailId) as DetailViewObject;
                                if (detail == null || !detail.DetailGeometry.Transform(xform) || !detail.CommitChanges())
                                    throw new InvalidOperationException("Could not resize the detail boundary.");
                            }
                            else
                            {
                                detailId = transformedId;
                            }
                            detail = doc.Objects.FindId(detailId) as DetailViewObject;
                            if (detail == null)
                                throw new InvalidOperationException("Detail disappeared after boundary resize.");
                            var newBox = detail.DetailGeometry.GetBoundingBox(true);
                            double verifyTol = Math.Max(1e-2, 0.05 / pageMm);
                            if (!newBox.IsValid ||
                                Math.Abs(newBox.Min.X - targetMinX) > verifyTol ||
                                Math.Abs(newBox.Min.Y - targetMinY) > verifyTol ||
                                Math.Abs(newBox.Max.X - targetMaxX) > verifyTol ||
                                Math.Abs(newBox.Max.Y - targetMaxY) > verifyTol)
                            {
                                throw new InvalidOperationException("Detail boundary resize did not reach the requested bounds.");
                            }
                        }
                    }
                    if (viewInfo != null)
                    {
                        if (!detail.Viewport.SetViewProjection(viewInfo.Viewport, true) || !detail.CommitViewportChanges())
                            throw new InvalidOperationException("Could not apply named view to detail.");
                        detail = doc.Objects.FindId(detailId) as DetailViewObject;
                    }
                    if (displayMode != null)
                    {
                        detail.Viewport.DisplayMode = displayMode;
                        if (!detail.CommitViewportChanges())
                            throw new InvalidOperationException("Could not commit detail display mode.");
                        DisplayModeMenu.VerifyApplied(detail.Viewport, displayMode);
                        detail = doc.Objects.FindId(detailId) as DetailViewObject;
                    }
                    if (scale.HasValue)
                    {
                        if (!detail.DetailGeometry.IsParallelProjection)
                            throw new ArgumentException("scale requires a parallel projection detail.");
                        if (!detail.DetailGeometry.SetScale(scale.Value / modelMm, doc.ModelUnitSystem, 1.0 / pageMm, doc.PageUnitSystem) ||
                            !detail.CommitChanges())
                            throw new InvalidOperationException("Could not set detail scale.");
                        detail = doc.Objects.FindId(detailId) as DetailViewObject;
                    }
                    IReadOnlyList<Guid> skippedClips = null;
                    if (hasClips)
                    {
                        skippedClips = ApplyClippingPlanes(doc, detail, desiredClips);
                        detail = doc.Objects.FindId(detailId) as DetailViewObject;
                    }
                    bool targetLocked = locked ?? wasLocked;
                    detail = ApplyDetailLockState(doc, detail, detailId, targetLocked);
                    return DetailResult(doc, page, detail, pageMm, skippedClips);
                }));
                if ((string)updateResponse["status"] != "success" || updateResponse["result_error"] != null)
                {
                    updateResponse["mutation_state"] = started ? "unknown" : "not_started";
                }
                return updateResponse;
            }
            catch (Exception error)
            {
                return new JObject
                {
                    ["status"] = "error",
                    ["error_code"] = "detail_management_error",
                    ["message"] = error.Message,
                    ["mutation_state"] = started ? "unknown" : "not_started"
                };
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
                    catch (Exception error)
                    {
                        RhinoApp.WriteLine("LayoutManagement view restoration: " + error.Message);
                    }
                }
            }
        }
    }
}
