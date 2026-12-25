using System;
using System.Collections.Generic;
using System.Drawing;
using System.Drawing.Drawing2D;
using System.Drawing.Text;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoAlmondBridge
{
    public static partial class ObservationEntities
    {
        public static List<Entity> CaptureRoots(RhinoDoc doc, string kind, Guid id)
        {
            if (kind == "group")
            {
                var group = doc.Groups.FirstOrDefault(g => g != null && !g.IsDeleted && g.Id == id);
                if (group == null) throw new ArgumentException("The group GUID is stale or unavailable.");
                var members = doc.Groups.GroupMembers(group.Index) ?? Array.Empty<RhinoObject>();
                if (members.Length == 0) throw new ArgumentException("The group has no live members.");
                var bounds = BoundingBox.Empty;
                foreach (var member in members) bounds.Union(member.Geometry.GetBoundingBox(true));
                return new List<Entity> { new Entity { Id = group.Id, Name = group.Name ?? "", Kind = "Group",
                    Members = members, Bounds = bounds, Path = new[] { group.Id } } };
            }
            var block = doc.Objects.FindId(id) as InstanceObject;
            if (block == null || block.IsDeleted || block.IsInstanceDefinitionGeometry)
                throw new ArgumentException("The block instance GUID is stale or unavailable; definition GUIDs are not capture targets.");
            return new List<Entity> { ObjectEntity(doc, block, Transform.Identity, null) };
        }

        public const int DefaultMaxLabels = 50;
        public const int MaxAllowedLabels = 200;

        internal readonly struct LabelCandidate
        {
            public LabelCandidate(Entity entity, int depth, PointF anchor, float projectedArea)
            {
                Entity = entity;
                Depth = depth;
                Anchor = anchor;
                ProjectedArea = projectedArea;
            }

            public Entity Entity { get; }
            public int Depth { get; }
            public PointF Anchor { get; }
            public float ProjectedArea { get; }
        }

        private sealed class PlacedLabel
        {
            public string Tag;
            public Entity Entity;
            public RectangleF Rect;
            public PointF Anchor;
            public PointF LeaderEnd;
            public bool HasLeader;
        }

        public static JObject DrawLabels(RhinoDoc doc, Bitmap bitmap, RhinoViewport viewport,
            IEnumerable<Entity> roots, int depth, JArray warnings, int maxLabels = DefaultMaxLabels)
        {
            int cap = Math.Max(1, Math.Min(MaxAllowedLabels, maxLabels));
            int scanLimit = Math.Max(cap * 20, 1000);
            bool scanTruncated, depthLimited;
            var rows = Expand(doc, roots, depth, scanLimit, out scanTruncated, out depthLimited,
                entity => entity.Bounds.IsValid && viewport.IsVisible(entity.Bounds));

            var candidates = new List<LabelCandidate>(rows.Count);
            if (bitmap != null && viewport != null && bitmap.Width > 0 && bitmap.Height > 0 &&
                viewport.Size.Width > 0 && viewport.Size.Height > 0)
            {
                double scaleX = (double)bitmap.Width / viewport.Size.Width;
                double scaleY = (double)bitmap.Height / viewport.Size.Height;
                foreach (var entity in rows)
                {
                    if (TryProjectEntity(viewport, entity, bitmap.Width, bitmap.Height, scaleX, scaleY,
                        out PointF anchor, out float projectedArea))
                    {
                        int entityDepth = entity.Path == null || entity.Path.Length == 0 ? 1 : entity.Path.Length;
                        candidates.Add(new LabelCandidate(entity, entityDepth, anchor, projectedArea));
                    }
                }
            }

            return RenderLabelOverlay(bitmap, candidates, cap, scanTruncated, warnings);
        }

        private static bool TryProjectEntity(RhinoViewport viewport, Entity entity, int width, int height,
            double scaleX, double scaleY, out PointF anchor, out float projectedArea)
        {
            anchor = PointF.Empty;
            projectedArea = 1f;
            if (!entity.Bounds.IsValid || !viewport.IsVisible(entity.Bounds))
                return false;

            float minX = float.MaxValue, minY = float.MaxValue;
            float maxX = float.MinValue, maxY = float.MinValue;
            int finiteCorners = 0;
            foreach (var corner in entity.Bounds.GetCorners())
            {
                var client = viewport.WorldToClient(corner);
                if (!Double.IsFinite(client.X) || !Double.IsFinite(client.Y))
                    continue;
                float px = (float)(client.X * scaleX);
                float py = (float)(client.Y * scaleY);
                if (!Single.IsFinite(px) || !Single.IsFinite(py))
                    continue;
                if (px < minX) minX = px;
                if (px > maxX) maxX = px;
                if (py < minY) minY = py;
                if (py > maxY) maxY = py;
                finiteCorners++;
            }

            if (finiteCorners > 0)
            {
                if (maxX < 0f || minX > width || maxY < 0f || minY > height)
                    return false;
                float clipW = Math.Max(0f, Math.Min(maxX, width) - Math.Max(minX, 0f));
                float clipH = Math.Max(0f, Math.Min(maxY, height) - Math.Max(minY, 0f));
                projectedArea = Math.Max(1f, clipW * clipH);
            }

            var centerClient = viewport.WorldToClient(entity.Bounds.Center);
            float ax = (float)(centerClient.X * scaleX);
            float ay = (float)(centerClient.Y * scaleY);
            if (!Single.IsFinite(ax) || !Single.IsFinite(ay) ||
                ax < 4f || ax > width - 4f || ay < 4f || ay > height - 4f)
            {
                if (finiteCorners > 0)
                {
                    ax = (Math.Max(minX, 0f) + Math.Min(maxX, width)) * 0.5f;
                    ay = (Math.Max(minY, 0f) + Math.Min(maxY, height)) * 0.5f;
                }
                else
                {
                    ax = width * 0.5f;
                    ay = height * 0.5f;
                }
            }

            float edgeX = Math.Min(6f, Math.Max(0f, width * 0.5f - 1f));
            float edgeY = Math.Min(6f, Math.Max(0f, height * 0.5f - 1f));
            anchor = new PointF(
                Math.Max(edgeX, Math.Min(ax, width - edgeX)),
                Math.Max(edgeY, Math.Min(ay, height - edgeY)));
            return true;
        }

        internal static JObject RenderLabelOverlay(Bitmap bitmap, IReadOnlyList<LabelCandidate> candidates,
            int maxLabels, bool scanTruncated, JArray warnings)
        {
            int cap = Math.Max(1, Math.Min(MaxAllowedLabels, maxLabels));
            int totalCandidates = candidates?.Count ?? 0;
            var entries = new JArray();

            if (bitmap == null || bitmap.Width < 16 || bitmap.Height < 16 || totalCandidates == 0)
            {
                bool emptyTruncated = scanTruncated || totalCandidates > 0;
                if (emptyTruncated && warnings != null)
                    warnings.Add($"labels: showing 0 of {(scanTruncated ? totalCandidates + "+" : totalCandidates.ToString())} visible entities (max_labels={cap}).");
                return BuildLegend(cap, totalCandidates, 0, emptyTruncated, entries);
            }

            int width = bitmap.Width;
            int height = bitmap.Height;
            float rowBand = Math.Max(24f, height / 20f);

            var selected = candidates
                .OrderByDescending(PriorityScore)
                .ThenBy(c => c.Entity.Kind, StringComparer.Ordinal)
                .ThenBy(c => c.Entity.Name, StringComparer.Ordinal)
                .ThenBy(c => c.Entity.Id)
                .Take(cap)
                .OrderBy(c => (int)(c.Anchor.Y / rowBand))
                .ThenBy(c => c.Anchor.X)
                .ThenBy(c => c.Entity.Kind, StringComparer.Ordinal)
                .ThenBy(c => c.Entity.Name, StringComparer.Ordinal)
                .ThenBy(c => c.Entity.Id)
                .ToList();

            // Spread identical or nearly stacked anchors slightly so concentric members stay distinguishable.
            var anchors = new List<PointF>(selected.Count);
            float padEdgeX = Math.Min(6f, width * 0.5f);
            float padEdgeY = Math.Min(6f, height * 0.5f);
            foreach (var c in selected)
            {
                var pt = c.Anchor;
                if (anchors.Any(a => (a.X - pt.X) * (a.X - pt.X) + (a.Y - pt.Y) * (a.Y - pt.Y) < 36f))
                {
                    for (int k = 1; k <= 16; k++)
                    {
                        double ang = k * (2.0 * Math.PI / 8.0);
                        float r = 7f * (1 + (k - 1) / 8);
                        var shifted = new PointF(
                            Math.Max(padEdgeX, Math.Min(width - padEdgeX, pt.X + (float)(Math.Cos(ang) * r))),
                            Math.Max(padEdgeY, Math.Min(height - padEdgeY, pt.Y + (float)(Math.Sin(ang) * r))));
                        if (!anchors.Any(a => (a.X - shifted.X) * (a.X - shifted.X) + (a.Y - shifted.Y) * (a.Y - shifted.Y) < 36f))
                        {
                            pt = shifted;
                            break;
                        }
                    }
                }
                anchors.Add(pt);
            }

            var anchorZones = anchors.Select(a => new RectangleF(a.X - 5f, a.Y - 5f, 10f, 10f)).ToList();
            var placed = new List<PlacedLabel>();
            var occupied = new List<RectangleF>();

            using (var graphics = Graphics.FromImage(bitmap))
            {
                graphics.SmoothingMode = SmoothingMode.AntiAlias;
                graphics.TextRenderingHint = TextRenderingHint.ClearTypeGridFit;

                float fontSize = Math.Min(width, height) < 520 ? 9.5f : 10f;
                using (var badgeFont = new System.Drawing.Font("Segoe UI", fontSize, FontStyle.Bold, GraphicsUnit.Pixel))
                using (var pillBg = new SolidBrush(Color.FromArgb(232, 18, 24, 34)))
                using (var pillBorder = new Pen(Color.FromArgb(230, 255, 255, 255), 1.0f))
                using (var textFg = new SolidBrush(Color.White))
                using (var dotFill = new SolidBrush(Color.FromArgb(255, 255, 167, 38)))
                using (var dotRing = new Pen(Color.FromArgb(245, 16, 20, 28), 1.4f))
                using (var leaderHalo = new Pen(Color.FromArgb(215, 16, 20, 28), 2.5f))
                using (var leaderPen = new Pen(Color.FromArgb(240, 255, 193, 7), 1.25f))
                {
                    for (int i = 0; i < selected.Count; i++)
                    {
                        var entity = selected[i].Entity;
                        var anchor = anchors[i];
                        string tag = "#" + (placed.Count + 1);
                        var measured = graphics.MeasureString(tag, badgeFont, 200, StringFormat.GenericTypographic);
                        float bw = (float)Math.Ceiling(measured.Width) + 8f;
                        float bh = (float)Math.Ceiling(measured.Height) + 4f;

                        var slot = FindBestSlot(anchor, bw, bh, width, height, occupied, anchorZones, placed);
                        if (!slot.HasValue)
                            continue;

                        var rect = slot.Value;
                        var end = ClosestPointOnRect(anchor, rect);
                        float dist = (float)Math.Sqrt((end.X - anchor.X) * (end.X - anchor.X) + (end.Y - anchor.Y) * (end.Y - anchor.Y));
                        occupied.Add(rect);
                        placed.Add(new PlacedLabel
                        {
                            Tag = tag,
                            Entity = entity,
                            Rect = rect,
                            Anchor = anchor,
                            LeaderEnd = end,
                            HasLeader = dist > 3.5f
                        });
                    }

                    // 3-pass painter's order: leader lines, anchor dots, then pill badges on top.
                    foreach (var badge in placed)
                    {
                        if (!badge.HasLeader) continue;
                        graphics.DrawLine(leaderHalo, badge.Anchor, badge.LeaderEnd);
                        graphics.DrawLine(leaderPen, badge.Anchor, badge.LeaderEnd);
                    }

                    foreach (var badge in placed)
                    {
                        graphics.FillEllipse(dotFill, badge.Anchor.X - 3f, badge.Anchor.Y - 3f, 6f, 6f);
                        graphics.DrawEllipse(dotRing, badge.Anchor.X - 3f, badge.Anchor.Y - 3f, 6f, 6f);
                    }

                    foreach (var badge in placed)
                    {
                        using (var path = RoundedRect(badge.Rect, 3f))
                        {
                            graphics.FillPath(pillBg, path);
                            graphics.DrawPath(pillBorder, path);
                        }
                        graphics.DrawString(badge.Tag, badgeFont, textFg, badge.Rect.X + 4f, badge.Rect.Y + 2f, StringFormat.GenericTypographic);
                    }
                }
            }

            foreach (var badge in placed)
            {
                entries.Add(new JObject
                {
                    ["tag"] = badge.Tag,
                    ["id"] = badge.Entity.Id.ToString(),
                    ["name"] = badge.Entity.Name ?? "",
                    ["layer"] = badge.Entity.Layer == null ? JValue.CreateNull() : new JValue(badge.Entity.Layer),
                    ["kind"] = badge.Entity.Kind ?? ""
                });
            }

            bool truncated = scanTruncated || totalCandidates > placed.Count;
            if (truncated && warnings != null)
            {
                string totalLabel = scanTruncated ? totalCandidates + "+" : totalCandidates.ToString();
                warnings.Add($"labels: showing {placed.Count} of {totalLabel} visible entities (max_labels={cap}); raise max_labels (up to {MaxAllowedLabels}), capture a narrower target/group/block, or zoom in.");
            }

            return BuildLegend(cap, totalCandidates, placed.Count, truncated, entries);
        }

        private static JObject BuildLegend(int maxLabels, int total, int shown, bool truncated, JArray entries)
        {
            return new JObject
            {
                ["max_labels"] = maxLabels,
                ["total"] = total,
                ["shown"] = shown,
                ["truncated"] = truncated,
                ["entries"] = entries
            };
        }

        private static float PriorityScore(LabelCandidate candidate)
        {
            bool hasName = !String.IsNullOrWhiteSpace(candidate.Entity.Name);
            bool isAggregate = candidate.Entity.Kind == "Group" || candidate.Entity.Kind == "Block";
            return (float)Math.Log10(1.0 + Math.Max(1f, candidate.ProjectedArea)) * 100f
                 + (hasName ? 120f : 0f)
                 + (isAggregate ? 40f : 0f)
                 - Math.Max(0, candidate.Depth - 1) * 35f;
        }

        private static RectangleF? FindBestSlot(
            PointF anchor, float bw, float bh, int width, int height,
            List<RectangleF> occupied, List<RectangleF> anchorZones, List<PlacedLabel> placed)
        {
            float margin = 4f;
            float pad = 2.5f;
            if (width < bw + margin * 2f || height < bh + margin * 2f)
                return null;

            RectangleF? bestRect = null;
            double bestCost = double.MaxValue;

            var offsets = new List<(float dx, float dy)>(360);
            float gap = 9f;
            offsets.Add((-bw / 2f, -bh - gap));
            offsets.Add((-bw / 2f, gap));
            offsets.Add((gap, -bh / 2f));
            offsets.Add((-bw - gap, -bh / 2f));
            offsets.Add((gap * 0.75f, -bh - gap * 0.75f));
            offsets.Add((-bw - gap * 0.75f, -bh - gap * 0.75f));
            offsets.Add((gap * 0.75f, gap * 0.75f));
            offsets.Add((-bw - gap * 0.75f, gap * 0.75f));

            for (int ring = 2; ring <= 22; ring++)
            {
                float r = ring * 8f;
                int steps = 12 + ring;
                for (int s = 0; s < steps; s++)
                {
                    double ang = (2.0 * Math.PI * s) / steps - Math.PI / 2.0;
                    offsets.Add(((float)(Math.Cos(ang) * r) - bw / 2f, (float)(Math.Sin(ang) * r) - bh / 2f));
                }
            }

            foreach (var (dx, dy) in offsets)
            {
                float rx = Math.Max(margin, Math.Min(anchor.X + dx, width - bw - margin));
                float ry = Math.Max(margin, Math.Min(anchor.Y + dy, height - bh - margin));
                var cand = new RectangleF(rx, ry, bw, bh);
                var inflated = RectangleF.Inflate(cand, pad, pad);
                if (occupied.Any(p => p.IntersectsWith(inflated)))
                    continue;

                var end = ClosestPointOnRect(anchor, cand);
                double dist = Math.Sqrt((end.X - anchor.X) * (end.X - anchor.X) + (end.Y - anchor.Y) * (end.Y - anchor.Y));
                double cost = dist;

                int dotHits = anchorZones.Count(z => z.IntersectsWith(cand));
                cost += dotHits * 90.0;

                if (dist > 3.5)
                {
                    foreach (var pb in placed)
                    {
                        if (SegmentIntersectsRect(anchor, end, pb.Rect))
                            cost += 70.0;
                        if (pb.HasLeader && SegmentsIntersect(anchor, end, pb.Anchor, pb.LeaderEnd))
                            cost += 55.0;
                    }
                }

                if (cost < bestCost)
                {
                    bestCost = cost;
                    bestRect = cand;
                    if (dotHits == 0 && cost <= 14.0)
                        return bestRect;
                }
            }

            return bestRect;
        }

        private static bool SegmentsIntersect(PointF a1, PointF a2, PointF b1, PointF b2)
        {
            float d1 = Cross(b1, b2, a1), d2 = Cross(b1, b2, a2);
            float d3 = Cross(a1, a2, b1), d4 = Cross(a1, a2, b2);
            return ((d1 > 0f && d2 < 0f) || (d1 < 0f && d2 > 0f)) && ((d3 > 0f && d4 < 0f) || (d3 < 0f && d4 > 0f));
        }

        private static float Cross(PointF a, PointF b, PointF c) =>
            (b.X - a.X) * (c.Y - a.Y) - (b.Y - a.Y) * (c.X - a.X);

        private static bool SegmentIntersectsRect(PointF p1, PointF p2, RectangleF r)
        {
            if (r.Contains(p1) || r.Contains(p2)) return true;
            var tl = new PointF(r.Left, r.Top);
            var tr = new PointF(r.Right, r.Top);
            var br = new PointF(r.Right, r.Bottom);
            var bl = new PointF(r.Left, r.Bottom);
            return SegmentsIntersect(p1, p2, tl, tr) || SegmentsIntersect(p1, p2, tr, br)
                || SegmentsIntersect(p1, p2, br, bl) || SegmentsIntersect(p1, p2, bl, tl);
        }

        private static PointF ClosestPointOnRect(PointF p, RectangleF r) =>
            new PointF(Math.Max(r.Left, Math.Min(p.X, r.Right)), Math.Max(r.Top, Math.Min(p.Y, r.Bottom)));

        private static GraphicsPath RoundedRect(RectangleF rect, float radius)
        {
            var path = new GraphicsPath();
            float d = radius * 2f;
            path.AddArc(rect.X, rect.Y, d, d, 180f, 90f);
            path.AddArc(rect.Right - d, rect.Y, d, d, 270f, 90f);
            path.AddArc(rect.Right - d, rect.Bottom - d, d, d, 0f, 90f);
            path.AddArc(rect.X, rect.Bottom - d, d, d, 90f, 90f);
            path.CloseFigure();
            return path;
        }
    }
}
