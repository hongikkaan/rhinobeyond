using System.Drawing;
using Newtonsoft.Json.Linq;
using Rhino.Display;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace Rhino
{
    public sealed class RhinoDoc
    {
        internal RhinoDoc(params RhinoObject[] roots) => Objects = new(roots);
        public const uint Serial = 7;
        public static RhinoDoc ActiveDoc { get; set; }
        public uint RuntimeSerialNumber => Serial;
        public string Path => @"C:\fixture.3dm";
        public bool IsHeadless => false;
        public bool Modified => false;
        public double ModelAbsoluteTolerance => .001;
        public ActiveSpace ActiveSpace => ActiveSpace.ModelSpace;
        internal ViewTable Views { get; } = new();
        internal ObjectTable Objects { get; }
    }

    sealed class ObjectTable(RhinoObject[] roots)
    {
        public RhinoObject[] Roots => roots;
        public RhinoObject[] GetSelectedObjects(bool lights, bool grips) => [roots[0]];
    }

    enum ViewTypeFilter { Model }

    sealed class ViewTable
    {
        public RhinoView ActiveView { get; } = new();
        public RhinoView[] GetViewList(ViewTypeFilter _) => [ActiveView];
    }
}

namespace Rhino.DocObjects
{
    // The SDK model separates source definition geometry from occurrence bounds.
    class RhinoObject(BoundingBox bounds, Color color)
    {
        public Guid Id { get; } = Guid.NewGuid();
        public bool Visible => true;
        public bool IsInstanceDefinitionGeometry { get; set; }
        public BoundingBox Bounds => bounds;
        public GeometryBase Geometry => new Rhino.Geometry.Point(bounds.Min);
        public Color Color => color;

        public static bool GetTightBoundingBox(IEnumerable<RhinoObject> objects, out BoundingBox bounds)
        {
            bounds = BoundingBox.Empty;
            foreach (var obj in objects) { bounds.Union(obj.Bounds); }
            return bounds.IsValid;
        }
    }

    sealed class InstanceObject : RhinoObject
    {
        public InstanceObject(RhinoObject member, Transform placement)
            : base(WorldBounds(member.Bounds, placement), Color.Empty)
        {
            Member = member;
            Placement = placement;
            Member.IsInstanceDefinitionGeometry = true;
        }

        public RhinoObject Member { get; }
        public Transform Placement { get; }

        static BoundingBox WorldBounds(BoundingBox bounds, Transform placement)
        {
            bounds.Transform(placement);
            return bounds;
        }
    }
}

namespace Rhino.Display
{
    enum OccurrenceEvidence { Available, Missing, Foreign }

    class RhinoView
    {
        public uint RuntimeSerialNumber => Rhino.RhinoDoc.Serial;
        public RhinoViewport MainViewport { get; } = new();
        public RhinoViewport ActiveViewport => MainViewport;
    }

    sealed class RhinoPageView : RhinoView { }

    sealed class RhinoViewport
    {
        readonly ViewportInfo projection = new();
        public RhinoViewport()
        {
            projection.SetFrustum(-1, 1, -1, 1, 1, 100);
        }
        public static implicit operator ViewportInfo(RhinoViewport viewport) => viewport.projection;
        public Guid Id { get; } = Guid.NewGuid();
        public Size Size { get; set; } = new(128, 100);
        public Point3d CameraLocation { get; private set; }
        public Point3d CameraTarget { get; private set; }
        public Vector3d CameraUp { get; set; }
        public Vector3d CameraDirection => -Vector3d.ZAxis;
        public double Camera35mmLensLength => 50;
        public bool IsParallelProjection => true;
        public bool IsTwoPointPerspectiveProjection => false;
        public DisplayModeDescription DisplayMode { get; set; } = new();

        public void SetFrustumBounds(double left, double right, double bottom, double top, double near = 1, double far = 100) =>
            projection.SetFrustum(left, right, bottom, top, near, far);

        public bool SetViewProjection(ViewportInfo info, bool updateTarget)
        {
            if (info == null || !info.GetFrustum(out double l, out double r, out double b, out double t, out double n, out double f))
                return false;
            return projection.SetFrustum(l, r, b, t, n, f);
        }
        public void ChangeToParallelProjection(bool updateTarget) { }
        public void SetCameraLocations(Point3d target, Point3d location) => (CameraTarget, CameraLocation) = (target, location);
        public bool ZoomBoundingBox(BoundingBox bounds)
        {
            DisplayPipeline.Frames.Add(bounds);
            return bounds.IsValid;
        }

        public bool GetFrustum(out double left, out double right, out double bottom, out double top, out double near, out double far) =>
            projection.GetFrustum(out left, out right, out bottom, out top, out near, out far);
    }

    sealed class ModeAttributes(Guid id)
    {
        public Guid Id => id;
        public Guid RealtimeDisplayId => Guid.Empty;
        public bool ShadingEnabled { get; init; }
        public bool ShowSurfaceEdges { get; init; }
        public bool ShowCurves { get; init; }
    }

    sealed class DisplayModeDescription
    {
        public static DisplayModeDescription[] Menu { get; set; } = [];
        public static DisplayModeDescription[] GetDisplayModes() => Menu;
        public Guid Id { get; init; } = Guid.NewGuid();
        public string EnglishName { get; init; } = "Fixture";
        private readonly string localName;
        public string LocalName { get => localName ?? EnglishName; init => localName = value; }
        public bool InMenu { get; init; } = true;
        private readonly ModeAttributes attributes;
        public ModeAttributes DisplayAttributes { get => attributes ?? new(Id); init => attributes = value; }
        public static Guid ArtisticId { get; } = Guid.NewGuid();
        public static Guid GhostedId { get; } = Guid.NewGuid();
        public static Guid PenId { get; } = Guid.NewGuid();
        public static Guid RenderedId { get; } = Guid.NewGuid();
        public static Guid RenderedShadowsId { get; } = Guid.NewGuid();
        public static Guid ShadedId { get; } = Guid.NewGuid();
        public static Guid TechId { get; } = Guid.NewGuid();
        public static Guid WireframeId { get; } = Guid.NewGuid();
        public static Guid XRayId { get; } = Guid.NewGuid();
        public static Guid AmbientOcclusionId { get; } = Guid.NewGuid();
        public static Guid RaytracedId { get; } = Guid.NewGuid();
        public static Guid MonochromeId { get; } = Guid.NewGuid();
    }

    sealed class DisplayPipeline(RhinoViewport viewport)
    {
        public static OccurrenceEvidence Ownership { get; set; }
        public static List<BoundingBox> Frames { get; } = [];
        public bool IsOpen { get; private set; }
        public ModeAttributes DisplayPipelineAttributes => viewport.DisplayMode.DisplayAttributes;
        public RhinoObject ActiveTopLevelObject { get; private set; }
        public bool Open() => IsOpen = true;
        public void Close() => IsOpen = false;

        public static Bitmap DrawToBitmap(RhinoViewport viewport, int width, int height)
        {
            var pipeline = new DisplayPipeline(viewport);
            var bitmap = new Bitmap(width, height);
            using var graphics = Graphics.FromImage(bitmap);
            graphics.Clear(Color.White);
            var doc = Rhino.RhinoDoc.ActiveDoc;
            foreach (var root in doc.Objects.Roots) { Draw(root, root, Transform.Identity); }
            return bitmap;

            void Draw(RhinoObject obj, RhinoObject root, Transform parent)
            {
                var conduit = DisplayConduit.Current;
                var cull = new CullObjectEventArgs(doc, viewport, pipeline, obj);
                pipeline.ActiveTopLevelObject = null; // An owner is available only while drawing an object.
                conduit.Cull(cull);
                if (cull.CullObject) { return; }

                pipeline.ActiveTopLevelObject = Ownership switch
                {
                    OccurrenceEvidence.Available => root,
                    OccurrenceEvidence.Foreign => doc.Objects.Roots[1],
                    _ => null
                };
                var draw = new DrawObjectEventArgs(doc, viewport, pipeline, obj);
                conduit.BeforeDraw(draw);
                if (!draw.DrawObject) { return; }
                if (obj is InstanceObject instance)
                {
                    Draw(instance.Member, root, parent * instance.Placement);
                    return;
                }

                var position = obj.Bounds.Max;
                position.Transform(parent);
                using var brush = new SolidBrush(obj.Color);
                graphics.FillRectangle(brush, (int)position.X, 20, 3, 3);
            }
        }
    }

    class DrawEventArgs(Rhino.RhinoDoc doc, RhinoViewport viewport, DisplayPipeline display)
    {
        public Rhino.RhinoDoc RhinoDoc => doc;
        public RhinoViewport Viewport => viewport;
        public DisplayPipeline Display => display;
    }

    sealed class CullObjectEventArgs(Rhino.RhinoDoc doc, RhinoViewport viewport, DisplayPipeline display, RhinoObject obj)
        : DrawEventArgs(doc, viewport, display)
    {
        public RhinoObject RhinoObject => obj;
        public bool CullObject { get; set; }
    }

    sealed class DrawObjectEventArgs(Rhino.RhinoDoc doc, RhinoViewport viewport, DisplayPipeline display, RhinoObject obj)
        : DrawEventArgs(doc, viewport, display)
    {
        public RhinoObject RhinoObject => obj;
        public bool DrawObject { get; set; } = true;
    }

    class DisplayConduit
    {
        public static DisplayConduit Current { get; private set; }
        public bool Enabled { set => Current = value ? this : null; }
        public void Cull(CullObjectEventArgs e) => ObjectCulling(e);
        public void BeforeDraw(DrawObjectEventArgs e) => PreDrawObject(e);
        protected virtual void ObjectCulling(CullObjectEventArgs e) { }
        protected virtual void PreDrawObject(DrawObjectEventArgs e) { }
    }
}

namespace RhinoAlmondBridge
{
    using Rhino;

    static class DocumentObservation
    {
        public const int MaxImageBytes = 4 * 1024 * 1024;
        public sealed class CaptureViewportControl : IDisposable
        {
            public bool Visible { get; set; }
            public IntPtr Handle => IntPtr.Zero;
            public Size Size { get => Viewport.Size; set => Viewport.Size = value; }
            public RhinoViewport Viewport { get; } = new();
            public DisplayPipeline Display => new(Viewport);
            public void InitializeCapturePipeline() { }
            public void Dispose() { }
        }
    }

    static class EditingContext
    {
        public static (JObject State, int MemberCount) ObserveObjects(RhinoDoc _) => (new JObject(), 0);
        public static bool CanObserve(JObject _) => true;
    }

    static class ObjectObservation
    {
        public static void ValidateDocument(RhinoDoc _, JObject request) { }
        public static Guid[] ReadIds(JToken token, int limit, bool required) =>
            token?.Values<string>().Select(Guid.Parse).ToArray() ?? [];
        public static RhinoObject[] ModelObjects(RhinoDoc doc) => doc.Objects.Roots;
        public static string SnapshotToken(RhinoDoc doc, JObject query, RhinoObject[] objects, JObject editor) => "";
    }

    static class GeometryJson
    {
        public static JArray Point(Point3d point) => new(point.X, point.Y, point.Z);
    }
}
