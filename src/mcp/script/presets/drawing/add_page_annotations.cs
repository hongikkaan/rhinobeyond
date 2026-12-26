// Preset: drawing/add_page_annotations.cs
// Runs inside RhinoBeyond RhinoCode C# statement-body wrapper (doc, result_json, JObject, JArray, Formatting are in scope).
var p = JObject.Parse(/*__PRESET_PARAMS_JSON__*/"{}");

string layoutName = p["layout_name"] != null ? ((string)p["layout_name"] ?? "").Trim() : "";
string layoutIdText = p["layout_id"] != null ? ((string)p["layout_id"] ?? "").Trim() : "";
if (string.IsNullOrEmpty(layoutName) && string.IsNullOrEmpty(layoutIdText))
    throw new System.ArgumentException("layout_name or layout_id is required.");

Rhino.Display.RhinoPageView targetPage = null;
var pages = doc.Views.GetPageViews() ?? new Rhino.Display.RhinoPageView[0];
if (!string.IsNullOrEmpty(layoutIdText))
{
    if (!System.Guid.TryParse(layoutIdText, out var lid))
        throw new System.ArgumentException($"Invalid layout_id: {layoutIdText}");
    foreach (var pv in pages)
    {
        if (pv.MainViewport.Id == lid || pv.ActiveViewportID == lid) { targetPage = pv; break; }
    }
}
if (targetPage == null && !string.IsNullOrEmpty(layoutName))
{
    foreach (var pv in pages)
    {
        if (string.Equals(pv.PageName, layoutName, System.StringComparison.OrdinalIgnoreCase)) { targetPage = pv; break; }
    }
}
if (targetPage == null)
    throw new System.ArgumentException($"Layout not found: {(!string.IsNullOrEmpty(layoutName) ? layoutName : layoutIdText)}");

string layerPath = p["layer_path"] != null ? ((string)p["layer_path"] ?? "").Trim() : "D::Text";
if (string.IsNullOrEmpty(layerPath)) layerPath = "D::Text";

int layerIndex = doc.Layers.FindByFullPath(layerPath, -1);
if (layerIndex < 0)
{
    var parts = layerPath.Split(new[] { "::" }, System.StringSplitOptions.RemoveEmptyEntries);
    System.Guid parentId = System.Guid.Empty;
    foreach (var part in parts)
    {
        int found = -1;
        for (int i = 0; i < doc.Layers.Count; i++)
        {
            var lyr = doc.Layers[i];
            if (lyr != null && !lyr.IsDeleted && !lyr.IsReference && lyr.ParentLayerId == parentId &&
                string.Equals(lyr.Name, part, System.StringComparison.OrdinalIgnoreCase))
            {
                found = i;
                break;
            }
        }
        if (found < 0)
        {
            var created = new Rhino.DocObjects.Layer { Name = part, ParentLayerId = parentId };
            found = doc.Layers.Add(created);
            if (found < 0) throw new System.InvalidOperationException($"Could not create layer segment '{part}' in '{layerPath}'.");
        }
        parentId = doc.Layers[found].Id;
        layerIndex = found;
    }
}

var items = p["items"] as JArray;
if (items == null || items.Count == 0)
    throw new System.ArgumentException("items must be a nonempty array.");

var createdIds = new JArray();
double pageScale = Rhino.RhinoMath.UnitScale(Rhino.UnitSystem.Millimeters, doc.PageUnitSystem);

for (int idx = 0; idx < items.Count; idx++)
{
    var item = items[idx] as JObject;
    if (item == null) throw new System.ArgumentException($"items[{idx}] must be an object.");
    string kind = ((string)item["type"] ?? "text").Trim().ToLowerInvariant();
    var attrs = new Rhino.DocObjects.ObjectAttributes
    {
        LayerIndex = layerIndex,
        Space = Rhino.DocObjects.ActiveSpace.PageSpace,
        ViewportId = targetPage.MainViewport.Id
    };
    if (item["name"] != null) attrs.Name = (string)item["name"];

    if (kind == "text")
    {
        string text = (string)item["text"] ?? "";
        if (string.IsNullOrWhiteSpace(text)) throw new System.ArgumentException($"items[{idx}].text is required.");
        var ptArr = item["position_mm"] as JArray;
        if (ptArr == null || ptArr.Count < 2) throw new System.ArgumentException($"items[{idx}].position_mm [x, y] is required.");
        double heightMm = item["height_mm"] != null ? (double)item["height_mm"] : 2.5;
        var origin = new Rhino.Geometry.Point3d((double)ptArr[0] * pageScale, (double)ptArr[1] * pageScale, 0.0);
        var plane = new Rhino.Geometry.Plane(origin, Rhino.Geometry.Vector3d.XAxis, Rhino.Geometry.Vector3d.YAxis);
        var te = new Rhino.Geometry.TextEntity
        {
            PlainText = text,
            Plane = plane,
            TextHeight = heightMm * pageScale,
            Justification = Rhino.Geometry.TextJustification.BottomLeft
        };
        var gid = doc.Objects.AddText(te, attrs);
        if (gid == System.Guid.Empty) throw new System.InvalidOperationException($"Failed to add text items[{idx}].");
        createdIds.Add(gid.ToString());
    }
    else if (kind == "leader")
    {
        string text = (string)item["text"] ?? "";
        var ptsArr = item["points_mm"] as JArray;
        if (ptsArr == null || ptsArr.Count < 2) throw new System.ArgumentException($"items[{idx}].points_mm needs at least 2 [x, y] points.");
        var pts = new System.Collections.Generic.List<Rhino.Geometry.Point3d>();
        foreach (var ptTok in ptsArr)
        {
            var xy = ptTok as JArray;
            if (xy == null || xy.Count < 2) throw new System.ArgumentException($"items[{idx}].points_mm entries must be [x, y].");
            pts.Add(new Rhino.Geometry.Point3d((double)xy[0] * pageScale, (double)xy[1] * pageScale, 0.0));
        }
        var dimStyle = doc.DimStyles.Current;
        var leader = Rhino.Geometry.Leader.Create(text, Rhino.Geometry.Plane.WorldXY, dimStyle, pts);
        if (leader == null) throw new System.InvalidOperationException($"Could not build leader items[{idx}].");
        if (item["height_mm"] != null) leader.TextHeight = (double)item["height_mm"] * pageScale;
        var gid = doc.Objects.AddLeader(leader, attrs);
        if (gid == System.Guid.Empty) throw new System.InvalidOperationException($"Failed to add leader items[{idx}].");
        createdIds.Add(gid.ToString());
    }
    else if (kind == "scale_bar")
    {
        var ptArr = item["position_mm"] as JArray;
        if (ptArr == null || ptArr.Count < 2) throw new System.ArgumentException($"items[{idx}].position_mm [x, y] is required.");
        double lengthMm = item["length_mm"] != null ? (double)item["length_mm"] : 50.0;
        double barHeightMm = item["bar_height_mm"] != null ? (double)item["bar_height_mm"] : 1.5;
        int segments = item["segments"] != null ? (int)item["segments"] : 5;
        if (segments < 1) segments = 1;
        double x0 = (double)ptArr[0] * pageScale;
        double y0 = (double)ptArr[1] * pageScale;
        double segW = (lengthMm / segments) * pageScale;
        double h = barHeightMm * pageScale;
        for (int s = 0; s < segments; s++)
        {
            double sx = x0 + s * segW;
            var corners = new[]
            {
                new Rhino.Geometry.Point3d(sx, y0, 0),
                new Rhino.Geometry.Point3d(sx + segW, y0, 0),
                new Rhino.Geometry.Point3d(sx + segW, y0 + h, 0),
                new Rhino.Geometry.Point3d(sx, y0 + h, 0),
                new Rhino.Geometry.Point3d(sx, y0, 0)
            };
            var crv = new Rhino.Geometry.PolylineCurve(corners);
            var gid = doc.Objects.AddCurve(crv, attrs);
            if (gid != System.Guid.Empty) createdIds.Add(gid.ToString());
        }
        if (item["label"] != null && !string.IsNullOrWhiteSpace((string)item["label"]))
        {
            double labelH = item["height_mm"] != null ? (double)item["height_mm"] : 2.0;
            var plane = new Rhino.Geometry.Plane(new Rhino.Geometry.Point3d(x0, y0 + h + 0.8 * pageScale, 0), Rhino.Geometry.Vector3d.XAxis, Rhino.Geometry.Vector3d.YAxis);
            var te = new Rhino.Geometry.TextEntity { PlainText = (string)item["label"], Plane = plane, TextHeight = labelH * pageScale, Justification = Rhino.Geometry.TextJustification.BottomLeft };
            var gid = doc.Objects.AddText(te, attrs);
            if (gid != System.Guid.Empty) createdIds.Add(gid.ToString());
        }
    }
    else
    {
        throw new System.ArgumentException($"Unsupported annotation type '{kind}' at items[{idx}]. Use text, leader, or scale_bar.");
    }
}

doc.Views.Redraw();
result_json = new JObject
{
    ["layout_name"] = targetPage.PageName,
    ["layout_id"] = targetPage.MainViewport.Id.ToString(),
    ["layer_path"] = doc.Layers[layerIndex].FullPath,
    ["created_count"] = createdIds.Count,
    ["created_ids"] = createdIds
}.ToString(Formatting.None);
