"""Exercise the PlanSection command with Rhino document and geometry doubles."""

from contextlib import ExitStack, redirect_stdout
from copy import copy
import importlib.util
import io
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch


class Point:
    def __init__(self, x, y, z):
        self.X, self.Y, self.Z = x, y, z
        self.IsValid = True

    def DistanceTo(self, other):
        return abs(self.X - other.X)

    def __sub__(self, other):
        return Point(self.X - other.X, self.Y - other.Y, self.Z - other.Z)


class Plane:
    def __init__(self, origin, x_axis=None, y_axis=None):
        self.Origin, self.XAxis, self.YAxis = (
            (origin.Origin, origin.XAxis, origin.YAxis)
            if isinstance(origin, Plane)
            else (origin, x_axis, y_axis)
        )
        self.IsValid = True

    OriginX = property(lambda self: self.Origin.X)
    OriginY = property(lambda self: self.Origin.Y)
    OriginZ = property(lambda self: self.Origin.Z)

    def DistanceTo(self, point):
        return point.Z - self.Origin.Z


Plane.WorldXY = Plane(Point(0, 0, 0), Point(1, 0, 0), Point(0, 1, 0))


class Dictionary(dict):
    def ContainsKey(self, key):
        return key in self

    def Set(self, key, value):
        self[key] = value
        return True


class Attributes:
    def __init__(self, texts, typed=None):
        self.Name = ""
        self.LayerIndex = 0
        self.PlotWeight = .14
        self.text = dict(texts)
        self.UserDictionary = Dictionary(typed or {})

    def GetUserString(self, key):
        return self.text.get(key)

    def SetUserString(self, key, value):
        self.text[key] = value
        return True

    def DeleteAllUserStrings(self):
        self.text.clear()

    def GetCustomSectionStyle(self):
        return None

    def Duplicate(self):
        other = copy(self)
        other.text = dict(self.text)
        other.UserDictionary = Dictionary(self.UserDictionary)
        return other


class Clipping:
    Id = "ccb9aeaf-d185-47b5-8165-75985b869510"
    Name = "Third floor"
    IsReference = False
    Geometry = None
    ClippingPlaneGeometry = SimpleNamespace(Plane=Plane.WorldXY)

    def __init__(self):
        self.Attributes = Attributes({})


class Events:
    def __iadd__(self, handler):
        return self

    def __isub__(self, handler):
        return self


def load_plan_section():
    model_space = SimpleNamespace(ModelSpace="model")
    rhino = SimpleNamespace(
        RhinoMath=SimpleNamespace(UnitScale=lambda *_: 1),
        UnitSystem=SimpleNamespace(Millimeters="mm"),
        Display=SimpleNamespace(RhinoPageView=type("RhinoPageView", (), {})),
        Geometry=SimpleNamespace(Plane=Plane, Point3d=Point, Vector3d=Point, Curve=type("Curve", (), {}),
                                 Mesh=type("Mesh", (), {}), Transform=SimpleNamespace(Translation=lambda offset: offset)),
        DocObjects=SimpleNamespace(
            ClippingPlaneObject=Clipping,
            ObjectEnumeratorSettings=SimpleNamespace,
            ActiveSpace=model_space,
            ObjectColorSource=SimpleNamespace(ColorFromLayer="ColorFromLayer", ColorFromObject="ColorFromObject",
                                              ColorFromParent="ColorFromParent"),
            ObjectPlotColorSource=SimpleNamespace(PlotColorFromLayer="layer", PlotColorFromObject="object",
                                                  PlotColorFromDisplay="display"),
            ObjectPlotWeightSource=SimpleNamespace(PlotWeightFromLayer="layer", PlotWeightFromObject="object"),
        ),
        RhinoApp=SimpleNamespace(Wait=lambda: None, EscapeKeyPressed=Events()),
    )
    modules = {
        "clr": SimpleNamespace(),
        "Rhino": rhino,
        "System": SimpleNamespace(Guid=type("Guid", (str,), {"Empty": ""})),
        "System.Drawing": SimpleNamespace(Color=SimpleNamespace(FromArgb=lambda *rgb: rgb)),
    }
    script = Path(__file__).resolve().parents[1] / "PlanSection.py"
    spec = importlib.util.spec_from_file_location("plan_section_update", script)
    module = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, modules):
        spec.loader.exec_module(module)
    return module


class Layers:
    def __init__(self):
        self.paths = []
        self.items = {}

    def FindByFullPath(self, path, default):
        return self.paths.index(path) if path in self.paths else default

    def AddPath(self, path):
        if path not in self.paths:
            self.items[len(self.paths)] = Layer(path)
            self.paths.append(path)
        return self.paths.index(path)

    def __getitem__(self, index):
        layer = self.items[index]
        return layer.Duplicate()

    def Modify(self, layer, index, _quiet):
        self.items[index] = layer.Duplicate()
        return True

    def Delete(self, index, _quiet):
        # Fixture has no dependent objects once rollback removes committed additions.
        self.paths[index] = None
        del self.items[index]
        return True


class Layer(Attributes):
    def __init__(self, path):
        super().__init__({})
        self.FullPath = path
        self.IsReference = self.IsLocked = False
        self.IsVisible = True

    def EnsurePrivateCopy(self):
        pass


class Objects:
    def __init__(self, *objects):
        self.active = {obj.Id: obj for obj in objects}
        self.deleted = {}
        self.serial = 0
        self.reject_delete = None
        self.remove_after_add = None

    def GetObjectList(self, _settings):
        return list(self.active.values())

    def FindId(self, identity):
        return self.active.get(identity)

    def Add(self, geometry, attrs):
        self.serial += 1
        identity = "new-{}".format(self.serial)
        self.active[identity] = drawing_object(identity, attrs.Duplicate(), geometry, self.serial)
        if self.remove_after_add is not None and self.serial == 2:
            self.active.pop(self.remove_after_add)
        return identity

    def Delete(self, obj, *_options):
        if obj.Id == self.reject_delete:
            return False

        self.deleted[obj.RuntimeSerialNumber] = self.active.pop(obj.Id)
        return True

    def Undelete(self, serial):
        obj = self.deleted.pop(serial)
        self.active[obj.Id] = obj
        return True

    def Replace(self, identity, geometry, _ignore_modes):
        self.active[identity].Geometry = geometry
        return True

    def ModifyAttributes(self, identity, attrs, _quiet):
        self.active[identity].Attributes = attrs.Duplicate()
        return True


class Geometry:
    IsValid = True
    PatternIndex = 2

    def Transform(self, _offset):
        return True

    def Dispose(self):
        pass


class MoveGeometry(Geometry):
    def __init__(self, origin):
        self.origin = origin

    def Duplicate(self):
        return MoveGeometry(self.origin)

    def Transform(self, offset):
        self.origin = Point(self.origin.X + offset.X, self.origin.Y + offset.Y, self.origin.Z + offset.Z)
        return True


class LinearCurve(Geometry):
    IsValid = True
    IsClosed = False

    def __init__(self, start, stop):
        self.Domain = SimpleNamespace(T0=start, T1=stop)
        self.PointAtStart = Point(start, 0, 0)
        self.PointAtEnd = Point(stop, 0, 0)

    def GetBoundingBox(self, _accurate):
        return SimpleNamespace(Diagonal=SimpleNamespace(Length=self.Domain.T1 - self.Domain.T0),
                               Inflate=lambda _tolerance: None)

    def Trim(self, start, stop):
        return LinearCurve(start, stop)

    def IsShort(self, tolerance):
        return self.Domain.T1 - self.Domain.T0 <= tolerance


class Tree:
    def __init__(self):
        self.ids = []

    def Insert(self, _bounds, index):
        self.ids.append(index)

    def Search(self, _bounds, hit):
        for index in self.ids:
            hit(self, SimpleNamespace(Id=index))

    def Dispose(self):
        pass


def curve_overlap(first, second, *_tolerances):
    start = max(first.Domain.T0, second.Domain.T0)
    end = min(first.Domain.T1, second.Domain.T1)
    if start >= end:
        return []
    overlap = SimpleNamespace(T0=start, T1=end)
    return [SimpleNamespace(IsOverlap=True, OverlapA=overlap, OverlapB=overlap)]


def use_linear_curves(ps):
    ps.G.Curve = LinearCurve
    ps.G.RTree = Tree
    ps.G.Intersect = SimpleNamespace(Intersection=SimpleNamespace(CurveCurve=curve_overlap))
    ps.R.RhinoMath.ZeroTolerance = 1e-12


def drawing_object(identity, attrs, geometry=None, serial=0):
    return SimpleNamespace(Id=identity, IsReference=False, RuntimeSerialNumber=serial,
                           Geometry=geometry, Attributes=attrs)


def document(clip, model_view=True):
    return SimpleNamespace(
        Objects=Objects(clip),
        Layers=Layers(),
        Views=SimpleNamespace(Redraw=lambda: None, ActiveView="original",
                              GetViewList=lambda *_: ["model"] if model_view else []),
        ActiveSpace="model",
        ModelAbsoluteTolerance=.01,
        ModelUnitSystem="mm",
        ModelAngleToleranceRadians=.01,
        CurrentUndoRecordSerialNumber=1,
    )


def run_section(ps, doc, clip, outputs=None, operation="Create", records=(), **options):
    with ExitStack() as stack:
        stack.enter_context(redirect_stdout(io.StringIO()))
        # Use native stand-ins only for geometry and extraction inputs.
        stack.enter_context(patch.object(ps, "read_clip", lambda _doc, _cp, target:
                                         {"plane": Plane.WorldXY, "target": target or Plane.WorldXY}))
        stack.enter_context(patch.object(ps, "model_objects", lambda *_: list(records)))
        if outputs is not None:
            stack.enter_context(patch.object(ps, "sections", outputs))
        stack.enter_context(patch.object(ps, "drawing_transform", lambda source, target:
                                         target.Origin - source.Origin))
        return ps.run(doc, operation, [clip.Id], elevation=False, **options)


def previous_output(doc, clip):
    owned = [drawing_object("old-{}".format(index), Attributes({}), serial=index + 20)
             for index in (1, 2)]
    unowned = [
        drawing_object("manual", Attributes({"ps:sources": json.dumps([clip.Id])})),
        drawing_object("other-clip-output", Attributes({"ps:generator": "PlanSection/3",
                                                        "ps:clip": "another-clip"})),
    ]
    doc.Objects.active.update((obj.Id, obj) for obj in owned + unowned)
    root = doc.Layers.AddPath("D::PlanSection")
    layer = doc.Layers[root]
    layer.SetUserString("ps:clip:" + clip.Id, json.dumps([obj.Id for obj in owned]))
    doc.Layers.Modify(layer, root, True)
    return [obj.Id for obj in owned], [obj.Id for obj in unowned]


def registry(doc, clip):
    root = doc.Layers.FindByFullPath("D::PlanSection", -1)
    return json.loads(doc.Layers[root].GetUserString("ps:clip:" + clip.Id))


class UpdatePlacement(unittest.TestCase):
    def setUp(self):
        self.ps = load_plan_section()
        self.clip = Clipping()
        self.doc = document(self.clip)
        self.old, self.unowned = previous_output(self.doc, self.clip)
        for identity in self.old:
            attrs = self.doc.Objects.FindId(identity).Attributes
            attrs.SetUserString("ps:placement", self.ps.plane_json(
                Plane(Point(1800, -450, 25), Plane.WorldXY.XAxis, Plane.WorldXY.YAxis)))
            attrs.SetUserString("ps:include_attachments", "true")
        self.mixed = self.doc.Objects.FindId(self.old[-1]).Attributes

    def test_legacy_and_typed_objects_keep_the_same_placed_height(self):
        self.mixed.UserDictionary["ps:placement"] = Point(1800, -450, 25)

        def sections(*_):
            return [self.ps.output(MoveGeometry(Point(0, 0, 0)), Attributes({}), "section", {"wall"})]

        result = run_section(self.ps, self.doc, self.clip, sections, operation="Update",
                             observe_attachments=lambda: lambda _model: True)

        self.assertEqual(result["status"], "completed", result)
        updated = result["results"][0]
        identity, = updated["object_ids"]
        obj = self.doc.Objects.FindId(identity)
        self.assertEqual(updated["draw_plane"]["origin"], [1800, -450, 25])
        self.assertEqual((obj.Geometry.origin.X, obj.Geometry.origin.Y, obj.Geometry.origin.Z), (1800, -450, 25))
        self.assertEqual(json.loads(obj.Attributes.GetUserString("ps:placement"))["origin"], [1800, -450, 25])
        self.assertEqual(obj.Attributes.GetUserString("ps:include_attachments"), "true")

    def test_conflicting_typed_placement_preserves_previous_drawing(self):
        self.mixed.UserDictionary["ps:placement"] = Point(1800, -450, 90)

        result = run_section(self.ps, self.doc, self.clip, lambda *_: [], operation="Update")

        self.assertEqual(result["status"], "failed", result)
        self.assertIn("conflicts with the JSON", result["results"][0]["error"])
        self.assertEqual(set(self.doc.Objects.active), {self.clip.Id, *self.old, *self.unowned})
        self.assertEqual(registry(self.doc, self.clip), self.old)


class OutputCommit(unittest.TestCase):
    def test_attachment_scope(self):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip)

        class Brep(Geometry):
            def Duplicate(self):
                return Brep()

            def GetBoundingBox(self, _accurate):
                return SimpleNamespace(Transform=lambda _: None,
                                       GetCorners=lambda: [Point(0, 0, -1), Point(0, 0, 1)])

        ps.G.Brep = Brep
        for kind in ("Surface", "Extrusion", "SubD", "ClippingPlaneSurface"):
            setattr(ps.G, kind, type(kind, (), {}))
        ps.D.InstanceObject = type("InstanceObject", (), {})
        ps.G.Transform.Identity = None
        for name, serial in (("local", None), ("attached", 42), ("unattached", 43)):
            source = drawing_object(name, Attributes({}), Brep())
            source.IsReference = serial is not None
            source.ReferenceModelSerialNumber = serial
            doc.Objects.active[name] = source
        doc.Layers.AddPath("Model walls")

        def sections(_doc, records, *_options):
            return [ps.output(Geometry(), Attributes({}), "section", {row["source"]}) for row in records]

        plane = clip.ClippingPlaneGeometry.Plane
        cut = dict(plane=plane, target=plane, enabled=False, ids=set(), layers=set())
        cases = (
            ("Create", {}, False),
            ("Create", {"include_attachments": True}, True),
            ("Update", {}, True),
            ("Update", {"include_attachments": False}, False),
            ("Update", {}, False),
        )
        with (redirect_stdout(io.StringIO()), patch.object(ps, "read_clip", return_value=cut),
              patch.object(ps, "sections", side_effect=sections),
              patch.object(ps, "resolved_attributes", side_effect=lambda _, attrs, __: attrs.Duplicate()),
              patch.object(ps, "drawing_transform", return_value=Point(0, 0, 0))):
            for operation, options, expected in cases:
                with self.subTest(operation=operation, options=options, include=expected):
                    result = ps.run(doc, operation, [clip.Id], elevation=False,
                                    observe_attachments=lambda: lambda serial: serial == 42, **options)
                    self.assertEqual(result["status"], "completed", result)
                    output = result["results"][0]
                    self.assertIs(output["extraction"]["include_attachments"], expected)
                    source_names = set()
                    for identity in output["object_ids"]:
                        attrs = doc.Objects.FindId(identity).Attributes
                        self.assertIsNone(attrs.GetUserString("ps:sources"))
                        source_names.update(attrs.UserDictionary["ps:sources"])
                    self.assertEqual(source_names, {"local", "attached"} if expected else {"local"})

    def test_elevation_color_at_bake(self):
        ps = load_plan_section()
        use_linear_curves(ps)
        ps.G.Curve.JoinCurves = staticmethod(lambda curves, *_: (curves, list(range(len(curves)))))
        ps.G.Intersect.Intersection.CurveSelf = lambda *_: []
        clip = Clipping()
        doc = document(clip)
        colors = ps.D.ObjectColorSource
        ps.D.ObjectLinetypeSource = SimpleNamespace(LinetypeFromObject="object")
        ps.D.ObjectSectionAttributesSource = SimpleNamespace(FromObject="object", FromSectioner="sectioner")

        class Rgb(tuple[int, int, int]):
            def ToArgb(self):
                return int.from_bytes(bytes(self), "big")

        class Source(Attributes):
            PlotColorSource = PlotWeightSource = LinetypeSource = SectionAttributesSource = "object"
            LinetypeIndex = -1
            LinetypePatternScale = 1

            def __init__(self, mode, color, layer):
                super().__init__({})
                self.ColorSource, self.ObjectColor, self.LayerIndex = mode, color, layer

            def DrawColor(self, doc):
                if self.ColorSource == colors.ColorFromLayer:
                    return doc.Layers[self.LayerIndex].Color
                return self.ObjectColor

            def ComputedPlotColor(self, _doc):
                return (0, 0, 0)

            def ComputedPlotWeight(self, _doc):
                return self.PlotWeight

            def GetCustomLinetype(self):
                return None

        ps.D.ObjectAttributes = lambda: Source(colors.ColorFromObject, None, 0)
        layer_index = doc.Layers.AddPath("Model walls")
        layer = doc.Layers[layer_index]
        layer.Color = Rgb((31, 97, 193))
        doc.Layers.Modify(layer, layer_index, True)
        custom = Source(colors.ColorFromObject, Rgb((211, 32, 53)), layer_index)
        by_layer = Source(colors.ColorFromLayer, (9, 9, 9), layer_index)
        by_parent = Source(colors.ColorFromParent, (8, 8, 8), layer_index)
        parent = Source(colors.ColorFromObject, Rgb((102, 56, 149)), layer_index)
        samples = (
            ("custom", custom, (), (211, 32, 53), 51, .09),
            ("layer", by_layer, (), (31, 97, 193), 96, .065),
            ("nested", by_parent, (parent, by_parent), (102, 56, 149), 140, .04),
        )

        def lines(_doc, _records, *_options):
            outputs = []
            for index, (name, source, parents, _, gray, width) in enumerate(samples):
                attrs = ps.resolved_attributes(doc, source, parents)
                attrs.PlotColor, attrs.PlotWeight = Rgb((gray, gray, gray)), width
                outputs.append(ps.output(LinearCurve(index * 200, index * 200 + 100), attrs, "elevation", {name}))
            return outputs

        result = run_section(ps, doc, clip, lines)
        self.assertEqual(result["status"], "completed", result)
        baked = {}
        for identity in result["results"][0]["object_ids"]:
            attrs = doc.Objects.FindId(identity).Attributes
            self.assertIsNone(attrs.GetUserString("ps:sources"))
            name, = list(attrs.UserDictionary["ps:sources"])
            baked[name] = attrs
        self.assertEqual(set(baked), {row[0] for row in samples})
        elevation = doc.Layers.FindByFullPath("D::PlanSection::Elevation", -1)
        for name, _, _, expected, gray, width in samples:
            with self.subTest(source=name):
                attrs = baked[name]
                self.assertEqual(attrs.LayerIndex, elevation)
                self.assertEqual((attrs.ColorSource, attrs.ObjectColor), (colors.ColorFromObject, expected))
                self.assertEqual((attrs.PlotColorSource, attrs.PlotColor), ("object", (gray, gray, gray)))
                self.assertEqual((attrs.PlotWeightSource, attrs.PlotWeight), ("object", width))

    def test_update_with_no_geometry_clears_only_its_drawing(self):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip, model_view=False)
        _old, unowned = previous_output(doc, clip)

        result = run_section(ps, doc, clip, lambda *_: [], operation="Update")

        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["results"][0]["object_ids"], [])
        self.assertEqual(set(doc.Objects.active), {clip.Id, *unowned})
        self.assertEqual(registry(doc, clip), [])
        self.assertEqual(doc.Views.ActiveView, "original")

    def test_create_with_invalid_selected_geometry_preserves_drawing(self):
        self._check_invalid_source("Create")

    def test_update_with_invalid_selected_geometry_preserves_drawing(self):
        self._check_invalid_source("Update")

    def test_update_with_partial_geometry_preserves_drawing(self):
        self._check_invalid_source("Update", valid_source=True)

    def _check_invalid_source(self, operation, *, valid_source=False):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip)
        old, unowned = previous_output(doc, clip)

        class Brep(Geometry):
            def GetBoundingBox(self, _accurate):
                return SimpleNamespace(Transform=lambda _: None,
                                       GetCorners=lambda: [Point(0, 0, -1), Point(0, 0, 1)])

            def Duplicate(self):
                return Brep()

        for kind in ("Surface", "Extrusion", "SubD", "ClippingPlaneSurface"):
            setattr(ps.G, kind, type(kind, (), {}))
        ps.G.Brep = Brep
        ps.D.InstanceObject = type("InstanceObject", (), {})
        ps.G.Transform.Identity = None
        clip.Geometry = None
        broken = Brep()
        broken.IsValid = False
        doc.Objects.active["broken"] = drawing_object("broken", Attributes({}), broken)
        if valid_source:
            doc.Objects.active["wall"] = drawing_object("wall", Attributes({}), Brep())
        cut = {"plane": Plane.WorldXY, "target": Plane.WorldXY, "enabled": False,
               "ids": set(), "layers": set()}
        before = set(doc.Objects.active)

        def sections(_doc, records, *_options):
            return [ps.output(Geometry(), Attributes({}), "section", {record["source"]}) for record in records]

        points = {clip.Id: [0, 0, 0]} if operation == "Create" else None
        with (redirect_stdout(io.StringIO()), patch.object(ps, "read_clip", return_value=cut),
              patch.object(ps, "sections", side_effect=sections),
              patch.object(ps, "resolved_attributes", return_value=Attributes({})),
              patch.object(ps, "drawing_transform", return_value=Point(0, 0, 0))):
            result = ps.run(doc, operation, [clip.Id], points=points, elevation=False)

        self.assertEqual(result["status"], "failed", result)
        item = result["results"][0]
        self.assertEqual(item["report"]["section"], int(valid_source), item)
        self.assertEqual(item["report"]["skipped"]["invalid"], 1, item)
        self.assertIn("invalid", item["error"].lower())
        self.assertEqual(set(doc.Objects.active), before)
        self.assertEqual(registry(doc, clip), old)

    def test_failed_brep_intersection_leaves_previous_drawing(self):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip)
        old, unowned = previous_output(doc, clip)
        ps.G.Intersect = SimpleNamespace(Intersection=SimpleNamespace(
            BrepPlane=lambda *_: (False, [], []),
        ))
        ps.G.Curve.JoinCurves = staticmethod(lambda *_: [])
        bounds = SimpleNamespace(GetCorners=lambda: [Point(0, 0, -1), Point(0, 0, 1)])

        result = run_section(ps, doc, clip, operation="Update",
                             records=[dict(geometry=Geometry(), bounds=bounds, source="broken", layer="Model", resolved=Attributes({}))])

        self.assertEqual(result["status"], "failed", result)
        self.assertIn("section intersection failed", result["results"][0]["error"].lower())
        self.assertEqual(set(doc.Objects.active), {clip.Id, *old, *unowned})
        self.assertEqual(registry(doc, clip), old)

    def test_update_keeps_old_drawing_when_added_output_disappears(self):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip)
        old, unowned = previous_output(doc, clip)
        doc.Objects.remove_after_add = "new-1"

        def sections(*_):
            return [ps.output(Geometry(), Attributes({}), "section", {"wall"})
                    for _ in range(2)]

        result = run_section(ps, doc, clip, sections, operation="Update")

        self.assertEqual(result["status"], "failed", result)
        self.assertEqual(registry(doc, clip), old)
        self.assertEqual(set(doc.Objects.active), {clip.Id, *old, *unowned})

    def test_update_uses_ownership_at_commit_after_extraction(self):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip)
        old, unowned = previous_output(doc, clip)

        def sections(*_):
            # A Rhino event during extraction registers a later output for the same clipping.
            other = drawing_object("new-owner", Attributes({}), serial=30)
            doc.Objects.active[other.Id] = other
            root = doc.Layers.FindByFullPath("D::PlanSection", -1)
            layer = doc.Layers[root]
            layer.SetUserString("ps:clip:" + clip.Id, json.dumps([*old, other.Id]))
            doc.Layers.Modify(layer, root, True)
            return [ps.output(Geometry(), Attributes({}), "section", {"wall"})]

        result = run_section(ps, doc, clip, sections, operation="Update")

        self.assertEqual(result["status"], "completed", result)
        new, = result["results"][0]["object_ids"]
        self.assertEqual(registry(doc, clip), [new])
        self.assertEqual(set(doc.Objects.active), {clip.Id, new, *unowned})

    def test_update_restores_previous_drawing_after_partial_delete_failure(self):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip)
        old, unowned = previous_output(doc, clip)
        doc.Objects.reject_delete = old[-1]

        def sections(*_):
            return [ps.output(Geometry(), Attributes({}), "section", {"wall"})]

        result = run_section(ps, doc, clip, sections, operation="Update")

        self.assertEqual(result["status"], "failed", result)
        self.assertTrue(result["results"][0]["recovery"]["tracked_changes_restored"])
        self.assertEqual(registry(doc, clip), old)
        self.assertEqual(set(doc.Objects.active), {clip.Id, *old, *unowned})

    def test_move_keeps_ids_source_paths_and_manual_attributes(self):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip)
        old, unowned = previous_output(doc, clip)
        for identity in old:
            obj = doc.Objects.FindId(identity)
            obj.Geometry = MoveGeometry(Point(7, 2, 3))
            obj.Attributes.Name = "Hand-edited"
            obj.Attributes.PlotWeight = .36
            obj.Attributes.UserDictionary["ps:sources"] = ["block/wall"]
            obj.Attributes.SetUserString("Floor", "manual-floor")
            obj.Attributes.UserDictionary["manual-typed"] = 77

        with redirect_stdout(io.StringIO()):
            result = ps.run(doc, "Move", [clip.Id], points={clip.Id: [10, 20, 30]})

        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(set(result["results"][0]["object_ids"]), set(old))
        self.assertEqual(registry(doc, clip), old)
        self.assertEqual(set(doc.Objects.active), {clip.Id, *old, *unowned})
        for identity in old:
            obj = doc.Objects.FindId(identity)
            attrs = obj.Attributes
            self.assertEqual(attrs.Name, "Hand-edited")
            self.assertEqual(attrs.PlotWeight, .36)
            self.assertIsNone(attrs.GetUserString("ps:sources"))
            self.assertEqual(list(attrs.UserDictionary["ps:sources"]), ["block/wall"])
            self.assertEqual(attrs.GetUserString("Floor"), "manual-floor")
            self.assertEqual(attrs.UserDictionary["manual-typed"], 77)
            self.assertEqual((obj.Geometry.origin.X, obj.Geometry.origin.Y, obj.Geometry.origin.Z), (17, 22, 33))
            self.assertEqual(json.loads(attrs.GetUserString("ps:placement"))["origin"], [10, 20, 30])

    def test_create_keeps_all_confirmed_sources_on_retained_duplicate(self):
        ps = load_plan_section()
        use_linear_curves(ps)
        clip = Clipping()
        doc = document(clip)

        def sections(*_):
            return [ps.output(LinearCurve(0, 100), Attributes({}), "section", {source})
                    for source in ("block/left-wall", "right-wall")]

        result = run_section(ps, doc, clip, sections)

        self.assertEqual(result["status"], "completed", result)
        generated, = result["results"][0]["object_ids"]
        attrs = doc.Objects.FindId(generated).Attributes
        self.assertIsNone(attrs.GetUserString("ps:sources"))
        self.assertEqual(list(attrs.UserDictionary["ps:sources"]),
                         ["block/left-wall", "right-wall"])

    def test_trimmed_fragments_are_released_on_success_and_failure(self):
        for fail_trim in (False, True):
            with self.subTest(fail_trim=fail_trim):
                ps = load_plan_section()
                use_linear_curves(ps)
                clip = Clipping()
                doc = document(clip)
                old, unowned = previous_output(doc, clip)
                fragments = []

                class Fragment(LinearCurve):
                    disposals = 0

                    def Dispose(self):
                        self.disposals += 1

                class Source(LinearCurve):
                    def Trim(self, start, stop):
                        if fail_trim and fragments:
                            return None
                        fragment = Fragment(start, stop)
                        fragments.append(fragment)
                        return fragment

                def sections(*_):
                    curves = [LinearCurve(.005, 4), Source(0, 10)]
                    return [ps.output(curve, Attributes({}), "section", {"wall"}) for curve in curves]

                result = run_section(ps, doc, clip, sections, operation="Update")

                if fail_trim:
                    self.assertEqual(result["status"], "failed", result)
                    self.assertEqual(set(doc.Objects.active), {clip.Id, *old, *unowned})
                    self.assertEqual(len(fragments), 1)
                else:
                    self.assertEqual(result["status"], "completed", result)
                    self.assertEqual(len(result["results"][0]["object_ids"]), 2)
                    self.assertEqual(len(fragments), 2)
                self.assertEqual([fragment.disposals for fragment in fragments], [1] * len(fragments))

    def test_create_records_only_sources_confirmed_on_each_split_branch(self):
        ps = load_plan_section()
        use_linear_curves(ps)
        clip = Clipping()
        doc = document(clip)
        # Join/split are Rhino geometry boundaries. Each half has a distinct source.
        halves = [LinearCurve(0, 100), LinearCurve(100, 200)]
        LinearCurve.JoinCurves = staticmethod(lambda *_: ([LinearCurve(0, 200)], [0, 0]))
        ps.style_key = lambda _attrs: (0,)
        ps.split_crossings = lambda *_: (halves, True, False)

        def sections(*_):
            return [ps.output(curve, Attributes({}), "elevation", {source})
                    for curve, source in zip(halves, ("block/wall", "slab"))]

        result = run_section(ps, doc, clip, sections)

        self.assertEqual(result["status"], "completed", result)
        generated = [doc.Objects.FindId(identity) for identity in result["results"][0]["object_ids"]]
        self.assertEqual({obj.Geometry.Domain.T0: list(obj.Attributes.UserDictionary["ps:sources"])
                          for obj in generated}, {0: ["block/wall"], 100: ["slab"]})

    def test_create_persists_final_source_paths_without_inheriting_general_metadata(self):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip)
        attrs = Attributes({"ps:source_layer": "Model::Walls"})
        source = {
            "name": "Wall",
            "user_text": {"Construction": "Masonry", "Classification": "Wall"},
            "dictionary": {"ConstructionId": "w1"},
        }

        def sections(*_):
            return [ps.output(Geometry(), attrs.Duplicate(), role, {"block/wall": source, "other-wall": source})
                    for role in ("section", "hatch")]

        result = run_section(ps, doc, clip, sections)

        self.assertEqual(result["status"], "completed", result)
        section, hatch = (doc.Objects.FindId(identity)
                          for identity in result["results"][0]["object_ids"])
        for item in (section, hatch):
            baked = item.Attributes
            self.assertIsNone(baked.GetUserString("ps:sources"))
            self.assertEqual(list(baked.UserDictionary["ps:sources"]), ["block/wall", "other-wall"])
            self.assertEqual(baked.GetUserString("ps:source_layer"), "Model::Walls")
            self.assertEqual(baked.GetUserString("ps:include_attachments"), "false")
            self.assertIsNone(baked.GetUserString("Classification"))
            self.assertIsNone(baked.GetUserString("Construction"))
            self.assertNotIn("ConstructionId", baked.UserDictionary)
            self.assertEqual(baked.Name, "")
            self.assertEqual(baked.ColorSource, ps.D.ObjectColorSource.ColorFromLayer)
            self.assertEqual(baked.PlotColorSource, "layer")
        self.assertEqual(section.Attributes.PlotWeight, .14)
        self.assertEqual(section.Attributes.PlotWeightSource, "object")
        self.assertEqual(hatch.Attributes.PlotWeightSource, "layer")
        self.assertEqual(hatch.Geometry.PatternIndex, 2)

    def test_output_attributes_preserves_user_dictionary_sources_and_drops_user_string(self):
        ps = load_plan_section()
        attrs = Attributes({"ps:sources": '["stale/json"]', "ps:source_layer": "Model::Walls"})
        ps.write_source_paths(attrs, {"b-wall", "a-wall"})
        preserved = ps.output_attributes(attrs, "section", "source")
        self.assertIsNone(preserved.GetUserString("ps:sources"))
        self.assertEqual(preserved.GetUserString("ps:source_layer"), "Model::Walls")
        self.assertEqual(list(preserved.UserDictionary["ps:sources"]), ["a-wall", "b-wall"])

    def test_none_hatch_index_minus_one_does_not_fall_back_to_solid(self):
        ps = load_plan_section()
        ps.R.RhinoMath.UnsetIntIndex = -2147483647
        ps.D.ObjectSectionFillRule = SimpleNamespace(ClosedCurves="ClosedCurves")
        ps.D.ObjectSectionAttributesSource = SimpleNamespace(FromObject="object", FromSectioner="sectioner")
        ps.D.ObjectLinetypeSource = SimpleNamespace(LinetypeFromObject="object")
        ps.G.Mesh = type("Mesh", (), {})
        ps.G.Brep = type("Brep", (), {"CreatePlanarBreps": staticmethod(lambda curves, _tol: list(curves))})

        class SectionStyle:
            def __init__(self, hatch_index, bg_mode="None"):
                self.HatchIndex = hatch_index
                self.BackgroundFillMode = bg_mode
                self.BackgroundFillColor = SimpleNamespace(A=255)
                self.BoundaryColor = SimpleNamespace(A=0)
                self.BoundaryPrintColor = SimpleNamespace(A=0)
                self.HatchRotationRadians = 0.0
                self.HatchScale = 1.0
                self.HatchPatternColor = SimpleNamespace(A=0)
                self.SectionFillRule = "ClosedCurves"

            def GetBoundaryLinetype(self):
                return None

            def DataCRC(self, _):
                return hash((self.HatchIndex, self.BackgroundFillMode))

        ps.D.SectionStyle = lambda s: SectionStyle(s.HatchIndex, s.BackgroundFillMode)
        ps.D.SectionAttributesSource = None
        ps.D.ObjectAttributes = lambda: SourceAttrs(None)

        class SourceAttrs(Attributes):
            ColorSource = "ColorFromObject"
            PlotColorSource = "object"
            PlotWeightSource = "object"
            LinetypeSource = "object"
            SectionAttributesSource = "object"
            ObjectColor = SimpleNamespace(ToArgb=lambda: 0)
            PlotColor = SimpleNamespace(ToArgb=lambda: 0)
            LinetypeIndex = -1
            LinetypePatternScale = 1.0

            def __init__(self, style):
                super().__init__({})
                self._style = style

            def DrawColor(self, _doc):
                return self.ObjectColor

            def ComputedPlotColor(self, _doc):
                return self.PlotColor

            def ComputedPlotWeight(self, _doc):
                return 0.35

            def GetCustomLinetype(self):
                return None

            def GetCustomSectionStyle(self):
                return self._style

            def SetCustomSectionStyle(self, style):
                self._style = style

        clip = Clipping()
        doc = document(clip)
        doc.HatchPatterns = SimpleNamespace(
            FindIndex=lambda _i: None,
            FindName=lambda _n: SimpleNamespace(Index=0),
        )
        doc.Layers.AddPath("Walls")
        doc.Layers.items[0].GetCustomSectionStyle = lambda: None
        solid_curve = SimpleNamespace(IsClosed=True, Duplicate=lambda: SimpleNamespace())
        solid_geo = SimpleNamespace(
            IsSolid=True,
            Faces=SimpleNamespace(Count=6),
            GetBoundingBox=lambda _acc: SimpleNamespace(GetCorners=lambda: [Point(0, 0, -1), Point(0, 0, 1)]),
        )

        # Pattern=None (-1) with no BackgroundFillMode must produce section lines only (zero hatches)
        none_style = SectionStyle(-1, "None")
        none_resolved = ps.resolved_attributes(doc, SourceAttrs(none_style))
        self.assertEqual(none_resolved.GetCustomSectionStyle().HatchIndex, -1)
        with (patch.object(ps, "intersect", return_value=[solid_curve]),
              patch.object(ps, "clean_closed_curve", side_effect=lambda c, *_: ([c], [])),
              patch.object(ps, "planar_union", side_effect=lambda r, *_: r),
              patch.object(ps, "section_region_contributors", side_effect=lambda regs, *_: [{} for _ in regs]),
              patch.object(ps, "region_boundaries", return_value=[solid_curve]),
              patch.object(ps, "section_line_sources", return_value=({"w1"}, {"w1"})),
              patch.object(ps, "create_hatches", side_effect=AssertionError("create_hatches should not run for Pattern=None"))):
            out_none = ps.sections(doc, [dict(geometry=solid_geo, bounds=solid_geo.GetBoundingBox(True),
                                              source="w1", resolved=none_resolved)], Plane.WorldXY, True)
        self.assertEqual([i["role"] for i in out_none], ["section"])

        # Intentional SolidColor background fill still produces hatch
        class Vec(Point):
            def __mul__(self, other):
                if isinstance(other, Point):
                    return self.X * other.X + self.Y * other.Y + self.Z * other.Z
                return Vec(self.X * other, self.Y * other, self.Z * other)

            def __add__(self, other):
                return Vec(self.X + other.X, self.Y + other.Y, self.Z + other.Z)

        plane_vec = Plane(Vec(0, 0, 0), Vec(1, 0, 0), Vec(0, 1, 0))
        solid_bg_resolved = ps.resolved_attributes(doc, SourceAttrs(SectionStyle(-1, "SolidColor")))
        fake_hatch = SimpleNamespace(IsValid=True, Plane=plane_vec, PatternRotation=0.0, BasePoint=Point(0, 0, 0))
        with (patch.object(ps, "intersect", return_value=[solid_curve]),
              patch.object(ps, "clean_closed_curve", side_effect=lambda c, *_: ([c], [])),
              patch.object(ps, "planar_union", side_effect=lambda r, *_: r),
              patch.object(ps, "section_region_contributors", side_effect=lambda regs, *_: [{} for _ in regs]),
              patch.object(ps, "region_boundaries", return_value=[solid_curve]),
              patch.object(ps, "section_line_sources", return_value=({"w1"}, {"w1"})),
              patch.object(ps, "create_hatches", return_value=[fake_hatch])):
            out_bg = ps.sections(doc, [dict(geometry=solid_geo, bounds=solid_geo.GetBoundingBox(True),
                                            source="w1", resolved=solid_bg_resolved)], plane_vec, True)
        self.assertEqual([i["role"] for i in out_bg], ["section", "hatch"])

    def test_bake_purges_stale_plansection_version_objects_while_preserving_current(self):
        ps = load_plan_section()
        clip = Clipping()
        doc = document(clip)
        old, unowned = previous_output(doc, clip)
        stale_v1 = drawing_object("stale-v1", Attributes({"ps:generator": "PlanSection/1", "ps:clip": "other"}), serial=40)
        stale_v2 = drawing_object("stale-v2", Attributes({"ps:generator": "PlanSection/2", "ps:clip": "other"}), serial=41)
        unversioned = drawing_object("unversioned-legacy", Attributes({"ps:placement": ps.plane_json(Plane.WorldXY)}), serial=42)
        doc.Objects.active[stale_v1.Id] = stale_v1
        doc.Objects.active[stale_v2.Id] = stale_v2
        doc.Objects.active[unversioned.Id] = unversioned

        def sections(*_):
            return [ps.output(Geometry(), Attributes({}), "section", {"wall"})]

        result = run_section(ps, doc, clip, sections, operation="Create")
        self.assertEqual(result["status"], "completed", result)
        self.assertNotIn(stale_v1.Id, doc.Objects.active)
        self.assertNotIn(stale_v2.Id, doc.Objects.active)
        self.assertNotIn(unversioned.Id, doc.Objects.active)
        for kept in unowned:
            self.assertIn(kept, doc.Objects.active)
        for created_id in result["results"][0]["object_ids"]:
            self.assertEqual(doc.Objects.FindId(created_id).Attributes.GetUserString("ps:generator"), ps.OWNER)

    def test_batch_update_preserves_pending_stale_clips_until_their_turn(self):
        ps = load_plan_section()
        clip1 = Clipping()
        clip2 = Clipping()
        clip2.Id = "11111111-2222-3333-4444-555555555555"
        clip2.Name = "Fourth floor"
        doc = document(clip1)
        doc.RuntimeSerialNumber = 1
        doc.Objects.active[clip2.Id] = clip2
        for idx, cp in enumerate((clip1, clip2), 1):
            old_obj = drawing_object("stale-clip-{}".format(idx), Attributes({
                "ps:generator": "PlanSection/2",
                "ps:placement": ps.plane_json(Plane(Point(idx * 1000, 0, 0), Plane.WorldXY.XAxis, Plane.WorldXY.YAxis)),
                "ps:include_attachments": "false",
            }), serial=50 + idx)
            doc.Objects.active[old_obj.Id] = old_obj
            root = doc.Layers.AddPath("D::PlanSection")
            layer = doc.Layers[root]
            layer.SetUserString("ps:clip:" + cp.Id, json.dumps([old_obj.Id]))
            doc.Layers.Modify(layer, root, True)

        def sections(*_):
            return [ps.output(Geometry(), Attributes({}), "section", {"wall"})]

        with ExitStack() as stack:
            stack.enter_context(redirect_stdout(io.StringIO()))
            stack.enter_context(patch.object(ps, "read_clip", lambda _doc, _cp, target:
                                             {"plane": Plane.WorldXY, "target": target or Plane.WorldXY}))
            stack.enter_context(patch.object(ps, "model_objects", lambda *_: []))
            stack.enter_context(patch.object(ps, "sections", sections))
            stack.enter_context(patch.object(ps, "drawing_transform", lambda source, target:
                                             target.Origin - source.Origin))
            result = ps.run(doc, "Update", [clip1.Id, clip2.Id], elevation=False)

        self.assertEqual(result["status"], "completed", result)
        self.assertEqual(result["completed"], 2)
        self.assertNotIn("stale-clip-1", doc.Objects.active)
        self.assertNotIn("stale-clip-2", doc.Objects.active)
        for cut in result["results"]:
            self.assertEqual(cut["status"], "completed")
            for created_id in cut["object_ids"]:
                self.assertEqual(doc.Objects.FindId(created_id).Attributes.GetUserString("ps:generator"), ps.OWNER)

    def test_trim_overlap_piece_skips_subtolerance_sliver_and_raises_on_real_segment(self):
        ps = load_plan_section()
        ps.R.RhinoMath.ZeroTolerance = 1e-12
        ps.G.Interval = lambda a, b: (a, b)

        class StubCurve:
            def __init__(self, length):
                self._length = length

            def Trim(self, _a, _b):
                return None

            def GetLength(self, _sub):
                return self._length

        created = []
        self.assertIsNone(ps.trim_overlap_piece(StubCurve(1e-6), 10.0, 10.0 + 1e-9, created, tol=0.05))
        self.assertEqual(created, [])
        with self.assertRaisesRegex(ValueError, "Cannot trim overlapping drawing curves"):
            ps.trim_overlap_piece(StubCurve(5.0), 0.0, 5.0, created, tol=0.05)

    def test_section_region_contributors_resolves_single_source_sliver(self):
        ps = load_plan_section()

        class StubBox:
            def Inflate(self, _tol):
                pass

        class StubTree:
            def __init__(self):
                self._count = 0

            def Insert(self, _box, _idx):
                self._count += 1

            def Search(self, _box, cb):
                for idx in range(self._count):
                    cb(None, SimpleNamespace(Id=idx))

            def Dispose(self):
                pass

        class StubBrep:
            def GetBoundingBox(self, _accurate):
                return StubBox()

        ps.G.RTree = StubTree
        src_a, src_b, sliver = StubBrep(), StubBrep(), StubBrep()
        resolved = ps.section_region_contributors(
            [sliver], [(src_a, "same-wall"), (src_b, "same-wall")], Plane.WorldXY, 0.01
        )
        self.assertEqual(resolved, [{"same-wall": [src_a, src_b]}])


if __name__ == "__main__":
    unittest.main()
