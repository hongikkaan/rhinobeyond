using System;
using System.Collections.Generic;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace Rhino
{
    public sealed class RhinoDoc
    {
        public double ModelAbsoluteTolerance => 0.01;
        public string ModelUnitSystem => "Millimeters";
        public ObjectTable Objects { get; } = new ObjectTable();
    }
}

namespace Rhino.DocObjects
{
    public sealed class ObjectTable { public RhinoObject FindId(Guid id) => throw new NotSupportedException(); }
    public sealed class ObjectAttributes { public string Name => ""; }
    public sealed class RhinoObject
    {
        public bool IsDeleted => false;
        public bool IsInstanceDefinitionGeometry => false;
        public string ObjectType => "Brep";
        public ObjectAttributes Attributes { get; } = new ObjectAttributes();
        public GeometryBase Geometry => throw new NotSupportedException();
    }
}

namespace Rhino.Geometry
{
    public enum BrepSolidOrientation { Outward, Inward }
    public readonly record struct Point3d(double X, double Y = 0, double Z = 0)
    {
        public bool IsValid => true;
    }
    public readonly record struct BoundingBox(Point3d Min, Point3d Max)
    {
        public bool IsValid => true;
    }
    public class GeometryBase
    {
        public bool IsValid => true;
        public static bool GeometryEquals(GeometryBase first, GeometryBase second) =>
            first is Brep a && second is Brep b && a.Volume == b.Volume && a.Vertices[0].Location == b.Vertices[0].Location;
    }
    public sealed class Extrusion : GeometryBase { public Brep ToBrep() => throw new NotSupportedException(); }
    public sealed class Curve : IDisposable { public void Dispose() { } }
    public sealed class BrepVertex { public Point3d Location { get; init; } }

    public sealed class Brep : GeometryBase, IDisposable
    {
        public static Func<Brep[]> IntersectionResult { get; set; }
        private readonly Func<Point3d, bool> inside;
        public double Volume { get; }
        public bool IsSolid => true;
        public bool IsManifold => true;
        public BrepSolidOrientation SolidOrientation => BrepSolidOrientation.Outward;
        public List<int> Faces { get; } = new List<int> { 1 };
        public List<BrepVertex> Vertices { get; }

        public Brep(double volume, Point3d sample, Func<Point3d, bool> inside)
        {
            Volume = volume;
            Vertices = new List<BrepVertex> { new BrepVertex { Location = sample } };
            this.inside = inside;
        }

        public Brep DuplicateBrep() => new Brep(Volume, Vertices[0].Location, inside);
        public BoundingBox GetBoundingBox(bool accurate) => new BoundingBox(new Point3d(0), new Point3d(5));
        public Brep[] GetConnectedComponents() => Array.Empty<Brep>();
        public bool IsPointInside(Point3d point, double tolerance, bool strictlyIn) => inside(point);
        public void Dispose() { }
        public void Flip() { }
        public static Brep[] CreateBooleanIntersection(Brep first, Brep second, double tolerance) => IntersectionResult();
        public static Brep[] CreateBooleanUnion(Brep[] solids, double tolerance) => null;
    }

    public sealed class VolumeMassProperties : IDisposable
    {
        public double Volume { get; private init; }
        public double VolumeError => 0;
        public static VolumeMassProperties Compute(Brep part) => new VolumeMassProperties { Volume = part.Volume };
        public void Dispose() { }
    }
}

namespace Rhino.Geometry.Intersect
{
    public static class Intersection
    {
        public static bool BoundariesCross { get; set; }
        public static bool ProbeSucceeded { get; set; } = true;

        public static bool BrepBrep(Brep first, Brep second, double tolerance, out Curve[] curves, out Point3d[] points)
        {
            curves = BoundariesCross ? new[] { new Curve() } : Array.Empty<Curve>();
            points = Array.Empty<Point3d>();
            return ProbeSucceeded;
        }
    }
}
