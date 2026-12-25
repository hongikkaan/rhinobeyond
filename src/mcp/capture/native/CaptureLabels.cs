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
        private const int MaxScanEntities = 20000;

        internal readonly struct LabelCandidate
        {
            public LabelCandidate(Entity entity, int depth, PointF anchor, float projectedArea, bool isFocused = false)
            {
                Entity = entity;
                Depth = depth;
                Anchor = anchor;
                ProjectedArea = projectedArea;
                IsFocused = isFocused;
            }

            public Entity Entity { get; }
            public int Depth { get; }
            public PointF Anchor { get; }
            public float ProjectedArea { get; }
            public bool IsFocused { get; }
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

        private readonly struct ProjectionContext
        {
            public ProjectionContext(
                RhinoViewport viewport,
                int width,
                int height,
                double scaleX,
                double scaleY,
                bool hasNearPlane,
                Plane nearPlane,
                Vector3d nearInward,
                Point3d cameraLocation,
                Vector3d cameraDirection,
                List<Plane> clippingPlanes,
                double clipEpsilon,
                double unitScaleToMeters,
                ZBufferCapture zBuffer)
            {
                Viewport = viewport;
                Width = width;
                Height = height;
                ScaleX = scaleX;
                ScaleY = scaleY;
                HasNearPlane = hasNearPlane;
                NearPlane = nearPlane;
                NearInward = nearInward;
                CameraLocation = cameraLocation;
                CameraDirection = cameraDirection;
                ClippingPlanes = clippingPlanes;
                ClipEpsilon = clipEpsilon;
                UnitScaleToMeters = unitScaleToMeters;
                ZBuffer = zBuffer;
            }

            public RhinoViewport Viewport { get; }
            public int Width { get; }
            public int Height { get; }
            public double ScaleX { get; }
            public double ScaleY { get; }
            public bool HasNearPlane { get; }
            public Plane NearPlane { get; }
            public Vector3d NearInward { get; }
            public Point3d CameraLocation { get; }
            public Vector3d CameraDirection { get; }
            public List<Plane> ClippingPlanes { get; }
            public double ClipEpsilon { get; }
            public double UnitScaleToMeters { get; }
            public ZBufferCapture ZBuffer { get; }

            public double SignedNearDepth(Point3d point)
            {
                if (!HasNearPlane) return 1.0;
                return (point - NearPlane.Origin) * NearInward;
            }

            public double CameraDepth(Point3d point)
            {
                return (point - CameraLocation) * CameraDirection;
            }

            public bool IsClippedPoint(Point3d point)
            {
                if (ClippingPlanes == null || ClippingPlanes.Count == 0) return false;
                for (int i = 0; i < ClippingPlanes.Count; i++)
                {
                    // Rhino ClippingPlaneSurface.Plane normal points toward the clipped (hidden) half-space.
                    if (ClippingPlanes[i].DistanceTo(point) > ClipEpsilon)
                        return true;
                }
                return false;
            }

            public bool IsBoundsFullyClipped(BoundingBox bounds)
            {
                if (ClippingPlanes == null || ClippingPlanes.Count == 0 || !bounds.IsValid) return false;
                var corners = bounds.GetCorners();
                if (corners == null || corners.Length == 0) return false;
                for (int i = 0; i < ClippingPlanes.Count; i++)
                {
                    var plane = ClippingPlanes[i];
                    bool allClipped = true;
                    for (int c = 0; c < corners.Length; c++)
                    {
                        if (plane.DistanceTo(corners[c]) <= ClipEpsilon)
                        {
                            allClipped = false;
                            break;
                        }
                    }
                    if (allClipped) return true;
                }
                return false;
            }
        }

        private static readonly int[,] BoxEdges =
        {
            { 0, 1 }, { 1, 2 }, { 2, 3 }, { 3, 0 },
            { 4, 5 }, { 5, 6 }, { 6, 7 }, { 7, 4 },
            { 0, 4 }, { 1, 5 }, { 2, 6 }, { 3, 7 }
        };

        public static JObject DrawLabels(RhinoDoc doc, Bitmap bitmap, RhinoViewport viewport,
            IEnumerable<Entity> roots, int depth, JArray warnings, int maxLabels = DefaultMaxLabels,
            ISet<Guid> priorityObjectIds = null, Guid? sourceViewportId = null)
        {
            int cap = Math.Max(1, Math.Min(MaxAllowedLabels, maxLabels));
            int scanLimit = Math.Max(cap * 200, MaxScanEntities);

            var clippingPlanes = CollectActiveClippingPlanes(doc, viewport, sourceViewportId);
            double clipEps = Math.Max(1e-4, doc != null ? doc.ModelAbsoluteTolerance : 1e-3);

            bool scanTruncated, depthLimited;
            var rows = Expand(doc, roots, depth, scanLimit, out scanTruncated, out depthLimited,
                entity => entity.Bounds.IsValid &&
                          viewport != null &&
                          viewport.IsVisible(entity.Bounds) &&
                          !IsBoundsFullyClippedByPlanes(entity.Bounds, clippingPlanes, clipEps));

            var candidates = new List<LabelCandidate>(rows.Count);
            if (bitmap != null && viewport != null && bitmap.Width > 0 && bitmap.Height > 0 &&
                viewport.Size.Width > 0 && viewport.Size.Height > 0 && rows.Count > 0)
            {
                double scaleX = (double)bitmap.Width / viewport.Size.Width;
                double scaleY = (double)bitmap.Height / viewport.Size.Height;

                var camLoc = viewport.CameraLocation;
                var camDir = viewport.CameraDirection;
                if (camDir.IsValid && camDir.Length > 1e-9)
                    camDir.Unitize();
                else
                    camDir = new Vector3d(0, 0, -1);

                bool hasNear = viewport.GetFrustumNearPlane(out Plane nearPlane) && nearPlane.IsValid;
                Vector3d nearInward = camDir;
                if (hasNear)
                {
                    nearInward = nearPlane.Normal;
                    if (nearInward.IsValid && nearInward.Length > 1e-9)
                    {
                        nearInward.Unitize();
                        if (nearInward * camDir < 0.0)
                            nearInward = -nearInward;
                    }
                    else
                    {
                        hasNear = false;
                    }
                }

                double unitScale = ResolveModelUnitsPerMeter(doc);

                ZBufferCapture zBuffer = null;
                try
                {
                    if (ShouldUseZBufferOcclusion(viewport))
                    {
                        var captured = new ZBufferCapture(viewport);
                        if (captured.HitCount() > 0)
                            zBuffer = captured;
                        else
                            captured.Dispose();
                    }
                }
                catch
                {
                    zBuffer?.Dispose();
                    zBuffer = null;
                }

                try
                {
                    var ctx = new ProjectionContext(
                        viewport, bitmap.Width, bitmap.Height, scaleX, scaleY,
                        hasNear, nearPlane, nearInward, camLoc, camDir,
                        clippingPlanes, clipEps, unitScale, zBuffer);

                    foreach (var entity in rows)
                    {
                        if (TryProjectEntity(in ctx, entity, out PointF anchor, out float projectedArea))
                        {
                            int entityDepth = entity.Path == null || entity.Path.Length == 0 ? 1 : entity.Path.Length;
                            bool isFocused = IsEntityFocused(entity, priorityObjectIds);
                            candidates.Add(new LabelCandidate(entity, entityDepth, anchor, projectedArea, isFocused));
                        }
                    }
                }
                finally
                {
                    zBuffer?.Dispose();
                }
            }

            return RenderLabelOverlay(bitmap, candidates, cap, scanTruncated, warnings);
        }

        private static bool IsEntityFocused(Entity entity, ISet<Guid> priorityObjectIds)
        {
            if (priorityObjectIds == null || priorityObjectIds.Count == 0 || entity == null)
                return false;
            if (priorityObjectIds.Contains(entity.Id))
                return true;
            if (entity.Members != null)
            {
                for (int i = 0; i < entity.Members.Length; i++)
                {
                    if (entity.Members[i] != null && priorityObjectIds.Contains(entity.Members[i].Id))
                        return true;
                }
            }
            return false;
        }

        private static double ResolveModelUnitsPerMeter(RhinoDoc doc)
        {
            if (doc == null) return 1.0;
            try
            {
                double scale = RhinoMath.UnitScale(UnitSystem.Meters, doc.ModelUnitSystem);
                if (Double.IsFinite(scale) && scale > 1e-6)
                    return scale;
            }
            catch
            {
                // Fall back to 1.0 when unit system is unset or custom.
            }
            return 1.0;
        }

        private static bool ShouldUseZBufferOcclusion(RhinoViewport viewport)
        {
            var mode = viewport?.DisplayMode;
            if (mode == null) return false;
            var attrs = mode.DisplayAttributes;
            if (attrs != null)
            {
                if (!attrs.ShadingEnabled) return false;
                if (attrs.XrayAllObjects) return false;
            }
            string name = mode.EnglishName ?? "";
            if (name.IndexOf("wireframe", StringComparison.OrdinalIgnoreCase) >= 0 ||
                name.IndexOf("x-ray", StringComparison.OrdinalIgnoreCase) >= 0 ||
                name.IndexOf("xray", StringComparison.OrdinalIgnoreCase) >= 0 ||
                name.IndexOf("ghost", StringComparison.OrdinalIgnoreCase) >= 0)
                return false;
            return true;
        }

        private static List<Plane> CollectActiveClippingPlanes(RhinoDoc doc, RhinoViewport viewport, Guid? sourceViewportId)
        {
            var planes = new List<Plane>();
            if (doc == null || viewport == null) return planes;
            var seen = new HashSet<Guid>();
            try
            {
                var found = doc.Objects.FindClippingPlanesForViewport(viewport);
                if (found != null)
                {
                    foreach (var cp in found)
                    {
                        if (cp == null || cp.IsDeleted || !seen.Add(cp.Id)) continue;
                        var surf = cp.ClippingPlaneGeometry;
                        if (surf != null && surf.Plane.IsValid)
                            planes.Add(surf.Plane);
                    }
                }
            }
            catch
            {
                // Ignore if viewport/table does not support clipping plane lookup.
            }

            if (sourceViewportId.HasValue && sourceViewportId.Value != Guid.Empty && sourceViewportId.Value != viewport.Id)
            {
                try
                {
                    foreach (var obj in doc.Objects.GetObjectList(new ObjectEnumeratorSettings
                    {
                        NormalObjects = true, HiddenObjects = true, LockedObjects = true,
                        ReferenceObjects = true, DeletedObjects = false, IdefObjects = false
                    }))
                    {
                        if (!(obj is ClippingPlaneObject cp) || cp.IsDeleted || !seen.Add(cp.Id)) continue;
                        var surf = cp.ClippingPlaneGeometry;
                        if (surf == null || !surf.Plane.IsValid) continue;
                        var vpIds = surf.ViewportIds();
                        if (vpIds != null && vpIds.Contains(sourceViewportId.Value))
                            planes.Add(surf.Plane);
                    }
                }
                catch
                {
                    // Detached named-view fallback is best-effort.
                }
            }

            return planes;
        }

        private static bool IsBoundsFullyClippedByPlanes(BoundingBox bounds, List<Plane> planes, double clipEps)
        {
            if (planes == null || planes.Count == 0 || !bounds.IsValid) return false;
            var corners = bounds.GetCorners();
            if (corners == null || corners.Length == 0) return false;
            for (int i = 0; i < planes.Count; i++)
            {
                var plane = planes[i];
                bool allClipped = true;
                for (int c = 0; c < corners.Length; c++)
                {
                    if (plane.DistanceTo(corners[c]) <= clipEps)
                    {
                        allClipped = false;
                        break;
                    }
                }
                if (allClipped) return true;
            }
            return false;
        }

        private static bool TryProjectEntity(in ProjectionContext ctx, Entity entity, out PointF anchor, out float projectedArea)
        {
            anchor = PointF.Empty;
            projectedArea = 1f;
            if (!entity.Bounds.IsValid || !ctx.Viewport.IsVisible(entity.Bounds) || ctx.IsBoundsFullyClipped(entity.Bounds))
                return false;

            if (!TryComputeClippedProjectedArea(in ctx, entity.Bounds, out projectedArea))
                return false;

            bool isWireEntity = IsWireLikeKind(entity.Kind);
            var samples = new List<Point3d>(32);
            CollectGeometrySamples(entity, samples, maxSamples: 32);

            if (samples.Count == 0)
            {
                // Offline/mock GeometryProxy fallback: only accept Bounds.Center or front-of-near-plane corners that project inside the viewport.
                samples.Add(entity.Bounds.Center);
                var corners = entity.Bounds.GetCorners();
                if (corners != null)
                {
                    foreach (var corner in corners)
                        samples.Add(corner);
                }
            }

            float marginX = Math.Min(6f, Math.Max(2f, ctx.Width * 0.5f - 1f));
            float marginY = Math.Min(6f, Math.Max(2f, ctx.Height * 0.5f - 1f));
            float centerX = ctx.Width * 0.5f;
            float centerY = ctx.Height * 0.5f;

            bool foundAnchor = false;
            PointF bestAnchor = PointF.Empty;
            double bestScore = double.MaxValue;

            for (int i = 0; i < samples.Count; i++)
            {
                var pt = samples[i];
                if (!pt.IsValid) continue;
                if (ctx.SignedNearDepth(pt) < 0.0) continue;
                if (ctx.IsClippedPoint(pt)) continue;

                var client = ctx.Viewport.WorldToClient(pt);
                if (!Double.IsFinite(client.X) || !Double.IsFinite(client.Y)) continue;
                float px = (float)(client.X * ctx.ScaleX);
                float py = (float)(client.Y * ctx.ScaleY);
                if (!Single.IsFinite(px) || !Single.IsFinite(py)) continue;
                if (px < marginX || px > ctx.Width - marginX || py < marginY || py > ctx.Height - marginY)
                    continue;

                if (ctx.ZBuffer != null && IsOccludedByZBuffer(in ctx, pt, client.X, client.Y, isWireEntity))
                    continue;

                // Prefer earlier (more central/representative) surface samples, slightly favoring points closer to frame interior.
                double dx = (px - centerX) / Math.Max(1.0, ctx.Width);
                double dy = (py - centerY) / Math.Max(1.0, ctx.Height);
                double edgeDist = Math.Min(Math.Min(px, ctx.Width - px), Math.Min(py, ctx.Height - py));
                double edgePenalty = edgeDist < 18.0 ? (18.0 - edgeDist) * 0.15 : 0.0;
                double score = i * 0.25 + (dx * dx + dy * dy) + edgePenalty;

                if (score < bestScore)
                {
                    bestScore = score;
                    bestAnchor = new PointF(px, py);
                    foundAnchor = true;
                }
            }

            if (!foundAnchor)
                return false;

            anchor = bestAnchor;
            return true;
        }

        private static bool TryComputeClippedProjectedArea(in ProjectionContext ctx, BoundingBox bounds, out float projectedArea)
        {
            projectedArea = 1f;
            var corners = bounds.GetCorners();
            if (corners == null || corners.Length != 8)
                return false;

            var depths = new double[8];
            int inFrontCount = 0;
            for (int i = 0; i < 8; i++)
            {
                depths[i] = ctx.SignedNearDepth(corners[i]);
                if (depths[i] >= 0.0) inFrontCount++;
            }

            if (inFrontCount == 0)
                return false;

            float minX = float.MaxValue, minY = float.MaxValue;
            float maxX = float.MinValue, maxY = float.MinValue;
            int projectedPoints = 0;
            var viewport = ctx.Viewport;
            double scaleX = ctx.ScaleX;
            double scaleY = ctx.ScaleY;

            void Accumulate(Point3d worldPt)
            {
                var client = viewport.WorldToClient(worldPt);
                if (!Double.IsFinite(client.X) || !Double.IsFinite(client.Y)) return;
                float px = (float)(client.X * scaleX);
                float py = (float)(client.Y * scaleY);
                if (!Single.IsFinite(px) || !Single.IsFinite(py)) return;
                if (px < minX) minX = px;
                if (px > maxX) maxX = px;
                if (py < minY) minY = py;
                if (py > maxY) maxY = py;
                projectedPoints++;
            }

            for (int i = 0; i < 8; i++)
            {
                if (depths[i] >= 0.0)
                    Accumulate(corners[i]);
            }

            if (inFrontCount < 8)
            {
                // Clip bounding box edges against the near plane so behind-camera corners never invert projection.
                for (int e = 0; e < 12; e++)
                {
                    int i0 = BoxEdges[e, 0];
                    int i1 = BoxEdges[e, 1];
                    double d0 = depths[i0];
                    double d1 = depths[i1];
                    if ((d0 >= 0.0) == (d1 >= 0.0)) continue;
                    double denom = d0 - d1;
                    if (Math.Abs(denom) < 1e-12) continue;
                    double t = d0 / denom;
                    var clipped = corners[i0] + (corners[i1] - corners[i0]) * t;
                    Accumulate(clipped);
                }
            }

            if (projectedPoints == 0)
                return false;

            if (maxX < 0f || minX > ctx.Width || maxY < 0f || minY > ctx.Height)
                return false;

            float clipW = Math.Max(0f, Math.Min(maxX, ctx.Width) - Math.Max(minX, 0f));
            float clipH = Math.Max(0f, Math.Min(maxY, ctx.Height) - Math.Max(minY, 0f));
            if (clipW <= 0f || clipH <= 0f)
                return false;

            projectedArea = Math.Max(1f, clipW * clipH);
            return true;
        }

        private static bool IsOccludedByZBuffer(in ProjectionContext ctx, Point3d samplePoint, double clientX, double clientY, bool isWireEntity)
        {
            int vx = (int)Math.Round(clientX);
            int vy = (int)Math.Round(clientY);
            int maxW = ctx.Viewport.Size.Width;
            int maxH = ctx.Viewport.Size.Height;
            if (vx < 0 || vx >= maxW || vy < 0 || vy >= maxH)
                return true;

            double sampleDepth = ctx.CameraDepth(samplePoint);
            bool hasHit = false;
            double closestHitDepth = double.MaxValue;

            // Sample a small 3x3 pixel neighborhood to absorb sub-pixel rasterization jitter.
            for (int dy = -1; dy <= 1; dy++)
            {
                int sy = vy + dy;
                if (sy < 0 || sy >= maxH) continue;
                for (int dx = -1; dx <= 1; dx++)
                {
                    int sx = vx + dx;
                    if (sx < 0 || sx >= maxW) continue;
                    var hit = ctx.ZBuffer.WorldPointAt(sx, sy);
                    if (!hit.IsValid) continue;
                    double hitDepth = ctx.CameraDepth(hit);
                    if (!Double.IsFinite(hitDepth)) continue;
                    if (hitDepth < closestHitDepth)
                        closestHitDepth = hitDepth;
                    hasHit = true;
                }
            }

            if (!hasHit)
            {
                // For solid entities in opaque display modes, zero z-buffer hits means empty background (void/hole).
                // Wire-like entities (curves/points/dots) may not populate the z-buffer, so allow them on empty background.
                return !isWireEntity;
            }

            // Allow small tessellation/surface tolerance scaled to document units and viewing distance.
            double minTol = 0.05 * ctx.UnitScaleToMeters;
            double maxTol = 0.25 * ctx.UnitScaleToMeters;
            double distTol = Math.Abs(sampleDepth) * 0.008;
            double tolerance = Math.Max(minTol, Math.Min(maxTol, distTol));
            return sampleDepth > closestHitDepth + tolerance;
        }

        private static void CollectGeometrySamples(Entity entity, List<Point3d> samples, int maxSamples)
        {
            if (entity == null || samples.Count >= maxSamples) return;

            if (entity.Kind == "Group" && entity.Members != null && entity.Members.Length > 0)
            {
                var orderedMembers = entity.Members
                    .Where(m => m != null && !m.IsDeleted && m.Geometry != null)
                    .OrderByDescending(m =>
                    {
                        var b = m.Geometry.GetBoundingBox(true);
                        return b.IsValid ? b.Diagonal.Length : 0.0;
                    })
                    .Take(6);
                foreach (var member in orderedMembers)
                {
                    CollectObjectGeometrySamples(member, entity.ToWorld, samples, maxSamples);
                    if (samples.Count >= maxSamples) break;
                }
                return;
            }

            if (entity.Object is InstanceObject block)
            {
                var defObjs = block.InstanceDefinition?.GetObjects();
                if (defObjs != null && defObjs.Length > 0)
                {
                    var ordered = defObjs
                        .Where(o => o != null && !o.IsDeleted && o.Geometry != null)
                        .OrderByDescending(o =>
                        {
                            var b = o.Geometry.GetBoundingBox(true);
                            return b.IsValid ? b.Diagonal.Length : 0.0;
                        })
                        .Take(6);
                    foreach (var defObj in ordered)
                    {
                        CollectObjectGeometrySamples(defObj, entity.ToWorld, samples, maxSamples);
                        if (samples.Count >= maxSamples) break;
                    }
                }
                return;
            }

            if (entity.Object != null)
                CollectObjectGeometrySamples(entity.Object, entity.ToWorld, samples, maxSamples);
        }

        private static void CollectObjectGeometrySamples(RhinoObject obj, Transform toWorld, List<Point3d> samples, int maxSamples)
        {
            if (obj == null || obj.Geometry == null || samples.Count >= maxSamples) return;
            object rawGeom = obj.Geometry;
            if (!(rawGeom is GeometryBase geom))
                return;

            void AddPoint(Point3d p)
            {
                if (!p.IsValid || samples.Count >= maxSamples) return;
                if (toWorld.IsValid && toWorld != Transform.Identity)
                    p.Transform(toWorld);
                if (p.IsValid)
                    samples.Add(p);
            }

            if (geom is Extrusion extrusion)
            {
                double[] sValues = { 0.5, 0.25, 0.75, 0.0, 1.0 };
                foreach (double s in sValues)
                {
                    if (samples.Count >= maxSamples) break;
                    using (var profile = extrusion.Profile3d(0, s))
                    {
                        if (profile == null || !profile.IsValid) continue;
                        var dom = profile.Domain;
                        AddPoint(profile.PointAt(dom.ParameterAt(0.5)));
                        AddPoint(profile.PointAt(dom.ParameterAt(0.25)));
                        AddPoint(profile.PointAt(dom.ParameterAt(0.75)));
                        AddPoint(profile.PointAt(dom.ParameterAt(0.0)));
                    }
                }
                using (var path = extrusion.PathLineCurve())
                {
                    if (path != null && path.IsValid)
                        AddPoint(path.PointAt(path.Domain.Mid));
                }
                return;
            }

            if (geom is Brep brep)
            {
                int faceCount = brep.Faces.Count;
                if (faceCount > 0)
                {
                    var faceIndices = Enumerable.Range(0, faceCount)
                        .Select(idx =>
                        {
                            var fb = brep.Faces[idx].GetBoundingBox(false);
                            double diag = fb.IsValid ? fb.Diagonal.Length : 0.0;
                            return (Index: idx, Diag: diag);
                        })
                        .OrderByDescending(x => x.Diag)
                        .Take(8);

                    foreach (var item in faceIndices)
                    {
                        if (samples.Count >= maxSamples) break;
                        var face = brep.Faces[item.Index];
                        var du = face.Domain(0);
                        var dv = face.Domain(1);
                        AddPoint(face.PointAt(du.Mid, dv.Mid));
                        if (faceCount <= 12)
                        {
                            AddPoint(face.PointAt(du.ParameterAt(0.2), dv.Mid));
                            AddPoint(face.PointAt(du.ParameterAt(0.8), dv.Mid));
                            AddPoint(face.PointAt(du.Mid, dv.ParameterAt(0.2)));
                            AddPoint(face.PointAt(du.Mid, dv.ParameterAt(0.8)));
                        }
                    }
                }

                int edgeCount = brep.Edges.Count;
                if (edgeCount > 0 && samples.Count < maxSamples)
                {
                    int step = Math.Max(1, edgeCount / 6);
                    for (int i = 0; i < edgeCount && samples.Count < maxSamples; i += step)
                    {
                        var edge = brep.Edges[i];
                        AddPoint(edge.PointAt(edge.Domain.Mid));
                    }
                }
                return;
            }

            if (geom is Surface surface)
            {
                var du = surface.Domain(0);
                var dv = surface.Domain(1);
                AddPoint(surface.PointAt(du.Mid, dv.Mid));
                AddPoint(surface.PointAt(du.ParameterAt(0.25), dv.Mid));
                AddPoint(surface.PointAt(du.ParameterAt(0.75), dv.Mid));
                AddPoint(surface.PointAt(du.Mid, dv.ParameterAt(0.25)));
                AddPoint(surface.PointAt(du.Mid, dv.ParameterAt(0.75)));
                return;
            }

            if (geom is Mesh mesh)
            {
                int vCount = mesh.Vertices.Count;
                if (vCount > 0)
                {
                    var center = mesh.GetBoundingBox(false).Center;
                    int step = Math.Max(1, vCount / 64);
                    Point3d closest = Point3d.Unset;
                    double bestDistSq = double.MaxValue;
                    for (int i = 0; i < vCount; i += step)
                    {
                        var vp = (Point3d)mesh.Vertices[i];
                        double dSq = vp.DistanceToSquared(center);
                        if (dSq < bestDistSq)
                        {
                            bestDistSq = dSq;
                            closest = vp;
                        }
                    }
                    AddPoint(closest);

                    int sampleStep = Math.Max(1, vCount / 10);
                    for (int i = 0; i < vCount && samples.Count < maxSamples; i += sampleStep)
                        AddPoint((Point3d)mesh.Vertices[i]);
                }
                return;
            }

            if (geom is Curve curve)
            {
                var dom = curve.Domain;
                // Sample interior-first along the curve so long grids/beams land on a visible on-screen segment.
                double[] tFractions = { 0.5, 0.35, 0.65, 0.2, 0.8, 0.1, 0.9, 0.05, 0.95 };
                foreach (double f in tFractions)
                    AddPoint(curve.PointAt(dom.ParameterAt(f)));
                return;
            }

            if (geom is Rhino.Geometry.Point pt)
            {
                AddPoint(pt.Location);
                return;
            }

            if (geom is TextDot dot)
            {
                AddPoint(dot.Point);
                return;
            }

            var bb = geom.GetBoundingBox(false);
            if (bb.IsValid)
                AddPoint(bb.Center);
        }

        private static bool IsWireLikeKind(string kind)
        {
            if (String.IsNullOrEmpty(kind)) return false;
            return kind.Equals("Curve", StringComparison.OrdinalIgnoreCase) ||
                   kind.Equals("Point", StringComparison.OrdinalIgnoreCase) ||
                   kind.Equals("PointSet", StringComparison.OrdinalIgnoreCase) ||
                   kind.Equals("TextDot", StringComparison.OrdinalIgnoreCase) ||
                   kind.Equals("Annotation", StringComparison.OrdinalIgnoreCase) ||
                   kind.Equals("ClipPlane", StringComparison.OrdinalIgnoreCase) ||
                   kind.Equals("Light", StringComparison.OrdinalIgnoreCase);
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

            var selected = SelectSpatiallyBalancedCandidates(candidates, cap, width, height)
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

        private static List<LabelCandidate> SelectSpatiallyBalancedCandidates(
            IReadOnlyList<LabelCandidate> candidates, int cap, int width, int height)
        {
            if (candidates.Count <= cap)
                return candidates.ToList();

            double aspect = (double)width / Math.Max(1, height);
            int cols = Math.Max(3, Math.Min(8, (int)Math.Ceiling(Math.Sqrt(cap * Math.Max(0.5, aspect)))));
            int rows = Math.Max(3, Math.Min(6, (int)Math.Ceiling(cols / Math.Max(0.5, aspect))));

            var focused = new List<LabelCandidate>();
            var buckets = new Dictionary<int, List<(LabelCandidate Candidate, float Score)>>();

            foreach (var c in candidates)
            {
                if (c.IsFocused)
                {
                    focused.Add(c);
                    continue;
                }
                int gx = Math.Max(0, Math.Min(cols - 1, (int)(c.Anchor.X / Math.Max(1f, width) * cols)));
                int gy = Math.Max(0, Math.Min(rows - 1, (int)(c.Anchor.Y / Math.Max(1f, height) * rows)));
                int key = gy * cols + gx;
                if (!buckets.TryGetValue(key, out var list))
                {
                    list = new List<(LabelCandidate, float)>();
                    buckets[key] = list;
                }
                list.Add((c, PriorityScore(c)));
            }

            var result = new List<LabelCandidate>(cap);
            if (focused.Count > 0)
            {
                result.AddRange(focused
                    .OrderByDescending(PriorityScore)
                    .ThenBy(c => c.Entity.Kind, StringComparer.Ordinal)
                    .ThenBy(c => c.Entity.Name, StringComparer.Ordinal)
                    .ThenBy(c => c.Entity.Id)
                    .Take(cap));
                if (result.Count >= cap)
                    return result;
            }

            foreach (var list in buckets.Values)
            {
                list.Sort((a, b) =>
                {
                    int cmp = b.Score.CompareTo(a.Score);
                    if (cmp != 0) return cmp;
                    cmp = StringComparer.Ordinal.Compare(a.Candidate.Entity.Kind, b.Candidate.Entity.Kind);
                    if (cmp != 0) return cmp;
                    cmp = StringComparer.Ordinal.Compare(a.Candidate.Entity.Name, b.Candidate.Entity.Name);
                    if (cmp != 0) return cmp;
                    return a.Candidate.Entity.Id.CompareTo(b.Candidate.Entity.Id);
                });
            }

            // Pick iteratively with per-cell crowding decay so comparable structural members spread across
            // the whole viewport while high-priority named solids still outrank tiny unnamed clutter.
            const float CrowdingDecayPerPick = 85f;
            var pickedPerCell = new Dictionary<int, int>(buckets.Count);
            var cellKeys = buckets.Keys.ToList();

            while (result.Count < cap)
            {
                int bestKey = -1;
                float bestEffective = float.NegativeInfinity;
                LabelCandidate bestCand = default;

                for (int i = 0; i < cellKeys.Count; i++)
                {
                    int key = cellKeys[i];
                    pickedPerCell.TryGetValue(key, out int pickedCount);
                    var list = buckets[key];
                    if (pickedCount >= list.Count) continue;

                    var next = list[pickedCount];
                    float effective = next.Score - pickedCount * CrowdingDecayPerPick;
                    if (bestKey == -1 || effective > bestEffective ||
                        (effective == bestEffective && CompareTieBreak(next.Candidate, bestCand) < 0))
                    {
                        bestKey = key;
                        bestEffective = effective;
                        bestCand = next.Candidate;
                    }
                }

                if (bestKey == -1) break;
                result.Add(bestCand);
                pickedPerCell.TryGetValue(bestKey, out int current);
                pickedPerCell[bestKey] = current + 1;
            }

            return result;
        }

        private static int CompareTieBreak(LabelCandidate a, LabelCandidate b)
        {
            int cmp = StringComparer.Ordinal.Compare(a.Entity.Kind, b.Entity.Kind);
            if (cmp != 0) return cmp;
            cmp = StringComparer.Ordinal.Compare(a.Entity.Name, b.Entity.Name);
            if (cmp != 0) return cmp;
            return a.Entity.Id.CompareTo(b.Entity.Id);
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
            bool isWire = IsWireLikeKind(candidate.Entity.Kind);
            string layer = candidate.Entity.Layer ?? "";
            bool isReferenceLayer = layer.IndexOf("grid", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                    layer.IndexOf("feedback", StringComparison.OrdinalIgnoreCase) >= 0 ||
                                    layer.IndexOf("clipping", StringComparison.OrdinalIgnoreCase) >= 0;

            float score = (float)Math.Log10(1.0 + Math.Max(1f, candidate.ProjectedArea)) * 100f
                        + (hasName ? 120f : 0f)
                        + (isAggregate ? 40f : 0f)
                        - Math.Max(0, candidate.Depth - 1) * 35f;

            if (isWire)
            {
                score -= 180f;
                if (!hasName || isReferenceLayer)
                    score -= 80f;
            }
            else if (isReferenceLayer && !hasName)
            {
                score -= 60f;
            }

            return score;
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
