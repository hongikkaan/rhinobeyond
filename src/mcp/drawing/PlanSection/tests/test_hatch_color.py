"""Verify SectionStyle hatch colors survive output_attributes while unset hatches fall back to layer."""

import importlib.util
from copy import copy
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


class Point:
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = x, y, z

    def __mul__(self, other):
        if isinstance(other, Point):
            return self.X * other.X + self.Y * other.Y + self.Z * other.Z
        return Point(self.X * other, self.Y * other, self.Z * other)

    def __add__(self, other):
        return Point(self.X + other.X, self.Y + other.Y, self.Z + other.Z)


class Plane:
    def __init__(self, origin, x_axis, y_axis):
        self.Origin = origin
        self.XAxis = x_axis
        self.YAxis = y_axis

    def DistanceTo(self, point):
        return point.Z - self.Origin.Z


Plane.WorldXY = Plane(Point(0, 0, 0), Point(1, 0, 0), Point(0, 1, 0))


class Color:
    def __init__(self, a, r, g, b):
        self.A, self.R, self.G, self.B = a, r, g, b

    def ToArgb(self):
        return (self.A << 24) | (self.R << 16) | (self.G << 8) | self.B

    def __eq__(self, other):
        return isinstance(other, Color) and (self.A, self.R, self.G, self.B) == (other.A, other.R, other.G, other.B)


class Attributes:
    def __init__(self, layer_index=0, section_style=None):
        self.LayerIndex = layer_index
        self.ObjectColor = Color(255, 10, 20, 30)
        self.PlotColor = Color(255, 10, 20, 30)
        self.ColorSource = "ColorFromObject"
        self.PlotColorSource = "PlotColorFromObject"
        self.PlotWeight = 0.25
        self.PlotWeightSource = "PlotWeightFromObject"
        self.LinetypeIndex = -1
        self.LinetypePatternScale = 1.0
        self.text = {}
        self._style = section_style

    def GetUserString(self, key):
        return self.text.get(key)

    def SetUserString(self, key, value):
        self.text[key] = value
        return True

    def DeleteAllUserStrings(self):
        self.text.clear()

    def GetCustomSectionStyle(self):
        return self._style

    def GetCustomLinetype(self):
        return None

    def Duplicate(self):
        other = copy(self)
        other.text = dict(self.text)
        return other


class SolidCurve:
    IsClosed = True
    IsValid = True


class SolidRegion:
    IsValid = True

    def Duplicate(self):
        return self


class SolidBrep:
    IsSolid = True
    Faces = [1, 2]

    def __init__(self):
        self.IsValid = True


class HatchGeom:
    IsValid = True
    PatternIndex = 0
    Plane = Plane.WorldXY
    PatternRotation = 0.0
    BasePoint = Point(0, 0, 0)


def load_plan_section():
    rhino = SimpleNamespace(
        RhinoMath=SimpleNamespace(UnitScale=lambda *_: 1.0, UnsetIntIndex=-1),
        UnitSystem=SimpleNamespace(Millimeters="mm"),
        Display=SimpleNamespace(RhinoPageView=type("RhinoPageView", (), {})),
        Geometry=SimpleNamespace(
            Plane=Plane,
            Point3d=Point,
            Vector3d=Point,
            Curve=type("Curve", (), {}),
            Mesh=type("Mesh", (), {}),
            Brep=type("Brep", (), {"CreatePlanarBreps": staticmethod(lambda *_: [SolidRegion()])}),
            Transform=SimpleNamespace(Translation=lambda offset: offset),
        ),
        DocObjects=SimpleNamespace(
            ClippingPlaneObject=type("ClippingPlaneObject", (), {}),
            ObjectEnumeratorSettings=SimpleNamespace,
            ActiveSpace=SimpleNamespace(ModelSpace="model"),
            ObjectColorSource=SimpleNamespace(
                ColorFromLayer="ColorFromLayer",
                ColorFromObject="ColorFromObject",
                ColorFromParent="ColorFromParent",
            ),
            ObjectPlotColorSource=SimpleNamespace(
                PlotColorFromLayer="PlotColorFromLayer",
                PlotColorFromObject="PlotColorFromObject",
                PlotColorFromDisplay="PlotColorFromDisplay",
            ),
            ObjectPlotWeightSource=SimpleNamespace(
                PlotWeightFromLayer="PlotWeightFromLayer",
                PlotWeightFromObject="PlotWeightFromObject",
            ),
            ObjectSectionFillRule=SimpleNamespace(ClosedCurves="ClosedCurves"),
            HatchPattern=SimpleNamespace(Defaults=SimpleNamespace(Solid=SimpleNamespace(Index=-1, IsDeleted=False))),
        ),
        RhinoApp=SimpleNamespace(Wait=lambda: None, EscapeKeyPressed=None),
    )
    modules = {
        "clr": SimpleNamespace(),
        "Rhino": rhino,
        "System": SimpleNamespace(Guid=type("Guid", (str,), {"Empty": ""})),
        "System.Drawing": SimpleNamespace(Color=SimpleNamespace(FromArgb=lambda *rgba: Color(*rgba) if len(rgba) == 4 else Color(255, *rgba))),
    }
    script = Path(__file__).resolve().parents[1] / "PlanSection.py"
    spec = importlib.util.spec_from_file_location("plan_section_hatch_color", script)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class HatchColorTests(unittest.TestCase):
    def _run_sections(self, fill_color, pattern_color, hatch_index=-1, fill_mode="SolidColor"):
        ps = load_plan_section()
        style = SimpleNamespace(
            BackgroundFillMode=fill_mode,
            BackgroundFillColor=fill_color,
            HatchIndex=hatch_index,
            HatchPatternColor=pattern_color,
            HatchRotationRadians=0.0,
            HatchScale=1.0,
            SectionFillRule="ClosedCurves",
            BoundaryColor=Color(0, 0, 0, 0),
            BoundaryPrintColor=Color(0, 0, 0, 0),
            GetBoundaryLinetype=lambda: None,
            DataCRC=lambda _: 123,
        )
        attrs = Attributes(layer_index=0, section_style=style)
        doc = SimpleNamespace(
            ModelAbsoluteTolerance=0.01,
            ModelAngleToleranceRadians=0.01,
            ModelUnitSystem="mm",
            Layers=[SimpleNamespace(FullPath="Model::Walls")],
            HatchPatterns=SimpleNamespace(
                FindIndex=lambda idx: SimpleNamespace(Index=idx, IsDeleted=False),
                FindName=lambda _name: SimpleNamespace(Index=0, IsDeleted=False),
            ),
        )
        bounds = SimpleNamespace(GetCorners=lambda: [Point(0, 0, -1), Point(0, 0, 1)])
        record = {"geometry": SolidBrep(), "bounds": bounds, "source": "wall-1", "layer": "Model::Walls", "resolved": attrs}

        with (
            patch.object(ps, "intersect", return_value=[SolidCurve()]),
            patch.object(ps, "clean_closed_curve", return_value=([SolidCurve()], [])),
            patch.object(ps, "planar_union", side_effect=lambda regions, *_: list(regions)),
            patch.object(ps, "section_region_contributors", side_effect=lambda regions, *_: [{"wall-1"} for _ in regions]),
            patch.object(ps, "region_boundaries", return_value=[SolidCurve()]),
            patch.object(ps, "split_crossings", side_effect=lambda curve, *_: ([curve], False, False)),
            patch.object(ps, "section_line_sources", return_value=({"wall-1"}, {"wall-1"})),
            patch.object(ps, "create_hatches", return_value=[HatchGeom()]),
        ):
            return ps, ps.sections(doc, [record], Plane.WorldXY, hatch_on=True)

    def test_explicit_background_fill_color_survives_output_attributes(self):
        explicit = Color(255, 224, 96, 48)
        ps, items = self._run_sections(fill_color=explicit, pattern_color=Color(0, 0, 0, 0))
        hatch_items = [item for item in items if item["role"] == "hatch"]
        section_items = [item for item in items if item["role"] == "section"]
        self.assertEqual(len(hatch_items), 1)
        self.assertEqual(len(section_items), 1)

        baked_hatch = ps.output_attributes(hatch_items[0]["attributes"], "hatch")
        self.assertEqual(baked_hatch.ColorSource, ps.D.ObjectColorSource.ColorFromObject)
        self.assertEqual(baked_hatch.PlotColorSource, ps.D.ObjectPlotColorSource.PlotColorFromObject)
        self.assertEqual(baked_hatch.ObjectColor, explicit)
        self.assertEqual(baked_hatch.PlotColor, explicit)
        self.assertIsNone(baked_hatch.GetUserString("ps:hatch_color"))

        baked_section = ps.output_attributes(section_items[0]["attributes"], "section")
        self.assertEqual(baked_section.ColorSource, ps.D.ObjectColorSource.ColorFromLayer)
        self.assertEqual(baked_section.PlotColorSource, ps.D.ObjectPlotColorSource.PlotColorFromLayer)

    def test_explicit_pattern_color_survives_output_attributes(self):
        explicit = Color(255, 45, 130, 210)
        ps, items = self._run_sections(fill_color=Color(0, 0, 0, 0), pattern_color=explicit, hatch_index=3, fill_mode="None")
        hatch_items = [item for item in items if item["role"] == "hatch"]
        self.assertEqual(len(hatch_items), 1)

        baked_hatch = ps.output_attributes(hatch_items[0]["attributes"], "hatch")
        self.assertEqual(baked_hatch.ColorSource, ps.D.ObjectColorSource.ColorFromObject)
        self.assertEqual(baked_hatch.PlotColorSource, ps.D.ObjectPlotColorSource.PlotColorFromObject)
        self.assertEqual(baked_hatch.ObjectColor, explicit)
        self.assertEqual(baked_hatch.PlotColor, explicit)
        self.assertIsNone(baked_hatch.GetUserString("ps:hatch_color"))

    def test_unset_hatch_color_falls_back_to_layer(self):
        ps, items = self._run_sections(fill_color=Color(0, 0, 0, 0), pattern_color=Color(0, 0, 0, 0))
        hatch_items = [item for item in items if item["role"] == "hatch"]
        self.assertEqual(len(hatch_items), 1)

        baked_hatch = ps.output_attributes(hatch_items[0]["attributes"], "hatch")
        self.assertEqual(baked_hatch.ColorSource, ps.D.ObjectColorSource.ColorFromLayer)
        self.assertEqual(baked_hatch.PlotColorSource, ps.D.ObjectPlotColorSource.PlotColorFromLayer)
        self.assertIsNone(baked_hatch.GetUserString("ps:hatch_color"))


if __name__ == "__main__":
    unittest.main()
