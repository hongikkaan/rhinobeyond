using System;
using System.Globalization;

namespace RhinoBeyondBridge;

// Read-only compatibility boundary for tags embedded in existing 3dm files.
// Writers use the standard key or the current product name exclusively.
internal static class ModelKeyReader
{
#if SCENE_DISPLAY_FIXTURE
    internal static string SceneNames(Func<string, string> read, string desired)
    {
        var previous = read("Almond.SceneNames");
        var current = read("RhinoBeyond.SceneNames");
        if (previous != null && (previous != desired || (current != null && current != previous)))
            throw new ArgumentException("Resolve previous Scene names before updating the display.");
        return current ?? previous;
    }
#endif

    internal static string AssetId(Func<string, string> read) =>
        Unique(read, "asset_id", "RhinoBeyond.AssetId", "rhinobeyond.asset_id", "Almond.AssetId", "almond.asset_id");

    internal static string Section(Func<string, string> read) =>
        Unique(read, "section", "RhinoBeyond.Section", "Almond.Section");

    internal static string Release(Func<string, string> read) =>
        Unique(read, "release", "RhinoBeyond.Release", "Almond.Release");

    internal static bool Material(string value, string id) =>
        String.Equals(value, "RHINOBEYOND::" + id, StringComparison.OrdinalIgnoreCase) ||
        String.Equals(value, "ALMOND::" + id, StringComparison.OrdinalIgnoreCase);

    internal static string PreviousBlock(string name) =>
        name.StartsWith("RHINOBEYOND::", StringComparison.Ordinal)
            ? "ALMOND::" + name.Substring("RHINOBEYOND::".Length) : null;

    private static string Unique(Func<string, string> read, params string[] keys)
    {
        string result = null;
        foreach (string key in keys)
        {
            var text = read(key)?.Trim();
            if (String.IsNullOrEmpty(text)) continue;
            if (result != null && !String.Equals(result, text, StringComparison.Ordinal))
                throw new ArgumentException("Conflicting model metadata for " + keys[0] + " and " + key);
            result = text;
        }
        return result;
    }

    internal static double Scale(Func<string, string> read)
    {
        double? scale = null;
        bool invalid = false;
        foreach (var key in new[] { "scale", "RhinoBeyond.UniformScale", "Almond.UniformScale" })
        {
            var text = read(key);
            if (String.IsNullOrWhiteSpace(text)) continue;
            if (!Double.TryParse(text, NumberStyles.Float, CultureInfo.InvariantCulture, out var value) ||
                !Double.IsFinite(value) || value <= 0)
            {
                invalid = true;
                continue;
            }
            if (scale.HasValue && scale.Value != value)
                throw new ArgumentException("Conflicting model scale in " + key);
            scale = value;
        }
        if (invalid && scale.HasValue)
            throw new ArgumentException("Conflicting valid and invalid model scales.");
        // An absent or unusable standalone scale has always meant unit scale.
        return scale ?? 1.0;
    }
}
