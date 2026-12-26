// Preset: drawing/set_layer_state.cs
// Runs inside RhinoBeyond RhinoCode C# statement-body wrapper (doc, result_json, JObject, JArray, Formatting are in scope).
var p = JObject.Parse(/*__PRESET_PARAMS_JSON__*/"{}");

var specs = p["layers"] as JArray;
if (specs == null || specs.Count == 0)
    throw new System.ArgumentException("layers must be a nonempty array.");

var results = new JArray();
for (int i = 0; i < specs.Count; i++)
{
    var spec = specs[i] as JObject;
    if (spec == null) throw new System.ArgumentException($"layers[{i}] must be an object.");
    string layerPath = spec["layer_path"] != null ? ((string)spec["layer_path"] ?? "").Trim() : "";
    if (string.IsNullOrEmpty(layerPath)) throw new System.ArgumentException($"layers[{i}].layer_path is required.");

    int rootIdx = doc.Layers.FindByFullPath(layerPath, -1);
    if (rootIdx < 0) throw new System.ArgumentException($"Layer not found: {layerPath}");

    bool hasVisible = spec["visible"] != null && spec["visible"].Type == JTokenType.Boolean;
    bool hasLocked = spec["locked"] != null && spec["locked"].Type == JTokenType.Boolean;
    bool includeChildren = spec["include_children"] != null && (bool)spec["include_children"];
    if (!hasVisible && !hasLocked)
        throw new System.ArgumentException($"layers[{i}] must specify visible and/or locked boolean.");

    var targets = new System.Collections.Generic.List<int> { rootIdx };
    if (includeChildren)
    {
        var queue = new System.Collections.Generic.Queue<System.Guid>();
        queue.Enqueue(doc.Layers[rootIdx].Id);
        while (queue.Count > 0)
        {
            var pid = queue.Dequeue();
            for (int li = 0; li < doc.Layers.Count; li++)
            {
                var lyr = doc.Layers[li];
                if (lyr != null && !lyr.IsDeleted && lyr.ParentLayerId == pid)
                {
                    targets.Add(li);
                    queue.Enqueue(lyr.Id);
                }
            }
        }
    }

    int modified = 0;
    foreach (int idx in targets)
    {
        var layer = doc.Layers[idx];
        if (layer == null || layer.IsDeleted) continue;
        if (layer.IsReference)
            throw new System.InvalidOperationException($"Cannot modify Worksession reference layer: {layer.FullPath}");
        bool changed = false;
        if (hasVisible)
        {
            bool targetVis = (bool)spec["visible"];
            if (layer.IsVisible != targetVis)
            {
                layer.IsVisible = targetVis;
                changed = true;
            }
        }
        if (hasLocked)
        {
            bool targetLock = (bool)spec["locked"];
            if (layer.IsLocked != targetLock)
            {
                layer.IsLocked = targetLock;
                changed = true;
            }
        }
        if (changed)
        {
            layer.CommitChanges();
            modified++;
        }
        var verified = doc.Layers.FindIndex(idx);
        results.Add(new JObject
        {
            ["layer_path"] = verified?.FullPath ?? layer.FullPath,
            ["visible"] = verified?.IsVisible,
            ["locked"] = verified?.IsLocked,
            ["modified"] = changed
        });
    }
}

doc.Views.Redraw();
result_json = new JObject
{
    ["updated_layers"] = results.Count,
    ["layers"] = results
}.ToString(Formatting.None);
