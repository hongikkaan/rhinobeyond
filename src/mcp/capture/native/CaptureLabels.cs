using System;
using System.Collections.Generic;
using System.Drawing;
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

        public static void DrawLabels(RhinoDoc doc, Bitmap bitmap, RhinoViewport viewport,
            IEnumerable<Entity> roots, int depth, JArray warnings)
        {
            bool truncated, depthLimited;
            var rows = Expand(doc, roots, depth, 200, out truncated, out depthLimited,
                entity => entity.Bounds.IsValid && viewport.IsVisible(entity.Bounds));
            if (truncated) warnings.Add("labels: limited to 200 entities; capture a group/block or lower depth for a smaller scope.");
            using (var graphics = Graphics.FromImage(bitmap))
            using (var font = new System.Drawing.Font("Segoe UI", 9f, GraphicsUnit.Pixel))
            using (var background = new SolidBrush(Color.FromArgb(220, 22, 27, 35)))
            using (var foreground = new SolidBrush(Color.White))
            {
                var occupied = new List<RectangleF>();
                foreach (var entity in rows)
                {
                    if (!entity.Bounds.IsValid || !viewport.IsVisible(entity.Bounds)) continue;
                    var point = viewport.WorldToClient(entity.Bounds.Center);
                    float x = (float)(point.X * bitmap.Width / viewport.Size.Width);
                    float y = (float)(point.Y * bitmap.Height / viewport.Size.Height);
                    string name = entity.Name.Length > 64 ? entity.Name.Substring(0, 64) + "…" : entity.Name;
                    string text = (String.IsNullOrWhiteSpace(name) ? entity.Kind : name) + "\n" + entity.Id;
                    var size = graphics.MeasureString(text, font);
                    var rect = new RectangleF(Math.Max(0, Math.Min(x, bitmap.Width - size.Width - 8)),
                        Math.Max(0, Math.Min(y, bitmap.Height - size.Height - 4)), size.Width + 8, size.Height + 4);
                    // A bounded vertical nudge keeps nearby labels readable without hiding entities silently.
                    for (int step = 0; step < 8 && occupied.Any(r => r.IntersectsWith(rect)); step++)
                        rect.Y = Math.Max(0, Math.Min(rect.Y + size.Height + 4, bitmap.Height - rect.Height));
                    occupied.Add(rect);
                    graphics.FillRectangle(background, rect);
                    graphics.DrawString(text, font, foreground, rect.X + 4, rect.Y + 2);
                }
            }
        }
    }
}
