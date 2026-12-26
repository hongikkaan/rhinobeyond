// Preset: clipping/create_clipping_plane.cs
// Runs inside RhinoBeyond RhinoCode C# statement-body wrapper (doc, result_json, JObject, JArray, Formatting are in scope).
var p = JObject.Parse(/*__PRESET_PARAMS_JSON__*/"{}");

string cpName = (string)p["name"];
if (string.IsNullOrWhiteSpace(cpName))
    throw new System.ArgumentException("name is required.");

double[] ReadVec(string key, double[] fallback = null)
{
    var tok = p[key] as JArray;
    if (tok == null)
    {
        if (fallback != null) return fallback;
        throw new System.ArgumentException($"{key} must be a [x, y, z] array.");
    }
    if (tok.Count != 3)
        throw new System.ArgumentException($"{key} must have exactly 3 numbers.");
    return new[] { (double)tok[0], (double)tok[1], (double)tok[2] };
}

var o = ReadVec("origin");
var xa = ReadVec("xaxis");
var ya = ReadVec("yaxis");

var origin = new Rhino.Geometry.Point3d(o[0], o[1], o[2]);
var xaxis = new Rhino.Geometry.Vector3d(xa[0], xa[1], xa[2]);
var yaxis = new Rhino.Geometry.Vector3d(ya[0], ya[1], ya[2]);
if (!xaxis.Unitize() || !yaxis.Unitize())
    throw new System.ArgumentException("xaxis and yaxis must be non-zero vectors.");

var plane = new Rhino.Geometry.Plane(origin, xaxis, yaxis);
if (!plane.IsValid)
    throw new System.ArgumentException("Invalid clipping plane axes.");

double widthMm = p["width_mm"] != null ? (double)p["width_mm"] : 5000.0;
double heightMm = p["height_mm"] != null ? (double)p["height_mm"] : 5000.0;
if (!double.IsFinite(widthMm) || widthMm <= 0 || !double.IsFinite(heightMm) || heightMm <= 0)
    throw new System.ArgumentException("width_mm and height_mm must be positive finite numbers.");

string layerPath = p["layer_path"] != null && !string.IsNullOrWhiteSpace((string)p["layer_path"])
    ? ((string)p["layer_path"]).Trim()
    : "D::Clipping";

int EnsureLayer(string fullPath)
{
    int existing = doc.Layers.FindByFullPath(fullPath, -1);
    if (existing >= 0) return existing;
    var parts = fullPath.Split(new[] { "::" }, System.StringSplitOptions.RemoveEmptyEntries);
    System.Guid parentId = System.Guid.Empty;
    string running = "";
    int idx = -1;
    foreach (var part in parts)
    {
        running = string.IsNullOrEmpty(running) ? part : running + "::" + part;
        idx = doc.Layers.FindByFullPath(running, -1);
        if (idx < 0)
        {
            var layer = new Rhino.DocObjects.Layer { Name = part, ParentLayerId = parentId };
            idx = doc.Layers.Add(layer);
            if (idx < 0)
                throw new System.InvalidOperationException($"Could not create layer '{running}'.");
        }
        parentId = doc.Layers[idx].Id;
    }
    return idx;
}

int layerIndex = EnsureLayer(layerPath);

var vpIds = new System.Collections.Generic.List<System.Guid>();
if (p["viewport_ids"] is JArray vpArr)
{
    foreach (var item in vpArr)
    {
        if (System.Guid.TryParse((string)item, out var gid) && gid != System.Guid.Empty)
            vpIds.Add(gid);
    }
}
if (vpIds.Count == 0 && doc.Views.ActiveView?.ActiveViewport != null)
{
    vpIds.Add(doc.Views.ActiveView.ActiveViewport.Id);
}

var attrs = new Rhino.DocObjects.ObjectAttributes
{
    Name = cpName.Trim(),
    LayerIndex = layerIndex
};

System.Guid cpId = doc.Objects.AddClippingPlane(plane, widthMm, heightMm, vpIds, attrs);
if (cpId == System.Guid.Empty)
    throw new System.InvalidOperationException("Rhino could not create the clipping plane.");

result_json = new JObject
{
    ["clipping_plane_id"] = cpId.ToString("D"),
    ["name"] = cpName.Trim(),
    ["layer_path"] = doc.Layers[layerIndex].FullPath,
    ["origin"] = new JArray(plane.Origin.X, plane.Origin.Y, plane.Origin.Z),
    ["normal"] = new JArray(plane.Normal.X, plane.Normal.Y, plane.Normal.Z),
    ["viewport_ids"] = new JArray(vpIds.ConvertAll(g => g.ToString("D")))
}.ToString(Formatting.None);
