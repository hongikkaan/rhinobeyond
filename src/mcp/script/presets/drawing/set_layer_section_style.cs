// Preset: drawing/set_layer_section_style.cs
// Runs inside RhinoBeyond RhinoCode C# statement-body wrapper (doc, result_json, JObject, JArray, Formatting are in scope).
var p = JObject.Parse(/*__PRESET_PARAMS_JSON__*/"{}");

string layerPath = (string)p["layer_path"];
if (string.IsNullOrWhiteSpace(layerPath))
    throw new System.ArgumentException("layer_path is required.");
layerPath = layerPath.Trim();

int layerIndex = doc.Layers.FindByFullPath(layerPath, -1);
if (layerIndex < 0)
    throw new System.ArgumentException($"Layer not found: {layerPath}");

var layer = doc.Layers[layerIndex];
if (layer == null || layer.IsDeleted)
    throw new System.ArgumentException($"Layer is deleted or unavailable: {layerPath}");
if (layer.IsReference)
    throw new System.InvalidOperationException($"Cannot modify SectionStyle of a Worksession reference layer: {layerPath}");

string hatchPatternName = p["hatch_pattern"] != null ? ((string)p["hatch_pattern"] ?? "").Trim() : "Solid";
double hatchScale = p["hatch_scale"] != null ? (double)p["hatch_scale"] : 1.0;
double hatchRotationDeg = p["hatch_rotation_deg"] != null ? (double)p["hatch_rotation_deg"] : 0.0;
if (!double.IsFinite(hatchScale) || hatchScale <= 0)
    throw new System.ArgumentException("hatch_scale must be a positive finite number.");
if (!double.IsFinite(hatchRotationDeg))
    throw new System.ArgumentException("hatch_rotation_deg must be a finite number.");

var existing = layer.GetCustomSectionStyle();
var ss = existing != null ? new Rhino.DocObjects.SectionStyle(existing) : new Rhino.DocObjects.SectionStyle();

string hatchSource = "none";
if (string.IsNullOrEmpty(hatchPatternName) || string.Equals(hatchPatternName, "None", System.StringComparison.OrdinalIgnoreCase))
{
    ss.HatchIndex = -1;
}
else
{
    var pattern = doc.HatchPatterns.FindName(hatchPatternName);
    if (pattern != null)
    {
        hatchSource = "document";
    }
    else
    {
        Rhino.DocObjects.HatchPattern builtIn = null;
        if (string.Equals(hatchPatternName, "Solid", System.StringComparison.OrdinalIgnoreCase))
            builtIn = Rhino.DocObjects.HatchPattern.Defaults.Solid;
        else if (string.Equals(hatchPatternName, "Hatch1", System.StringComparison.OrdinalIgnoreCase))
            builtIn = Rhino.DocObjects.HatchPattern.Defaults.Hatch1;
        else if (string.Equals(hatchPatternName, "Hatch2", System.StringComparison.OrdinalIgnoreCase))
            builtIn = Rhino.DocObjects.HatchPattern.Defaults.Hatch2;
        else if (string.Equals(hatchPatternName, "Hatch3", System.StringComparison.OrdinalIgnoreCase))
            builtIn = Rhino.DocObjects.HatchPattern.Defaults.Hatch3;
        else if (string.Equals(hatchPatternName, "Dash", System.StringComparison.OrdinalIgnoreCase))
            builtIn = Rhino.DocObjects.HatchPattern.Defaults.Dash;
        else if (string.Equals(hatchPatternName, "Grid", System.StringComparison.OrdinalIgnoreCase))
            builtIn = Rhino.DocObjects.HatchPattern.Defaults.Grid;
        else if (string.Equals(hatchPatternName, "Grid60", System.StringComparison.OrdinalIgnoreCase))
            builtIn = Rhino.DocObjects.HatchPattern.Defaults.Grid60;
        else if (string.Equals(hatchPatternName, "Plus", System.StringComparison.OrdinalIgnoreCase))
            builtIn = Rhino.DocObjects.HatchPattern.Defaults.Plus;
        else if (string.Equals(hatchPatternName, "Squares", System.StringComparison.OrdinalIgnoreCase))
            builtIn = Rhino.DocObjects.HatchPattern.Defaults.Squares;

        if (builtIn != null)
        {
            int added = doc.HatchPatterns.Add(builtIn);
            if (added < 0)
                throw new System.InvalidOperationException($"Could not create default hatch pattern: {hatchPatternName}");
            pattern = doc.HatchPatterns[added];
            hatchSource = "rhino_default";
        }
        else
        {
            string patDir = p["default_pat_dir"] != null ? ((string)p["default_pat_dir"] ?? "").Trim() : "";
            if (string.IsNullOrEmpty(patDir))
                patDir = (/*__DEFAULT_PAT_DIR_JSON__*/"" ?? "").Trim();
            if (!string.IsNullOrEmpty(patDir) && System.IO.Directory.Exists(patDir))
            {
                var patFiles = System.IO.Directory.GetFiles(patDir, "*.pat");
                System.Array.Sort(patFiles, System.StringComparer.OrdinalIgnoreCase);
                foreach (var patFile in patFiles)
                {
                    var loaded = Rhino.DocObjects.HatchPattern.ReadFromFile(patFile, true);
                    if (loaded == null) continue;
                    foreach (var candidate in loaded)
                    {
                        if (candidate != null && !string.IsNullOrWhiteSpace(candidate.Name) &&
                            string.Equals(candidate.Name, hatchPatternName, System.StringComparison.OrdinalIgnoreCase))
                        {
                            int added = doc.HatchPatterns.Add(candidate);
                            if (added < 0)
                                throw new System.InvalidOperationException($"Could not add local hatch pattern '{candidate.Name}' from '{patFile}'.");
                            pattern = doc.HatchPatterns[added];
                            hatchSource = "bundled_pat";
                            break;
                        }
                    }
                    if (pattern != null) break;
                }
            }
            if (pattern == null)
                throw new System.ArgumentException($"Hatch pattern not found in document, Rhino defaults, or local .pat library: {hatchPatternName}");
        }
    }
    ss.HatchIndex = pattern.Index;
}

ss.HatchScale = hatchScale;
ss.HatchRotationRadians = hatchRotationDeg * System.Math.PI / 180.0;

if (p["boundary_width_scale"] != null)
{
    double bws = (double)p["boundary_width_scale"];
    if (!double.IsFinite(bws) || bws <= 0)
        throw new System.ArgumentException("boundary_width_scale must be a positive finite number.");
    ss.BoundaryWidthScale = bws;
}

if (p["background_fill"] != null && p["background_fill"].Type == JTokenType.String)
{
    string fillMode = ((string)p["background_fill"]).Trim();
    if (string.Equals(fillMode, "None", System.StringComparison.OrdinalIgnoreCase))
        ss.BackgroundFillMode = Rhino.DocObjects.SectionBackgroundFillMode.None;
    else if (string.Equals(fillMode, "SolidColor", System.StringComparison.OrdinalIgnoreCase))
        ss.BackgroundFillMode = Rhino.DocObjects.SectionBackgroundFillMode.SolidColor;
    else if (string.Equals(fillMode, "Viewport", System.StringComparison.OrdinalIgnoreCase))
        ss.BackgroundFillMode = Rhino.DocObjects.SectionBackgroundFillMode.Viewport;
    else
        throw new System.ArgumentException("background_fill must be None, SolidColor, or Viewport.");
}

var updated = new Rhino.DocObjects.Layer();
updated.CopyAttributesFrom(layer);
updated.Name = layer.Name;
updated.ParentLayerId = layer.ParentLayerId;
updated.SetCustomSectionStyle(ss);
if (!doc.Layers.Modify(updated, layer.Id, true))
    throw new System.InvalidOperationException($"Could not modify layer '{layerPath}'.");

var verifiedLayer = doc.Layers.FindIndex(layerIndex);
var verifiedSs = verifiedLayer?.GetCustomSectionStyle();
if (verifiedSs == null)
    throw new System.InvalidOperationException($"SectionStyle did not persist on layer '{layerPath}'.");
string verifiedPattern = (verifiedSs != null && verifiedSs.HatchIndex >= 0 && verifiedSs.HatchIndex < doc.HatchPatterns.Count)
    ? doc.HatchPatterns[verifiedSs.HatchIndex]?.Name
    : "None";

result_json = new JObject
{
    ["layer_path"] = verifiedLayer?.FullPath ?? layerPath,
    ["hatch_index"] = verifiedSs?.HatchIndex ?? -1,
    ["hatch_pattern"] = verifiedPattern,
    ["hatch_source"] = hatchSource,
    ["hatch_scale"] = verifiedSs?.HatchScale,
    ["hatch_rotation_deg"] = verifiedSs != null ? verifiedSs.HatchRotationRadians * 180.0 / System.Math.PI : (double?)null,
    ["boundary_width_scale"] = verifiedSs?.BoundaryWidthScale,
    ["background_fill"] = verifiedSs?.BackgroundFillMode.ToString()
}.ToString(Formatting.None);
