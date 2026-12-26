using System;
using System.Collections.Generic;
using System.Drawing;
using System.Globalization;
using System.Linq;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.Geometry;

namespace RhinoBeyondBridge
{
    /// <summary>
    /// Live structure view: runs Karamba on a line model and draws the result in every
    /// viewport through a display conduit - undeformed wireframe, exaggerated deformed shape
    /// coloured by displacement or utilization, supports, loads and a legend panel.
    /// Nothing is baked into the document.
    ///
    /// Bridge request: {"type": "structure_view", "guids": [...curves and support points...],
    ///   "load_kn": 20, "material": "Steel", "beam_diameter_mm": 168.3, "beam_wall_mm": 8,
    ///   "self_weight": true, "fixed_rotations": true, "deflection_limit_ratio": 250,
    ///   "scale": null (auto) | number, "color_by": "displacement"|"utilization",
    ///   "title": "...", "reanalyze": true, "reveal": 1.0, "clear": false}
    /// With "reanalyze": false only the display options change (scale, colouring, reveal),
    /// which is cheap enough to animate frame by frame.
    /// </summary>
    public class StructureViewRequest
    {
        [JsonProperty("guids")] public List<string> Guids { get; set; } = new List<string>();
        [JsonProperty("load_kn")] public double LoadKN { get; set; } = 10.0;
        [JsonProperty("material")] public string Material { get; set; } = "Steel";
        [JsonProperty("beam_diameter_mm")] public double? BeamDiameterMM { get; set; }
        [JsonProperty("beam_wall_mm")] public double? BeamWallMM { get; set; }
        [JsonProperty("self_weight")] public bool IncludeSelfWeight { get; set; } = true;
        [JsonProperty("fixed_rotations")] public bool FixedRotations { get; set; } = true;
        [JsonProperty("deflection_limit_ratio")] public double LimitRatio { get; set; } = 250;
        [JsonProperty("scale")] public double? Scale { get; set; }
        [JsonProperty("color_by")] public string ColorBy { get; set; } = "displacement";
        [JsonProperty("title")] public string Title { get; set; }
        [JsonProperty("reanalyze")] public bool Reanalyze { get; set; } = true;
        [JsonProperty("physics")] public bool Physics { get; set; } = true;
        [JsonProperty("span_m")] public double? SpanM { get; set; }
        [JsonProperty("reveal")] public double Reveal { get; set; } = 1.0;
        [JsonProperty("display_guids")] public List<string> DisplayGuids { get; set; }
        [JsonProperty("load_label")] public string LoadLabel { get; set; }
        /// <summary>Replaces PASS when there is no capacity verdict (e.g. "INDICATIVE" for concrete).</summary>
        [JsonProperty("verdict_label")] public string VerdictLabel { get; set; }
        [JsonProperty("show_legend")] public bool ShowLegend { get; set; } = true;
        [JsonProperty("clear")] public bool Clear { get; set; }
    }

    public static class StructureView
    {
        private static StructureConduit _conduit;
        private static readonly ModelConditioner Conditioner = new ModelConditioner();

        public static string Handle(JObject jobj) => Handle(RhinoDoc.ActiveDoc, jobj);

        internal static string Handle(RhinoDoc doc, JObject jobj)
        {
            var req = jobj.ToObject<StructureViewRequest>();
            if (doc == null) return Error("No active Rhino document.");
            if (_conduit == null) _conduit = new StructureConduit();
            if (_conduit.DocumentSerial != doc.RuntimeSerialNumber) { _conduit.Data = null; _conduit.Enabled = false; }
            _conduit.DocumentSerial = doc.RuntimeSerialNumber;

            if (req.Clear)
            {
                _conduit.Enabled = false;
                _conduit.Data = null;
                doc.Views.Redraw();
                return JsonConvert.SerializeObject(new { status = "cleared" });
            }

            if (req.Reanalyze || _conduit.Data == null)
            {
                var cond = Conditioner.Condition(doc, req.Guids);
                if (cond.Beams.Count == 0) return Error("No curve members found for the given GUIDs.");
                if (req.BeamDiameterMM.HasValue)
                {
                    double toDoc = RhinoMath.UnitScale(UnitSystem.Millimeters, doc.ModelUnitSystem);
                    foreach (var b in cond.Beams)
                        b.Section = new SectionSpec
                        {
                            Shape = "circular_hollow", Source = "user",
                            Diameter = req.BeamDiameterMM.Value * toDoc,
                            WallThickness = (req.BeamWallMM ?? req.BeamDiameterMM.Value / 20) * toDoc,
                        };
                }
                var res = KarambaAdapter.BuildAndAnalyze(new KarambaModelSpec
                {
                    Conditioned = cond, MaterialName = req.Material, ImposedLoadKN = req.LoadKN,
                    IncludeSelfWeight = req.IncludeSelfWeight, FixedRotations = req.FixedRotations,
                    ReturnGeometry = true,
                });
                if (!res.Available) return Error(res.FailureReason ?? "Karamba analysis unavailable.", res.Warnings);
                if (!res.GeometryAvailable) return Error("Karamba solved but returned no displacement field.", res.Warnings);
                // reference span for the L/limit check: the member length unless the caller
                // names the structural span (members split at every node are shorter than it)
                double spanM = Math.Max(1e-3, req.SpanM ?? cond.MaxMemberSpan * cond.UnitScaleToMeters);
                _conduit.Data = new StructureData
                {
                    Result = res, ToDoc = 1.0 / cond.UnitScaleToMeters, SpanM = spanM,
                    LimitMM = spanM * 1000.0 / Math.Max(1, req.LimitRatio), LimitRatio = req.LimitRatio,
                    Material = req.Material, LoadKN = req.LoadKN, SelfWeight = req.IncludeSelfWeight,
                    Engine = "api", DefaultTitle = "RHINOBEYOND  //  KARAMBA LIVE ANALYSIS",
                };
            }
            return Present(doc, req);
        }

        /// <summary>
        /// "structure_draw": display results computed elsewhere (RhinoBeyond's native solver in the
        /// MCP server) through the same conduit. "result" carries elements with start/end points
        /// and sampled global displacements (meters), utilization, supports and loads; without
        /// "result" only the display options of the current overlay change.
        /// </summary>
        public static string HandleDraw(JObject jobj) => HandleDraw(RhinoDoc.ActiveDoc, jobj);

        internal static string HandleDraw(RhinoDoc doc, JObject jobj)
        {
            if (doc == null) return Error("No active Rhino document.");
            var expectedId = jobj.Value<string>("expected_overlay_id");
            if (expectedId != null && (_conduit?.Data?.OverlayId != expectedId ||
                _conduit.DocumentSerial != doc.RuntimeSerialNumber))
            {
                return JsonConvert.SerializeObject(new
                {
                    status = "error", error_code = "overlay_changed",
                    message = "The overlay was cleared or replaced. Display the analysis result again before updating it.",
                });
            }

            if (_conduit == null) _conduit = new StructureConduit();
            if (_conduit.DocumentSerial != doc.RuntimeSerialNumber) { _conduit.Data = null; _conduit.Enabled = false; }
            _conduit.DocumentSerial = doc.RuntimeSerialNumber;
            var result = jobj["result"] as JObject;
            var req = result == null && expectedId != null
                ? ReadDisplayUpdate(jobj, _conduit.Data)
                : jobj.ToObject<StructureViewRequest>();
            if (result != null)
            {
                var res = new KarambaResults { Available = true, GeometryAvailable = true, DisplacementAvailable = true };
                foreach (var e in (result["elements"] as JArray) ?? new JArray())
                    res.Elements.Add(new ElementDeflection
                    {
                        SourceGuids = e["source_guids"]?.ToObject<List<string>>() ?? new List<string>(),
                        StartM = e["start_m"].ToObject<double[]>(),
                        EndM = e["end_m"].ToObject<double[]>(),
                        SampleDispM = e["samples_m"].ToObject<List<double[]>>(),
                        Utilization = e["utilization"] != null && (e["utilization"].Type == JTokenType.Float || e["utilization"].Type == JTokenType.Integer)
                            ? e["utilization"].Value<double>() : double.NaN,
                        Hinges = e["hinges"]?.ToObject<bool[]>(),
                    });
                if (res.Elements.Count == 0 || res.Elements.Any(x => x.SampleDispM == null || x.SampleDispM.Count < 2))
                    return Error("structure_draw needs elements with at least two displacement samples.");
                res.SupportPointsM = result["support_points_m"]?.ToObject<List<double[]>>() ?? new List<double[]>();
                res.LoadedPointsM = result["loaded_points_m"]?.ToObject<List<double[]>>() ?? new List<double[]>();
                res.MaxDisplacementMM = result["max_displacement_mm"]?.Value<double>()
                    ?? res.Elements.Max(x => x.SampleDispM.Max(d => Len(d))) * 1000.0;
                res.Warnings = result["warnings"]?.ToObject<List<string>>() ?? new List<string>();
                double spanM = Math.Max(1e-3, req.SpanM ?? 5.0);
                var reviewStatus = jobj.Value<string>("review_status");
                if (reviewStatus != null && !StructureData.IsReviewStatus(reviewStatus))
                {
                    return Error("Unknown structural review status.");
                }

                _conduit.Data = new StructureData
                {
                    Result = res, ToDoc = RhinoMath.UnitScale(UnitSystem.Meters, doc.ModelUnitSystem), SpanM = spanM,
                    LimitMM = result.Value<double?>("deflection_limit_mm") ?? spanM * 1000.0 / Math.Max(1, req.LimitRatio),
                    LimitRatio = req.LimitRatio,
                    Material = req.Material, LoadKN = req.LoadKN, SelfWeight = req.IncludeSelfWeight,
                    Engine = jobj["engine"]?.ToString() ?? "native", DefaultTitle = "RHINOBEYOND  //  NATIVE FEA",
                    BucklingAlpha = jobj["buckling_alpha"] != null && jobj["buckling_alpha"].Type != JTokenType.Null
                        ? jobj["buckling_alpha"].Value<double>() : (double?)null,
                    VerdictLabel = string.IsNullOrWhiteSpace(req.VerdictLabel) ? null : req.VerdictLabel.Trim(),
                    ReviewStatus = reviewStatus,
                    ExecutionStatus = jobj.Value<string>("execution_status"),
                    Counts = (result["counts"] as JObject)?.ToObject<StructureCounts>(),
                };
            }
            else if (_conduit.Data == null)
                return Error("Nothing to display yet: send a result first.");
            return Present(doc, req);
        }

        private static StructureViewRequest ReadDisplayUpdate(JObject fields, StructureData current)
        {
            var request = new StructureViewRequest
            {
                Scale = current.Scale,
                ColorBy = current.ColorBy,
                Reveal = current.Reveal,
                ShowLegend = current.ShowLegend,
                Physics = current.Physics,
                DisplayGuids = current.DisplaySet?.ToList(),
            };
            var serializer = JsonSerializer.CreateDefault(new JsonSerializerSettings
            {
                // An explicit list replaces the filter; an empty list clears it.
                ObjectCreationHandling = ObjectCreationHandling.Replace,
            });
            using var reader = fields.CreateReader();
            serializer.Populate(reader, request);
            return request;
        }

        /// <summary>Apply the display options, enable the conduit and report the shown result.</summary>
        private static string Present(RhinoDoc doc, StructureViewRequest req)
        {
            var data = _conduit.Data;
            data.Title = req.Title ?? data.Title ?? data.DefaultTitle;
            data.ColorBy = (req.ColorBy ?? "displacement").ToLowerInvariant();
            data.Reveal = Math.Max(0, Math.Min(1, req.Reveal));
            data.ShowLegend = req.ShowLegend;
            data.Physics = req.Physics;
            if (req.LoadLabel != null) data.LoadLabel = req.LoadLabel;
            data.DisplaySet = req.DisplayGuids != null && req.DisplayGuids.Count > 0
                ? new HashSet<string>(req.DisplayGuids, StringComparer.OrdinalIgnoreCase) : null;
            double maxM = data.Result.MaxDisplacementMM / 1000.0;
            // auto exaggeration: largest deflection drawn at ~6% of the model span
            data.Scale = req.Scale ?? (maxM > 1e-9 ? 0.06 * data.SpanM / maxM : 1.0);
            _conduit.Enabled = true;
            doc.Views.Redraw();

            var r = data.Result;
            double maxUtil = r.Elements.Where(e => !double.IsNaN(e.Utilization)).Select(e => e.Utilization).DefaultIfEmpty(double.NaN).Max();
            var response = JObject.FromObject(new
            {
                // A buckling mode's amplitude is arbitrary, not a deflection.
                status = data.OverlayStatus(maxUtil),
                overlay_id = data.OverlayId,
                analysis_method = data.Engine,
                max_displacement_mm = data.Engine == "native" ? r.MaxDisplacementMM : Math.Round(r.MaxDisplacementMM, 3),
                deflection_limit_mm = data.Engine == "native" ? data.LimitMM : Math.Round(data.LimitMM, 3),
                span_m = Math.Round(data.SpanM, 3),
                max_utilization = double.IsNaN(maxUtil) ? (double?)null : Math.Round(maxUtil, 4),
                scale = data.Scale,
                elements = r.Elements.Select(e => new
                {
                    source_guids = e.SourceGuids,
                    max_displacement_mm = data.Engine == "native" ? e.SampleDispM.Max(d => Len(d)) * 1000
                        : Math.Round(e.SampleDispM.Max(d => Len(d)) * 1000, 3),
                    utilization = double.IsNaN(e.Utilization) ? (double?)null : Math.Round(e.Utilization, 4),
                }),
                nodes = r.NodeDispM.Count > 0 ? r.NodeDispM.Count : r.Elements
                    .SelectMany(e => new[] { e.StartM, e.EndM })
                    .Select(p => Tuple.Create(p[0], p[1], p[2])).Distinct().Count(),
                warnings = r.Warnings,
            });
            if (data.BucklingAlpha.HasValue) response.Remove("max_displacement_mm");
            if (data.EffectiveReview != null)
            {
                response["review_status"] = data.EffectiveReview;
            }
            if (data.ExecutionStatus != null) response["execution_status"] = data.ExecutionStatus;
            if (data.Counts != null) response["counts"] = JObject.FromObject(data.Counts);
            return response.ToString(Formatting.None);
        }

        private static double Len(double[] d) => Math.Sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);

        private static string Error(string msg, List<string> warnings = null) =>
            JsonConvert.SerializeObject(new { status = "error", message = msg, warnings = warnings ?? new List<string>() });
    }

    internal sealed record StructureCounts(
        [property: JsonProperty("input_objects")] int? InputObjects,
        [property: JsonProperty("members")] int? Members,
        [property: JsonProperty("supports")] int? Supports,
        [property: JsonProperty("solver_elements")] int? SolverElements);

    public class StructureData
    {
        internal const string Pass = "pass", Fail = "fail", PartialPass = "partial_pass", Unreviewed = "unreviewed";
        private const string Indicative = "indicative";
        internal const double BucklingLimit = 1.0;

        // Identity belongs to this process-wide result, never to a caller's cache.
        public readonly string OverlayId = Guid.NewGuid().ToString("N");
        public KarambaResults Result;
        public double ToDoc = 1000, SpanM, LimitMM, LimitRatio, Scale = 1, Reveal = 1;
        public double LoadKN;
        public bool SelfWeight, Physics = true;
        public HashSet<string> DisplaySet;
        /// <summary>Set when the overlay shows a buckling mode: its elastic critical load factor.</summary>
        public double? BucklingAlpha;
        public string LoadLabel;
        public string VerdictLabel;
        public string Title, ColorBy = "displacement", Material;
        public string Engine = "api", DefaultTitle = "RHINOBEYOND  //  KARAMBA LIVE ANALYSIS";
        public bool ShowLegend = true;
        internal string ReviewStatus, ExecutionStatus;
        internal StructureCounts Counts;
        internal bool Buckles => BucklingAlpha <= BucklingLimit;
        // A confirmed buckling failure takes precedence over any earlier verdict.
        internal string EffectiveReview => Buckles ? Fail : ReviewStatus;

        internal static bool IsReviewStatus(string status)
        {
            return status is Pass or Fail or PartialPass or Unreviewed;
        }

        internal string OverlayStatus(double maxUtil)
        {
            var review = EffectiveReview;
            if (review != null)
            {
                return review is Pass or Fail ? review : Indicative;
            }
            if (BucklingAlpha.HasValue)
            {
                return VerdictLabel == null ? Pass : Indicative;
            }
            if (Result.MaxDisplacementMM > LimitMM)
            {
                return Fail;
            }
            if (VerdictLabel != null)
            {
                return Indicative;
            }
            return double.IsNaN(maxUtil) || maxUtil <= 1 ? Pass : Fail;
        }

        internal (string Text, Color Accent) Badge(double maxUtil)
        {
            return (EffectiveReview ?? OverlayStatus(maxUtil)) switch
            {
                Pass => ("PASS", Color.FromArgb(40, 220, 90)),
                Fail => ("FAIL", Color.FromArgb(233, 68, 43)),
                PartialPass => ("PARTIAL PASS", Color.FromArgb(255, 186, 60)),
                Unreviewed => ("UNREVIEWED", Color.FromArgb(255, 186, 60)),
                _ => (VerdictLabel ?? "INDICATIVE", Color.FromArgb(255, 186, 60)),
            };
        }
    }

    public class StructureConduit : DisplayConduit
    {
        internal uint DocumentSerial;
        public StructureData Data;
        private static readonly Color Ghost = Color.FromArgb(150, 150, 158);

        // Karamba-style ramp: blue -> cyan -> green -> yellow -> red
        public static Color Ramp(double t)
        {
            t = Math.Max(0, Math.Min(1, t));
            var stops = new[] { Color.FromArgb(30, 70, 255), Color.FromArgb(0, 210, 255), Color.FromArgb(40, 220, 90),
                                Color.FromArgb(255, 220, 0), Color.FromArgb(240, 40, 30) };
            double x = t * (stops.Length - 1); int i = Math.Min(stops.Length - 2, (int)x); double f = x - i;
            Color a = stops[i], b = stops[i + 1];
            return Color.FromArgb((int)(a.R + (b.R - a.R) * f), (int)(a.G + (b.G - a.G) * f), (int)(a.B + (b.B - a.B) * f));
        }

        private Point3d P(double[] m, double[] d, double s) =>
            new Point3d((m[0] + d[0] * s) * Data.ToDoc, (m[1] + d[1] * s) * Data.ToDoc, (m[2] + d[2] * s) * Data.ToDoc);

        protected override void CalculateBoundingBox(CalculateBoundingBoxEventArgs e)
        {
            if (e.RhinoDoc?.RuntimeSerialNumber != DocumentSerial) return;
            if (Data?.Result == null) return;
            foreach (var el in Data.Result.Elements)
            {
                e.IncludeBoundingBox(new BoundingBox(new[] { P(el.StartM, new double[3], 0), P(el.EndM, new double[3], 0) }));
            }
        }

        protected override void DrawForeground(DrawEventArgs e)
        {
            if (e.RhinoDoc?.RuntimeSerialNumber != DocumentSerial) return;
            if (Data?.Result == null) return;
            var r = Data.Result;
            int n = r.Elements.Count;
            int shown = (int)Math.Ceiling(n * Data.Reveal);
            double maxM = Math.Max(1e-9, r.MaxDisplacementMM / 1000.0);
            bool byUtil = Data.ColorBy == "utilization" && r.Elements.Any(x => !double.IsNaN(x.Utilization));
            float dpi = (float)e.Viewport.Bounds.Height / 1000f;
            int thick = Math.Max(3, (int)(7 * dpi));

            // display filter (e.g. one frame line for a section view); the solve still covers every member
            bool Visible(int k) => k < shown && (Data.DisplaySet == null ||
                r.Elements[k].SourceGuids.Any(g => Data.DisplaySet.Contains(g)));
            var endsM = Enumerable.Range(0, n).Where(Visible)
                .SelectMany(k => new[] { r.Elements[k].StartM, r.Elements[k].EndM }).ToList();
            bool NearShown(double[] p) => Data.DisplaySet == null ||
                endsM.Any(q => Math.Abs(q[0] - p[0]) + Math.Abs(q[1] - p[1]) + Math.Abs(q[2] - p[2]) < 1e-3);

            if (!Data.Physics)
            {
                // physics off: the same members as plain geometry, no analysis drawn
                for (int k = 0; k < shown; k++)
                {
                    if (!Visible(k)) continue;
                    var el = r.Elements[k];
                    e.Display.DrawLine(P(el.StartM, new double[3], 0), P(el.EndM, new double[3], 0), Color.FromArgb(245, 245, 240), thick);
                }
                if (Data.ShowLegend) DrawOffLegend(e, dpi, shown, n);
                return;
            }
            for (int k = 0; k < shown; k++)
            {
                if (!Visible(k)) continue;
                var el = r.Elements[k];
                // undeformed wireframe
                e.Display.DrawLine(P(el.StartM, new double[3], 0), P(el.EndM, new double[3], 0), Ghost, Math.Max(1, thick / 3));
                // deformed shape, coloured per station
                int m = el.SampleDispM.Count;
                for (int i = 0; i < m - 1; i++)
                {
                    double t0 = (double)i / (m - 1), t1 = (double)(i + 1) / (m - 1);
                    var a = Lerp(el.StartM, el.EndM, t0); var b = Lerp(el.StartM, el.EndM, t1);
                    var da = el.SampleDispM[i]; var db = el.SampleDispM[i + 1];
                    double v = byUtil ? el.Utilization : (Len(da) + Len(db)) / 2 / maxM;
                    e.Display.DrawLine(P(a, da, Data.Scale), P(b, db, Data.Scale), Ramp(byUtil ? v : v), thick);
                }
            }
            // pinned member ends: hollow circles just inside the member on the deformed shape
            for (int k = 0; k < shown; k++)
            {
                if (!Visible(k)) continue;
                var el = r.Elements[k];
                if (el.Hinges == null || el.SampleDispM.Count < 2) continue;
                for (int side = 0; side < 2; side++)
                {
                    if (side >= el.Hinges.Length || !el.Hinges[side]) continue;
                    double t = side == 0 ? 0.06 : 0.94;
                    double fi = t * (el.SampleDispM.Count - 1);
                    int i0 = Math.Min((int)fi, el.SampleDispM.Count - 2);
                    double fr = fi - i0;
                    var d0 = el.SampleDispM[i0]; var d1 = el.SampleDispM[i0 + 1];
                    var dd = new[] { d0[0] + (d1[0] - d0[0]) * fr, d0[1] + (d1[1] - d0[1]) * fr, d0[2] + (d1[2] - d0[2]) * fr };
                    var pt = P(Lerp(el.StartM, el.EndM, t), dd, Data.Scale);
                    e.Display.DrawPoint(pt, PointStyle.RoundControlPoint, Math.Max(5, (int)(7 * dpi)), Color.White);
                }
            }
            // supports (triangles) and loaded nodes (arrows)
            double arrow = Data.SpanM * 0.12 * Data.ToDoc;
            foreach (var s in r.SupportPointsM)
            {
                if (!NearShown(s)) continue;
                var p = new Point3d(s[0] * Data.ToDoc, s[1] * Data.ToDoc, s[2] * Data.ToDoc);
                double h = arrow * 0.22;
                var side = e.Viewport.CameraX; side.Z = 0;
                if (!side.Unitize()) side = Vector3d.XAxis;
                var down = new Vector3d(0, 0, -h);
                var tri = new[] { p, p + down + side * h * 0.8, p + down - side * h * 0.8 };
                e.Display.DrawPolygon(tri, Color.FromArgb(233, 68, 43), true);
                e.Display.DrawPolyline(new[] { tri[0], tri[1], tri[2], tri[0] }, Color.White, Math.Max(1, thick / 3));
                e.Display.DrawLine(p + down * 1.25 + side * h, p + down * 1.25 - side * h, Color.White, Math.Max(1, thick / 3));
            }
            if (Data.Reveal >= 0.999)
                foreach (var lp in r.LoadedPointsM)
                {
                    if (!NearShown(lp)) continue;
                    var p = new Point3d(lp[0] * Data.ToDoc, lp[1] * Data.ToDoc, lp[2] * Data.ToDoc);
                    e.Display.DrawArrow(new Line(p + new Vector3d(0, 0, arrow), p), Color.FromArgb(255, 70, 50), 0, 0.25);
                }
            if (Data.ShowLegend) DrawLegend(e, byUtil, dpi);
        }

        private void DrawLegend(DrawEventArgs e, bool byUtil, float dpi)
        {
            if (Data.BucklingAlpha.HasValue) { DrawBucklingLegend(e, dpi); return; }
            var r = Data.Result;
            var vp = e.Viewport.Bounds;
            int w = (int)(380 * dpi), h = (int)((Data.Counts == null ? 300 : 342) * dpi);
            int x0 = vp.Width - w - (int)(30 * dpi), y0 = (int)(30 * dpi);
            double maxU = r.Elements.Where(x => !double.IsNaN(x.Utilization)).Select(x => x.Utilization).DefaultIfEmpty(double.NaN).Max();
            var badge = Data.Badge(maxU);
            var accent = badge.Accent;
            e.Display.Draw2dRectangle(new Rectangle(x0, y0, w, h), Color.FromArgb(0, 0, 0, 0), 0, Color.FromArgb(215, 10, 10, 12));
            e.Display.Draw2dRectangle(new Rectangle(x0, y0, (int)(5 * dpi), h), Color.FromArgb(0, 0, 0, 0), 0, accent);
            int tx = x0 + (int)(24 * dpi);
            int fs = Math.Max(10, (int)(16 * dpi)), fb = Math.Max(14, (int)(30 * dpi));
            DrawTitle(e, accent, tx, y0 + 18 * dpi, w - (int)(40 * dpi), fs);
            e.Display.Draw2dText(byUtil ? "UTILIZATION" : "DISPLACEMENT", Color.White, new Point2d(tx, y0 + 50 * dpi), false, fs, "Consolas");
            e.Display.Draw2dText($"max δ {Disp(r.MaxDisplacementMM)} mm", Color.White,
                new Point2d(tx, y0 + 76 * dpi), false, fb, "Arial Black");
            e.Display.Draw2dText($"limit L/{Data.LimitRatio:0} = {Disp(Data.LimitMM)} mm", Color.FromArgb(200, 200, 205),
                new Point2d(tx, y0 + 122 * dpi), false, fs, "Consolas");
            if (!double.IsNaN(maxU))
                e.Display.Draw2dText(maxU > 10 ? "utilization > 10  (unstable)" : string.Format("utilization {0:0.00}", maxU), maxU > 1 ? Color.FromArgb(255, 120, 100) : Color.FromArgb(200, 200, 205),
                    new Point2d(tx, y0 + 146 * dpi), false, fs, "Consolas");
            e.Display.Draw2dText(Data.LoadLabel ?? string.Format("load {0:0} kN{1}  ·  {2}", Data.LoadKN, Data.SelfWeight ? " + self weight" : "", Data.Material),
                Color.FromArgb(200, 200, 205), new Point2d(tx, y0 + 170 * dpi), false, fs, "Consolas");
            DrawBadge(e, badge, x0 + w - (int)(24 * dpi), y0 + 54 * dpi, dpi);
            // gradient bar
            int bx = tx, by = (int)(y0 + 206 * dpi), bw = w - (int)(48 * dpi), bh = (int)(16 * dpi);
            for (int i = 0; i < bw; i++)
                e.Display.Draw2dLine(new System.Drawing.Point(bx + i, by), new System.Drawing.Point(bx + i, by + bh), Ramp((double)i / bw), 1);
            string lo = byUtil ? "0" : "0 mm", hi = byUtil ? "1.0" : $"{Disp(r.MaxDisplacementMM)} mm";
            e.Display.Draw2dText(lo, Color.White, new Point2d(bx, by + bh + 16 * dpi), false, fs, "Consolas");
            var hiBox = e.Display.Measure2dText(hi, new Point2d(0, 0), false, 0, fs, "Consolas");
            e.Display.Draw2dText(hi, Color.White, new Point2d(bx + bw - hiBox.Width, by + bh + 16 * dpi), false, fs, "Consolas");
            e.Display.Draw2dText(string.Format("deformation shown x{0:0}", Data.Scale), Color.FromArgb(160, 160, 168),
                new Point2d(tx, by + bh + 44 * dpi), false, fs, "Consolas");
            DrawCounts(e, tx, y0 + 294 * dpi, fs, dpi);
        }

        /// <summary>Legend for a buckling mode: alpha_cr and its EN 1993-1-1 5.2.1 classification.</summary>
        private void DrawBucklingLegend(DrawEventArgs e, float dpi)
        {
            double a = Data.BucklingAlpha.Value;
            var vp = e.Viewport.Bounds;
            int w = (int)(380 * dpi), h = (int)((Data.Counts == null ? 250 : 288) * dpi);
            int x0 = vp.Width - w - (int)(30 * dpi), y0 = (int)(30 * dpi), tx = x0 + (int)(24 * dpi);
            int fs = Math.Max(10, (int)(16 * dpi)), fb = Math.Max(14, (int)(30 * dpi));
            var stabilityColor = Data.Buckles ? Color.FromArgb(233, 68, 43)
                : a < 10 ? Color.FromArgb(255, 200, 0) : Color.FromArgb(40, 220, 90);
            var badge = Data.Badge(double.NaN);
            var accent = Data.EffectiveReview != null ? badge.Accent : stabilityColor;
            string verdict = Data.Buckles ? "UNSTABLE" : a < 10 ? "SWAY-SENSITIVE" : "STABLE";
            e.Display.Draw2dRectangle(new Rectangle(x0, y0, w, h), Color.FromArgb(0, 0, 0, 0), 0, Color.FromArgb(215, 10, 10, 12));
            e.Display.Draw2dRectangle(new Rectangle(x0, y0, (int)(5 * dpi), h), Color.FromArgb(0, 0, 0, 0), 0, accent);
            DrawTitle(e, accent, tx, y0 + 18 * dpi, w - (int)(40 * dpi), fs);
            e.Display.Draw2dText("BUCKLING MODE 1", Color.White, new Point2d(tx, y0 + 50 * dpi), false, fs, "Consolas");
            if (Data.EffectiveReview != null)
            {
                DrawBadge(e, badge, x0 + w - (int)(24 * dpi), y0 + 54 * dpi, dpi);
            }
            // Do not print equality if the display precision would hide a threshold crossing.
            string factor = Math.Round(a, 2) == StructureData.BucklingLimit && a != StructureData.BucklingLimit
                ? (Data.Buckles ? "αcr < 1" : "αcr > 1") : $"αcr = {a:0.0#}";
            e.Display.Draw2dText(factor, Color.White, new Point2d(tx, y0 + 76 * dpi), false, fb, "Arial Black");
            e.Display.Draw2dText(verdict, stabilityColor, new Point2d(tx, y0 + 124 * dpi), false, fs, "Consolas");
            e.Display.Draw2dText("≥ 10 first order  ·  1-10 second order", Color.FromArgb(200, 200, 205),
                new Point2d(tx, y0 + 152 * dpi), false, fs, "Consolas");
            e.Display.Draw2dText("≤ 1 buckles below the ULS loads", Color.FromArgb(200, 200, 205),
                new Point2d(tx, y0 + 176 * dpi), false, fs, "Consolas");
            e.Display.Draw2dText(string.Format("mode shape normalised  ·  shown x{0:0.##}", Data.Scale), Color.FromArgb(160, 160, 168),
                new Point2d(tx, y0 + 206 * dpi), false, fs, "Consolas");
            DrawCounts(e, tx, y0 + 234 * dpi, fs, dpi);
        }

        /// <summary>Legend title shrunk to fit the panel width (long stage/iteration titles).</summary>
        private void DrawTitle(DrawEventArgs e, Color c, int x, double y, int maxW, int fs)
        {
            int size = fs;
            while (size > 8 && e.Display.Measure2dText(Data.Title, new Point2d(0, 0), false, 0, size, "Consolas").Width > maxW) size--;
            e.Display.Draw2dText(Data.Title, c, new Point2d(x, y), false, size, "Consolas");
        }

        private void DrawOffLegend(DrawEventArgs e, float dpi, int shown, int n)
        {
            var vp = e.Viewport.Bounds;
            int w = (int)(380 * dpi), h = (int)((Data.Counts == null ? 150 : 192) * dpi);
            int x0 = vp.Width - w - (int)(30 * dpi), y0 = (int)(30 * dpi), tx = x0 + (int)(24 * dpi);
            int fs = Math.Max(10, (int)(16 * dpi)), fb = Math.Max(14, (int)(30 * dpi));
            e.Display.Draw2dRectangle(new Rectangle(x0, y0, w, h), Color.FromArgb(0, 0, 0, 0), 0, Color.FromArgb(215, 10, 10, 12));
            e.Display.Draw2dRectangle(new Rectangle(x0, y0, (int)(5 * dpi), h), Color.FromArgb(0, 0, 0, 0), 0, Color.FromArgb(150, 150, 158));
            DrawTitle(e, Color.FromArgb(150, 150, 158), tx, y0 + 18 * dpi, w - (int)(40 * dpi), fs);
            e.Display.Draw2dText("PHYSICS OFF", Color.White, new Point2d(tx, y0 + 50 * dpi), false, fb, "Arial Black");
            e.Display.Draw2dText($"geometry only  ·  {shown}/{n} elements", Color.FromArgb(200, 200, 205),
                new Point2d(tx, y0 + 100 * dpi), false, fs, "Consolas");
            DrawCounts(e, tx, y0 + 130 * dpi, fs, dpi);
        }

        private string Disp(double millimeters)
        {
            return millimeters.ToString(Data.Engine == "native" ? "G6" : "0.0", CultureInfo.InvariantCulture);
        }

        private static void DrawBadge(DrawEventArgs e, (string Text, Color Accent) badge, int right, double y, float dpi)
        {
            const string font = "Arial Black";
            int size = Math.Max(10, (int)(20 * dpi));
            var bounds = e.Display.Measure2dText(badge.Text, Point2d.Origin, false, 0, size, font);
            e.Display.Draw2dText(badge.Text, badge.Accent, new Point2d(right - bounds.Width, y), false, size, font);
        }

        private void DrawCounts(DrawEventArgs e, int x, double y, int size, float dpi)
        {
            if (Data.Counts is not StructureCounts counts)
            {
                return;
            }
            string N(int? count) => count?.ToString(CultureInfo.InvariantCulture) ?? "—";
            var color = Color.FromArgb(200, 200, 205);
            e.Display.Draw2dText($"inputs {N(counts.InputObjects)}  ·  members {N(counts.Members)}  ·  supports {N(counts.Supports)}",
                color, new Point2d(x, y), false, size, "Consolas");
            e.Display.Draw2dText($"solver elements {N(counts.SolverElements)}", color, new Point2d(x, y + 22 * dpi), false, size, "Consolas");
        }

        private static double[] Lerp(double[] a, double[] b, double t) =>
            new[] { a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t };

        private static double Len(double[] d) => Math.Sqrt(d[0] * d[0] + d[1] * d[1] + d[2] * d[2]);
    }
}
