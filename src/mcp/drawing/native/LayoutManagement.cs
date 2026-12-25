using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoAlmondBridge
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

            // Default for create when no preset/dimensions specified: A3 landscape or portrait.
            var a3 = PaperPresets["A3"];
            return orientation == "portrait" ? (a3.ShortMm, a3.LongMm) : (a3.LongMm, a3.ShortMm);
        }

        private static bool PageSizeMatches(RhinoPageView page, double targetWMm, double targetHMm, double pageMm)
        {
            double actualWMm = page.PageWidth * pageMm;
            double actualHMm = page.PageHeight * pageMm;
            return Double.IsFinite(actualWMm) && Double.IsFinite(actualHMm) &&
                Math.Abs(actualWMm - targetWMm) <= 0.5 &&
                Math.Abs(actualHMm - targetHMm) <= 0.5;
        }

        private static void ApplyAndVerifyPageSize(
            RhinoDoc doc, RhinoPageView page, double targetWMm, double targetHMm, double pageMm, bool applyDirectFirst)
        {
            double targetWidth = targetWMm / pageMm;
            double targetHeight = targetHMm / pageMm;
            if (applyDirectFirst)
            {
                page.PageWidth = targetWidth;
                page.PageHeight = targetHeight;
            }
            if (!PageSizeMatches(page, targetWMm, targetHMm, pageMm))
            {
                if (!applyDirectFirst)
                {
                    page.PageWidth = targetWidth;
                    page.PageHeight = targetHeight;
                }
                if (!PageSizeMatches(page, targetWMm, targetHMm, pageMm))
                {
                    doc.Views.ActiveView = page;
                    page.SetPageAsActive();
                    page.PageWidth = targetWidth;
                    page.PageHeight = targetHeight;
                }
            }
            if (!PageSizeMatches(page, targetWMm, targetHMm, pageMm))
            {
                double actualWMm = page.PageWidth * pageMm;
                double actualHMm = page.PageHeight * pageMm;
                throw new InvalidOperationException(
                    $"Rhino did not apply the requested layout dimensions (expected {targetWMm:0.###}x{targetHMm:0.###} mm, got {actualWMm:0.###}x{actualHMm:0.###} mm).");
            }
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

                    var response = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                    {
                        started = true;
                        var page = doc.Views.AddPageView(targetName, wMm / pageMm, hMm / pageMm);
                        if (page == null)
                            throw new InvalidOperationException("Rhino could not create the layout.");
                        createdPage = page;
                        ApplyAndVerifyPageSize(doc, page, wMm, hMm, pageMm, applyDirectFirst: false);
                        return LayoutSummary(page.MainViewport.Id, page.PageName, page.PageWidth * pageMm, page.PageHeight * pageMm);
                    }));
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

                var updateResponse = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                {
                    started = true;
                    if (!String.IsNullOrWhiteSpace(newName))
                        targetPage.PageName = newName;
                    ApplyAndVerifyPageSize(doc, targetPage, newWMm, newHMm, pageMm, applyDirectFirst: true);
                    return LayoutSummary(
                        targetPage.MainViewport.Id,
                        targetPage.PageName,
                        targetPage.PageWidth * pageMm,
                        targetPage.PageHeight * pageMm);
                }));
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
                        return DetailResult(doc, page, detail, pageMm, skippedClips);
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
                        var anchor = new Plane(oldBox.Min, Vector3d.ZAxis);
                        var size = Transform.Scale(anchor,
                            (boundsMm[2] - boundsMm[0]) / pageMm / (oldBox.Max.X - oldBox.Min.X),
                            (boundsMm[3] - boundsMm[1]) / pageMm / (oldBox.Max.Y - oldBox.Min.Y), 1.0);
                        var move = Transform.Translation(
                            boundsMm[0] / pageMm - oldBox.Min.X,
                            boundsMm[1] / pageMm - oldBox.Min.Y, -oldBox.Min.Z);
                        if (!geometry.Transform(move * size) || !detail.CommitChanges())
                            throw new InvalidOperationException("Could not resize the detail boundary.");
                        detail = doc.Objects.FindId(detailId) as DetailViewObject;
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
