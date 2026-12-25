using System;
using Rhino.DocObjects;

namespace RhinoAlmondBridge
{
    internal enum PlacementAssetKind { Drawing, Model }

    internal readonly record struct PlacementDestination(ActiveSpace Space, Guid LayoutId)
    {
        internal static PlacementDestination Resolve(string space, string layout, PlacementAssetKind kind, Func<Guid, bool> isLayout)
        {
            if (space == nameof(ActiveSpace.ModelSpace) && layout == null)
            {
                return new PlacementDestination(ActiveSpace.ModelSpace, Guid.Empty);
            }
            if (space != nameof(ActiveSpace.PageSpace))
            {
                throw new ArgumentException("Select ModelSpace without layout_id or PageSpace with layout_id.");
            }
            if (kind == PlacementAssetKind.Model)
            {
                throw new ArgumentException("Place 3D model assets in ModelSpace only.");
            }
            if (!Guid.TryParseExact(layout, "D", out var id) || id == Guid.Empty || !isLayout(id))
            {
                throw new ArgumentException("layout_id must identify a Layout MainViewport in this document.");
            }
            return new PlacementDestination(ActiveSpace.PageSpace, id);
        }

        internal void Apply(ObjectAttributes attributes)
        {
            attributes.Space = Space;
            attributes.ViewportId = LayoutId;
        }

        internal PlacementDestination ReadBack(ObjectAttributes attributes)
        {
            // Confirm the stored attributes instead of echoing the requested destination.
            if (attributes == null || new PlacementDestination(attributes.Space, attributes.ViewportId) != this)
            {
                throw new InvalidOperationException("Rhino did not retain the instance destination. Inspect the placed object before retrying.");
            }
            return new PlacementDestination(attributes.Space, attributes.ViewportId);
        }
    }
}
