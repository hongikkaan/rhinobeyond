using Rhino;

namespace RhinoBeyondBridge;

// Consumed on the UI thread by the placement command that owns Undo.
internal sealed class PlacementRequest(RhinoDoc document, string id, bool drag, bool light)
{
    bool consumed;
    internal string Id { get; } = id;
    internal bool Drag { get; } = drag;
    internal bool Light { get; } = light;

    internal bool TryConsume(RhinoDoc current)
    {
        if (consumed || !ReferenceEquals(current, document)) return false;
        consumed = true;
        return true;
    }
}
