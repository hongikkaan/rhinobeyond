using System;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoBeyondBridge
{
    // An atomic, relative operation on one active model perspective, not a scene edit.
    internal static class ViewManipulation
    {
        private const double Epsilon = 1e-8;
        internal record Pose(Point3d Location, Point3d Target, Vector3d Direction, Vector3d Up);

        public static JObject Handle(RhinoDoc doc, JObject request)
        {
            RhinoViewport viewport = null;
            RhinoView view = null;
            ViewportInfo original = null;
            Pose before = null;
            double[] frustum = null;
            bool dispatched = false;
            string code = "invalid_arguments";
            try
            {
                string operation = request["operation"]?.Type == JTokenType.String ? (string)request["operation"] : "";
                bool isRestoreNamedView = string.Equals(operation, "restore_named_view", StringComparison.Ordinal);
                ObjectObservation.ValidateDocument(doc, request);
                code = "unsupported_viewport";
                view = doc.Views.ActiveView;
                if (doc.IsHeadless || view == null || view is RhinoPageView)
                    throw new ArgumentException("Use an active normal perspective model viewport.");
                viewport = view.ActiveViewport;
                ValidateActive(doc, view, viewport, requirePerspective: !isRestoreNamedView);
                bool beforeNormalPerspective = viewport.IsPerspectiveProjection && !viewport.IsTwoPointPerspectiveProjection;
                if (viewport.Size.Width <= 0 || viewport.Size.Height <= 0)
                {
                    code = "invalid_viewport_size";
                    throw new InvalidOperationException(
                        $"The active viewport has no positive pixel size ({viewport.Size.Width}x{viewport.Size.Height}). Restore or widen the Rhino viewport first.");
                }
                code = "invalid_arguments";
                var expected = request["expected_viewport_id"];
                if (expected != null)
                {
                    if (expected.Type != JTokenType.String || !Guid.TryParse((string)expected, out var id) || id == Guid.Empty)
                        throw new ArgumentException("Invalid expected_viewport_id.");
                    if (viewport.Id != id)
                    {
                        code = "viewport_mismatch";
                        throw new InvalidOperationException("The active viewport is not the expected viewport.");
                    }
                }

                original = new ViewportInfo(viewport);
                before = Read(viewport);
                frustum = Frustum(viewport);
                var proposed = new ViewportInfo(viewport);
                var after = before;
                var desiredFrustum = frustum;
                switch (operation)
                {
                    case "rotate":
                        if (new[] { "factor", "camera_location", "camera_target", "camera_up", "lens_mm", "forward", "right", "up", "named_view" }.Any(request.ContainsKey))
                            throw new ArgumentException("rotate accepts only mode, yaw_deg, and pitch_deg.");
                        string mode = (string)request["mode"];
                        if (mode != "look" && mode != "orbit") throw new ArgumentException("Use look or orbit.");
                        after = Rotate(before, mode == "orbit", Number(request, "yaw_deg", 0), Number(request, "pitch_deg", 0));
                        if (!proposed.SetCameraLocation(after.Location) || !proposed.SetCameraDirection(after.Direction)
                            || !proposed.SetCameraUp(after.Up))
                            throw new InvalidOperationException("The rotated camera frame is invalid.");
                        break;
                    case "zoom":
                        if (new[] { "mode", "yaw_deg", "pitch_deg", "camera_location", "camera_target", "camera_up", "lens_mm", "forward", "right", "up", "named_view" }.Any(request.ContainsKey))
                            throw new ArgumentException("zoom accepts only factor.");
                        desiredFrustum = Zoom(frustum, Number(request, "factor"));
                        if (!proposed.SetFrustum(desiredFrustum[0], desiredFrustum[1], desiredFrustum[2],
                            desiredFrustum[3], desiredFrustum[4], desiredFrustum[5]))
                            throw new ArgumentException("The requested zoom is outside the supported frustum.");
                        break;
                    case "set_camera":
                        if (new[] { "mode", "yaw_deg", "pitch_deg", "factor", "forward", "right", "up", "named_view" }.Any(request.ContainsKey))
                            throw new ArgumentException("set_camera accepts only camera_location, camera_target, camera_up, and lens_mm.");
                        var loc = ReadPoint(request, "camera_location");
                        var tgt = ReadPoint(request, "camera_target");
                        var rawUp = request.ContainsKey("camera_up") ? ReadVector(request, "camera_up") : Vector3d.ZAxis;
                        var dirVec = tgt - loc;
                        double dirLen = dirVec.Length;
                        if (!double.IsFinite(dirLen) || dirLen <= Epsilon)
                            throw new ArgumentException("camera_location and camera_target must be distinct points.");
                        var dir = dirVec * (1.0 / dirLen);
                        if (Math.Sqrt(dir.X * dir.X + dir.Y * dir.Y) <= Epsilon)
                            throw new ArgumentException("A vertical camera direction is not supported.");
                        var rightVec = Unit(Vector3d.CrossProduct(dir, rawUp));
                        var upVec = Unit(Vector3d.CrossProduct(rightVec, dir));
                        after = new Pose(loc, tgt, dir, upVec);
                        if (!proposed.SetCameraLocation(after.Location) || !proposed.SetCameraDirection(after.Direction)
                            || !proposed.SetCameraUp(after.Up))
                            throw new InvalidOperationException("The requested camera frame is invalid.");
                        if (request.ContainsKey("lens_mm"))
                        {
                            double lensMm = Number(request, "lens_mm");
                            if (lensMm <= 0)
                                throw new ArgumentException("lens_mm must be a positive finite number.");
                            proposed.Camera35mmLensLength = lensMm;
                        }
                        if (!proposed.GetFrustum(out double sl, out double sr, out double sb, out double st, out double sn, out double sf) || sn <= 0)
                            throw new InvalidOperationException("The requested camera frustum is invalid.");
                        desiredFrustum = new[] { sl, sr, sb, st, sn, sf };
                        break;
                    case "move":
                        if (new[] { "mode", "yaw_deg", "pitch_deg", "factor", "camera_location", "camera_target", "camera_up", "lens_mm", "named_view" }.Any(request.ContainsKey))
                            throw new ArgumentException("move accepts only forward, right, and up.");
                        double fwd = Number(request, "forward", 0);
                        double rgt = Number(request, "right", 0);
                        double upMove = Number(request, "up", 0);
                        if (fwd == 0 && rgt == 0 && upMove == 0)
                            throw new ArgumentException("Specify a nonzero forward, right, or up distance.");
                        var hFwd = Unit(new Vector3d(before.Direction.X, before.Direction.Y, 0));
                        var hRight = Unit(Vector3d.CrossProduct(hFwd, Vector3d.ZAxis));
                        var delta = hFwd * fwd + hRight * rgt + Vector3d.ZAxis * upMove;
                        var movedLoc = before.Location + delta;
                        var movedTgt = before.Target + delta;
                        if (!movedLoc.IsValid || !movedTgt.IsValid)
                            throw new ArgumentException("Moved camera coordinates are invalid.");
                        after = new Pose(movedLoc, movedTgt, before.Direction, before.Up);
                        if (!proposed.SetCameraLocation(after.Location) || !proposed.SetCameraDirection(after.Direction)
                            || !proposed.SetCameraUp(after.Up))
                            throw new InvalidOperationException("The moved camera frame is invalid.");
                        break;
                    case "restore_named_view":
                        if (new[] { "mode", "yaw_deg", "pitch_deg", "factor", "camera_location", "camera_target", "camera_up", "lens_mm", "forward", "right", "up" }.Any(request.ContainsKey))
                            throw new ArgumentException("restore_named_view accepts only named_view.");
                        string nvText = request["named_view"]?.Type == JTokenType.String ? ((string)request["named_view"]).Trim() : "";
                        if (string.IsNullOrEmpty(nvText))
                            throw new ArgumentException("named_view must be a nonempty string.");
                        var views = doc.NamedViews.ToArray();
                        ViewInfo nvInfo = null;
                        if (Guid.TryParse(nvText, out var nvId) && nvId != Guid.Empty)
                            nvInfo = views.FirstOrDefault(v => v.NamedViewId == nvId);
                        if (nvInfo == null)
                        {
                            var matches = views.Where(v => string.Equals(v.Name, nvText, StringComparison.OrdinalIgnoreCase)).ToArray();
                            if (matches.Length > 1)
                                throw new ArgumentException($"Ambiguous named view name: {nvText}");
                            nvInfo = matches.FirstOrDefault();
                        }
                        if (nvInfo == null)
                            throw new ArgumentException($"Named view not found: {nvText}");
                        if (!nvInfo.Viewport.IsPerspectiveProjection || nvInfo.Viewport.IsTwoPointPerspectiveProjection)
                            throw new ArgumentException("restore_named_view requires a normal perspective named view.");
                        proposed = new ViewportInfo(nvInfo.Viewport);
                        var nvDir = Unit(proposed.CameraDirection);
                        var nvRight = Unit(Vector3d.CrossProduct(nvDir, proposed.CameraUp));
                        var nvUp = Unit(Vector3d.CrossProduct(nvRight, nvDir));
                        after = new Pose(proposed.CameraLocation, proposed.TargetPoint, nvDir, nvUp);
                        if (!proposed.GetFrustum(out double nl, out double nr, out double nb, out double nt, out double nn, out double nf) || nn <= 0)
                            throw new InvalidOperationException("The named view frustum is invalid.");
                        desiredFrustum = new[] { nl, nr, nb, nt, nn, nf };
                        break;
                    default: throw new ArgumentException("Use rotate, zoom, set_camera, move, or restore_named_view.");
                }

                ValidateActive(doc, view, viewport, requirePerspective: !isRestoreNamedView);
                if (beforeNormalPerspective && Matches(before, after, frustum, desiredFrustum))
                    return Success(viewport, before, false);

                code = "view_manipulation_failed";
                dispatched = true;
                if (!viewport.SetViewProjection(proposed, false))
                    throw new InvalidOperationException("Rhino rejected the viewport projection.");
                if (after.Target != before.Target) viewport.SetCameraTarget(after.Target, false);
                view.Redraw();
                ValidateActive(doc, view, viewport, requirePerspective: true);
                var actual = Read(viewport);
                if (!Matches(actual, after, Frustum(viewport), desiredFrustum))
                    throw new InvalidOperationException("Rhino did not apply the requested viewport transform.");
                return Success(viewport, actual, true);
            }
            catch (Exception exception)
            {
                bool unknown = false;
                if (dispatched)
                {
                    // Roll back only while this is still the same active viewport/document.
                    try
                    {
                        ValidateActive(doc, view, viewport, requirePerspective: false);
                        if (!viewport.SetViewProjection(original, false))
                            throw new InvalidOperationException("Rhino rejected viewport restoration.");
                        viewport.SetCameraTarget(before.Target, false);
                        view.Redraw();
                        ValidateActive(doc, view, viewport, requirePerspective: false);
                        unknown = !Matches(Read(viewport), before, Frustum(viewport), frustum);
                    }
                    catch { unknown = true; }
                }
                return new JObject { ["status"] = "error", ["error_code"] = code, ["message"] = exception.Message,
                    ["mutation_applied"] = unknown ? JValue.CreateNull() : new JValue(false),
                    ["requires_reconciliation"] = unknown };
            }
        }

        private static void ValidateActive(RhinoDoc doc, RhinoView view, RhinoViewport viewport, bool requirePerspective = true)
        {
            if (RhinoDoc.ActiveDoc?.RuntimeSerialNumber != doc.RuntimeSerialNumber ||
                viewport == null || view is RhinoPageView || viewport.Id == Guid.Empty ||
                doc.Views.ActiveView?.ActiveViewport.Id != viewport.Id ||
                (requirePerspective && (!viewport.IsPerspectiveProjection || viewport.IsTwoPointPerspectiveProjection)))
                throw new InvalidOperationException(
                    requirePerspective
                        ? "The active normal perspective model viewport changed or is unavailable."
                        : "The active model viewport changed or is unavailable.");
            if (Rhino.Commands.Command.InCommand() || doc.UndoRecordingIsActive || doc.UndoActive || doc.RedoActive)
                throw new InvalidOperationException("Complete the current command or Undo/Redo first.");
        }

        private static double Number(JObject request, string key, double? defaultValue = null)
        {
            var token = request[key];
            if (token == null && defaultValue.HasValue) return defaultValue.Value;
            if (token == null || (token.Type != JTokenType.Integer && token.Type != JTokenType.Float))
                throw new ArgumentException($"{key} must be a finite number.");
            double number = token.Value<double>();
            if (!double.IsFinite(number)) throw new ArgumentException($"{key} must be a finite number.");
            return number;
        }

        private static double[] ReadTriple(JObject request, string key)
        {
            if (request[key] is not JArray arr || arr.Count != 3)
                throw new ArgumentException($"{key} must be a [x, y, z] array of finite numbers.");
            var coords = new double[3];
            for (int i = 0; i < 3; i++)
            {
                var item = arr[i];
                if (item.Type != JTokenType.Integer && item.Type != JTokenType.Float)
                    throw new ArgumentException($"{key} must contain finite numbers.");
                double val = item.Value<double>();
                if (!double.IsFinite(val))
                    throw new ArgumentException($"{key} must contain finite numbers.");
                coords[i] = val;
            }
            return coords;
        }

        private static Point3d ReadPoint(JObject request, string key)
        {
            var c = ReadTriple(request, key);
            return new Point3d(c[0], c[1], c[2]);
        }

        private static Vector3d ReadVector(JObject request, string key)
        {
            var c = ReadTriple(request, key);
            return new Vector3d(c[0], c[1], c[2]);
        }

        private static Pose Read(RhinoViewport viewport)
        {
            var pose = new Pose(viewport.CameraLocation, viewport.CameraTarget, viewport.CameraDirection, viewport.CameraUp);
            if (!pose.Location.IsValid || !pose.Target.IsValid || !pose.Direction.IsValid || !pose.Up.IsValid)
                throw new InvalidOperationException("The viewport does not have a valid camera frame and target.");
            return pose;
        }

        private static double[] Frustum(RhinoViewport viewport)
        {
            if (!viewport.GetFrustum(out double left, out double right, out double bottom, out double top,
                out double near, out double far) || near <= 0)
                throw new InvalidOperationException("No valid perspective frustum is available.");
            return new[] { left, right, bottom, top, near, far };
        }

        internal static Pose Rotate(Pose pose, bool orbit, double yaw, double pitch)
        {
            if (yaw == 0 && pitch == 0) throw new ArgumentException("Specify a nonzero rotation.");
            var direction = Unit(pose.Direction);
            var right = Unit(Vector3d.CrossProduct(direction, pose.Up));
            var up = Vector3d.CrossProduct(right, direction);
            var offset = orbit ? pose.Location - pose.Target : pose.Target - pose.Location;
            RotateAround(up, yaw, orbit ? 1 : -1, ref right, ref direction, ref offset);
            RotateAround(right, pitch, orbit ? -1 : 1, ref up, ref direction, ref offset);
            if (Math.Sqrt(direction.X * direction.X + direction.Y * direction.Y) <= Epsilon)
                throw new ArgumentException("A vertical camera direction is not supported.");
            var location = orbit ? pose.Target + offset : pose.Location;
            var target = orbit ? pose.Target : pose.Location + offset;
            if (!location.IsValid || !target.IsValid) throw new ArgumentException("Invalid rotated camera coordinates.");
            return new Pose(location, target, direction, up);
        }

        private static void RotateAround(Vector3d axis, double angle, int sign,
            ref Vector3d first, ref Vector3d second, ref Vector3d third)
        {
            double radians = Math.IEEERemainder(angle, 360) * sign * Math.PI / 180;
            double cosine = Math.Cos(radians), sine = Math.Sin(radians);
            Vector3d Rotated(Vector3d vector) => vector * cosine + Vector3d.CrossProduct(axis, vector) * sine
                + axis * ((axis.X * vector.X + axis.Y * vector.Y + axis.Z * vector.Z) * (1 - cosine));
            first = Rotated(first);
            second = Rotated(second);
            third = Rotated(third);
        }

        private static Vector3d Unit(Vector3d vector)
        {
            double length = Math.Sqrt(vector.X * vector.X + vector.Y * vector.Y + vector.Z * vector.Z);
            if (!double.IsFinite(length) || length <= Epsilon) throw new ArgumentException("Invalid camera basis.");
            return vector * (1 / length);
        }

        internal static double[] Zoom(double[] frustum, double factor)
        {
            if (!double.IsFinite(factor) || factor <= 0) throw new ArgumentException("factor must be finite and positive.");
            var zoomed = (double[])frustum.Clone();
            foreach (int min in new[] { 0, 2 })
            {
                double center = frustum[min] * 0.5 + frustum[min + 1] * 0.5;
                double half = (frustum[min + 1] * 0.5 - frustum[min] * 0.5) / factor;
                zoomed[min] = center - half;
                zoomed[min + 1] = center + half;
                if (!double.IsFinite(zoomed[min]) || !double.IsFinite(zoomed[min + 1]) || zoomed[min] >= zoomed[min + 1])
                    throw new ArgumentException("Zoom would collapse or overflow the perspective frustum.");
            }
            return zoomed;
        }

        private static bool Matches(Pose actual, Pose expected, double[] actualFrustum, double[] expectedFrustum) =>
            actual.Location.DistanceTo(expected.Location) <= Epsilon * Math.Max(1, (expected.Target - expected.Location).Length) &&
            actual.Target.DistanceTo(expected.Target) <= Epsilon * Math.Max(1, (expected.Target - expected.Location).Length) &&
            (actual.Direction - expected.Direction).Length <= Epsilon && (actual.Up - expected.Up).Length <= Epsilon &&
            Math.Abs(actualFrustum[4] - expectedFrustum[4]) <= Epsilon * expectedFrustum[4] &&
            Math.Abs(actualFrustum[5] - expectedFrustum[5]) <= Epsilon * expectedFrustum[5] &&
            Enumerable.Range(0, 4).All(i => Math.Abs(actualFrustum[i] - expectedFrustum[i]) <=
                Epsilon * Math.Max(expectedFrustum[4], Math.Abs(expectedFrustum[i])));

        private static JObject Success(RhinoViewport viewport, Pose pose, bool applied)
        {
            int w = viewport.Size.Width;
            int h = viewport.Size.Height;
            bool validSize = w > 0 && h > 0;
            double? aspect = validSize ? (double?)Math.Round((double)w / h, 4) : null;
            var obj = new JObject
            {
                ["status"] = "success",
                ["viewport_id"] = viewport.Id.ToString(),
                ["camera_location"] = new JArray(pose.Location.X, pose.Location.Y, pose.Location.Z),
                ["camera_target"] = new JArray(pose.Target.X, pose.Target.Y, pose.Target.Z),
                ["viewport_size"] = new JArray(w, h),
                ["aspect_ratio"] = aspect.HasValue ? new JValue(aspect.Value) : JValue.CreateNull(),
                ["mutation_applied"] = applied,
                ["requires_reconciliation"] = false
            };
            if (aspect.HasValue && (aspect.Value < 0.5 || aspect.Value > 2.5))
            {
                obj["warnings"] = new JArray(
                    $"Active viewport aspect ratio ({aspect.Value:0.##}, {w}x{h}) is extreme (likely narrowed by docked panels). Pass explicit aspect_ratio (e.g. 1.414, 1.5, or 1.778) when saving via view_02-save_named_view tool.");
            }
            return obj;
        }
    }
}
