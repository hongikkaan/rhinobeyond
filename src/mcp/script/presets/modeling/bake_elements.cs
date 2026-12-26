// Preset: modeling/bake_elements.cs
// Runs inside RhinoBeyond RhinoCode C# statement-body wrapper (doc, result_json, project_root, artifact_dir, JObject, JArray, Formatting are in scope).
// Idempotent 2D/3D element baker: tags created objects with UserText (rb:batch_id, rb:elem_id, rb:bake_mode, rb:elem_kind)
// and deletes/replaces prior baked geometry for the same batch_id/elem_id on re-bake (2d <-> 3d without leftover artifacts).
var p = JObject.Parse(/*__PRESET_PARAMS_JSON__*/"{}");

double tol = doc.ModelAbsoluteTolerance > 0.0 ? doc.ModelAbsoluteTolerance : 0.01;
string batchId = p["batch_id"] != null && !string.IsNullOrWhiteSpace((string)p["batch_id"])
    ? ((string)p["batch_id"]).Trim()
    : "default";

string mode = p["mode"] != null && !string.IsNullOrWhiteSpace((string)p["mode"])
    ? ((string)p["mode"]).Trim().ToLowerInvariant()
    : "2d";
if (mode != "2d" && mode != "3d")
    throw new System.ArgumentException("mode must be '2d' or '3d'.");

bool clearBatch = p["clear_batch"] != null && (bool)p["clear_batch"];
bool pruneMissing = p["prune_missing"] == null || (bool)p["prune_missing"];
double cutOffsetMm = p["cut_offset_mm"] != null ? (double)p["cut_offset_mm"] : 1200.0;

string defaultLayerPath = p["layer_path"] != null && !string.IsNullOrWhiteSpace((string)p["layer_path"])
    ? ((string)p["layer_path"]).Trim()
    : (mode == "2d" ? "D::Study2D" : "D::Study3D");

void ValidateLayerName(string fullPath)
{
    var segments = fullPath.Split(new[] { "::" }, System.StringSplitOptions.RemoveEmptyEntries);
    if (segments.Length == 0)
        throw new System.ArgumentException("layer_path must not be empty.");
    foreach (var seg in segments)
    {
        string s = seg.Trim();
        if (s.StartsWith("GS_A_", System.StringComparison.OrdinalIgnoreCase) ||
            s.EndsWith("_root", System.StringComparison.OrdinalIgnoreCase))
        {
            throw new System.ArgumentException($"Prohibited classification layer name '{fullPath}'. Use D::* or M::<category>::<material_id>.");
        }
    }
}

int EnsureLayer(string fullPath)
{
    ValidateLayerName(fullPath);
    int existing = doc.Layers.FindByFullPath(fullPath, -1);
    if (existing >= 0)
    {
        if (doc.Layers[existing].IsReference)
            throw new System.InvalidOperationException($"Cannot bake onto Worksession reference layer '{fullPath}'.");
        return existing;
    }
    var parts = fullPath.Split(new[] { "::" }, System.StringSplitOptions.RemoveEmptyEntries);
    System.Guid parentId = System.Guid.Empty;
    string running = "";
    int idx = -1;
    foreach (var rawPart in parts)
    {
        string part = rawPart.Trim();
        running = string.IsNullOrEmpty(running) ? part : running + "::" + part;
        idx = doc.Layers.FindByFullPath(running, -1);
        if (idx < 0)
        {
            var layer = new Rhino.DocObjects.Layer { Name = part, ParentLayerId = parentId };
            idx = doc.Layers.Add(layer);
            if (idx < 0)
                throw new System.InvalidOperationException($"Could not create layer '{running}'.");
        }
        else if (doc.Layers[idx].IsReference)
        {
            throw new System.InvalidOperationException($"Cannot bake onto Worksession reference layer '{running}'.");
        }
        parentId = doc.Layers[idx].Id;
    }
    return idx;
}

var elemSpecs = new System.Collections.Generic.List<JObject>();
string jsonlPathRaw = p["jsonl_path"] != null ? ((string)p["jsonl_path"] ?? "").Trim() : "";
if (!string.IsNullOrEmpty(jsonlPathRaw))
{
    string baseDir = !string.IsNullOrWhiteSpace(project_root) ? project_root : System.IO.Directory.GetCurrentDirectory();
    string resolvedPath = System.IO.Path.IsPathRooted(jsonlPathRaw)
        ? System.IO.Path.GetFullPath(jsonlPathRaw)
        : System.IO.Path.GetFullPath(System.IO.Path.Combine(baseDir, jsonlPathRaw));
    if (!System.IO.File.Exists(resolvedPath))
        throw new System.IO.FileNotFoundException($"jsonl_path not found: {resolvedPath}");
    string[] lines = System.IO.File.ReadAllLines(resolvedPath, System.Text.Encoding.UTF8);
    for (int li = 0; li < lines.Length; li++)
    {
        string trimmed = (lines[li] ?? "").Trim();
        if (string.IsNullOrEmpty(trimmed) || trimmed.StartsWith("#") || trimmed.StartsWith("//"))
            continue;
        var parsedLine = JToken.Parse(trimmed) as JObject;
        if (parsedLine == null)
            throw new System.ArgumentException($"jsonl_path line {li + 1} must be a JSON object.");
        elemSpecs.Add(parsedLine);
    }
}

if (p["elements"] is JArray inlineArr)
{
    for (int i = 0; i < inlineArr.Count; i++)
    {
        var itemObj = inlineArr[i] as JObject;
        if (itemObj == null)
            throw new System.ArgumentException($"elements[{i}] must be a JSON object.");
        elemSpecs.Add(itemObj);
    }
}

if (!clearBatch && elemSpecs.Count == 0)
    throw new System.ArgumentException("Provide nonempty 'elements' array, 'jsonl_path', or set 'clear_batch': true.");

var incomingIds = new System.Collections.Generic.HashSet<string>(System.StringComparer.Ordinal);
for (int i = 0; i < elemSpecs.Count; i++)
{
    string eid = elemSpecs[i]["id"] != null ? ((string)elemSpecs[i]["id"] ?? "").Trim() : "";
    if (string.IsNullOrEmpty(eid))
        throw new System.ArgumentException($"Element at index {i} is missing required string 'id'.");
    if (!incomingIds.Add(eid))
        throw new System.ArgumentException($"Duplicate element id '{eid}' in the same bake call.");
}

// Delete previously baked objects matching batch_id (either replaced ids, pruned missing ids, or full clear_batch).
var enumSettings = new Rhino.DocObjects.ObjectEnumeratorSettings
{
    NormalObjects = true,
    LockedObjects = true,
    HiddenObjects = true,
    ReferenceObjects = false,
    IncludeLights = false,
    IncludeGrips = false
};

var toDelete = new System.Collections.Generic.List<System.Guid>();
foreach (var rhObj in doc.Objects.GetObjectList(enumSettings))
{
    if (rhObj == null || rhObj.IsDeleted) continue;
    string objBatch = rhObj.Attributes.GetUserString("rb:batch_id");
    if (!string.Equals(objBatch, batchId, System.StringComparison.Ordinal)) continue;
    string objElem = rhObj.Attributes.GetUserString("rb:elem_id") ?? "";
    if (clearBatch || pruneMissing || incomingIds.Contains(objElem))
    {
        toDelete.Add(rhObj.Id);
    }
}

int deletedPrevCount = 0;
foreach (var gid in toDelete)
{
    var existingObj = doc.Objects.FindId(gid);
    if (existingObj == null || existingObj.IsDeleted) continue;
    if (existingObj.IsLocked)
        doc.Objects.Unlock(gid, true);
    if (doc.Objects.Delete(gid, true))
        deletedPrevCount++;
}

if (clearBatch && elemSpecs.Count == 0)
{
    doc.Views.Redraw();
    result_json = new JObject
    {
        ["batch_id"] = batchId,
        ["mode"] = mode,
        ["deleted_prev_count"] = deletedPrevCount,
        ["baked_element_count"] = 0,
        ["created_object_count"] = 0,
        ["elements"] = new JArray()
    }.ToString(Formatting.None);
    return;
}

int defaultLayerIndex = EnsureLayer(defaultLayerPath);

double ReadNum(JObject obj, string k1, string k2, double fallback, bool required = false)
{
    JToken tok = obj[k1] ?? (k2 != null ? obj[k2] : null);
    if (tok == null || tok.Type == JTokenType.Null)
    {
        if (required) throw new System.ArgumentException($"Missing required numeric field '{k1}'.");
        return fallback;
    }
    double val = (double)tok;
    if (!double.IsFinite(val))
        throw new System.ArgumentException($"Field '{k1}' must be a finite number.");
    return val;
}

double[] ReadPt2Or3(JToken tok, string label)
{
    var arr = tok as JArray;
    if (arr == null || (arr.Count != 2 && arr.Count != 3))
        throw new System.ArgumentException($"{label} must be [x, y] or [x, y, z].");
    double x = (double)arr[0];
    double y = (double)arr[1];
    double z = arr.Count == 3 ? (double)arr[2] : double.NaN;
    if (!double.IsFinite(x) || !double.IsFinite(y) || (arr.Count == 3 && !double.IsFinite(z)))
        throw new System.ArgumentException($"{label} coordinates must be finite numbers.");
    return new[] { x, y, z };
}

Rhino.Geometry.Polyline ReadClosedLoop2D(JArray ptsArr, double z0, string label)
{
    if (ptsArr == null || ptsArr.Count < 3)
        throw new System.ArgumentException($"{label} requires at least 3 [x, y] points.");
    var poly = new Rhino.Geometry.Polyline(ptsArr.Count + 1);
    for (int i = 0; i < ptsArr.Count; i++)
    {
        var c = ReadPt2Or3(ptsArr[i], $"{label}[{i}]");
        poly.Add(c[0], c[1], z0);
    }
    if (poly[0].DistanceTo(poly[poly.Count - 1]) > tol)
        poly.Add(poly[0]);
    else
        poly[poly.Count - 1] = poly[0];
    if (poly.Count < 4 || !poly.IsValid)
        throw new System.ArgumentException($"{label} does not form a valid closed polygon.");
    return poly;
}

Rhino.DocObjects.ObjectAttributes MakeAttrs(string elemId, string kind, int layerIdx, JObject spec, string subRole = null)
{
    string baseName = spec["name"] != null && !string.IsNullOrWhiteSpace((string)spec["name"])
        ? ((string)spec["name"]).Trim()
        : $"{batchId}:{elemId}";
    var attrs = new Rhino.DocObjects.ObjectAttributes
    {
        Name = string.IsNullOrEmpty(subRole) ? baseName : $"{baseName}:{subRole}",
        LayerIndex = layerIdx
    };
    attrs.SetUserString("rb:batch_id", batchId);
    attrs.SetUserString("rb:elem_id", elemId);
    attrs.SetUserString("rb:bake_mode", mode);
    attrs.SetUserString("rb:elem_kind", kind);
    if (!string.IsNullOrEmpty(subRole))
        attrs.SetUserString("rb:sub_role", subRole);
    if (spec["structural_role"] != null && !string.IsNullOrWhiteSpace((string)spec["structural_role"]))
        attrs.SetUserString("structural_role", ((string)spec["structural_role"]).Trim());
    return attrs;
}

var bakedResults = new JArray();
int totalCreatedObjects = 0;

for (int idx = 0; idx < elemSpecs.Count; idx++)
{
    var spec = elemSpecs[idx];
    string elemId = ((string)spec["id"]).Trim();
    string kind = spec["kind"] != null && !string.IsNullOrWhiteSpace((string)spec["kind"])
        ? ((string)spec["kind"]).Trim().ToLowerInvariant()
        : "wall";
    int layerIdx = spec["layer_path"] != null && !string.IsNullOrWhiteSpace((string)spec["layer_path"])
        ? EnsureLayer(((string)spec["layer_path"]).Trim())
        : defaultLayerIndex;

    var createdIds = new System.Collections.Generic.List<System.Guid>();

    if (kind == "wall")
    {
        var pa = ReadPt2Or3(spec["a"], $"wall({elemId}).a");
        var pb = ReadPt2Or3(spec["b"], $"wall({elemId}).b");
        double z0 = spec["z0"] != null ? ReadNum(spec, "z0", null, 0.0) : (!double.IsNaN(pa[2]) ? pa[2] : 0.0);
        double thickness = ReadNum(spec, "thickness", "t", 200.0);
        double height = ReadNum(spec, "height", "h", 3000.0);
        if (thickness <= tol || height <= tol)
            throw new System.ArgumentException($"wall({elemId}) thickness and height must be positive.");

        var axisVec = new Rhino.Geometry.Vector3d(pb[0] - pa[0], pb[1] - pa[1], 0.0);
        double wallLen = axisVec.Length;
        if (wallLen <= tol)
            throw new System.ArgumentException($"wall({elemId}) length between 'a' and 'b' must be > tolerance.");

        var ux = axisVec / wallLen;
        var uy = new Rhino.Geometry.Vector3d(-ux.Y, ux.X, 0.0);
        var basePlane = new Rhino.Geometry.Plane(new Rhino.Geometry.Point3d(pa[0], pa[1], z0), ux, uy);
        double halfT = 0.5 * thickness;

        // Parse openings: { u0, u1, sill, head, opKind, swing }
        var openings = new System.Collections.Generic.List<(double U0, double U1, double Sill, double Head, string OpKind, string Swing)>();
        if (spec["openings"] is JArray opArr)
        {
            for (int oi = 0; oi < opArr.Count; oi++)
            {
                var op = opArr[oi] as JObject;
                if (op == null)
                    throw new System.ArgumentException($"wall({elemId}).openings[{oi}] must be an object.");
                double w = ReadNum(op, "width", "w", 0.0, required: true);
                if (w <= tol)
                    throw new System.ArgumentException($"wall({elemId}).openings[{oi}].width must be > tolerance.");
                double u0;
                if (op["offset"] != null || op["u0"] != null)
                    u0 = ReadNum(op, "offset", "u0", 0.0);
                else if (op["center_offset"] != null)
                    u0 = ReadNum(op, "center_offset", null, 0.0) - 0.5 * w;
                else
                    throw new System.ArgumentException($"wall({elemId}).openings[{oi}] requires 'offset' (or 'center_offset').");

                double u1 = u0 + w;
                if (u0 < -tol || u1 > wallLen + tol)
                    throw new System.ArgumentException($"wall({elemId}).openings[{oi}] [{u0}, {u1}] exceeds wall length {wallLen}.");
                u0 = System.Math.Max(0.0, u0);
                u1 = System.Math.Min(wallLen, u1);
                if (u1 - u0 <= tol)
                    continue;

                string opKind = op["kind"] != null && !string.IsNullOrWhiteSpace((string)op["kind"])
                    ? ((string)op["kind"]).Trim().ToLowerInvariant()
                    : "door";
                double defaultSill = opKind == "window" ? 900.0 : 0.0;
                double sill = ReadNum(op, "sill", null, defaultSill);
                double head = ReadNum(op, "head", null, System.Math.Min(height, 2100.0));
                if (sill < -tol || head <= sill + tol || head > height + tol)
                    throw new System.ArgumentException($"wall({elemId}).openings[{oi}] invalid vertical range [{sill}, {head}] within wall height {height}.");
                sill = System.Math.Max(0.0, sill);
                head = System.Math.Min(height, head);
                string swing = op["swing"] != null ? ((string)op["swing"] ?? "").Trim().ToLowerInvariant() : (opKind == "door" ? "left" : "none");
                openings.Add((u0, u1, sill, head, opKind, swing));
            }
        }

        if (mode == "2d")
        {
            var cutGaps = new System.Collections.Generic.List<(double U0, double U1, double Sill, string OpKind, string Swing)>();
            foreach (var op in openings)
            {
                if (op.Sill <= tol || (op.Sill <= cutOffsetMm && op.Head >= cutOffsetMm))
                    cutGaps.Add((op.U0, op.U1, op.Sill, op.OpKind, op.Swing));
            }
            cutGaps.Sort((x, y) => x.U0.CompareTo(y.U0));

            var mergedGaps = new System.Collections.Generic.List<(double U0, double U1)>();
            foreach (var g in cutGaps)
            {
                if (mergedGaps.Count == 0 || g.U0 > mergedGaps[mergedGaps.Count - 1].U1 + tol)
                    mergedGaps.Add((g.U0, g.U1));
                else
                {
                    var last = mergedGaps[mergedGaps.Count - 1];
                    mergedGaps[mergedGaps.Count - 1] = (last.U0, System.Math.Max(last.U1, g.U1));
                }
            }

            double cursor = 0.0;
            var solidSpans = new System.Collections.Generic.List<(double S0, double S1)>();
            foreach (var g in mergedGaps)
            {
                if (g.U0 - cursor > tol)
                    solidSpans.Add((cursor, g.U0));
                cursor = System.Math.Max(cursor, g.U1);
            }
            if (wallLen - cursor > tol)
                solidSpans.Add((cursor, wallLen));

            foreach (var sp in solidSpans)
            {
                var rect = new Rhino.Geometry.Polyline(5)
                {
                    basePlane.PointAt(sp.S0, -halfT),
                    basePlane.PointAt(sp.S1, -halfT),
                    basePlane.PointAt(sp.S1, halfT),
                    basePlane.PointAt(sp.S0, halfT),
                    basePlane.PointAt(sp.S0, -halfT)
                };
                var id = doc.Objects.AddPolyline(rect, MakeAttrs(elemId, kind, layerIdx, spec));
                if (id != System.Guid.Empty) createdIds.Add(id);
            }

            foreach (var g in cutGaps)
            {
                double ow = g.U1 - g.U0;
                if (g.OpKind == "window" || g.Sill > tol)
                {
                    var l1 = new Rhino.Geometry.Line(basePlane.PointAt(g.U0, -halfT), basePlane.PointAt(g.U1, -halfT));
                    var l2 = new Rhino.Geometry.Line(basePlane.PointAt(g.U0, halfT), basePlane.PointAt(g.U1, halfT));
                    var lg = new Rhino.Geometry.Line(basePlane.PointAt(g.U0, 0.0), basePlane.PointAt(g.U1, 0.0));
                    foreach (var ln in new[] { l1, l2, lg })
                    {
                        var lid = doc.Objects.AddLine(ln, MakeAttrs(elemId, kind, layerIdx, spec, "window"));
                        if (lid != System.Guid.Empty) createdIds.Add(lid);
                    }
                }
                else if (g.OpKind == "door" && g.Swing != "none")
                {
                    double signY = g.Swing.Contains("right") || g.Swing.Contains("neg") ? -1.0 : 1.0;
                    double hingeU = g.Swing.Contains("end") ? g.U1 : g.U0;
                    double dirU = g.Swing.Contains("end") ? -1.0 : 1.0;
                    var hingePt = basePlane.PointAt(hingeU, 0.0);
                    var openTip = basePlane.PointAt(hingeU, signY * ow);
                    var closedTip = basePlane.PointAt(hingeU + dirU * ow, 0.0);
                    var midArc = basePlane.PointAt(hingeU + dirU * ow * 0.70710678, signY * ow * 0.70710678);

                    var leafId = doc.Objects.AddLine(new Rhino.Geometry.Line(hingePt, openTip), MakeAttrs(elemId, kind, layerIdx, spec, "door_leaf"));
                    if (leafId != System.Guid.Empty) createdIds.Add(leafId);
                    var arc = new Rhino.Geometry.Arc(openTip, midArc, closedTip);
                    if (arc.IsValid)
                    {
                        var arcId = doc.Objects.AddArc(arc, MakeAttrs(elemId, kind, layerIdx, spec, "door_swing"));
                        if (arcId != System.Guid.Empty) createdIds.Add(arcId);
                    }
                }
            }
        }
        else
        {
            var wallBox = new Rhino.Geometry.Box(
                basePlane,
                new Rhino.Geometry.Interval(0.0, wallLen),
                new Rhino.Geometry.Interval(-halfT, halfT),
                new Rhino.Geometry.Interval(0.0, height)
            ).ToBrep();

            var pieces = new System.Collections.Generic.List<Rhino.Geometry.Brep> { wallBox };
            double margin = System.Math.Max(5.0, tol * 20.0);
            foreach (var op in openings)
            {
                double uLow = op.U0 <= tol ? -margin : op.U0;
                double uHigh = op.U1 >= wallLen - tol ? wallLen + margin : op.U1;
                double zLow = op.Sill <= tol ? -margin : op.Sill;
                double zHigh = op.Head >= height - tol ? height + margin : op.Head;
                var cutter = new Rhino.Geometry.Box(
                    basePlane,
                    new Rhino.Geometry.Interval(uLow, uHigh),
                    new Rhino.Geometry.Interval(-halfT - margin, halfT + margin),
                    new Rhino.Geometry.Interval(zLow, zHigh)
                ).ToBrep();
                var cutterBox = cutter.GetBoundingBox(true);

                var nextPieces = new System.Collections.Generic.List<Rhino.Geometry.Brep>();
                foreach (var piece in pieces)
                {
                    var pBox = piece.GetBoundingBox(true);
                    bool disjoint = pBox.Max.X < cutterBox.Min.X - tol || pBox.Min.X > cutterBox.Max.X + tol ||
                                    pBox.Max.Y < cutterBox.Min.Y - tol || pBox.Min.Y > cutterBox.Max.Y + tol ||
                                    pBox.Max.Z < cutterBox.Min.Z - tol || pBox.Min.Z > cutterBox.Max.Z + tol;
                    if (disjoint)
                    {
                        nextPieces.Add(piece);
                        continue;
                    }
                    var diff = Rhino.Geometry.Brep.CreateBooleanDifference(new[] { piece }, new[] { cutter }, tol);
                    if (diff != null && diff.Length > 0)
                    {
                        foreach (var db in diff)
                        {
                            if (db != null && db.IsValid)
                                nextPieces.Add(db);
                        }
                    }
                }
                pieces = nextPieces;
            }

            foreach (var piece in pieces)
            {
                piece.MergeCoplanarFaces(tol);
                if (piece.SolidOrientation == Rhino.Geometry.BrepSolidOrientation.Inward)
                    piece.Flip();
                var bid = doc.Objects.AddBrep(piece, MakeAttrs(elemId, kind, layerIdx, spec));
                if (bid != System.Guid.Empty) createdIds.Add(bid);
            }
        }
    }
    else if (kind == "slab")
    {
        double z0 = ReadNum(spec, "z0", null, 0.0);
        double thickness = ReadNum(spec, "thickness", "t", 200.0);
        if (thickness <= tol)
            throw new System.ArgumentException($"slab({elemId}) thickness must be > tolerance.");

        Rhino.Geometry.Polyline outerPoly;
        JArray ptsArr = (spec["points"] as JArray) ?? (spec["boundary"] as JArray);
        if (ptsArr != null)
        {
            outerPoly = ReadClosedLoop2D(ptsArr, z0, $"slab({elemId}).points");
        }
        else if (spec["min"] != null && spec["max"] != null)
        {
            var mn = ReadPt2Or3(spec["min"], $"slab({elemId}).min");
            var mx = ReadPt2Or3(spec["max"], $"slab({elemId}).max");
            if (System.Math.Abs(mx[0] - mn[0]) <= tol || System.Math.Abs(mx[1] - mn[1]) <= tol)
                throw new System.ArgumentException($"slab({elemId}) min/max must span non-zero area.");
            outerPoly = new Rhino.Geometry.Polyline(5)
            {
                new Rhino.Geometry.Point3d(mn[0], mn[1], z0),
                new Rhino.Geometry.Point3d(mx[0], mn[1], z0),
                new Rhino.Geometry.Point3d(mx[0], mx[1], z0),
                new Rhino.Geometry.Point3d(mn[0], mx[1], z0),
                new Rhino.Geometry.Point3d(mn[0], mn[1], z0)
            };
        }
        else
        {
            throw new System.ArgumentException($"slab({elemId}) requires 'points' (or 'boundary') array or 'min'/'max'.");
        }

        var voidPolys = new System.Collections.Generic.List<Rhino.Geometry.Polyline>();
        if (spec["voids"] is JArray voidsArr)
        {
            for (int vi = 0; vi < voidsArr.Count; vi++)
            {
                voidPolys.Add(ReadClosedLoop2D(voidsArr[vi] as JArray, z0, $"slab({elemId}).voids[{vi}]"));
            }
        }

        if (mode == "2d")
        {
            var oid = doc.Objects.AddPolyline(outerPoly, MakeAttrs(elemId, kind, layerIdx, spec));
            if (oid != System.Guid.Empty) createdIds.Add(oid);
            foreach (var vp in voidPolys)
            {
                var vid = doc.Objects.AddPolyline(vp, MakeAttrs(elemId, kind, layerIdx, spec, "void"));
                if (vid != System.Guid.Empty) createdIds.Add(vid);
            }
        }
        else
        {
            var loops = new System.Collections.Generic.List<Rhino.Geometry.Curve> { new Rhino.Geometry.PolylineCurve(outerPoly) };
            foreach (var vp in voidPolys)
                loops.Add(new Rhino.Geometry.PolylineCurve(vp));

            var planars = Rhino.Geometry.Brep.CreatePlanarBreps(loops, tol);
            if (planars == null || planars.Length == 0)
                throw new System.InvalidOperationException($"slab({elemId}) failed to form planar Brep from boundary/voids.");

            foreach (var pl in planars)
            {
                if (pl == null || pl.Faces.Count == 0) continue;
                double signedOffset = pl.Faces[0].NormalAt(0.5, 0.5).Z >= 0.0 ? thickness : -thickness;
                var solid = Rhino.Geometry.Brep.CreateFromOffsetFace(pl.Faces[0], signedOffset, tol, false, true);
                if (solid == null || !solid.IsValid)
                    throw new System.InvalidOperationException($"slab({elemId}) extrusion failed.");
                solid.MergeCoplanarFaces(tol);
                if (solid.SolidOrientation == Rhino.Geometry.BrepSolidOrientation.Inward)
                    solid.Flip();
                var sid = doc.Objects.AddBrep(solid, MakeAttrs(elemId, kind, layerIdx, spec));
                if (sid != System.Guid.Empty) createdIds.Add(sid);
            }
        }
    }
    else if (kind == "column")
    {
        var c = ReadPt2Or3(spec["center"], $"column({elemId}).center");
        double z0 = spec["z0"] != null ? ReadNum(spec, "z0", null, 0.0) : (!double.IsNaN(c[2]) ? c[2] : 0.0);
        double height = ReadNum(spec, "height", "h", 3000.0);
        double rotDeg = ReadNum(spec, "rotation_deg", null, 0.0);
        double rotRad = Rhino.RhinoMath.ToRadians(rotDeg);
        var ux = new Rhino.Geometry.Vector3d(System.Math.Cos(rotRad), System.Math.Sin(rotRad), 0.0);
        var uy = new Rhino.Geometry.Vector3d(-ux.Y, ux.X, 0.0);
        var colPlane = new Rhino.Geometry.Plane(new Rhino.Geometry.Point3d(c[0], c[1], z0), ux, uy);

        bool isCircle = spec["radius"] != null || spec["r"] != null;
        if (isCircle)
        {
            double r = ReadNum(spec, "radius", "r", 200.0);
            if (r <= tol || height <= tol)
                throw new System.ArgumentException($"column({elemId}) radius and height must be > tolerance.");
            var circle = new Rhino.Geometry.Circle(colPlane, r);
            if (mode == "2d")
            {
                var cid = doc.Objects.AddCircle(circle, MakeAttrs(elemId, kind, layerIdx, spec));
                if (cid != System.Guid.Empty) createdIds.Add(cid);
            }
            else
            {
                var cyl = new Rhino.Geometry.Cylinder(circle, height).ToBrep(true, true);
                var cid = doc.Objects.AddBrep(cyl, MakeAttrs(elemId, kind, layerIdx, spec));
                if (cid != System.Guid.Empty) createdIds.Add(cid);
            }
        }
        else
        {
            double w = ReadNum(spec, "width", "w", 400.0);
            double d = ReadNum(spec, "depth", "d", w);
            if (w <= tol || d <= tol || height <= tol)
                throw new System.ArgumentException($"column({elemId}) width, depth, and height must be > tolerance.");
            if (mode == "2d")
            {
                var rect = new Rhino.Geometry.Polyline(5)
                {
                    colPlane.PointAt(-0.5 * w, -0.5 * d),
                    colPlane.PointAt(0.5 * w, -0.5 * d),
                    colPlane.PointAt(0.5 * w, 0.5 * d),
                    colPlane.PointAt(-0.5 * w, 0.5 * d),
                    colPlane.PointAt(-0.5 * w, -0.5 * d)
                };
                var cid = doc.Objects.AddPolyline(rect, MakeAttrs(elemId, kind, layerIdx, spec));
                if (cid != System.Guid.Empty) createdIds.Add(cid);
            }
            else
            {
                var box = new Rhino.Geometry.Box(
                    colPlane,
                    new Rhino.Geometry.Interval(-0.5 * w, 0.5 * w),
                    new Rhino.Geometry.Interval(-0.5 * d, 0.5 * d),
                    new Rhino.Geometry.Interval(0.0, height)
                ).ToBrep();
                var cid = doc.Objects.AddBrep(box, MakeAttrs(elemId, kind, layerIdx, spec));
                if (cid != System.Guid.Empty) createdIds.Add(cid);
            }
        }
    }
    else
    {
        throw new System.ArgumentException($"Unsupported element kind '{kind}' on id '{elemId}' (supported: wall, slab, column).");
    }

    totalCreatedObjects += createdIds.Count;
    bakedResults.Add(new JObject
    {
        ["id"] = elemId,
        ["kind"] = kind,
        ["object_ids"] = new JArray(createdIds.ConvertAll(g => g.ToString("D")))
    });
}

doc.Views.Redraw();
result_json = new JObject
{
    ["batch_id"] = batchId,
    ["mode"] = mode,
    ["default_layer_path"] = doc.Layers[defaultLayerIndex].FullPath,
    ["deleted_prev_count"] = deletedPrevCount,
    ["baked_element_count"] = bakedResults.Count,
    ["created_object_count"] = totalCreatedObjects,
    ["elements"] = bakedResults
}.ToString(Formatting.None);
