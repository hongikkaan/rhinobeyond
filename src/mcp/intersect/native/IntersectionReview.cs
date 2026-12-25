using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Imaging;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using Newtonsoft.Json;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoAlmondBridge
{
    /// <summary>Context and native-Isolate captures of one live pair.</summary>
    public static class IntersectionReview
    {
        public static JObject Capture(RhinoDoc doc, JObject request)
        {
            bool started = false, isolationAttempted = false, isolated = false, restored = false;
            uint serial = 0;
            HashSet<Guid> hidden = null;
            bool duplicate = false;
            IntersectionAnalysis.Scope sa = null, sb = null;
            JObject answer = null, incomplete = null;
            try
            {
                ObjectObservation.ValidateDocument(doc, request);
                serial = doc.RuntimeSerialNumber;
                var view = doc.Views.ActiveView;
                if (doc.IsHeadless || doc.IsReadOnly || RhinoDoc.ActiveDoc?.RuntimeSerialNumber != serial ||
                    view == null || view is RhinoPageView)
                    throw new ArgumentException("Use the current writable document and a model viewport for comparison.");
                var editor = EditingContext.Observe(doc);
                if ((bool?)editor["stable"] != true || (string)editor["mode"] != "model")
                    throw new ArgumentException("Finish group/block editing before reviewing document objects.");
                if (view.ActiveViewport.DisplayMode.DisplayAttributes.RealtimeDisplayId != Guid.Empty)
                    throw new ArgumentException("Use a raster display mode for synchronized comparison captures.");
                var a = IntersectionAnalysis.ResolveHandle(doc, request["a"] as JObject, out sa);
                var b = IntersectionAnalysis.ResolveHandle(doc, request["b"] as JObject, out sb, (a, sa));
                if (a.Key == b.Key) throw new ArgumentException("Choose distinct occurrences.");
                string pairState = IntersectionAnalysis.PairState(doc, a, b);
                if ((string)request["pair_state"] != pairState)
                {
                    throw new ArgumentException("The pair changed before comparison; start a new review.");
                }
                ObjectObservation.ValidateUserText(request["user_text"]);
                ObjectObservation.ValidateUserDictionary(request["user_dictionary"]);
                var first = Describe(doc, a, request, out bool firstMatches);
                var second = Describe(doc, b, request, out bool secondMatches);
                if (!firstMatches && !secondMatches)
                    return new JObject { ["status"] = "success", ["filtered_out"] = true };
                using (var observed = IntersectionAnalysis.Observe(doc, a, b, identifyDuplicates: true))
                {
                    string status = (string)observed.Report["overlap"]?["status"];
                    duplicate = status == SolidIntersections.IdenticalGeometry;
                    if (status != "positive_volume" && !duplicate)
                    {
                        if (status == "unknown")
                            incomplete = new JObject { ["assessment"] = "incomplete",
                                ["failed_pairs"] = new JArray(observed.Report.DeepClone()), ["unsupported_objects"] = new JArray(),
                                ["tolerance_model_units"] = doc.ModelAbsoluteTolerance, ["document_units"] = doc.ModelUnitSystem.ToString() };
                        throw new ArgumentException("The current pair has no confirmed positive overlap; query again.");
                    }
                    first["number"] = duplicate ? 0 : 1;
                    second["number"] = duplicate ? 1 : 2;
                    bool referencesComplete = true;
                    if (duplicate)
                    {
                        var scenes = request["scene_references"] as JObject;
                        var records = ComponentSemanticRegistry.Snapshot(doc, request["registrations"] as JArray, out referencesComplete);
                        AddMembership(doc, a, first, scenes, records);
                        AddMembership(doc, b, second, scenes, records);
                    }
                    answer = new JObject { ["status"] = "success", ["objects"] = new JArray(first, second),
                        ["pair_kind"] = duplicate ? "duplicate" : "overlap",
                        ["pair_state"] = pairState,
                        ["overlap"] = observed.Report["overlap"].DeepClone(),
                        ["regions"] = observed.Report["regions"]?.DeepClone(),
                        ["warnings"] = new JArray("Block occurrences are shown as their whole top-level instances.") };
                    if (duplicate)
                    {
                        string metadataState = IntersectionAnalysis.DuplicateState(doc, a, b,
                            (JObject)first["direct_references"], (JObject)second["direct_references"]);
                        answer["duplicate_state"] = metadataState;
                        if (metadataState == null)
                        {
                            ((JArray)answer["warnings"]).Add("Duplicate metadata could not be verified. Skip this pair or inspect both objects before comparing again.");
                        }
                    }
                    if (!referencesComplete) { ((JArray)answer["warnings"]).Add("Some Holon references could not be verified."); }
                }
                var objectIds = new[] { a.RootId, b.RootId }.Distinct().ToArray();
                if (duplicate)
                {
                    var roots = objectIds.Select(id => doc.Objects.FindId(id)).ToArray();
                    objectIds = roots.Where(obj => obj.IsSelectable(true, false, false, false)).Select(obj => obj.Id).ToArray();
                    if (objectIds.Length == 0)
                    {
                        using var detail = DetachedDuplicateImage(doc, roots.Where(obj => obj.Visible).Select(obj => obj.Id).ToArray(), request);
                        var message = detail == null
                            ? "Neither occurrence can be isolated in the current document. Compare the object details or skip."
                            : "The occurrences cannot be selected. The right image shows the document-visible occurrence in a detached viewport.";
                        ((JArray)answer["warnings"]).Add(message);
                        answer["mutation_applied"] = false;
                        RenderComparison(answer, first, second, null, detail, true,
                            detail == null ? "Isolated image unavailable" : "Visible duplicate geometry");
                        return answer;
                    }
                    if (objectIds.Length < roots.Length)
                        ((JArray)answer["warnings"]).Add("Only the selectable occurrence was isolated. The comparison lists both objects.");
                }
                ((JArray)answer["warnings"]).Add("Markers show the compared geometry. Native Isolate can retain locked context; visibility is restored after capture.");
                hidden = Hidden(doc);
                var focus = ComponentOperations.FocusObjects(doc, objectIds, false);
                if ((string)focus["status"] != "success") return focus;
                started = true;
                AddFrameMargin(view.ActiveViewport);
                Guid viewportId = view.ActiveViewport.Id;
                var contextCamera = DocumentObservation.ImageViewState(view);
                using (var labels = new PairLabels(serial, viewportId, a.Bounds.Center, b.Bounds.Center, duplicate ? "0 / 1" : null))
                {
                    labels.Enabled = true;
                    doc.Views.Redraw();
                    CheckView(doc, serial, viewportId, contextCamera);
                    using (var context = duplicate ? null : Image(doc))
                    {
                        CheckView(doc, serial, viewportId, contextCamera);
                        isolationAttempted = true;
                        if (!RhinoApp.RunScript("_Isolate", false))
                            throw new InvalidOperationException("Rhino did not complete comparison Isolate.");
                        isolated = true;
                        CheckView(doc, serial, viewportId, contextCamera);
                        var isolatedFocus = ComponentOperations.FocusObjects(doc, objectIds, false);
                        if ((string)isolatedFocus["status"] != "success")
                            throw new InvalidOperationException((string)isolatedFocus["message"] ?? "Rhino could not refocus the isolated pair.");
                        AddFrameMargin(view.ActiveViewport);
                        var isolatedCamera = DocumentObservation.ImageViewState(view);
                        doc.Views.Redraw();
                        CheckView(doc, serial, viewportId, isolatedCamera);
                        using (var detail = Image(doc))
                        {
                            CheckView(doc, serial, viewportId, isolatedCamera);
                            RenderComparison(answer, first, second, context, detail, duplicate, "Isolated pair");
                        }
                    }
                }
            }
            catch (Exception ex)
            {
                answer = new JObject { ["status"] = "error", ["error_code"] = "intersection_review_failed", ["message"] = ex.Message,
                    ["requires_reconciliation"] = started };
                if (incomplete != null) answer.Merge(incomplete);
            }
            finally
            {
                sa?.Dispose(); sb?.Dispose();
                if (isolationAttempted)
                {
                    try
                    {
                        if (RhinoDoc.ActiveDoc?.RuntimeSerialNumber != serial)
                            throw new InvalidOperationException("Comparison isolation could not be restored.");
                        if ((isolated || !hidden.SetEquals(Hidden(doc))) && !RhinoApp.RunScript("_Unisolate", false))
                            throw new InvalidOperationException("Comparison isolation could not be restored.");
                        if (RhinoDoc.ActiveDoc?.RuntimeSerialNumber != serial || !hidden.SetEquals(Hidden(doc)))
                            throw new InvalidOperationException("Visibility differs from before comparison; inspect it before continuing.");
                        restored = true;
                    }
                    catch (Exception ex)
                    {
                        answer = new JObject { ["status"] = "error", ["error_code"] = "intersection_visibility_unconfirmed",
                            ["message"] = ex.Message, ["requires_reconciliation"] = true };
                    }
                }
                if (started && RhinoDoc.ActiveDoc?.RuntimeSerialNumber == serial) doc.Views.Redraw();
            }
            answer["mutation_applied"] = started;
            answer["view_change"] = new JObject { ["selection_changed"] = started, ["zoom_selected"] = started,
                ["comparison_isolation_restored"] = restored, ["geometry_changed"] = false };
            return answer;
        }

        static HashSet<Guid> Hidden(RhinoDoc doc) => new HashSet<Guid>(ObjectObservation.ModelObjects(doc).Where(o => o.IsHidden).Select(o => o.Id));

        static void AddFrameMargin(RhinoViewport viewport)
        {
            if (!viewport.Magnify(0.8, false) || !viewport.Magnify(0.8, false))
                throw new InvalidOperationException("Rhino could not add margin around the selected pair.");
        }

        static void CheckView(RhinoDoc doc, uint serial, Guid viewport, JObject camera)
        {
            var current = doc.Views.ActiveView?.ActiveViewport;
            if (RhinoDoc.ActiveDoc?.RuntimeSerialNumber != serial || current == null || current.Id != viewport ||
                !JToken.DeepEquals(camera, DocumentObservation.ImageViewState(doc.Views.ActiveView)))
                throw new InvalidOperationException("The document or comparison camera changed; no combined image is returned.");
        }

        static Bitmap Image(RhinoDoc doc)
        {
            int scalePercent = 100;
            var vpSize = doc.Views.ActiveView?.MainViewport?.Size ?? Size.Empty;
            if (vpSize.Width > 0 && vpSize.Height > 0)
            {
                double fitRatio = Math.Min(640.0 / vpSize.Width, 480.0 / vpSize.Height);
                if (fitRatio < 1.0)
                    scalePercent = Math.Max(1, Math.Min(100, (int)Math.Ceiling(fitRatio * 100.0)));
            }
            var captured = DocumentObservation.GetViewportImage(doc, "", scalePercent, "", false, 1, "view", "");
            if ((string)captured["status"] != "success") throw new InvalidOperationException((string)captured["message"] ?? "Capture failed.");
            return DecodeImage(captured);
        }

        static Bitmap DetachedDuplicateImage(RhinoDoc doc, Guid[] visibleIds, JObject request)
        {
            if (visibleIds.Length == 0) return null;
            var observed = InspectionCapture.Handle(doc, new JObject {
                ["type"] = "capture_rhino_inspection",
                ["expected_model_path"] = request["expected_model_path"]?.DeepClone(),
                ["views"] = new JArray(new JObject {
                    ["object_ids"] = new JArray(visibleIds.Select(id => id.ToString("D"))), ["frame_objects"] = true })
            });
            if ((string)observed["status"] == "success") return DecodeImage(observed);
            if ((string)observed["error_code"] is "observation_state_changed" or "document_mismatch" or
                "editing_context_changed" or "editing_context_unverified")
                throw new InvalidOperationException((string)observed["message"]);
            return null;
        }

        static Bitmap DecodeImage(JObject captured)
        {
            using (var stream = new MemoryStream(Convert.FromBase64String((string)captured["image"]["data"])))
            using (var decoded = System.Drawing.Image.FromStream(stream)) return new Bitmap(decoded);
        }

        static void RenderComparison(JObject answer, JObject first, JObject second, Bitmap context, Bitmap detail,
            bool duplicate, string title)
        {
            using var combined = new Bitmap(1280, 504);
            using var graphics = Graphics.FromImage(combined);
            using var font = new System.Drawing.Font(FontFamily.GenericSansSerif, 12);
            graphics.Clear(Color.White);
            graphics.DrawString(title, font, Brushes.Black, 648, 2);
            if (duplicate)
            {
                DrawMetadata(graphics, first, 0);
                DrawMetadata(graphics, second, 252);
            }
            else
            {
                graphics.DrawString("Context", font, Brushes.Black, 8, 2);
                DrawAspectPreserving(graphics, context, new Rectangle(0, 24, 640, 480));
            }
            if (detail != null) DrawAspectPreserving(graphics, detail, new Rectangle(640, 24, 640, 480));
            using var stream = new MemoryStream();
            combined.Save(stream, ImageFormat.Png);
            if (stream.Length > 4 * 1024 * 1024) throw new InvalidOperationException("Comparison PNG exceeds 4 MiB.");
            answer["image"] = new JObject { ["mime_type"] = "image/png", ["data"] = Convert.ToBase64String(stream.ToArray()),
                ["width"] = 1280, ["height"] = 504 };
        }

        static void DrawAspectPreserving(Graphics graphics, Bitmap bitmap, Rectangle slot)
        {
            if (bitmap == null || bitmap.Width <= 0 || bitmap.Height <= 0) return;
            if (bitmap.Width == slot.Width && bitmap.Height == slot.Height)
            {
                graphics.DrawImageUnscaled(bitmap, slot.X, slot.Y);
                return;
            }
            double scale = Math.Min((double)slot.Width / bitmap.Width, (double)slot.Height / bitmap.Height);
            int drawW = Math.Max(1, (int)Math.Round(bitmap.Width * scale));
            int drawH = Math.Max(1, (int)Math.Round(bitmap.Height * scale));
            int offsetX = slot.X + (slot.Width - drawW) / 2;
            int offsetY = slot.Y + (slot.Height - drawH) / 2;
            graphics.InterpolationMode = System.Drawing.Drawing2D.InterpolationMode.HighQualityBicubic;
            graphics.DrawImage(bitmap, new Rectangle(offsetX, offsetY, drawW, drawH));
        }

        static JObject Describe(RhinoDoc doc, IntersectionAnalysis.Member member, JObject request, out bool matches)
        {
            var obj = doc.Objects.FindId(member.RootId);
            var blocks = new JArray();
            foreach (Guid id in member.Path)
            {
                var instance = obj as InstanceObject;
                blocks.Add(new JObject { ["instance_id"] = obj.Id.ToString("D"), ["name"] = instance.InstanceDefinition.Name });
                obj = instance.InstanceDefinition.GetObjects().Single(o => o.Id == id);
            }
            JObject detail;
            try
            {
                matches = ObjectObservation.MatchesObjectMetadata(obj, request["user_text"], request["user_dictionary"]);
                detail = ObjectObservation.IntersectionMetadata(obj);
            }
            catch (Exception ex)
            {
                throw new InvalidOperationException("Object metadata could not be read. Inspect both objects before comparing again.", ex);
            }
            detail["guid"] = member.RootId.ToString("D");
            detail["member_id"] = obj.Id.ToString("D");
            detail["handle"] = member.Info["handle"].DeepClone();
            detail["name"] = member.Info["name"].DeepClone();
            detail["layer"] = member.Info["layer_path"].DeepClone();
            detail["blocks"] = blocks;
            detail["document_object"] = member.Path.Length == 0;
            detail["is_reference"] = obj.IsReference;
            return detail;
        }

        private static void AddMembership(RhinoDoc doc, IntersectionAnalysis.Member member, JObject detail,
            JObject scenes, JObject records)
        {
            var groups = new JArray();
            var obj = doc.Objects.FindId(member.RootId);
            foreach (Guid id in member.Path)
            {
                obj = ((InstanceObject)obj).InstanceDefinition.GetObjects().Single(entry => entry.Id == id);
            }
            foreach (int index in (obj.Attributes.GetGroupList() ?? Array.Empty<int>()).Take(64))
            {
                var group = doc.Groups[index];
                if (group != null && !group.IsDeleted) { groups.Add(group.Name); }
            }
            detail["groups"] = groups;
            detail["direct_references"] = IntersectionAnalysis.DirectReferences(doc, member, scenes, records);
        }

        private static void DrawMetadata(Graphics graphics, JObject detail, int top)
        {
            using var heading = new System.Drawing.Font("Malgun Gothic", 14, FontStyle.Bold);
            using var body = new System.Drawing.Font("Malgun Gothic", 10);
            using var format = new StringFormat { Trimming = StringTrimming.EllipsisCharacter, FormatFlags = StringFormatFlags.LineLimit };
            graphics.FillRectangle(Brushes.WhiteSmoke, 0, top, 639, 251);
            string name = (string)detail["name"];
            string label = $"{detail["number"]}  {(String.IsNullOrWhiteSpace(name) ? "Object" : name)}";
            var references = detail["direct_references"];
            string[] rows = {
                $"Layer   {detail["layer"]}", $"Group   {TextOf(detail["groups"])}", $"Block   {TextOf(detail["blocks"], "name")}",
                $"Scene   {TextOf(references["scenes"], "name")}", $"Holon   {TextOf(references["holons"], "name")}",
                $"User Text   {TextOf(detail["attributes"]?["user_strings"]?["values"])}",
                $"Attribute Dictionary   {TextOf(detail["user_dictionary"]?["attributes"]?["values"])}",
                $"Geometry Dictionary   {TextOf(detail["user_dictionary"]?["geometry"]?["values"])}"
            };
            graphics.DrawString(label, heading, Brushes.Black, new RectangleF(16, top + 9, 606, 29), format);
            for (int i = 0; i < rows.Length; i++)
            {
                graphics.DrawString(rows[i], body, Brushes.Black, new RectangleF(16, top + 43 + i * 24, 606, 23), format);
            }
        }

        private static string TextOf(JToken token, string key = null)
        {
            if (token is JObject values && values.HasValues)
            {
                return String.Join(" · ", values.Properties().Select(item => $"{item.Name}={item.Value.ToString(Formatting.None)}"));
            }
            if (token is JArray items && items.HasValues)
            {
                return String.Join(" · ", items.Select(item => key == null ? (string)item : (string)item[key]));
            }
            return "—";
        }

        sealed class PairLabels : DisplayConduit, IDisposable
        {
            readonly uint serial; readonly Guid view; readonly Point3d a, b;
            readonly string sharedLabel;
            internal PairLabels(uint document, Guid viewport, Point3d first, Point3d second, string coincidence)
            { serial = document; view = viewport; a = first; b = second; sharedLabel = coincidence; }
            protected override void DrawForeground(DrawEventArgs e)
            {
                if (e.RhinoDoc?.RuntimeSerialNumber != serial || e.Viewport.Id != view) return;
                e.Display.DrawDot(a, sharedLabel ?? "1", Color.DarkBlue, Color.White);
                if (sharedLabel == null) { e.Display.DrawDot(b, "2", Color.DarkRed, Color.White); }
            }
            public void Dispose() { Enabled = false; }
        }
    }
}
