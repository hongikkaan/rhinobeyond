using System;
using Newtonsoft.Json.Linq;
using Rhino.Geometry;
using Rhino.Geometry.Intersect;

// Drive the shared native Brep observation against controlled Rhino kernel evidence.
using var outer = new Brep(64, new Point3d(0), _ => true);
using var inner = new Brep(8, new Point3d(1), _ => false);
Brep.IntersectionResult = () => Array.Empty<Brep>();

Intersection.BoundariesCross = false;
Check(Observe(outer, inner), "positive_volume", 8, "b_contained_in_a");
Check(Observe(inner, outer), "positive_volume", 8, "a_contained_in_b");

using var separated = new Brep(8, new Point3d(3), _ => false);
using var other = new Brep(8, new Point3d(4), _ => false);
Check(Observe(separated, other), "zero_volume", 0, "disjoint");

Intersection.BoundariesCross = true;
Check(Observe(separated, other), "unknown", null, null);

Intersection.BoundariesCross = false;
Intersection.ProbeSucceeded = false;
Check(Observe(separated, other), "unknown", null, null);

Brep.IntersectionResult = () => new[] { new Brep(0, new Point3d(0), _ => false) };
Check(Observe(separated, other), "unknown", null, null);

Brep.IntersectionResult = () => null;
JObject failed = Observe(outer, inner);
Check(failed, "unknown", null, null);
if ((string)failed["failure_code"] != "boolean_intersection_null")
{
    throw new Exception("Null kernel result must retain its cause for post-cut review.");
}
using var same = outer.DuplicateBrep();
Check(SolidIntersections.Duplicate(outer, same), "identical_geometry", null, null);
if (SolidIntersections.Duplicate(outer, inner) != null)
{
    throw new Exception("A matching bounding box does not establish identical geometry.");
}
Console.WriteLine("PASS: positive containment, confirmed separation, numeric zero and unusable kernel results");

static JObject Observe(Brep first, Brep second)
{
    JObject result = SolidIntersections.IntersectDetached(first, second, 0.01, out var pieces);
    if (pieces != null)
    {
        foreach (var piece in pieces)
        {
            piece.Dispose();
        }
    }
    return result;
}

static void Check(JObject result, string status, double? volume, string relation)
{
    if ((string)result["status"] != status || (double?)result["volume_model_units3"] != volume ||
        (string)result["relation"] != relation)
    {
        throw new Exception($"Expected {status} / {volume} / {relation}. Got {result}.");
    }
}
