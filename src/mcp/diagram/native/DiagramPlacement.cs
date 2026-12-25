namespace RhinoAlmondBridge
{
    internal static class DiagramPlacement
    {
        // Keep the established layer, block names and instance metadata on existing drawings.
        internal static FurnitureAssetManager ForLibrary(string root) =>
            FurnitureAssetManager.ForDrawingLibrary(root, "diagram asset", ".dwg", ".dxf", ".svg");
    }
}
