using System;
using System.Drawing;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;

namespace RhinoAlmondBridge
{
    public static class NamedViewManagement
    {
        public static JObject Handle(RhinoDoc doc, JObject request)
        {
            bool started = false;
            try
            {
                if (request == null)
                    throw new ArgumentException("A save_named_view request is required.");
                ObjectObservation.ValidateDocument(doc, request);

                if (doc.IsHeadless || RhinoDoc.ActiveDoc?.RuntimeSerialNumber != doc.RuntimeSerialNumber)
                    return Error("unsupported_document", "Named View management requires the active non-headless Rhino document.", false);
                if (Rhino.Commands.Command.InCommand() || doc.UndoRecordingIsActive || doc.UndoActive || doc.RedoActive)
                    return Error("editing_context_unstable", "Finish the current command or Undo/Redo operation first.", false);

                var nameToken = request["name"];
                if (nameToken == null || nameToken.Type != JTokenType.String || string.IsNullOrWhiteSpace((string)nameToken))
                    throw new ArgumentException("name must be a non-empty string.");
                string name = ((string)nameToken).Trim();
                if (name.Length > 120)
                    throw new ArgumentException("name must be at most 120 characters.");

                bool overwrite = true;
                if (request["overwrite"] != null)
                {
                    if (request["overwrite"].Type != JTokenType.Boolean)
                        throw new ArgumentException("overwrite must be a boolean.");
                    overwrite = (bool)request["overwrite"];
                }

                bool delete = false;
                if (request["delete"] != null)
                {
                    if (request["delete"].Type != JTokenType.Boolean)
                        throw new ArgumentException("delete must be a boolean.");
                    delete = (bool)request["delete"];
                }

                string viewportText = string.Empty;
                if (request["viewport_id"] != null)
                {
                    if (request["viewport_id"].Type != JTokenType.String)
                        throw new ArgumentException("viewport_id must be a string.");
                    viewportText = ((string)request["viewport_id"]).Trim();
                }

                if (delete && viewportText.Length != 0)
                    throw new ArgumentException("viewport_id cannot be supplied when delete is true.");

                double? requestedAspect = null;
                var aspectToken = request["aspect_ratio"];
                if (aspectToken != null && aspectToken.Type != JTokenType.Null)
                {
                    if (delete)
                        throw new ArgumentException("aspect_ratio cannot be supplied when delete is true.");
                    if (aspectToken.Type != JTokenType.Float && aspectToken.Type != JTokenType.Integer)
                        throw new ArgumentException("aspect_ratio must be a positive finite number between 0.5 and 2.5.");
                    double val = aspectToken.Value<double>();
                    if (!double.IsFinite(val) || val < 0.5 || val > 2.5)
                        throw new ArgumentException("aspect_ratio must be between 0.5 and 2.5.");
                    requestedAspect = val;
                }

                var matches = Enumerable.Range(0, doc.NamedViews.Count)
                    .Select(i => (Index: i, Info: doc.NamedViews[i]))
                    .Where(item => string.Equals(item.Info.Name, name, StringComparison.OrdinalIgnoreCase))
                    .ToArray();

                if (matches.Length > 1)
                    return Error("ambiguous_named_view", $"Multiple Named Views match '{name}' ignoring case.", false);

                if (delete)
                {
                    if (matches.Length == 0)
                        return Error("named_view_not_found", $"Named View '{name}' was not found.", false);

                    var existing = matches[0];
                    Guid deletedId = existing.Info.NamedViewId;
                    string actualName = existing.Info.Name;
                    started = true;
                    if (!doc.NamedViews.Delete(existing.Index))
                        throw new InvalidOperationException($"Rhino could not delete Named View '{actualName}'.");

                    return new JObject
                    {
                        ["status"] = "success",
                        ["action"] = "deleted",
                        ["name"] = actualName,
                        ["named_view_id"] = deletedId.ToString("D"),
                        ["overwritten"] = false,
                        ["deleted"] = true,
                        ["mutation_applied"] = true,
                        ["requires_reconciliation"] = false,
                    };
                }

                RhinoViewport viewport = ResolveModelViewport(doc, viewportText);
                int srcW = viewport.Size.Width;
                int srcH = viewport.Size.Height;
                double srcAspect = (srcW > 0 && srcH > 0) ? (double)srcW / srcH : double.NaN;

                if (!requestedAspect.HasValue)
                {
                    if (srcW <= 0 || srcH <= 0)
                        return Error("invalid_viewport_size",
                            $"Active viewport has no positive pixel size ({srcW}x{srcH}). Pass explicit aspect_ratio (e.g. 1.414 for A4 landscape, 1.5, or 1.778) or restore the Rhino viewport pane.", false);
                    if (srcAspect < 0.5 || srcAspect > 2.5)
                        return Error("viewport_aspect_extreme",
                            $"Active viewport aspect ratio ({srcAspect:0.##}, {srcW}x{srcH}) is extreme (likely narrowed by docked panels). Pass explicit aspect_ratio (e.g. 1.414, 1.5, or 1.778) or widen the Rhino viewport before saving.", false);
                }

                bool existed = matches.Length == 1;
                if (existed && !overwrite)
                    return Error("named_view_exists", $"Named View '{matches[0].Info.Name}' already exists and overwrite is false.", false);

                started = true;
                if (existed)
                {
                    if (!doc.NamedViews.Delete(matches[0].Index))
                        throw new InvalidOperationException($"Rhino could not replace existing Named View '{matches[0].Info.Name}'.");
                }

                int addedIndex;
                int outW = srcW;
                int outH = srcH;
                double outAspect = srcAspect;
                if (requestedAspect.HasValue)
                {
                    double targetAspect = requestedAspect.Value;
                    const int LongSide = 1600;
                    if (targetAspect >= 1.0)
                    {
                        outW = LongSide;
                        outH = Math.Max(1, (int)Math.Round(LongSide / targetAspect));
                    }
                    else
                    {
                        outH = LongSide;
                        outW = Math.Max(1, (int)Math.Round(LongSide * targetAspect));
                    }
                    using (var projection = new ViewportInfo(viewport))
                    using (var tempViewport = new RhinoViewport(viewport))
                    {
                        projection.SetScreenPort(new Rectangle(0, 0, outW, outH));
                        projection.FrustumAspect = targetAspect;
                        tempViewport.Size = new Size(outW, outH);
                        tempViewport.SetViewProjection(projection, true);
                        tempViewport.Size = new Size(outW, outH);
                        using (var viewInfo = new ViewInfo(tempViewport) { Name = name })
                        {
                            addedIndex = doc.NamedViews.Add(viewInfo);
                        }
                    }
                    outAspect = targetAspect;
                }
                else
                {
                    addedIndex = doc.NamedViews.Add(name, viewport.Id);
                }
                if (addedIndex < 0 || addedIndex >= doc.NamedViews.Count)
                    throw new InvalidOperationException($"Rhino could not save Named View '{name}'.");

                var saved = doc.NamedViews[addedIndex];
                double savedAspect = saved.Viewport != null && double.IsFinite(saved.Viewport.FrustumAspect) && saved.Viewport.FrustumAspect > 0
                    ? Math.Round(saved.Viewport.FrustumAspect, 4)
                    : Math.Round(outAspect, 4);
                var result = new JObject
                {
                    ["status"] = "success",
                    ["action"] = existed ? "updated" : "created",
                    ["name"] = saved.Name,
                    ["named_view_id"] = saved.NamedViewId.ToString("D"),
                    ["viewport_id"] = viewport.Id.ToString("D"),
                    ["viewport_size"] = new JArray(outW, outH),
                    ["aspect_ratio"] = savedAspect,
                    ["overwritten"] = existed,
                    ["deleted"] = false,
                    ["mutation_applied"] = true,
                    ["requires_reconciliation"] = false,
                };
                if (requestedAspect.HasValue)
                    result["source_viewport_size"] = new JArray(srcW, srcH);
                return result;
            }
            catch (ArgumentException ex)
            {
                return Error("invalid_arguments", ex.Message, false);
            }
            catch (InvalidOperationException ex)
            {
                return Error("named_view_error", ex.Message, started ? (bool?)null : false);
            }
            catch (Exception ex)
            {
                return Error("named_view_error", ex.Message, started ? (bool?)null : false);
            }
        }

        private static RhinoViewport ResolveModelViewport(RhinoDoc doc, string viewportText)
        {
            if (viewportText.Length == 0)
            {
                var active = doc.Views.ActiveView;
                if (active == null || active is RhinoPageView || active.ActiveViewport == null || active.ActiveViewport.Id == Guid.Empty)
                    throw new ArgumentException("Activate a model viewport or specify viewport_id.");
                return active.ActiveViewport;
            }

            if (!Guid.TryParse(viewportText, out var vpId) || vpId == Guid.Empty)
                throw new ArgumentException("viewport_id must be a non-empty model viewport GUID.");

            foreach (var view in doc.Views.GetViewList(ViewTypeFilter.Model))
            {
                if (view is RhinoPageView)
                    continue;
                if (view.ActiveViewport != null && view.ActiveViewport.Id == vpId)
                    return view.ActiveViewport;
                if (view.MainViewport != null && view.MainViewport.Id == vpId)
                    return view.MainViewport;
            }
            throw new ArgumentException($"Model viewport not found: {vpId:D}");
        }

        private static JObject Error(string code, string message, bool? applied) => new JObject
        {
            ["status"] = "error",
            ["error_code"] = code,
            ["message"] = message,
            ["mutation_applied"] = applied.HasValue ? new JValue(applied.Value) : JValue.CreateNull(),
            ["requires_reconciliation"] = !applied.HasValue,
        };
    }
}
