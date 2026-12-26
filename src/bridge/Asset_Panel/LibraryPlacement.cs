using System;
using System.Drawing;
using System.IO;
using System.Runtime.InteropServices;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Commands;
using Rhino.Geometry;
using Rhino.Input;
using Rhino.Input.Custom;

namespace RhinoBeyondBridge
{
    internal static class LibraryPlacement
    {
        [DllImport("user32.dll")] private static extern bool ReleaseCapture();
        [DllImport("user32.dll")] private static extern short GetAsyncKeyState(int key);
        private static bool LeftDown => (GetAsyncKeyState(1) & 0x8000) != 0;
        private static PlacementRequest pending;
        internal static bool Busy { get; private set; }

        internal static PlacementRequest Take(RhinoDoc document)
        {
            if (pending == null)
            {
                RhinoApp.WriteLine("Use Place or drag a model from BeyondLibrary.");
                return null;
            }
            if (!pending.TryConsume(document)) return null;
            var request = pending;
            pending = null;
            return request;
        }

        internal static void Request(string id, bool drag, bool light)
        {
            if (Busy || AnalysisWorkspace.Busy) return;
            var doc = RhinoDoc.ActiveDoc;
            if (doc == null || doc.InCommand(false) > 0)
            {
                RhinoApp.WriteLine("Finish the current Rhino command before placing a library model.");
                return;
            }
            var request = new PlacementRequest(doc, id, drag, light);
            Busy = true;
            Eto.Forms.Application.Instance.AsyncInvoke(() =>
            {
                try
                {
                    if (!ReferenceEquals(RhinoDoc.ActiveDoc, doc))
                        throw new InvalidOperationException("The active document changed. Place the asset again in the intended document.");
                    if (drag && !LeftDown) return;
                    pending = request;
                    RhinoApp.RunScript("_BeyondPlaceLibraryAsset", false);
                }
                catch (Exception ex) { RhinoApp.WriteLine("RhinoBeyond placement: {0}", ex.Message); }
                finally { pending = null; Busy = false; }
            });
        }

        internal static Result Place(RhinoDoc doc, string id, bool drag, bool light)
        {
            string root = BridgeServer.ResolveLibraryDirectory("RHINO_MCP_DRAWING_ASSET_DIR", "DrawingAssetfiles");
            JObject asset = LibraryAssetSource.Read(root, id);
            if (doc.ModelUnitSystem == UnitSystem.None || doc.ModelUnitSystem == UnitSystem.CustomUnits)
                throw new InvalidDataException("Set standard document units before placing a model.");
            double scale = RhinoMath.UnitScale(UnitSystem.Millimeters, doc.ModelUnitSystem);
            var bounds = PreviewBounds(asset, scale);
            Point3d point;
            using (var get = new GetPoint())
            {
                get.SetCommandPrompt(drag ? "Release in a viewport to place; Esc cancels" : "Pick model insertion point; Esc cancels");
                get.EnableTransparentCommands(false);
                get.DynamicDraw += (s, e) =>
                {
                    if (!bounds.IsValid) return;
                    var box = new BoundingBox(bounds.Min + (Vector3d)e.CurrentPoint, bounds.Max + (Vector3d)e.CurrentPoint);
                    e.Display.DrawBox(box, Color.FromArgb(233, 68, 43), 2);
                };
                if (drag)
                {
                    if (!LeftDown) return Result.Cancel;
                    ReleaseCapture();
                    get.SetWaitDuration(150);
                }
                RhinoApp.SetFocusToMainWindow(doc);
                GetResult result;
                do { result = get.Get(drag); }
                while (drag && result == GetResult.Timeout && LeftDown);
                if (result != GetResult.Point || get.View() == null) return Result.Cancel;
                point = get.Point();
            }
            // The user may keep the point picker open while another process refreshes
            // this asset. Resolve the current record again for the actual placement.
            if (!ReferenceEquals(RhinoDoc.ActiveDoc, doc))
                throw new InvalidOperationException("The placement document changed while picking the insertion point.");
            var placed = LibraryAssetSource.Place(doc, root, id, point, out var name);
            if (placed.Status != "success")
            {
                RhinoApp.WriteLine("RhinoBeyond placement: {0}", placed.Message);
                if (placed.RequiresReconciliation) RhinoApp.WriteLine("Placement completion is uncertain. Inspect the document before retrying.");
                return Result.Failure;
            }
            doc.Objects.Select(Guid.Parse(placed.ObjectGuid));
            doc.Views.Redraw();
            RhinoApp.WriteLine("Placed {0} as a linked 3DM with document layers. Undo removes this placement.", name);
            return Result.Success;
        }

        private static BoundingBox PreviewBounds(JObject asset, double unitScale)
        {
            // Dimensions alone cannot locate an arbitrary preserved source origin.
            if (!(asset["spatial"]?["bounds_mm"] is JArray values) || values.Count != 6) return BoundingBox.Empty;
            var numbers = new double[6];
            for (int i = 0; i < 6; i++)
            {
                if (values[i].Type != JTokenType.Integer && values[i].Type != JTokenType.Float) return BoundingBox.Empty;
                numbers[i] = (double)values[i] * unitScale;
                if (!Double.IsFinite(numbers[i])) return BoundingBox.Empty;
            }
            return new BoundingBox(numbers[0], numbers[1], numbers[2], numbers[3], numbers[4], numbers[5]);
        }
    }

    public sealed class BeyondPlaceLibraryAssetCommand : Command
    {
        public override string EnglishName => "BeyondPlaceLibraryAsset";
        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            var request = LibraryPlacement.Take(doc);
            if (request == null) return Result.Cancel;
            try { return LibraryPlacement.Place(doc, request.Id, request.Drag, request.Light); }
            catch (Exception ex) { RhinoApp.WriteLine("RhinoBeyond placement: {0}", ex.Message); return Result.Failure; }
        }
    }
}
