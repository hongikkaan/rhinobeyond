# -*- coding: utf-8 -*-
"""Rhino 8: _-RunPythonScript. Contract and limitations: SPEC.md."""
import json
from contextlib import contextmanager
import math
import os
import re
import uuid
import clr
import Rhino as R
import System
from System.Drawing import Color

G = R.Geometry
D = R.DocObjects
CLIP_LAYER = 'setting::clipping::Section'
DRAWING_ROOT = 'D::PlanSection'
LEGACY_DRAWING_ROOT = 'Drawing'
SECTION_LAYER = DRAWING_ROOT+'::Section'
HATCH_LAYER = DRAWING_ROOT+'::Hatch'
ELEVATION_LAYER = DRAWING_ROOT+'::Elevation'
OWNER = 'PlanSection/3'
SOURCE_PATHS_KEY = 'ps:sources'
ATTACHMENT_SCOPE_KEY = 'ps:include_attachments'
try:
    STRING_TYPES = (basestring,)
except NameError:
    STRING_TYPES = (str,)


def objects(doc):
    s = D.ObjectEnumeratorSettings()
    s.NormalObjects = s.HiddenObjects = s.LockedObjects = True
    s.ReferenceObjects = True
    s.DeletedObjects = s.IdefObjects = False
    return list(doc.Objects.GetObjectList(s))


def clipping_planes(doc):
    return sorted([o for o in objects(doc) if isinstance(o, D.ClippingPlaneObject)],
                  key=lambda o: ((o.Name or '').lower(), str(o.Id)), reverse=True)


def finite(value):
    return not (math.isnan(value) or math.isinf(value))


def draft_plane(text):
    if not text:
        return G.Plane.WorldXY
    data = json.loads(text)
    values = [data[k] for k in ('origin', 'xaxis', 'yaxis')]
    if any(len(v) != 3 or not all(finite(float(n)) for n in v) for v in values):
        raise ValueError('draft_plane requires three finite XYZ vectors')
    p = G.Plane(G.Point3d(*values[0]), G.Vector3d(*values[1]), G.Vector3d(*values[2]))
    if not p.IsValid:
        raise ValueError('Invalid draft_plane axes')
    return p


def plane_data(p):
    return dict(origin=[p.OriginX, p.OriginY, p.OriginZ],
                xaxis=[p.XAxis.X, p.XAxis.Y, p.XAxis.Z],
                yaxis=[p.YAxis.X, p.YAxis.Y, p.YAxis.Z])


def plane_json(p):
    return json.dumps(plane_data(p))


def plane_components(plane, origin_only=False):
    result = (plane.OriginX, plane.OriginY, plane.OriginZ)
    if not origin_only:
        result += (plane.XAxis.X, plane.XAxis.Y, plane.XAxis.Z,
                   plane.YAxis.X, plane.YAxis.Y, plane.YAxis.Z)
    return result


def same_placement(a, b, origin_only=False):
    values_a, values_b = plane_components(a, origin_only), plane_components(b, origin_only)
    return all(finite(x) and finite(y) and
               abs(x-y) <= 1.e-9*max(1., abs(x), abs(y))
               for x, y in zip(values_a, values_b))


def read_saved_plane(attributes, key):
    return decode_saved_plane(attributes, key, attributes.GetUserString(key), G.Plane.WorldXY)


def decode_saved_plane(attributes, key, legacy, default):
    """Typed metadata wins only if the historical JSON mirror agrees with it."""
    if key not in ('draft_plane', 'ps:placement'):
        raise ValueError('Unknown PlanSection placement key')
    # Duplicating avoids attaching an empty UserDictionary to a live RhinoObject.
    values = attributes.Duplicate()
    dictionary = getattr(values, 'UserDictionary', None)
    if dictionary is None or not dictionary.ContainsKey(key):
        return default if legacy is None else draft_plane(legacy)
    typed = dictionary[key]
    point = key == 'ps:placement'
    if point:
        if not isinstance(typed, G.Point3d) or not typed.IsValid:
            raise ValueError('Invalid typed ps:placement; expected Point3d')
        result = placement_plane(G.Plane.WorldXY, typed)
    else:
        if not isinstance(typed, G.Plane) or not typed.IsValid:
            raise ValueError('Invalid typed draft_plane; expected Plane')
        result = G.Plane(typed)
    if legacy is not None and not same_placement(result, draft_plane(legacy), point):
        raise ValueError('Typed '+key+' conflicts with the JSON user text; resolve before updating')
    return result


def write_saved_plane(attributes, key, plane):
    """Write RhinoCommon data and a synchronized legacy JSON mirror on detached attrs."""
    if key not in ('draft_plane', 'ps:placement'):
        raise ValueError('Unknown PlanSection placement key')
    if not plane.IsValid or not all(finite(v) for v in plane_components(plane)):
        raise ValueError('Invalid placement plane')
    typed = (G.Point3d(plane.OriginX, plane.OriginY, plane.OriginZ)
             if key == 'ps:placement' else G.Plane(plane))
    if attributes.UserDictionary.Set(key, typed) is False:
        raise ValueError('Cannot write typed '+key)
    if attributes.SetUserString(key, plane_json(plane)) is False:
        raise ValueError('Cannot write JSON mirror for '+key)


def relative_style(distance, nearest, farthest, near_width, far_width, near_dark, far_dark):
    t = 0.0 if farthest <= nearest else max(0.0, min(1.0, (distance-nearest)/(farthest-nearest)))
    width = near_width + (far_width-near_width)*t
    gray = int(round(255.0*(1.0-(near_dark+(far_dark-near_dark)*t)/100.0)))
    return round(width, 8), gray


def validate_options(near_width, far_width, near_dark, far_dark):
    if not all(finite(x) for x in (near_width, far_width, near_dark, far_dark)):
        raise ValueError('Style values must be finite')
    if not 0 < far_width <= near_width or not 0 <= far_dark <= near_dark <= 100:
        raise ValueError('Require 0 < FarWidth <= NearWidth; 0 <= FarDark <= NearDark <= 100')


def read_clip(doc, cp, target=None):
    geo = cp.ClippingPlaneGeometry
    if not geo.Plane.IsValid:
        raise ValueError('Invalid clipping plane')
    depth = geo.PlaneDepth if geo.PlaneDepthEnabled else None
    if depth is not None and (not finite(depth) or depth < 0):
        raise ValueError('Enabled depth must be nonnegative and finite')
    ids, layers, exclude = geo.GetClipParticipation()
    ids, layers = set(ids), set(layers)
    enabled = geo.ParticipationListsEnabled and not cp.IsReference
    if enabled:
        if any(doc.Objects.FindId(i) is None for i in ids):
            raise ValueError('Clipping participation references a missing object')
        if any(i < 0 or i >= doc.Layers.Count or doc.Layers[i].IsDeleted for i in layers):
            raise ValueError('Clipping participation references a missing layer')
    placement = target if target is not None else read_saved_plane(cp.Attributes, 'draft_plane')
    if not placement.IsValid:
        raise ValueError('Invalid placement plane')
    return dict(plane=geo.Plane, depth=depth, target=placement, ids=ids, layers=layers,
                exclude=exclude, enabled=enabled)


def resolved_attributes(doc, original, parents=()):
    """Resolve only drawing properties; never copy reference/lock/group state."""
    chain = [original]+list(reversed(parents))
    def owner(field):
        return next((a for a in chain if not str(getattr(a, field)).endswith('FromParent')), chain[-1])
    a = D.ObjectAttributes()
    a.LayerIndex = original.LayerIndex
    color = owner('ColorSource')
    a.ObjectColor = color.DrawColor(doc)
    a.ColorSource = D.ObjectColorSource.ColorFromObject
    plot = owner('PlotColorSource')
    # FromDisplay must resolve the display source in the same ancestor context.
    if plot.PlotColorSource == D.ObjectPlotColorSource.PlotColorFromDisplay:
        index = next(i for i, item in enumerate(chain) if item is plot)
        display = next((item for item in chain[index:] if item.ColorSource != D.ObjectColorSource.ColorFromParent), chain[-1])
        a.PlotColor = display.DrawColor(doc)
    else:
        a.PlotColor = plot.ComputedPlotColor(doc)
    a.PlotColorSource = D.ObjectPlotColorSource.PlotColorFromObject
    a.PlotWeight = owner('PlotWeightSource').ComputedPlotWeight(doc)
    a.PlotWeightSource = D.ObjectPlotWeightSource.PlotWeightFromObject
    line = owner('LinetypeSource')
    a.LinetypeIndex = (line.LinetypeIndex if line.LinetypeSource == D.ObjectLinetypeSource.LinetypeFromObject
                      else doc.Layers[line.LayerIndex].LinetypeIndex)
    a.LinetypeSource = D.ObjectLinetypeSource.LinetypeFromObject
    a.LinetypePatternScale = line.LinetypePatternScale
    custom = line.GetCustomLinetype() if line.LinetypeSource == D.ObjectLinetypeSource.LinetypeFromObject else None
    if custom is not None: a.SetCustomLinetype(custom)
    section = owner('SectionAttributesSource')
    source = section.SectionAttributesSource
    if source == D.ObjectSectionAttributesSource.FromSectioner:
        raise ValueError('SectionStyle FromSectioner is not supported on source layer '+doc.Layers[original.LayerIndex].FullPath)
    style = section.GetCustomSectionStyle() if source == D.ObjectSectionAttributesSource.FromObject else None
    if style is None:
        style = doc.Layers[section.LayerIndex].GetCustomSectionStyle()
    if style is not None:
        style = D.SectionStyle(style)
        if has_hatch_pattern(style):
            pattern = hatch_pattern(doc, style.HatchIndex)
            if pattern.Index != style.HatchIndex:
                a.SetUserString('ps:hatch_fallback', str(style.HatchIndex))
                style.HatchIndex = pattern.Index
        a.SetCustomSectionStyle(style)
    a.SectionAttributesSource = D.ObjectSectionAttributesSource.FromObject
    return a


def has_hatch_pattern(style):
    """Rhino 8 uses both UnsetIntIndex and -1 for SectionStyle Pattern=None."""
    return style is not None and style.HatchIndex != R.RhinoMath.UnsetIntIndex and style.HatchIndex >= 0


def hatch_pattern(doc, index):
    pattern = doc.HatchPatterns.FindIndex(index)
    if pattern is None or pattern.IsDeleted:
        pattern = doc.HatchPatterns.FindName('Solid') or D.HatchPattern.Defaults.Solid
    return pattern


def style_key(a):
    style, line = a.GetCustomSectionStyle(), a.GetCustomLinetype()
    return (a.LayerIndex, a.ObjectColor.ToArgb(), a.PlotColor.ToArgb(), a.PlotWeight,
            a.LinetypeIndex, a.LinetypePatternScale,
            int(line.DataCRC(0)) if line is not None else None,
            int(style.DataCRC(0)) if style is not None else None)


def record_bounds(record):
    """Exact world bounds shared by section culling and elevation styling."""
    bounds = record.get('bounds')
    if bounds is None:
        bounds = record['geometry'].GetBoundingBox(True)
        record['bounds'] = bounds
    return bounds


def meets_plane(bounds, plane, tol):
    distances = [plane.DistanceTo(p) for p in bounds.GetCorners()]
    return min(distances) <= tol and max(distances) >= -tol


def section_tolerance(doc):
    """Keep cut topology and its overlap cleanup at the same physical accuracy."""
    return min(doc.ModelAbsoluteTolerance,
               .01*R.RhinoMath.UnitScale(R.UnitSystem.Millimeters, doc.ModelUnitSystem))


def input_entry(geometry, transform):
    valid = geometry.IsValid
    bounds = geometry.GetBoundingBox(True) if valid else None
    if bounds is not None: bounds.Transform(transform)
    return dict(valid=valid, cull_bounds=bounds, prepared=False, geometry=None)


def transform_values(transform):
    return (transform.M00,transform.M01,transform.M02,transform.M03,
            transform.M10,transform.M11,transform.M12,transform.M13,
            transform.M20,transform.M21,transform.M22,transform.M23,
            transform.M30,transform.M31,transform.M32,transform.M33)


class ModelCache(object):
    """Own lazy world geometry for one command; never cache resolved attributes."""
    def __init__(self, doc):
        self.document = doc.RuntimeSerialNumber
        self.entries = {}
        self.closed = False

    def check(self, doc):
        if self.closed or self.document != doc.RuntimeSerialNumber:
            raise ValueError('Invalid PlanSection model cache')

    def get(self, obj, transform, source, matrix):
        key = (source, int(obj.RuntimeSerialNumber), matrix)
        entry = self.entries.get(key)
        if entry is None:
            entry = self.entries[key] = input_entry(obj.Geometry, transform)
        return entry

    def Dispose(self):
        if self.closed: return
        self.closed = True
        for entry in self.entries.values():
            if entry['geometry'] is not None: entry['geometry'].Dispose()
        self.entries.clear()


def world_geometry(original, transform):
    """Create one owned world copy, releasing intermediate conversion geometry."""
    geo = original.Duplicate()
    try:
        if isinstance(geo, G.SubD):
            subd, geo = geo, None
            try:
                geo = subd.ToBrep()
                if geo is None or not geo.IsValid:
                    if geo is not None: geo.Dispose()
                    geo = None
                    geo = subd.ToBrep(G.SubDToBrepOptions.DefaultPacked)
            finally:
                subd.Dispose()
        elif isinstance(geo, (G.Extrusion, G.Surface)):
            surface, geo = geo, None
            try:
                geo = surface.ToBrep()
            finally:
                surface.Dispose()
        if geo is not None and (not geo.Transform(transform) or not geo.IsValid):
            geo.Dispose()
            geo = None
        return geo
    except:
        if geo is not None: geo.Dispose()
        raise


def model_objects(doc, clip, issues, model_cache=None):
    """Return fresh provenance/styles with owned or command-cache world geometry."""
    if model_cache is not None: model_cache.check(doc)
    records = []

    def walk(obj, transform, matrix, path, inherited, definitions, parents):
        if obj.Attributes.GetUserString('ps:generator'):
            return
        match = inherited or obj.Id in clip['ids'] or obj.Attributes.LayerIndex in clip['layers']
        if clip['enabled'] and clip['exclude'] and match:
            return
        if isinstance(obj, D.InstanceObject):
            idef = obj.InstanceDefinition
            if idef is None or idef.Id in definitions:
                raise ValueError('Missing or cyclic block definition: '+str(obj.Id))
            child_transform = transform*obj.InstanceXform
            child_matrix = transform_values(child_transform) if model_cache is not None else None
            child_path = path+[str(obj.Id)]
            child_definitions, child_parents = definitions+[idef.Id], parents+[obj.Attributes]
            for child in idef.GetObjects():
                walk(child, child_transform, child_matrix, child_path, match,
                     child_definitions, child_parents)
            return
        if clip['enabled'] and not clip['exclude'] and not match:
            return
        geo = obj.Geometry
        if not isinstance(geo, (G.Brep, G.Surface, G.Extrusion, G.SubD, G.Mesh)) or isinstance(geo, G.ClippingPlaneSurface):
            issues['unsupported'] = issues.get('unsupported', 0)+1
            return
        source = '/'.join(path+[str(obj.Id)])
        entry = (model_cache.get(obj, transform, source, matrix) if model_cache is not None
                 else input_entry(geo, transform))
        if not entry['valid']:
            issues['invalid'] = issues.get('invalid', 0)+1
            return
        # Keep the original conservative culling rule; copy only needed geometry.
        distances = [clip['plane'].DistanceTo(p) for p in entry['cull_bounds'].GetCorners()]
        tol = doc.ModelAbsoluteTolerance
        limit = clip['depth'] if clip.get('elevation', True) else 0.0
        if max(distances) < -tol or (limit is not None and min(distances) > limit+tol):
            issues['outside_depth'] = issues.get('outside_depth', 0)+1
            return
        if not entry['prepared']:
            entry['geometry'] = world_geometry(geo, transform)
            entry['prepared'] = True
        geo = entry['geometry']
        if geo is None:
            raise ValueError('Cannot prepare section geometry: '+source)
        record = dict(geometry=geo, source=source)
        records.append(record)  # Own the copy even if attribute resolution fails.
        if model_cache is not None:
            if 'bounds' not in entry: entry['bounds'] = geo.GetBoundingBox(True)
            record['bounds'] = entry['bounds']
        record['attributes'] = obj.Attributes.Duplicate()
        record['layer'] = doc.Layers[record['attributes'].LayerIndex].FullPath
        record['resolved'] = resolved_attributes(doc, obj.Attributes, parents)

    try:
        identity = G.Transform.Identity
        matrix = transform_values(identity) if model_cache is not None else None
        attached_model = clip.get('attached_model')
        for obj in objects(doc):
            if obj.IsReference and (attached_model is None or not attached_model(obj.ReferenceModelSerialNumber)):
                continue
            # Unlisted instances can contain explicitly included nested members.
            walk(obj, identity, matrix, [], False, [], [])
        return records
    except:
        if model_cache is None:
            for record in records: record['geometry'].Dispose()
        raise


def drawing_metadata(doc, resolved):
    return (doc.Layers[resolved.LayerIndex].FullPath, json.dumps(style_key(resolved)))


def drawing_attributes(doc, resolved, role, metadata=None):
    a = resolved.Duplicate()
    metadata = metadata or drawing_metadata(doc, resolved)
    a.SetUserString('ps:source_layer', metadata[0])
    a.SetUserString('ps:style', metadata[1])
    style = a.GetCustomSectionStyle()
    if role == 'section' and style is not None:
        if style.BoundaryColor.A: a.ObjectColor = style.BoundaryColor
        if style.BoundaryPrintColor.A: a.PlotColor = style.BoundaryPrintColor
        line = style.GetBoundaryLinetype()
        if line is not None: a.SetCustomLinetype(line)
    return a


def output(geo, attrs, role, contributors=(), whole_sources=None):
    # A source known somewhere on a curve may be unknown on a trimmed part.
    return dict(geometry=geo, attributes=attrs, role=role, contributors=set(contributors),
                whole_sources=set(contributors if whole_sources is None else whole_sources))


def overlap_events(first, second, tol):
    events = G.Intersect.Intersection.CurveCurve(first, second, tol, tol)
    return (event for event in events or () if event.IsOverlap and event.OverlapA.T0 != event.OverlapA.T1)


def covers_domain(interval, domain):
    return min(interval.T0, interval.T1) <= domain.T0 and max(interval.T0, interval.T1) >= domain.T1


def dispose_drawing_items(items, retained=()):
    """Release generated geometry replaced at a stage boundary; keep shared aliases."""
    keep = set(id(item['geometry']) for item in retained)
    errors = []
    for item in items:
        geometry = item['geometry']
        identity = id(geometry)
        if identity not in keep:
            keep.add(identity)
            try: geometry.Dispose()
            except Exception as error: errors.append(str(error))
    if errors: raise ValueError('Geometry cleanup failed: '+' / '.join(errors))


def intersect(geo, plane, tol, source):
    """Intersect a prepared Brep or mesh after section candidate culling."""
    if isinstance(geo, G.Mesh):
        curves = [p.ToNurbsCurve() for p in G.Intersect.Intersection.MeshPlane(geo, None, plane, tol) or []]
    else:
        ok, curves, points = G.Intersect.Intersection.BrepPlane(geo, plane, tol)
        if not ok:
            for curve in curves or (): curve.Dispose()
            raise ValueError('Section intersection failed: '+source)
        curves = list(curves or [])
    if not curves:
        return []
    joined = list(G.Curve.JoinCurves(curves, tol) or [])
    if not joined and any(not curve.IsShort(tol) for curve in curves):
        raise ValueError('Cannot join section intersection curves: '+source)
    return joined


def planar_union(regions, plane, tol):
    if not regions:
        return []
    if len(regions) == 1:
        return regions
    # Disconnected regions already have final topology. Union only connected
    # bbox groups instead of rebuilding all regions in one global operation.
    tree = G.RTree()
    boxes = [b.GetBoundingBox(True) for b in regions]
    for i, box in enumerate(boxes): tree.Insert(box, i)
    pending = set(range(len(regions)))
    results = []
    try:
        for seed in range(len(regions)):
            if seed not in pending: continue
            group = [seed]
            pending.remove(seed)
            for i in group:
                box = G.BoundingBox(boxes[i].Min, boxes[i].Max)
                box.Inflate(tol)
                hits = []
                tree.Search(box, lambda sender, args: hits.append(args.Id))
                for j in sorted(hits):
                    if j in pending:
                        pending.remove(j)
                        group.append(j)
            if len(group) == 1:
                results.append(regions[group[0]])
                continue
            members = [regions[i] for i in group]
            # Coplanar inputs can require either orientation in Rhino 8.
            cut = G.Plane(plane)
            result = G.Brep.CreatePlanarUnion(members, cut, tol)
            if result is None or not len(result):
                cut.Flip()
                result = G.Brep.CreatePlanarUnion(members, cut, tol)
            if result is None or not len(result) or any(not b.IsValid for b in result):
                reason = next((str(b.IsValidWithLog()[1]).splitlines()[0]
                               for b in result or [] if not b.IsValid), 'No regions returned')
                raise ValueError('Planar union failed ({0} regions): {1}; no drawing was replaced'.format(
                    len(group), reason))
            results.extend(result)
        return results
    finally:
        tree.Dispose()


def _planar_intersection(result, source, plane, tol):
    intersection = G.Brep.CreatePlanarIntersection(result, source, plane, tol)
    if intersection is None or not len(intersection):
        flipped = G.Plane(plane)
        flipped.Flip()
        flipped_result = G.Brep.CreatePlanarIntersection(result, source, flipped, tol)
        if flipped_result is not None and (intersection is None or len(flipped_result)):
            intersection = flipped_result
    return intersection


def _region_interior_point(region):
    area = G.AreaMassProperties.Compute(region)
    if area is not None:
        try:
            centroid = area.Centroid
            if centroid.IsValid:
                return centroid
        finally:
            area.Dispose()
    if region.Faces.Count > 0:
        face = region.Faces[0]
        u = face.Domain(0).Mid
        v = face.Domain(1).Mid
        pt = face.PointAt(u, v)
        if pt.IsValid:
            return pt
    return None


def _source_contains_point(source, point, tol):
    closest = source.ClosestPoint(point)
    return closest.IsValid and closest.DistanceTo(point) <= tol


def section_region_contributors(results, source_regions, plane, tol):
    """Associate each union result with regions proven to occupy its planar area."""
    if not results: return []
    tree = G.RTree()
    for index, (region, source_id) in enumerate(source_regions):
        tree.Insert(region.GetBoundingBox(True), index)
    output = []
    try:
        for result in results:
            box = result.GetBoundingBox(True)
            box.Inflate(tol)
            hits = []
            tree.Search(box, lambda sender, args: hits.append(args.Id))
            hit_indices = sorted(set(hits))
            hit_source_ids = set(source_regions[i][1] for i in hit_indices)
            if len(hit_source_ids) == 1:
                only_id = next(iter(hit_source_ids))
                output.append({only_id: [source_regions[i][0] for i in hit_indices]})
                continue
            contributors = {}
            for index in hit_indices:
                source, source_id = source_regions[index]
                if result is source:
                    contributes = True  # planar_union returned an untouched input region.
                else:
                    intersection = _planar_intersection(result, source, plane, tol)
                    if intersection is None:
                        raise ValueError('Cannot resolve section provenance for '+source_id+
                                         ': planar intersection failed; previous drawing retained')
                    contributes = False
                    try:
                        for region in intersection:
                            area = G.AreaMassProperties.Compute(region)
                            if area is None:
                                raise ValueError('Cannot measure section provenance for '+source_id+
                                                 '; previous drawing retained')
                            try:
                                if area.Area > area.AreaError:
                                    contributes = True
                            finally:
                                area.Dispose()
                    finally:
                        for region in intersection: region.Dispose()
                if contributes:
                    contributors.setdefault(source_id, []).append(source)
            if not contributors and hit_indices:
                # Thin slivers near tolerance can return empty planar intersections; retry finer, then point check.
                for index in hit_indices:
                    source, source_id = source_regions[index]
                    intersection = _planar_intersection(result, source, plane, tol * 0.1)
                    if intersection is None:
                        continue
                    try:
                        for region in intersection:
                            area = G.AreaMassProperties.Compute(region)
                            if area is not None:
                                try:
                                    if area.Area > area.AreaError:
                                        contributors.setdefault(source_id, []).append(source)
                                        break
                                finally:
                                    area.Dispose()
                    finally:
                        for region in intersection: region.Dispose()
            if not contributors and hit_indices:
                sample = _region_interior_point(result)
                if sample is not None:
                    for index in hit_indices:
                        source, source_id = source_regions[index]
                        if _source_contains_point(source, sample, tol):
                            contributors.setdefault(source_id, []).append(source)
            if not contributors:
                raise ValueError('Cannot identify contributors to section union; previous drawing retained')
            output.append(contributors)
        return output
    finally:
        tree.Dispose()


def section_line_sources(curve, by_source, tol):
    if len(by_source) == 1:
        # Only one source region lineage contributed to this boundary.
        sources = set(by_source)
        return sources, sources
    # Area can fill a hatch without contributing any visible outline or hole.
    contributors = set()
    whole = set()
    for source, regions in by_source.items():
        for edge in (edge for region in regions for edge in region.Edges
                     if edge.Valence == G.EdgeAdjacency.Naked):
            for event in overlap_events(curve, edge, tol):
                contributors.add(source)
                if covers_domain(event.OverlapA, curve.Domain):
                    whole.add(source)
            if source in whole:
                break
    return contributors, whole


def clean_closed_curve(curve, plane, tol, angle_tol):
    # Ordinary simple loops need no Boolean reconstruction. Positive area is only
    # a fast-path guard; zero/uncertain area still uses the topology checks below.
    if curve.IsValid and curve.IsClosed and curve.IsInPlane(plane, tol):
        if not G.Intersect.Intersection.CurveSelf(curve, tol):
            area = G.AreaMassProperties.Compute(curve, tol)
            try:
                if area is not None and area.Area > area.AreaError:
                    return [curve], []
            finally:
                if area is not None: area.Dispose()
    # Resolve each loop independently; combining outer and inner loops fills holes.
    # Rhino can leave a sub-tolerance retrace unchanged at the first tolerance.
    fixed = None
    for accuracy in (tol, tol*.1):
        regions = G.Curve.CreateBooleanRegions([curve], plane, True, accuracy)
        if regions is None:
            fixed = None
            continue
        try:
            fixed = [c for i in range(regions.RegionCount) for c in regions.RegionCurves(i)]
        finally:
            regions.Dispose()
        if fixed and all(c.IsValid and c.IsClosed and not G.Intersect.Intersection.CurveSelf(c, tol)
                         for c in fixed):
            return fixed, []
    if fixed == []:
        ok, polyline = curve.TryGetPolyline()
        if ok:
            start = polyline[0]
            end = max(polyline, key=lambda p: start.DistanceTo(p))
            axis = G.Line(start,end)
            if axis.IsValid and all(axis.DistanceTo(p,False) <= R.RhinoMath.ZeroTolerance for p in polyline):
                return [], [curve]  # A closed linear retrace has no enclosed area.
        # Opposite-winding lobes can cancel algebraic area while enclosing regions.
        raise ValueError('Curve Boolean returned no region for a section boundary')
    if fixed:
        # Boolean can retain an exact out-and-back spur. Reuse the stroke split
        # so its area boundary and area-free linework are both preserved.
        pieces = [p for c in fixed for p in split_crossings(c, tol, angle_tol)[0]]
        closed = [p for p in pieces if p.IsClosed]
        if closed and all(not G.Intersect.Intersection.CurveSelf(p, tol) for p in pieces):
            return closed, [p for p in pieces if not p.IsClosed]
    raise ValueError('Cannot resolve self-crossing section boundary')


def region_boundaries(region, tol, angle_tol, cleanup_tol=None):
    # Use the union's 3D boundary edges. To3dCurve reconstructs trims and can
    # introduce tiny self-overlaps even when the Brep itself is valid.
    edges = region.DuplicateNakedEdgeCurves(True, True)
    curves = list(G.Curve.JoinCurves(edges, tol) or [])
    # A collapsed polyline with fewer than four points cannot bound an area.
    curves = [c for c in curves if not (isinstance(c, G.PolylineCurve)
              and not c.IsValid and c.PointCount < 4)]
    # Discard open join remnants shorter than the document tolerance; keep holes.
    curves = [c for c in curves if c.IsClosed or c.GetLength() > (cleanup_tol or tol)]
    cleaned = []
    for curve in curves:
        simplified = curve.Simplify(G.CurveSimplifyOptions.All, tol, angle_tol)
        if simplified and simplified.IsValid and simplified.IsClosed:
            curve = simplified
        # Clean each self-crossing loop separately so inner holes stay holes.
        if G.Intersect.Intersection.CurveSelf(curve, tol):
            ok, plane = region.Faces[0].TryGetPlane(tol)
            fixed = clean_closed_curve(curve, plane, tol, angle_tol)[0] if ok else []
            if not fixed:
                raise ValueError('Cannot resolve self-crossing section boundary')
            cleaned.extend(fixed)
        else:
            cleaned.append(curve)
    curves = cleaned
    if curves and all(c.IsValid and c.IsClosed for c in curves):
        return curves

    # A valid planar face may have complete trim loops even when its 3D edges
    # fail to join. A single face has no internal seams to mistake for outlines.
    if region.IsValid and region.Faces.Count == 1:
        ok, plane = region.Faces[0].TryGetPlane(tol)
        if ok:
            loops = [loop.To3dCurve() for loop in region.Loops
                     if loop.LoopType in (G.BrepLoopType.Outer, G.BrepLoopType.Inner)]
            if loops and all(c is not None and c.IsValid and c.IsClosed and c.IsInPlane(plane, tol)
                             and not G.Intersect.Intersection.CurveSelf(c, tol) for c in loops):
                return loops
            for curve in loops:
                if curve is not None: curve.Dispose()
    raise ValueError('Cannot extract closed boundaries from section union')


def create_hatches(boundary, index, angle, scale, tol, region=None):
    # Native arc input can produce an invalid hatch plane; NURBS is exact.
    curves = [c.ToNurbsCurve() if isinstance(c, G.ArcCurve) else c for c in boundary]
    hatches = list(G.Hatch.Create(curves, index, angle, scale, tol) or [])
    if not hatches or any(not h.IsValid for h in hatches):
        hatches = list(G.Hatch.Create([c.ToNurbsCurve() for c in boundary], index, angle, scale, tol) or [])
    if region is not None and (not hatches or any(not h.IsValid for h in hatches)):
        # The union already owns valid face loops; rebuilding them from joined
        # edges can introduce self-crossings that Hatch.Create rejects.
        hatches = [G.Hatch.CreateFromBrep(region, face.FaceIndex, index, angle, scale,
                                       G.Point3d.Origin) for face in region.Faces]
        for hatch in hatches:
            if hatch is not None: hatch.PatternIndex = index  # Preserve system Solid (-1).
        if any(h is None for h in hatches): return []
    return hatches


def sections(doc, records, plane, hatch_on, progress=None):
    tol = section_tolerance(doc)
    groups = {}
    for record in records:
        original = record['geometry']
        if not meets_plane(record_bounds(record), plane, tol):
            continue
        # Select candidates before style grouping or mesh topology work.
        # Disjoint mesh pieces retain their own solid/fill classification.
        split = isinstance(original, G.Mesh) and original.DisjointMeshCount > 1
        pieces = original.SplitDisjointPieces() if split else [original]
        group = None
        try:
            for geo in pieces:
                if split and not meets_plane(geo.GetBoundingBox(True), plane, tol):
                    continue
                curves = intersect(geo, plane, tol, record['source'])
                if not curves:
                    continue
                if group is None:
                    resolved = record.get('resolved') or resolved_attributes(doc, record['attributes'])
                    key = style_key(resolved)
                    group = groups.setdefault(key, dict(regions=[], region_sources=[], fill=[], open=[],
                                                         attrs=resolved, style=resolved.GetCustomSectionStyle()))
                if isinstance(geo, G.Brep) and geo.Faces.Count == 1 and not geo.IsSolid:
                    group['open'].extend((curve, record['source']) for curve in curves)
                    continue
                closed = []
                for curve in curves:
                    if curve.IsClosed:
                        boundary, linework = clean_closed_curve(curve, plane, tol, doc.ModelAngleToleranceRadians)
                        closed.extend(boundary)
                        group['open'].extend((piece, record['source']) for piece in linework)
                    else:
                        group['open'].append((curve, record['source']))
                regions = list(G.Brep.CreatePlanarBreps(closed, tol) or []) if closed else []
                if closed and not regions:
                    raise ValueError('Cannot create section regions: '+record['source'])
                group['regions'].extend(regions)
                group['region_sources'].extend((region, record['source']) for region in regions)
                if hatch_on and regions:
                    style = group['style']
                    if (style is not None and (has_hatch_pattern(style)
                            or str(style.BackgroundFillMode) == 'SolidColor')
                            and (style.SectionFillRule == D.ObjectSectionFillRule.ClosedCurves or geo.IsSolid)):
                        group['fill'].extend(regions)
        finally:
            if split:
                for geo in pieces: geo.Dispose()
    results = []
    def checkpoint(stage):
        try:
            progress(stage)
        except DrawingCancelled:
            # generate() cannot take ownership until sections() returns.
            dispose_drawing_items(results)
            raise
    # Python 3 cannot order absent custom styles (None) against numeric CRCs.
    # Tag values only for sorting; keep grouping and stored style keys unchanged.
    for key, group in sorted(groups.items(),
                             key=lambda item: tuple((v is not None, v) for v in item[0])):
        layer = key[0]
        if progress: checkpoint('union '+doc.Layers[layer].FullPath+' ('+str(len(group['regions']))+' regions)')
        regions = planar_union(group['regions'], plane, tol)
        region_sources = section_region_contributors(regions, group['region_sources'], plane, tol)
        boundaries = [region_boundaries(region, tol, doc.ModelAngleToleranceRadians,
                                       doc.ModelAbsoluteTolerance) for region in regions]
        metadata = drawing_metadata(doc, group['attrs'])
        attributes = drawing_attributes(doc, group['attrs'], 'section', metadata)
        for curve, source in group['open']:
            pieces = split_crossings(curve, tol, doc.ModelAngleToleranceRadians)[0]
            results.extend(output(piece, attributes.Duplicate(), 'section', {source}) for piece in pieces)
        for boundary, by_source in zip(boundaries, region_sources):
            for curve in boundary:
                contributors, whole = section_line_sources(curve, by_source, tol)
                results.append(output(curve, attributes.Duplicate(), 'section', contributors, whole))
        if not hatch_on or not group['fill']:
            continue
        style = group['style']
        # Reuse the common union unless this style excludes open source objects.
        fill = regions
        fill_sources = region_sources
        if len(group['fill']) != len(group['regions']):
            fill = planar_union(group['fill'], plane, tol)
            eligible = set(id(region) for region in group['fill'])
            fill_inputs = [(region, source) for region, source in group['region_sources']
                           if id(region) in eligible]
            fill_sources = section_region_contributors(fill, fill_inputs, plane, tol)
            boundaries = [region_boundaries(region, tol, doc.ModelAngleToleranceRadians,
                                           doc.ModelAbsoluteTolerance) for region in fill]
        if progress: checkpoint('hatch '+doc.Layers[layer].FullPath)
        patterns = []
        if str(style.BackgroundFillMode) == 'SolidColor':
            patterns.append((hatch_pattern(doc, -1).Index, 0., 1.,
                             style.BackgroundFillColor))
        if has_hatch_pattern(style):
            pattern = hatch_pattern(doc, style.HatchIndex)
            patterns.append((pattern.Index, style.HatchRotationRadians, style.HatchScale,
                             style.HatchPatternColor))
        for region, boundary, contributors in zip(fill, boundaries, fill_sources):
            for index, angle, scale, color in patterns:
                hatches = create_hatches(boundary, index, angle, scale, tol, region)
                if not hatches or any(not h.IsValid for h in hatches):
                    reason = next((str(h.IsValidWithLog()[1]).splitlines()[0]
                                   for h in hatches if not h.IsValid), 'No hatch returned')
                    raise ValueError('Hatch creation failed on '+doc.Layers[layer].FullPath+': '+reason)
                for hatch in hatches:
                    direction = plane.XAxis*math.cos(angle)+plane.YAxis*math.sin(angle)
                    hatch.PatternRotation = math.atan2(direction*hatch.Plane.YAxis,
                                                        direction*hatch.Plane.XAxis)
                    hatch.BasePoint = plane.Origin
                    a = drawing_attributes(doc, group['attrs'], 'hatch', metadata)
                    if color.A:
                        a.ObjectColor, a.ColorSource = color, D.ObjectColorSource.ColorFromObject
                        a.PlotColor, a.PlotColorSource = color, D.ObjectPlotColorSource.PlotColorFromObject
                        a.SetUserString('ps:hatch_color', 'explicit')
                    else:
                        a.ObjectColor, a.ColorSource = group['attrs'].ObjectColor, D.ObjectColorSource.ColorFromObject
                        a.PlotColorSource = D.ObjectPlotColorSource.PlotColorFromLayer
                    results.append(output(hatch, a, 'hatch', contributors))
    return results


def elevations(doc, records, plane, depth, near_width, far_width, near_dark, far_dark, profile=None,
               cancellation_token=None):
    tol = doc.ModelAbsoluteTolerance
    if depth == 0:
        return []
    candidates = []
    for record in records:
        distances = [plane.DistanceTo(p) for p in record_bounds(record).GetCorners()]
        if max(distances) < -tol or (depth is not None and min(distances) > depth+tol):
            continue
        candidates.append(record)
    if not candidates:
        return []
    parameters = G.HiddenLineDrawingParameters()
    parameters.AbsoluteTolerance = tol
    parameters.Flatten = True
    parameters.IncludeHiddenCurves = False
    parameters.IncludeTangentEdges = True
    parameters.IncludeTangentSeams = False
    parameters.OccludingSectionOption = True
    viewport = R.Display.RhinoViewport()
    hld = None
    try:
        viewport.ChangeToParallelProjection(True)
        # Rhino clipping normal points INTO the visible model; HLD clips its positive side.
        viewport.SetCameraDirection(plane.Normal, True)
        viewport.CameraUp = plane.YAxis
        viewport.SetCameraLocation(plane.Origin-plane.Normal, False)
        viewport.SetCameraTarget(plane.Origin, False)
        parameters.SetViewport(viewport)
        front = G.Plane(plane); front.Flip()
        parameters.AddClippingPlane(front)
        if depth is not None:
            back = G.Plane(plane)
            back.Origin = plane.Origin+plane.Normal*depth
            parameters.AddClippingPlane(back)
        for i, record in enumerate(candidates):
            if not parameters.AddGeometry(record['geometry'], i):
                raise ValueError('HLD rejected geometry: '+record['source'])
        watch = System.Diagnostics.Stopwatch.StartNew() if profile is not None else None
        if cancellation_token is None:
            hld = G.HiddenLineDrawing.Compute(parameters, True)
        else:
            if cancellation_token.IsCancellationRequested: raise DrawingCancelled()
            try:
                hld = G.HiddenLineDrawing.Compute(parameters, True, None, cancellation_token)
            except System.OperationCanceledException:
                if cancellation_token.IsCancellationRequested: raise DrawingCancelled()
                raise
            if cancellation_token.IsCancellationRequested: raise DrawingCancelled()
        if watch is not None:
            profile['hld_compute_seconds'] = watch.Elapsed.TotalSeconds
        if hld is None:
            raise ValueError('HiddenLineDrawing failed')
        if watch is not None: watch.Restart()
        hld.RejoinCompatibleVisible()
        if watch is not None:
            profile['hld_rejoin_seconds'] = watch.Elapsed.TotalSeconds
            watch.Restart()
        ok, inverse = hld.WorldToHiddenLine.TryGetInverse()
        if not ok:
            raise ValueError('Invalid HLD coordinate transform')
        restore = G.Transform.PlanarProjection(plane)*inverse
        visible, distances = [], {}
        for segment in hld.Segments:
            parent = segment.ParentCurve
            if segment.SegmentVisibility != G.HiddenLineDrawingSegment.Visibility.Visible:
                continue
            if parent.SourceObject is None or str(parent.SilhouetteType) == 'SectionCut':
                continue
            index = int(parent.SourceObject.Tag)
            curve = segment.CurveGeometry.DuplicateCurve()
            if not curve.Transform(restore):
                curve.Dispose()
                raise ValueError('Cannot restore elevation coordinates: '+candidates[index]['source'])
            if curve.IsShort(R.RhinoMath.ZeroTolerance):
                curve.Dispose()
                continue
            if index not in distances:
                # Styling uses one bbox depth per visible source, not per segment.
                distances[index] = max(0.0, plane.DistanceTo(record_bounds(candidates[index]).Center))
            visible.append((distances[index], index, curve))
        if not visible:
            return []
        near, far = min(x[0] for x in visible), max(x[0] for x in visible)
        result, attributes = [], {}
        for distance, index, curve in sorted(visible, key=lambda x: x[0]):
            if index not in attributes:
                source = candidates[index]
                width, gray = relative_style(distance, near, far, near_width, far_width, near_dark, far_dark)
                resolved = source.get('resolved') or resolved_attributes(doc, source['attributes'])
                a = drawing_attributes(doc, resolved, 'elevation')
                a.PlotWeight, a.PlotWeightSource = width, D.ObjectPlotWeightSource.PlotWeightFromObject
                a.PlotColor = Color.FromArgb(gray, gray, gray)
                a.PlotColorSource = D.ObjectPlotColorSource.PlotColorFromObject
                a.SetUserString('ps:depth', str(distance))
                attributes[index] = a
            source = candidates[index]
            result.append(output(curve, attributes[index].Duplicate(), 'elevation', {source['source']}))
        if watch is not None:
            profile['hld_output_seconds'] = watch.Elapsed.TotalSeconds
        return result
    finally:
        if hld is not None: hld.Dispose()
        viewport.Dispose()


def trim_overlap_piece(curve, start, end, created, tol=None):
    piece = curve.Trim(start, end)
    if piece is None:
        limit = tol if tol is not None else R.RhinoMath.ZeroTolerance
        try:
            sub = G.Interval(start, end)
            if end - start <= R.RhinoMath.ZeroTolerance or curve.GetLength(sub) <= limit:
                return None
        except Exception:
            pass
        raise ValueError('Cannot trim overlapping drawing curves')
    created.append(dict(geometry=piece))
    return piece


def deduplicate(items, tol, section_tol=None):
    """Keep sections first; elevation overlap uses the document's cleanup tolerance."""
    trees, kept, result = {}, {}, []
    created = []
    complete = False
    try:
        for item in items:
            curve = item['geometry']
            if not isinstance(curve, G.Curve):
                result.append(item)
                continue
            layer = (item['attributes'].LayerIndex, item['attributes'].GetUserString('ps:style'))
            if layer not in trees:
                trees[layer], kept[layer] = G.RTree(), []
            item_tol = section_tol if item['role']=='section' and section_tol is not None else tol
            box = curve.GetBoundingBox(True); box.Inflate(item_tol)
            hits = []
            trees[layer].Search(box, lambda sender, args: hits.append(args.Id))
            intervals = []
            for index in hits:
                existing = kept[layer][index]
                for event in overlap_events(curve, existing['geometry'], item_tol):
                    span = event.OverlapA
                    intervals.append((min(span.T0, span.T1), max(span.T0, span.T1)))
                    existing['contributors'].update(item['whole_sources'])
                    if covers_domain(span, curve.Domain):
                        existing['contributors'].update(item['contributors'])
                    if covers_domain(event.OverlapB, existing['geometry'].Domain):
                        existing['whole_sources'].update(item['whole_sources'])
            cursor, end = curve.Domain.T0, curve.Domain.T1
            pieces = []
            for start, stop in sorted(intervals):
                start, stop = max(cursor, start), min(end, stop)
                if stop <= cursor: continue
                if start > cursor:
                    piece = trim_overlap_piece(curve, cursor, start, created, item_tol)
                    if piece is not None: pieces.append(piece)
                cursor = max(cursor, stop)
            if cursor < end:
                piece = curve if cursor == curve.Domain.T0 else trim_overlap_piece(curve, cursor, end, created, item_tol)
                if piece is not None: pieces.append(piece)
            for piece in pieces:
                minimum = R.RhinoMath.ZeroTolerance if item['role']=='elevation' else item_tol
                if piece.IsShort(minimum):
                    continue
                entry = dict(item); entry['geometry'] = piece
                entry['whole_sources'] = set(item['whole_sources'])
                sources = item['contributors'] if piece is curve else item['whole_sources']
                entry['contributors'] = set(sources)
                result.append(entry)
                trees[layer].Insert(piece.GetBoundingBox(True), len(kept[layer]))
                kept[layer].append(entry)
        complete = True
        return result
    finally:
        try:
            # Only a complete result transfers ownership of the retained trims.
            dispose_drawing_items(created, result if complete else ())
        finally:
            for tree in trees.values(): tree.Dispose()


def repair_invalid_polyline(curve):
    if curve.IsValid or not isinstance(curve, G.PolylineCurve): return curve
    # Native Split/projection can produce invalid A-B-A strokes. The return edge
    # duplicates the same visible segment; keep it once without approximating.
    if curve.PointCount == 3 and curve.Point(0) == curve.Point(2):
        return G.LineCurve(curve.Point(0), curve.Point(1))
    # Projection can collapse consecutive vertices. Use numerical tolerance so
    # valid small details survive independently of the document tolerance.
    simplified = curve.Simplify(G.CurveSimplifyOptions.All, R.RhinoMath.ZeroTolerance,
                               R.RhinoMath.ZeroTolerance)
    if simplified is not None:
        if simplified.IsValid: return simplified
        simplified.Dispose()
    return curve


def split_crossings(curve, tol, angle_tol):
    # Split strokes without turning an open section or elevation into a filled area.
    events = G.Intersect.Intersection.CurveSelf(curve, tol)
    parameters = []
    for event in events or []:
        parameters.extend([event.ParameterA, event.ParameterB] if event.IsPoint else
                          [event.OverlapA.T0, event.OverlapA.T1, event.OverlapB.T0, event.OverlapB.T1])
    start, end = curve.Domain.T0, curve.Domain.T1
    at_seam = curve.IsClosed and any(t in (start,end) for t in parameters)
    parameters = sorted(set(t for t in parameters if start<t<end))
    if at_seam:
        # Split requires interior parameters and rejoins across a closed seam.
        # Trim each interval so loops meeting at the seam remain separate.
        cuts = [start]+parameters+[end]
        pieces = [curve.Trim(a,b) for a,b in zip(cuts,cuts[1:])]
        if any(piece is None for piece in pieces):
            raise ValueError('Curve trim failed at closed self-intersection seam')
    else:
        pieces = list(curve.Split(parameters) or []) if parameters else [curve]
    for index, piece in enumerate(pieces):
        if not piece.IsClosed and piece.PointAtStart.DistanceTo(piece.PointAtEnd)<=tol:
            piece.MakeClosed(tol)
        pieces[index] = piece = repair_invalid_polyline(piece)
        if parameters:
            simplified = piece.Simplify(G.CurveSimplifyOptions.All,tol,angle_tol)
            if simplified is not None and simplified.IsValid: pieces[index] = simplified
    if not pieces or any(not c.IsValid for c in pieces):
        reason = '; '.join('{0:g}: {1}'.format(c.GetLength(),c.IsValidWithLog()[1]) for c in pieces if not c.IsValid)
        raise ValueError('Invalid curve after self-intersection split: '+reason)
    return pieces, bool(parameters), any(event.IsOverlap for event in events or [])


def split_curve_sources(piece, members, tol):
    contributors, whole = set(), set()
    for member in members:
        original = member['geometry']
        for event in overlap_events(piece, original, tol):
            contributors.update(member['whole_sources'])
            if covers_domain(event.OverlapB, original.Domain):
                contributors.update(member['contributors'])
            if covers_domain(event.OverlapA, piece.Domain):
                whole.update(member['whole_sources'])
    return contributors, whole


def cleanup_elevations(doc, items, plane=G.Plane.WorldXY):
    """Join equal styles and omit small elevation details without cutting long contours."""
    mm = R.RhinoMath.UnitScale(R.UnitSystem.Millimeters, doc.ModelUnitSystem)
    tol, cutoff = doc.ModelAbsoluteTolerance, 20.*mm
    groups, result = {}, [i for i in items if i['role']!='elevation']
    for item in items:
        if item['role']=='elevation':
            groups.setdefault(style_key(item['attributes']), []).append(item)
    report = dict(mode='Omit',
                  input=sum(len(g) for g in groups.values()), joined=0, repaired_join=0, self_split=0, join_discarded=0,
                  removed_small=0, protected_small=0)
    if not groups: return items, report
    for group in groups.values():
        inputs = [i['geometry'] for i in group]
        if hasattr(clr, 'Reference'):  # IronPython's explicit out parameter.
            reference = clr.Reference[System.Array[System.Int32]]()
            joined = G.Curve.JoinCurves(inputs, tol, False, reference)
            mapping = reference.Value
        else:  # Python.NET returns (result, out); select the four-argument overload.
            joined, mapping = G.Curve.JoinCurves(inputs, tol, False, None)
        curves = list(joined or [])
        if mapping is None or len(mapping)!=len(group):
            raise ValueError('Elevation join failed; previous drawing retained')
        contributors = [[] for c in curves]
        for i, k in enumerate(mapping):
            if 0<=k<len(curves): contributors[k].append(group[i])
            elif group[i]['geometry'].GetBoundingBox(plane).Diagonal.Length<=tol:
                report['join_discarded'] += 1  # Native Join can discard sub-tolerance remnants.
            else:
                raise ValueError('Elevation join lost a curve larger than document tolerance')
        report['joined'] += len(curves)
        for curve, members in zip(curves, contributors):
            if curve.GetBoundingBox(plane).Diagonal.Length <= tol:
                report['removed_small'] += 1
                continue
            if not curve.IsValid:
                # Reuse exact retrace/duplicate-vertex repair before the existing
                # document-tolerance simplification of a native Join result.
                simplified = repair_invalid_polyline(curve)
                if not simplified.IsValid:
                    simplified = curve.Simplify(G.CurveSimplifyOptions.All,tol,doc.ModelAngleToleranceRadians)
                if simplified is None or not simplified.IsValid:
                    raise ValueError('Invalid elevation join: '+str(curve.IsValidWithLog()[1]))
                curve = simplified
                report['repaired_join'] += 1
            if not curve.IsClosed and curve.PointAtStart.DistanceTo(curve.PointAtEnd)<=tol:
                curve.MakeClosed(tol)  # Only close the numerical seam, not missing edges.
            attrs = members[0]['attributes'].Duplicate()
            depths = set(i['attributes'].GetUserString('ps:depth') for i in members)
            if len(depths)>1: attrs.DeleteUserString('ps:depth')
            try:
                pieces, split, overlaps = split_crossings(curve, tol, doc.ModelAngleToleranceRadians)
            except ValueError as error:
                raise ValueError(str(error)+' on '+str(attrs.GetUserString('ps:source_layer')))
            if split:
                report['self_split'] += 1
            contributors = set().union(*(member['contributors'] for member in members))
            whole = set.intersection(*(member['whole_sources'] for member in members))
            entries = []
            for piece in pieces:
                verified, complete = split_curve_sources(piece, members, tol) if split else (contributors, whole)
                entries.append(output(piece, attrs.Duplicate(), 'elevation', verified, complete))
            if overlaps: entries = deduplicate(entries,tol)
            result.extend(entries)
    # Different styles cannot share one curve. Preserve endpoint bridges in Omit;
    # Keep retains valid details regardless of size or contact with other curves.
    boxes = {i: item['geometry'].GetBoundingBox(plane) for i,item in enumerate(result)
             if isinstance(item['geometry'], G.Curve)}
    pending = set(i for i,box in boxes.items() if result[i]['role']=='elevation' and box.Diagonal.Length<=cutoff)
    small = set(pending)
    if not pending: return result, report
    remove = set(i for i in small if boxes[i].Diagonal.Length<=tol)
    # A closed small outline is already complete, not a member needed by Join.
    remove.update(i for i in small if result[i]['geometry'].IsClosed)
    pending.difference_update(remove)
    tree = G.RTree()
    try:
        for i in boxes:
            if i not in remove: tree.Insert(result[i]['geometry'].GetBoundingBox(True), i)
        for seed in sorted(pending):
            if seed not in pending: continue
            group = [seed]; pending.remove(seed)
            bounds, anchors = G.BoundingBox.Empty, G.BoundingBox.Empty
            for i in group:
                bounds.Union(boxes[i])
                curve = result[i]['geometry']
                box = curve.GetBoundingBox(True); box.Inflate(tol)
                hits = []
                tree.Search(box, lambda sender,args: hits.append(args.Id))
                for j in hits:
                    if j==i or (j in small and j not in pending): continue
                    other = result[j]['geometry']
                    contacts = []
                    if not other.IsClosed:
                        for point in (curve.PointAtStart,curve.PointAtEnd):
                            if min(point.DistanceTo(other.PointAtStart),point.DistanceTo(other.PointAtEnd))<=tol:
                                contacts.append(point)
                    if not contacts: continue
                    if j in pending:
                        pending.remove(j); group.append(j)
                    elif j not in small:
                        for point in contacts: anchors.Union(point)
            anchored = anchors.IsValid and anchors.Diagonal.Length>tol
            if not anchored and bounds.Diagonal.Length<=cutoff: remove.update(group)
        report['removed_small'] += len(remove)
        report['protected_small'] = len(small)-len(remove)
        return [item for i,item in enumerate(result) if i not in remove], report
    finally:
        tree.Dispose()


def generate(doc, cp, hatch=True, elevation=True, target=None,
             near_width=.09, far_width=.04, near_dark=80., far_dark=45., progress=None, place=True,
             profile=None, model_cache=None, attached_model=None, cancellation_token=None):
    validate_options(near_width, far_width, near_dark, far_dark)
    clip = read_clip(doc, cp, target)
    clip['elevation'] = elevation
    clip['attached_model'] = attached_model
    include_attachments = attached_model is not None
    scope_marker = 'true' if include_attachments else 'false'
    issues = {}
    if progress: progress('parse')
    records = model_objects(doc, clip, issues, model_cache)
    items = []
    try:
        fallbacks = sorted(set((r['layer'],
                                r['resolved'].GetUserString('ps:hatch_fallback')) for r in records
                               if r['resolved'].GetUserString('ps:hatch_fallback')))
        if fallbacks:
            issues['hatch_fallback'] = ['{0}: pattern {1} -> Solid'.format(*row) for row in fallbacks]
            if progress:
                for warning in issues['hatch_fallback']: progress('WARNING '+warning)
        if progress: progress('section ('+str(len(records))+' objects)')
        items = sections(doc, records, clip['plane'], hatch, progress)
        if elevation:
            if progress: progress('elevation')
            items.extend(elevations(doc, records, clip['plane'], clip['depth'],
                                    near_width, far_width, near_dark, far_dark, profile, cancellation_token))
        if progress: progress('overlaps')
        previous, items = items, deduplicate(items, doc.ModelAbsoluteTolerance, section_tolerance(doc))
        dispose_drawing_items(previous, items)
        if progress: progress('join / small elevation outlines (20 mm)')
        previous = items
        items, cleanup = cleanup_elevations(doc, items, clip['plane'])
        dispose_drawing_items(previous, items)
        if place:
            move_drawing(dict(objects=items), clip['plane'], clip['target'])
        for item in items:
            # Write provenance after the joins, splits and overlap cleanup have finished.
            write_source_paths(item['attributes'], item['contributors'])
            if item['attributes'].SetUserString(ATTACHMENT_SCOPE_KEY, scope_marker) is False:
                raise ValueError('Cannot record drawing attachment scope')
        report = dict(sources=len(records), skipped=issues, cleanup=cleanup,
                      section=sum(i['role']=='section' for i in items),
                      hatch=sum(i['role']=='hatch' for i in items),
                      elevation=sum(i['role']=='elevation' for i in items))
        extraction = dict(layers=sorted(set(r['layer'] for r in records)),
                          source_object_count=len(records), include_hidden=True,
                          include_locked=True, include_attachments=include_attachments)
        drawing = dict(objects=items, report=report, extraction=extraction, target=clip['target'])
        items = []  # The caller now owns the final drawing geometry.
        return drawing
    finally:
        dispose_drawing_items(items)
        if model_cache is None:
            for record in records: record['geometry'].Dispose()


def drawing_objects(doc, cp):
    key = 'ps:clip:'+str(cp.Id)
    text = None
    for path in (DRAWING_ROOT, LEGACY_DRAWING_ROOT):
        index = doc.Layers.FindByFullPath(path, -1)
        if index >= 0:
            text = doc.Layers[index].GetUserString(key)
            if text is not None: break
    ids = set(System.Guid(value) for value in json.loads(text or '[]'))
    return [o for o in objects(doc) if not o.IsReference and (o.Id in ids
            or o.Attributes.GetUserString('ps:clip') == str(cp.Id))]


def registered_drawing_ids(doc):
    ids = set()
    for path in (DRAWING_ROOT, LEGACY_DRAWING_ROOT):
        index = doc.Layers.FindByFullPath(path, -1)
        if index < 0:
            continue
        layer = doc.Layers[index]
        if getattr(layer, 'IsReference', False):
            continue
        strings = layer.GetUserStrings() if hasattr(layer, 'GetUserStrings') else None
        keys = list(strings.AllKeys) if strings is not None else list(getattr(layer, 'text', {}).keys())
        for key in keys:
            if not isinstance(key, STRING_TYPES) or not key.startswith('ps:clip:'):
                continue
            text = layer.GetUserString(key)
            if not text:
                continue
            try:
                for value in json.loads(text):
                    ids.add(System.Guid(value))
            except Exception:
                continue
    return ids


def stale_version_objects(doc, exclude_ids=None):
    excluded = set(exclude_ids or ())
    registered = registered_drawing_ids(doc)
    stale = []
    for o in objects(doc):
        if o.IsReference or o.Id in excluded:
            continue
        gen = o.Attributes.GetUserString('ps:generator')
        if gen == OWNER:
            continue
        if gen:
            stale.append(o)
            continue
        # Also treat unversioned legacy PlanSection outputs (registered or bearing ps:clip / ps:placement) as stale.
        if (o.Id in registered
                or o.Attributes.GetUserString('ps:clip')
                or o.Attributes.GetUserString('ps:placement')):
            stale.append(o)
    return stale


def saved_placement(cp, existing):
    attributes = [obj.Attributes for obj in existing]
    legacy = [attrs.GetUserString('ps:placement') for attrs in attributes]
    # Compare the existing JSON mirrors before typed migration.
    if len(set(legacy)) > 1:
        raise ValueError('Drawing has inconsistent placement metadata; regenerate it first')
    saved = [decode_saved_plane(attrs, 'ps:placement', value, None)
             for attrs, value in zip(attributes, legacy)]
    if any(value is not None for value in saved):
        if any(value is None for value in saved):
            raise ValueError('Drawing has inconsistent placement metadata; regenerate it first')
        first = saved[0]
        if any(not same_placement(first, other, True) for other in saved[1:]):
            raise ValueError('Drawing has inconsistent placement metadata; regenerate it first')
        return first
    return read_saved_plane(cp.Attributes, 'draft_plane')


def saved_include_attachments(existing):
    scopes = {obj.Attributes.GetUserString(ATTACHMENT_SCOPE_KEY) or 'false' for obj in existing}
    if len(scopes) != 1 or not scopes.issubset({'true', 'false'}):
        raise ValueError('Drawing has inconsistent attachment scope; choose include_attachments explicitly')
    return 'true' in scopes


def write_source_paths(attributes, paths):
    ordered = sorted(paths)
    array_ctor = getattr(System, 'Array', None)
    string_type = getattr(System, 'String', str)
    typed = array_ctor[string_type](ordered) if array_ctor is not None else list(ordered)
    if attributes.UserDictionary.Set(SOURCE_PATHS_KEY, typed) is False:
        raise ValueError('Cannot record drawing source paths')
    if attributes.GetUserString(SOURCE_PATHS_KEY) is not None and hasattr(attributes, 'DeleteUserString'):
        attributes.DeleteUserString(SOURCE_PATHS_KEY)


def output_attributes(original, role=None, section_width_source='source'):
    attrs = original.Duplicate()
    explicit_hatch_color = role == 'hatch' and attrs.GetUserString('ps:hatch_color') == 'explicit'
    selected = ('ps:source_layer', 'ps:placement', ATTACHMENT_SCOPE_KEY)
    values = [(key, attrs.GetUserString(key)) for key in selected]
    attrs.DeleteAllUserStrings()
    # Only cut geometry and default hatches take layer colors; explicit SectionStyle hatch colors survive.
    if role == 'section':
        attrs.ColorSource = D.ObjectColorSource.ColorFromLayer
        attrs.PlotColorSource = D.ObjectPlotColorSource.PlotColorFromLayer
    elif role == 'hatch':
        if explicit_hatch_color:
            attrs.ColorSource = D.ObjectColorSource.ColorFromObject
            attrs.PlotColorSource = D.ObjectPlotColorSource.PlotColorFromObject
        else:
            attrs.ColorSource = D.ObjectColorSource.ColorFromLayer
            attrs.PlotColorSource = D.ObjectPlotColorSource.PlotColorFromLayer
    if role == 'hatch' or (role == 'section' and section_width_source == 'output_layer'):
        attrs.PlotWeightSource = D.ObjectPlotWeightSource.PlotWeightFromLayer
    elif role == 'section':
        # Generation already resolved the effective source width, including ByParent.
        attrs.PlotWeightSource = D.ObjectPlotWeightSource.PlotWeightFromObject
    for key, value in values:
        if value is not None and attrs.SetUserString(key, value) is False:
            raise ValueError('Cannot preserve drawing output field '+key)
    if attrs.SetUserString('ps:generator', OWNER) is False:
        raise ValueError('Cannot record PlanSection generator version')
    return attrs


class DrawingMutationError(ValueError):
    def __init__(self, message, recovery):
        ValueError.__init__(self, message)
        self.recovery = recovery


class DrawingCancelled(Exception):
    """Cancellation observed before entering a document mutation."""


class DrawingRecovery:
    """Best-effort recovery evidence for this operation only, inside the caller's Undo."""
    def __init__(self):
        self.layers = {}
        self.attempts = []

    def snapshot_layer(self, doc, path, index):
        if path not in self.layers:
            before = doc.Layers[index] if index >= 0 else None
            if before is not None:
                before.EnsurePrivateCopy()
            self.layers[path] = before

    def attempt(self, action, target, callback):
        entry = dict(action=action, target=str(target), status='restored')
        self.attempts.append(entry)
        try:
            if callback() is False:
                raise ValueError('Rhino rejected recovery')
        except Exception as error:
            entry.update(status='failed', error=str(error))

    def restore_layers(self, doc):
        # Restore children first, including paths whose AddPath threw after a partial add.
        for path in sorted(self.layers, key=lambda p: p.count('::'), reverse=True):
            before = self.layers[path]
            def restore(path=path, before=before):
                index = doc.Layers.FindByFullPath(path, -1)
                if before is None:
                    return True if index < 0 else doc.Layers.Delete(index, True)
                return False if index < 0 else doc.Layers.Modify(before, index, True)
            self.attempt('layer', path, restore)

    def failure(self, error):
        incomplete = any(a['status'] == 'failed' for a in self.attempts)
        evidence = dict(mutation_state='partial' if incomplete else 'unknown',
                        requires_reconciliation=True,
                        tracked_changes_restored=not incomplete, attempts=self.attempts)
        # A native exception can occur after a change but before its GUID/receipt returns.
        # Successful compensation of known changes is not proof of atomic rollback.
        return DrawingMutationError('{0}; recovery {1}; inspect drawing state or use Undo'.format(
            error, 'incomplete' if incomplete else 'completed for tracked changes'), evidence)


def save_drawing_registry(doc, cp, value, recovery=None):
    index = local_output_layer(doc, DRAWING_ROOT, recovery)
    layer = doc.Layers[index]
    layer.EnsurePrivateCopy()  # Keep the pre-edit layer available to native Undo.
    key = 'ps:clip:'+str(cp.Id)
    if not layer.SetUserString(key, value): raise ValueError('Cannot set drawing ownership')
    if not doc.Layers.Modify(layer, index, True) or doc.Layers[index].GetUserString(key) != value:
        raise ValueError('Cannot save PlanSection drawing ownership')


def output_layer(role):
    return {'elevation': ELEVATION_LAYER, 'hatch': HATCH_LAYER}.get(role, SECTION_LAYER)


def local_output_layer(doc, path, recovery=None):
    checked = []
    for end in range(1, len(path.split('::'))+1):
        name = '::'.join(path.split('::')[:end])
        index = doc.Layers.FindByFullPath(name, -1)
        if index >= 0:
            layer = doc.Layers[index]
            if layer.IsReference or layer.IsLocked or not layer.IsVisible:
                raise ValueError('Output layer must be local, visible and unlocked: '+name)
        checked.append((name, index))
    if recovery is not None:
        for name, index in checked:
            recovery.snapshot_layer(doc, name, index)
    index = doc.Layers.AddPath(path)
    if index < 0: raise ValueError('Cannot create output layer: '+path)
    return index


def configure_output_layer(layer, role, new):
    colors = {'section': (255, 165, 0), 'elevation': (144, 238, 144), 'hatch': (64, 64, 64)}
    layer.Color = Color.FromArgb(*colors[role])
    if role == 'section':
        layer.PlotColor = Color.FromArgb(0, 0, 0)
    elif role == 'hatch':
        layer.PlotColor = layer.Color
        if new: layer.PlotWeight = 0.0  # Rhino default print width.


def effective_output_width(doc, item, section_width_source):
    role = item['role']
    if role == 'hatch' or (role == 'section' and section_width_source == 'output_layer'):
        index = doc.Layers.FindByFullPath(output_layer(role), -1)
        if index >= 0 and not doc.Layers[index].IsReference:
            return doc.Layers[index].PlotWeight
        return 0.0  # Same default as a newly created output layer.
    return item['attributes'].PlotWeight


@contextmanager
def model_output_view(doc, model_view):
    """Add model-space output without retaining a change to the active page/detail."""
    original = doc.Views.ActiveView
    page = isinstance(original, R.Display.RhinoPageView)
    detail = original.ActiveDetailId if page else None
    try:
        doc.Views.ActiveView = model_view
        if doc.ActiveSpace != D.ActiveSpace.ModelSpace:
            raise ValueError('Cannot activate model space for drawing output')
        yield
    finally:
        doc.Views.ActiveView = original
        if page:
            if detail == System.Guid.Empty:
                original.SetPageAsActive()
                if original.ActiveDetailId != System.Guid.Empty:
                    raise ValueError('Cannot restore the previously active layout page')
            elif not original.SetActiveDetail(detail):
                raise ValueError('Cannot restore the previously active layout detail')


def add_drawing_objects(doc, items, view, width_source, added, patterns, recovery):
    layers = {}
    for role in sorted(set(i['role'] for i in items)):
        path = output_layer(role)
        new = doc.Layers.FindByFullPath(path, -1) < 0
        index = layers[role] = local_output_layer(doc, path, recovery)
        layer = doc.Layers[index]
        layer.EnsurePrivateCopy()
        configure_output_layer(layer, role, new)
        if not doc.Layers.Modify(layer, index, True):
            raise ValueError('Cannot configure output layer: '+path)
    with model_output_view(doc, view):
        for item in items:
            attrs = output_attributes(item['attributes'], item['role'], width_source)
            attrs.LayerIndex = layers[item['role']]
            attrs.Space = D.ActiveSpace.ModelSpace
            attrs.ViewportId = System.Guid.Empty
            style = attrs.GetCustomSectionStyle()
            geometry = item['geometry']
            # A document without Solid can compute with the system pattern (-1).
            # Materialize it only for hatch geometry carrying that sentinel.
            if item['role']=='hatch' and geometry.PatternIndex == -1:
                solid = doc.HatchPatterns.FindName('Solid')
                index = solid.Index if solid else doc.HatchPatterns.Add(D.HatchPattern.Defaults.Solid)
                if index < 0: raise ValueError('Cannot add Solid hatch pattern')
                if not solid: patterns.append(index)
                geometry = geometry.Duplicate()
                geometry.PatternIndex = index
            try:
                guid = doc.Objects.Add(geometry, attrs)
                if guid == System.Guid.Empty:
                    raise ValueError('Failed to add drawing object')
                added.append(guid)
            finally:
                if geometry is not item['geometry']: geometry.Dispose()


def bake(doc, cp, drawing, target=None, is_cancelled=None, exclude_stale_ids=None):
    if is_cancelled and is_cancelled(): raise DrawingCancelled()
    items = drawing['objects']
    model_views = doc.Views.GetViewList(True, False) if items else ()
    if items and not model_views:
        raise ValueError('An existing model viewport is required for drawing output')
    # Read owners again after extraction, which can process Rhino document events.
    old = drawing_objects(doc, cp)
    seen_old = {obj.Id for obj in old}
    for obj in stale_version_objects(doc, exclude_ids=exclude_stale_ids):
        if obj.Id not in seen_old:
            old.append(obj)
            seen_old.add(obj.Id)
    original = cp.Attributes.Duplicate() if target is not None and not cp.IsReference else None
    added, removed, added_patterns = [], [], []
    recovery = DrawingRecovery()
    try:
        if items:
            add_drawing_objects(doc, items, model_views[0], drawing.get('section_width_source', 'source'),
                                added, added_patterns, recovery)
        if original is not None:
            attrs = original.Duplicate()
            write_saved_plane(attrs, 'draft_plane', target)
            if not doc.Objects.ModifyAttributes(cp.Id, attrs, True):
                raise ValueError('Failed to save draft_plane')
        save_drawing_registry(doc, cp, json.dumps([str(i) for i in added]), recovery)
        # Verify the complete registered set before removing any previous output.
        for guid in added:
            created = doc.Objects.FindId(guid)
            if (created is None or created.Attributes.Space != D.ActiveSpace.ModelSpace
                    or created.Attributes.ViewportId != System.Guid.Empty):
                raise ValueError('Drawing output was not added to unrestricted model space')
        for obj in old:
            # Track before calling native code because it can fail after a mutation.
            removed.append((obj.Id, obj.RuntimeSerialNumber))
            if not doc.Objects.Delete(obj, True, True):
                raise ValueError('Cannot remove previous drawing object '+str(obj.Id))
        return added
    except Exception as error:
        for guid, serial in reversed(removed):
            def restore(guid=guid, serial=serial):
                return doc.Objects.FindId(guid) is not None or doc.Objects.Undelete(serial)
            recovery.attempt('undelete_output', serial, restore)
        for guid in reversed(added):
            def remove(guid=guid):
                created = doc.Objects.FindId(guid)
                return created is None or doc.Objects.Delete(created, True, True)
            recovery.attempt('remove_output', guid, remove)
        if original is not None:
            recovery.attempt('clipping_attributes', cp.Id,
                             lambda: doc.Objects.ModifyAttributes(cp.Id, original, True))
        for index in reversed(added_patterns):
            recovery.attempt('hatch_pattern', index, lambda index=index: doc.HatchPatterns.Delete(index, True))
        recovery.restore_layers(doc)
        raise recovery.failure(error)


def placement_plane(cut, point):
    target = G.Plane(G.Plane.WorldXY)
    target.Origin = G.Point3d(point.X, point.Y, point.Z)
    return target


def drawing_transform(source, target):
    target = placement_plane(source, target.Origin)
    # Applied right to left: align, mirror, then project at the target height.
    return (G.Transform.PlanarProjection(target)
            * G.Transform.Mirror(target.Origin, G.Vector3d.YAxis)
            * G.Transform.PlaneToPlane(source, target))


def drawing_frame(drawing, plane):
    bounds = G.BoundingBox.Empty
    for item in drawing['objects']:
        bounds.Union(item['geometry'].GetBoundingBox(plane))
    return G.Rectangle3d(plane, G.Interval(bounds.Min.X, bounds.Max.X),
                         G.Interval(bounds.Min.Y, bounds.Max.Y))


def pick_placement(drawing, cut, name, origin=None):
    rectangle = drawing_frame(drawing, cut)
    getter = R.Input.Custom.GetPoint()
    getter.SetCommandPrompt('Place clipping plane origin: '+name)
    def preview(sender, event):
        target = placement_plane(cut, event.CurrentPoint)
        transform = (G.Transform.Translation(target.Origin-origin) if origin is not None
                     else drawing_transform(cut, target))
        corners = [transform*rectangle.Corner(i) for i in range(4)]
        event.Display.DrawPolyline(corners+[corners[0]], Color.DodgerBlue, 2)
        event.Display.DrawDot(target.Origin, 'Clipping origin', Color.DodgerBlue, Color.White)
    getter.DynamicDraw += preview
    try:
        if getter.Get() != R.Input.GetResult.Point: return None
        return placement_plane(cut, getter.Point())
    finally:
        getter.DynamicDraw -= preview
        getter.Dispose()


def move_drawing(drawing, source, target):
    transform = drawing_transform(source, target)
    for item in drawing['objects']:
        transformed = item['geometry'].Transform(transform)
        curve = item['geometry']
        if transformed and isinstance(curve,G.Curve):
            item['geometry'] = repair_invalid_polyline(curve)
            if item['geometry'] is not curve: curve.Dispose()
        if not transformed or not item['geometry'].IsValid:
            valid, reason = item['geometry'].IsValidWithLog()
            raise ValueError('Invalid '+item['role']+' output: '+str(reason)+'; previous drawing retained')
        write_saved_plane(item['attributes'], 'ps:placement', placement_plane(source, target.Origin))


def reposition_drawing(doc, cp, target=None, is_cancelled=None, result=None):
    """Translate existing horizontal output in XYZ; retain IDs and user edits."""
    existing = drawing_objects(doc, cp)
    if not existing: raise ValueError('No generated drawing to move')
    origin = saved_placement(cp, existing).Origin
    drawing = dict(objects=[output(o.Geometry, o.Attributes, o.Attributes.GetUserString('ps:role')) for o in existing])
    if target is None:
        frame_plane = placement_plane(G.Plane.WorldXY, origin)
        target = pick_placement(drawing, frame_plane, cp.Name or str(cp.Id), origin)
    if target is None: return False
    target = placement_plane(G.Plane.WorldXY, target.Origin)
    transform = G.Transform.Translation(target.Origin-origin)
    original_cp = cp.Attributes.Duplicate()
    prepared, changed = [], []
    recovery = DrawingRecovery()
    try:
        for obj in existing:
            before, after = obj.Geometry.Duplicate(), obj.Geometry.Duplicate()
            prepared.append((obj.Id, before, obj.Attributes.Duplicate(), after))
            if not after.Transform(transform) or not after.IsValid:
                raise ValueError('Invalid drawing geometry after move')
        if is_cancelled and is_cancelled(): return False
        if result is not None: result['mutation_state'] = 'unknown'
        for guid, before, attrs_before, after in prepared:
            changed.append((guid, before, attrs_before))
            if not doc.Objects.Replace(guid, after, True): raise ValueError('Cannot move drawing object '+str(guid))
            # Rhino 8 can ignore user-text edits copied before Replace.
            # Move changes only placement. Keep existing Name, Floor, and manual metadata.
            attrs = doc.Objects.FindId(guid).Attributes.Duplicate()
            write_saved_plane(attrs, 'ps:placement', target)
            if not doc.Objects.ModifyAttributes(guid, attrs, True): raise ValueError('Cannot update drawing placement')
        if not cp.IsReference:
            attrs = original_cp.Duplicate()
            write_saved_plane(attrs, 'draft_plane', target)
            if not doc.Objects.ModifyAttributes(cp.Id, attrs, True): raise ValueError('Cannot save draft_plane')
        ids = [str(entry[0]) for entry in prepared]
        if result is not None: result['object_ids'] = ids
        return target, ids
    except Exception as error:
        for guid, geo, attrs in reversed(changed):
            recovery.attempt('geometry', guid, lambda guid=guid, geo=geo: doc.Objects.Replace(guid, geo, True))
            recovery.attempt('attributes', guid,
                             lambda guid=guid, attrs=attrs: doc.Objects.ModifyAttributes(guid, attrs, True))
        if not cp.IsReference:
            recovery.attempt('clipping_attributes', cp.Id,
                             lambda: doc.Objects.ModifyAttributes(cp.Id, original_cp, True))
        recovery.restore_layers(doc)
        failure = recovery.failure(error)
        if result is not None:
            result.update(error=str(failure), recovery=failure.recovery)
        raise failure
    finally:
        try:
            dispose_drawing_items(dict(geometry=geo) for guid, before, attrs, after in prepared for geo in (before, after))
        except Exception as error:
            if result is not None: result['cleanup_error'] = str(error)
            raise


def export_path(folder, name, extension):
    invalid = set(System.IO.Path.GetInvalidFileNameChars())
    stem = ''.join('_' if c in invalid else c for c in name).strip(' .')[:120] or 'Section'
    reserved = ['CON','PRN','AUX','NUL']+['COM'+str(i) for i in range(1,10)]+['LPT'+str(i) for i in range(1,10)]
    if stem.split('.')[0].upper() in reserved: stem = '_'+stem
    path, number = os.path.join(folder, stem+extension), 2
    while os.path.exists(path):
        path = os.path.join(folder, stem+'_'+str(number)+extension)
        number += 1
    return path


def export_drawing(doc, drawing, folder, name):
    """Write drawing only; table indices belong to the destination 3dm."""
    model = R.FileIO.File3dm()
    temporary = os.path.join(folder, str(System.Guid.NewGuid())+'.tmp.3dm')
    try:
        for key in ('ModelUnitSystem', 'ModelAbsoluteTolerance',
                    'ModelAngleToleranceRadians', 'ModelRelativeTolerance'):
            setattr(model.Settings, key, getattr(doc, key))
        patterns, linetypes, layers = {}, {}, {}
        def pattern(index):
            if index not in patterns:
                original = hatch_pattern(doc, index)
                model.HatchPatterns.Add(original)
                patterns[index] = model.HatchPatterns.FindId(original.Id).Index
            return patterns[index]
        def linetype(index):
            if index < 0: return index  # Rhino built-in linetypes use negative indices.
            if index not in linetypes:
                original = doc.Linetypes[index]
                model.Linetypes.Add(original)
                linetypes[index] = model.Linetypes.FindId(original.Id).Index
            return linetypes[index]
        def layer(role):
            path = output_layer(role)
            if path in layers: return layers[path]
            parent = System.Guid.Empty
            for end, part in enumerate(path.split('::'), 1):
                found = model.Layers.FindName(part, parent)
                if found is None:
                    copied = D.Layer()
                    copied.Name, copied.ParentLayerId = part, parent
                    # Preserve local drawing-layer print settings (hatches are ByLayer).
                    index = doc.Layers.FindByFullPath('::'.join(path.split('::')[:end]), -1)
                    local = index >= 0 and not doc.Layers[index].IsReference
                    if local:
                        original = doc.Layers[index]
                        copied.Color, copied.PlotColor, copied.PlotWeight = original.Color, original.PlotColor, original.PlotWeight
                    if end == len(path.split('::')):
                        configure_output_layer(copied, role, not local)
                    model.Layers.Add(copied)
                    found = model.Layers.FindName(part, parent)
                parent = found.Id
            layers[path] = found.Index
            return found.Index
        for item in drawing['objects']:
            attrs = output_attributes(item['attributes'], item['role'],
                                          drawing.get('section_width_source', 'source'))
            attrs.LayerIndex = layer(item['role'])
            attrs.LinetypeIndex = linetype(attrs.LinetypeIndex)
            style = attrs.GetCustomSectionStyle()
            if has_hatch_pattern(style):
                style.HatchIndex = pattern(style.HatchIndex)
                attrs.SetCustomSectionStyle(style)
            attrs.MaterialIndex = -1
            geometry = item['geometry'].Duplicate()
            try:
                if item['role']=='hatch': geometry.PatternIndex = pattern(geometry.PatternIndex)
                if model.Objects.Add(geometry, attrs) == System.Guid.Empty:
                    raise ValueError('Failed to add drawing to export')
            finally:
                geometry.Dispose()
        path = export_path(folder, name, '.3dm')
        if not model.Write(temporary, 8): raise IOError('3dm export failed')
        System.IO.File.Move(temporary, path)  # Does not overwrite an existing file.
        return path
    finally:
        model.Dispose()
        if os.path.exists(temporary): os.remove(temporary)


def pdf_settings(cp):
    """Clipping user text: paper width*height in mm and the 1:N denominator."""
    try:
        paper = [float(v) for v in (cp.Attributes.GetUserString('Paper') or '210*297').split('*')]
        if len(paper) != 2 or any(not finite(v) or v <= 0 for v in paper): raise ValueError()
    except ValueError:
        raise ValueError('Paper must be positive width*height in mm, e.g. 210*297')
    try:
        scale = float(cp.Attributes.GetUserString('Scale') or '300')
        if not finite(scale) or scale <= 0: raise ValueError()
    except ValueError:
        raise ValueError('Scale must be a positive denominator, e.g. 300 for 1:300')
    return paper, scale


def export_pdf(doc, drawing, folder, name, paper, scale):
    """Print an XY drawing centered at zero; never bake into the source doc."""
    import tempfile
    import shutil
    from System.Drawing import Size, Rectangle
    if str(doc.ModelUnitSystem) in ('None', 'Unset', 'CustomUnits'):
        raise ValueError('PDF requires a standard model unit system')
    units = R.RhinoMath.UnitScale(R.UnitSystem.Millimeters, doc.ModelUnitSystem)
    half_w, half_h = [v*scale*units/2. for v in paper]
    kept, widths = [], []
    section_width_source = drawing.get('section_width_source', 'source')
    for item in drawing['objects']:
        bounds = item['geometry'].GetBoundingBox(True)
        width = effective_output_width(doc, item, section_width_source)
        pad = max(.18, width)*scale*units
        if (bounds.Max.X < -half_w-pad or bounds.Min.X > half_w+pad or
                bounds.Max.Y < -half_h-pad or bounds.Min.Y > half_h+pad): continue
        attrs = item['attributes'].Duplicate()
        hatch_color = attrs.GetUserString('ps:hatch_color')
        attrs.DeleteAllUserStrings()  # Provenance is large and has no printed content.
        if hatch_color is not None:
            attrs.SetUserString('ps:hatch_color', hatch_color)
        kept.append(output(item['geometry'], attrs, item['role']))
        if width > 0: widths.append(width)
    if not kept: raise ValueError('No drawing geometry inside the PDF paper window')
    work = tempfile.mkdtemp(prefix='PlanSection-pdf-')
    temporary = os.path.join(folder, str(System.Guid.NewGuid())+'.tmp.pdf')
    target, viewport, settings = None, None, None
    try:
        path3dm = export_drawing(doc, dict(objects=kept, section_width_source=section_width_source), work, 'drawing')
        target = R.RhinoDoc.OpenHeadless(path3dm)
        if target is None: raise ValueError('Cannot open temporary PDF drawing')
        viewport = R.Display.RhinoViewport()
        # Native capture clamps strokes to one dot. Keep even the thinnest print
        # width; vector output does not allocate a page-sized bitmap.
        dot_mm = min([.01]+widths)
        size = Size(int(round(paper[0]/dot_mm)), int(round(paper[1]/dot_mm)))
        if size.Width <= 0 or size.Height <= 0: raise ValueError('PDF paper is too small')
        viewport.Size = size
        viewport.SetProjection(R.Display.DefinedViewportProjection.Top, 'PlanSection PDF', False)
        distance = max(half_w, half_h)*4
        viewport.SetCameraLocations(G.Point3d.Origin, G.Point3d(0,0,distance))
        info = D.ViewportInfo(viewport)
        if not info.SetFrustum(-half_w,half_w,-half_h,half_h,distance/100.,distance*2):
            raise ValueError('Invalid PDF paper/scale extent')
        if not viewport.SetViewProjection(info, False): raise ValueError('Cannot set PDF viewport')
        settings = R.Display.ViewCaptureSettings()
        settings.Document = target
        settings.SetViewport(viewport)
        settings.Resolution = 25.4/dot_mm
        settings.SetLayout(size, Rectangle(0,0,size.Width,size.Height))
        settings.SetModelScaleToValue(scale)
        settings.RasterMode = False
        settings.OutputColor = R.Display.ViewCaptureSettings.ColorMode.PrintColor
        settings.UsePrintWidths = True
        settings.DefaultPrintWidthMillimeters = .18
        settings.DrawBackground = settings.DrawGrid = settings.DrawAxis = False
        settings.DrawClippingPlanes = settings.DrawMargins = False
        settings.HeaderText = settings.FooterText = ''
        if not settings.IsValid: raise ValueError('Invalid PDF capture settings')
        pdf = R.FileIO.FilePdf.Create()
        if pdf is None or pdf.AddPage(settings) < 0: raise ValueError('Rhino PDF page creation failed')
        pdf.Write(temporary)
        if not os.path.isfile(temporary) or os.path.getsize(temporary) == 0:
            raise IOError('Rhino PDF export failed')
        path = export_path(folder, name, '.pdf')
        System.IO.File.Move(temporary, path)
        return path
    finally:
        if settings is not None: settings.Dispose()
        if viewport is not None: viewport.Dispose()
        if target is not None: target.Dispose()
        shutil.rmtree(work)
        if os.path.exists(temporary): os.remove(temporary)


def clipping_dialog(labels):
    import Eto.Forms as F
    import Eto.Drawing as E
    import scriptcontext as sc
    dialog = F.Dialog()
    dialog.Title, dialog.Resizable = 'PlanSection', True
    dialog.ClientSize = E.Size(*sc.sticky.get('PlanSection:list_size', (900, 600)))
    dialog.MinimumSize, dialog.Padding = E.Size(500, 300), E.Padding(12)
    grid = F.GridView()
    grid.AllowMultipleSelection, grid.ShowHeader = True, False
    column = F.GridColumn()
    column.DataCell, column.Expand = F.TextBoxCell(0), True
    grid.Columns.Add(column)
    grid.DataStore = [[label] for label in labels]
    ok, cancel = F.Button(), F.Button()
    ok.Text, cancel.Text = 'OK', 'Cancel'
    def accept(sender, event):
        selected = sorted(grid.SelectedRows)
        if selected:
            dialog.Tag = selected
            dialog.Close()
    def keydown(sender, event):
        if event.Key == F.Keys.Enter:
            event.Handled = True
            accept(sender, event)
    def remember(sender, event):
        sc.sticky['PlanSection:list_size'] = (dialog.ClientSize.Width, dialog.ClientSize.Height)
    ok.Click += accept
    cancel.Click += lambda sender, event: dialog.Close()
    grid.KeyDown += keydown
    dialog.Closed += remember
    dialog.DefaultButton, dialog.AbortButton = ok, cancel
    layout = F.DynamicLayout()
    layout.Spacing = E.Size(8, 8)
    label = F.Label()
    label.Text = 'Select clipping sections (Ctrl / Shift for multiple)'
    layout.AddRow(label)
    layout.Add(grid, yscale=True)
    layout.AddSeparateRow(None, ok, cancel)
    dialog.Content = layout
    return dialog, grid


def select_clipping_list(labels):
    dialog, grid = clipping_dialog(labels)
    try:
        dialog.ShowModal(R.UI.RhinoEtoApp.MainWindow)
        return [labels[i] for i in (dialog.Tag or [])]
    finally:
        dialog.Dispose()


def resolve_clippings(planes, clipping_ids):
    """Resolve the complete request before modifying anything; preserve input order."""
    if isinstance(clipping_ids, STRING_TYPES):
        clipping_ids = re.split(r'[,;\s]+', clipping_ids.strip())
    if not clipping_ids: raise ValueError('At least one clipping plane GUID is required')
    available = {str(cp.Id).lower(): cp for cp in planes}
    selected, seen = [], set()
    for value in clipping_ids:
        try: key = str(uuid.UUID(str(value)))
        except (ValueError, TypeError, AttributeError):
            raise ValueError('Invalid clipping plane GUID: '+str(value))
        if key not in available:
            raise ValueError('Clipping plane not found in this document: '+key)
        if key not in seen:
            selected.append(available[key])
            seen.add(key)
    return selected


def select_clippings(planes, caller='Project'):
    import rhinoscriptsyntax as rs
    labels = ['{0}: {1} [{2}] | {3}'.format(i+1, cp.Name or 'Unnamed', cp.Id,
              cp.Document.Layers[cp.Attributes.LayerIndex].FullPath)
              for i, cp in enumerate(planes)]
    if caller == 'Project':
        for label in labels: print(label)
        while True:
            answer = rs.GetString('Section number, All, or List to open the selection window',
                                  None, ['All', 'List'])
            if answer is None: return []
            answer = answer.strip().lower()
            if answer == 'all': return planes
            if answer == 'list':
                selected = select_clipping_list(labels)
                return [cp for label, cp in zip(labels, planes) if label in (selected or [])]
            try:
                number = int(answer)
                if number < 1 or number > len(planes): raise ValueError()
                return [planes[number-1]]
            except ValueError:
                print('Enter one number 1-{0}, All, or List.'.format(len(planes)))
    while True:
        answer = rs.GetString('Clipping plane GUIDs (comma or space separated)')
        if answer is None: return []
        try:
            return resolve_clippings(planes, answer)
        except ValueError as error:
            print(error)


def default_options(operation='Create'):
    modes = {'Create': 'Document', 'Update': 'Update', 'Move': 'Placement', 'PDF': 'PDF'}
    if operation not in modes: raise ValueError('Expected Create, Update, Move or PDF')
    return dict(mode=modes[operation], hatch=True, elevation=True, pick=False,
                near_width=.09, far_width=.04, near_dark=80., far_dark=45., section_width_source='source')


def get_options(operation='Create'):
    import scriptcontext as sc
    keys = ('near_width', 'far_width', 'near_dark', 'far_dark')
    values = default_options(operation)
    values.update(zip(keys, sc.sticky.get('PlanSection:style_defaults', [.09, .04, 80., 45.])))
    values.update(sc.sticky.get('PlanSection:options', {}))
    values['mode'] = default_options(operation)['mode']
    if operation != 'Create': values['pick'] = False
    if operation == 'Move': return values
    toggle_keys = [('Hatch','hatch'), ('Elevation','elevation')]
    if operation == 'Create': toggle_keys.append(('PickPlacement','pick'))
    toggles = [(name, key, R.Input.Custom.OptionToggle(values[key], 'False', 'True'))
               for name, key in toggle_keys]
    numbers = [(name, key, R.Input.Custom.OptionDouble(values[key], .001, System.Double.MaxValue)
                if key.endswith('width') else R.Input.Custom.OptionDouble(values[key], 0., 100.))
               for name, key in zip(('NearWidth','FarWidth','NearDark','FarDark'), keys)]
    modes = ['Document', 'Files']
    width_sources = ('source', 'output_layer')
    getter = R.Input.Custom.GetOption()
    getter.SetCommandPrompt('PlanSection options: change any option or Enter to run (width mm, darkness 0-100%)')
    getter.AcceptNothing(True)
    try:
        while True:
            getter.ClearCommandOptions()
            mode_index = (getter.AddOptionList('Output', modes, modes.index(values['mode']))
                          if operation == 'Create' else None)
            width_index = getter.AddOptionList('SectionWidthSource', ['Source', 'OutputLayer'],
                                                width_sources.index(values['section_width_source']))
            for name, key, option in toggles: getter.AddOptionToggle(name, option)
            for name, key, option in numbers: getter.AddOptionDouble(name, option)
            result = getter.Get()
            if result == R.Input.GetResult.Option:
                if mode_index is not None and getter.OptionIndex() == mode_index:
                    values['mode'] = modes[getter.Option().CurrentListOptionIndex]
                elif getter.OptionIndex() == width_index:
                    values['section_width_source'] = width_sources[getter.Option().CurrentListOptionIndex]
                continue
            if result != R.Input.GetResult.Nothing: return None
            values.update((key, option.CurrentValue) for name, key, option in toggles+numbers)
            try:
                validate_options(*(values[key] for key in keys))
                break
            except ValueError as error:
                print(error)
        sc.sticky['PlanSection:style_defaults'] = [values[key] for key in keys]
        sc.sticky['PlanSection:options'] = dict(values)
        return values
    finally:
        getter.Dispose()


def process_clipping(doc, cp, options, folder, progress, is_cancelled, model_cache=None,
                     target=None, result=None, exclude_stale_ids=None):
    """Handle one output and release only the newly generated, caller-owned geometry."""
    mode = options['mode']
    pick = options['pick'] and mode not in ('Update', 'PDF') and target is None
    near_width, far_width, near_dark, far_dark = [options[key]
        for key in ('near_width','far_width','near_dark','far_dark')]
    drawing = None
    finished = False
    try:
        observe_attachments = options.get('observe_attachments')
        attached_model = None
        if observe_attachments is not None and cp.IsReference:
            # RhinoApp.Wait can process native events after the adapter's preflight.
            attached_model = observe_attachments()
            if not attached_model(cp.ReferenceModelSerialNumber):
                raise ValueError('The reference clipping is no longer attached to the current Worksession')
        if mode == 'Placement':
            if is_cancelled(): return 'cancelled'
            moved = reposition_drawing(doc, cp, target, is_cancelled, result)
            if not moved: return 'cancelled'
            if result is not None:
                position, ids = moved
                result.update(mutation_state='unknown', object_ids=ids)
                result['draw_plane'] = plane_data(position)
            print('Moved: '+(cp.Name or str(cp.Id)))
            finished = True
            return 'completed'
        cut = cp.ClippingPlaneGeometry.Plane
        if mode == 'PDF':
            paper, scale = pdf_settings(cp)
            print('{0}: Paper={1}*{2} mm; Scale=1:{3}'.format(cp.Name, paper[0], paper[1], scale))
        placement = G.Plane.WorldXY if mode == 'PDF' else (cut if pick else target)
        include_attachments = options.get('include_attachments')
        if mode == 'Update':
            existing = drawing_objects(doc, cp)
            if not existing:
                print('SKIPPED {0}: no existing local drawing; use Create first.'.format(cp.Name or cp.Id))
                return 'skipped'
            placement = saved_placement(cp, existing)
            if include_attachments is None:
                include_attachments = saved_include_attachments(existing)
        if include_attachments and attached_model is None:
            if observe_attachments is None:
                raise ValueError('Use drawing_06-generate_plan_section tool to verify the current Worksession attachments')
            attached_model = observe_attachments()
        drawing = generate(doc, cp, options['hatch'], options['elevation'], placement,
                           near_width, far_width, near_dark, far_dark, progress, place=not pick,
                           model_cache=model_cache,
                           attached_model=attached_model if include_attachments else None,
                           cancellation_token=options.get('cancellation_token'))
        drawing['section_width_source'] = options.get('section_width_source', 'source')
        if is_cancelled(): return 'cancelled'
        if mode in ('Document', 'Update') and drawing['report']['skipped'].get('invalid'):
            # A partial extraction cannot replace a document drawing.
            if result is not None: result['report'] = drawing['report']
            raise ValueError('Cannot confirm the drawing with invalid model inputs; previous drawing preserved')
        if pick and drawing['objects']:
            R.RhinoApp.Wait()
            if is_cancelled(): return 'cancelled'
            target = pick_placement(drawing, cut, cp.Name or str(cp.Id))
            if target is None: return 'cancelled'
            move_drawing(drawing, cut, target)
        if mode == 'PDF':
            path = export_pdf(doc, drawing, folder, cp.Name or str(cp.Id), paper, scale)
            if result is not None: result['path'] = path
            print('Exported: '+path)
        elif mode == 'Files':
            path = export_drawing(doc, drawing, folder, cp.Name or str(cp.Id))
            if result is not None: result['path'] = path
            print('Exported: '+path)
            if target is not None and not cp.IsReference:
                attrs = cp.Attributes.Duplicate()
                write_saved_plane(attrs, 'draft_plane', target)
                if not doc.Objects.ModifyAttributes(cp.Id, attrs, True):
                    raise ValueError('3dm exported, but draft_plane could not be saved')
        else:
            position = target if pick else drawing['target']
            # All generated document output is horizontal, regardless of the cut axes.
            draw_plane = plane_data(placement_plane(G.Plane.WorldXY, position.Origin))
            ids = bake(doc, cp, drawing, target, is_cancelled, exclude_stale_ids=exclude_stale_ids)
            if result is not None:
                result.update(mutation_state='unknown', object_ids=[str(value) for value in ids])
                result.update(draw_plane=draw_plane, extraction=drawing['extraction'])
        if result is not None: result['report'] = drawing['report']
        print('{0}: {1}'.format(cp.Name or cp.Id, drawing['report']))
        finished = True
        return 'completed'
    except DrawingMutationError as error:
        if result is not None: result.update(recovery=error.recovery, error=str(error))
        raise
    finally:
        if drawing is not None:
            try: dispose_drawing_items(drawing['objects'])
            except Exception as error:
                if result is not None: result['cleanup_error'] = str(error)
                raise
        if finished and result is not None: result.pop('mutation_state', None)


def run_selected(doc, planes, options, folder=None, targets=None):
    """Shared batch lifecycle. Results distinguish failure, skip and cancellation."""
    mode = options['mode']
    targets = targets or {}
    results = []
    if mode == 'Update':
        print('Update: regenerate existing drawings at saved placement; PickPlacement is not used.')
    if mode == 'PDF':
        print('PDF: clipping origin at paper center; outside paper is cropped; PickPlacement is not used.')
    # RhinoCode (or the interactive script runner) may already own this record.
    serial = (doc.BeginUndoRecord('PlanSection')
              if mode != 'PDF' and not doc.CurrentUndoRecordSerialNumber else 0)
    done = 0
    escape = [False]
    token = options.get('cancellation_token')
    def cancel(sender, event): escape[0] = True
    def stop_reason():
        if token is not None and token.IsCancellationRequested: return 'deadline'
        if escape[0]: return 'user'
        return None
    R.RhinoApp.EscapeKeyPressed += cancel
    def progress(stage):
        print(stage)
        R.RhinoApp.Wait()
        if stop_reason(): raise DrawingCancelled()
    model_cache = None
    stopped = None
    try:
        if mode != 'Placement' and len(planes)>1: model_cache = ModelCache(doc)
        for idx, cp in enumerate(planes):
            R.RhinoApp.Wait()
            stopped = stop_reason()
            if stopped: break
            item = dict(clipping_id=str(cp.Id), name=cp.Name, status='failed')
            results.append(item)
            pending_update_ids = None
            if mode == 'Update' and idx + 1 < len(planes):
                pending_update_ids = set()
                for later_cp in planes[idx + 1:]:
                    for obj in drawing_objects(doc, later_cp):
                        pending_update_ids.add(obj.Id)
            try:
                status = process_clipping(doc, cp, options, folder, progress, stop_reason, model_cache,
                                          targets.get(str(cp.Id).lower()), item,
                                          exclude_stale_ids=pending_update_ids)
                item['status'] = status
                if status == 'cancelled':
                    stopped = stop_reason() or 'user'
                    break
                if status == 'completed': done += 1
            except DrawingCancelled:
                item['status'] = 'cancelled'
                stopped = stop_reason() or 'user'
                break
            except Exception as error:
                if item.setdefault('error', str(error)) != str(error):
                    item['cleanup_error'] = str(error)
                if isinstance(error, DrawingMutationError):
                    item['recovery'] = error.recovery
                print('FAILED {0}: {1}'.format(cp.Name or cp.Id, error))
        print('Completed {0}/{1} drawings. {2}'.format(done, len(planes),
              'Exported files remain after Undo.' if mode in ('Files','PDF') else 'Undo reverses this run.'))
    finally:
        try:
            if model_cache is not None: model_cache.Dispose()
        finally:
            try:
                R.RhinoApp.EscapeKeyPressed -= cancel
            finally:
                if serial and not doc.EndUndoRecord(serial):
                    raise ValueError('Cannot close the PlanSection Undo record')
                doc.Views.Redraw()
    outcome = dict(status=('cancelled' if stopped else 'completed' if done == len(planes) else 'partial' if done else 'failed'),
                   completed=done, requested=len(planes), results=results,
                   requires_reconciliation=any(i.get('mutation_state') == 'unknown' or i.get('cleanup_error') or
                       i.get('recovery', {}).get('requires_reconciliation') for i in results))
    if stopped:
        outcome['stop_reason'] = stopped
        results.extend(dict(clipping_id=str(cp.Id), name=cp.Name, status='not_started') for cp in planes[len(results):])
    return outcome


def run(doc, operation, clipping_ids, points=None, folder=None, output='Document',
        hatch=True, elevation=True,
        near_width=.09, far_width=.04, near_dark=80., far_dark=45.,
        include_attachments=None, observe_attachments=None, cancellation_token=None,
        section_width_source='source'):
    """Agent entry: explicit document/GUIDs/XYZ points; never opens an input dialog.

    points maps clipping GUIDs to [x, y] (Z=0) or [x, y, z] in document units.
    Move requires a point for every clipping. Create can use draft_plane defaults.
    """
    if doc is None: raise ValueError('A bound Rhino document is required')
    options = default_options(operation)
    if output not in ('Document', 'Files'): raise ValueError('Expected Document or Files output')
    if operation != 'Create' and output != 'Document':
        raise ValueError('Files output is only available for Create')
    if operation == 'Create': options['mode'] = output
    if section_width_source not in ('source', 'output_layer'):
        raise ValueError('section_width_source must be source or output_layer')
    options['section_width_source'] = section_width_source
    validate_options(near_width, far_width, near_dark, far_dark)
    options.update(hatch=hatch, elevation=elevation,
                   near_width=near_width, far_width=far_width, near_dark=near_dark, far_dark=far_dark,
                   include_attachments=include_attachments, observe_attachments=observe_attachments,
                   cancellation_token=cancellation_token)
    planes = resolve_clippings(clipping_planes(doc), clipping_ids)
    if points and operation not in ('Create', 'Move'):
        raise ValueError('Placement points apply only to Create or Move')
    targets = {}
    for key, value in (points or {}).items():
        cp = resolve_clippings(planes, [key])[0]
        if len(value) not in (2, 3) or not all(finite(float(n)) for n in value):
            raise ValueError('Placement requires finite [x, y] (Z=0) or [x, y, z]')
        point = G.Point3d(float(value[0]), float(value[1]), float(value[2]) if len(value) == 3 else 0)
        targets[str(cp.Id).lower()] = placement_plane(G.Plane.WorldXY, point)
    if operation == 'Move' and len(targets) != len(planes):
        raise ValueError('Move requires a placement point for every clipping GUID')
    if options['mode'] in ('Files', 'PDF') and (not folder or not os.path.isdir(folder)):
        raise ValueError('An existing output folder is required for Files/PDF')
    return run_selected(doc, planes, options, folder, targets)


def main(doc=None):
    import rhinoscriptsyntax as rs
    doc = doc or R.RhinoDoc.ActiveDoc
    if doc is None: raise ValueError('Open a Rhino document first')
    caller = rs.GetString('Choose Project or CurrentDocument', 'Project', ['Project', 'CurrentDocument'])
    if caller is None: return
    operation = rs.GetString('PlanSection operation', 'Create', ['Create', 'Update', 'Move', 'PDF'])
    if operation is None: return
    planes = clipping_planes(doc)
    if not planes:
        print('No clipping planes in this document')
        return
    planes = select_clippings(planes, caller)
    if not planes: return
    options = get_options(operation)
    if options is None: return
    folder = None
    if options['mode'] in ('Files', 'PDF'):
        folder = rs.BrowseForFolder(message='Folder for individual drawing files', title='PlanSection')
        if not folder: return
    return run_selected(doc, planes, options, folder)


if __name__ == '__main__':
    main()
