using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Rhino.DocObjects;
using Rhino.FileIO;

namespace RhinoAlmondBridge
{
    // Capture each occurrence and definition member separately before moving any object.
    internal sealed class AssetLayerVisibility
    {
        private sealed record State(HashSet<Guid> Views, Guid ViewportId, bool Member, bool Locked);
        private readonly HashSet<Guid> views;
        private readonly Dictionary<Guid, State> objects = new();

        internal AssetLayerVisibility(File3dm model)
        {
            views = model.AllViews.Concat(model.AllNamedViews).Select(view => view.Viewport.Id)
                .Concat(model.Objects.Select(item => item.Attributes.ViewportId)).ToHashSet();
            views.Add(Guid.Empty); // Model visibility outside a specifically saved view.

            var byLayer = new Dictionary<int, HashSet<Guid>>();
            var hidden = new HashSet<Guid>();
            foreach (var item in model.Objects)
            {
                var attr = item.Attributes;
                if (!byLayer.TryGetValue(attr.LayerIndex, out var visible))
                {
                    var layer = model.AllLayers.FindIndex(attr.LayerIndex);
                    visible = ReadLayerViews(model, layer, views);
                    byLayer.Add(attr.LayerIndex, visible);
                }
                if (!attr.Visible || attr.Mode == ObjectMode.Hidden)
                {
                    visible = hidden;
                }
                else if (attr.ViewportId != Guid.Empty)
                {
                    visible = visible.Contains(attr.ViewportId) ? new HashSet<Guid> { attr.ViewportId } : hidden;
                }
                objects.Add(item.Id, new State(visible, attr.ViewportId, attr.IsInstanceDefinitionObject,
                    attr.Mode == ObjectMode.Locked));
            }
        }

        private static HashSet<Guid> ReadLayerViews(File3dm model, Layer layer, HashSet<Guid> views)
        {
            var visible = new HashSet<Guid>(views);
            var visited = new HashSet<Guid>();
            while (layer != null && visited.Add(layer.Id))
            {
                if (!layer.IsVisible || !layer.ModelIsVisible)
                {
                    visible.Clear();
                }
                else
                {
                    visible.RemoveWhere(id => id != Guid.Empty && !layer.PerViewportIsVisible(id));
                }
                if (layer.ParentLayerId == Guid.Empty)
                {
                    return visible;
                }
                layer = model.AllLayers.FindId(layer.ParentLayerId);
            }
            throw new ArgumentException("Missing or cyclic source layer in the asset.");
        }

        private (HashSet<Guid> On, HashSet<Guid> Off) RequiredViews()
        {
            // A single layer can share one view profile. Hidden objects need no layer overrides.
            var requiredOn = new HashSet<Guid>();
            var requiredOff = new HashSet<Guid>();
            foreach (var state in objects.Values.Where(state => state.Views.Count > 0).Distinct())
            {
                requiredOn.UnionWith(state.Views);
                if (state.ViewportId == Guid.Empty)
                {
                    requiredOff.UnionWith(views.Except(state.Views));
                }
            }
            if (requiredOn.Overlaps(requiredOff))
            {
                throw new ArgumentException("Objects require different visibility in the same saved viewport; ASSETS::3D cannot preserve both.");
            }

            // Locked and hidden are exclusive modes. Keep the shared layer off wherever a
            // layer-hidden, locked object would otherwise become visible.
            foreach (var (id, state) in objects)
            {
                if (!state.Locked || state.Views.Count > 0)
                {
                    continue;
                }
                IEnumerable<Guid> scope = state.ViewportId == Guid.Empty ? views : new[] { state.ViewportId };
                if (requiredOn.Overlaps(scope))
                {
                    throw new ArgumentException("Hiding the locked object on ASSETS::3D would remove its lock: " + id);
                }
                requiredOff.UnionWith(scope);
            }

            return (requiredOn, requiredOff);
        }

        internal bool MoveTo(File3dm model, Layer parent, Layer target)
        {
            var (requiredOn, requiredOff) = RequiredViews();
            var before = ReadLayerViews(model, target, views);
            bool changed = !requiredOn.IsSubsetOf(before) || requiredOff.Overlaps(before);
            if (changed && requiredOff.Contains(Guid.Empty))
            {
                target.ModelIsVisible = false;
                target.ModelPersistentVisibility = false;
            }
            else if (changed)
            {
                // The global and Model On switches gate every model viewport, including children.
                foreach (var layer in new[] { parent, target })
                {
                    if (!layer.IsVisible) { layer.IsVisible = true; }
                    if (!layer.ModelIsVisible) { layer.ModelIsVisible = true; }
                }
                foreach (var id in requiredOn.Where(id => id != Guid.Empty))
                {
                    if (!parent.PerViewportIsVisible(id)) { parent.SetPerViewportVisible(id, true); }
                    if (!target.PerViewportIsVisible(id)) { target.SetPerViewportVisible(id, true); }
                }
                foreach (var id in requiredOff.Where(id => id != Guid.Empty))
                {
                    target.SetPerViewportVisible(id, false);
                }
            }

            var destination = ReadLayerViews(model, target, views);
            foreach (var item in model.Objects)
            {
                var state = objects[item.Id];
                var attr = item.Attributes;
                bool couldShow = state.ViewportId == Guid.Empty ? destination.Count > 0 : destination.Contains(state.ViewportId);
                if (state.Views.Count == 0 && couldShow && attr.Visible)
                {
                    attr.Visible = false; // openNURBS keeps definition members in definition mode.
                    changed = true;
                }
                if (attr.LayerIndex != target.Index)
                {
                    attr.LayerIndex = target.Index;
                    changed = true;
                }
            }
            return changed;
        }

        internal void Verify(File3dm model)
        {
            var actual = new AssetLayerVisibility(model);
            foreach (var (id, expected) in objects)
            {
                if (!actual.objects.TryGetValue(id, out var found) || found.Member != expected.Member || found.Locked != expected.Locked ||
                    found.ViewportId != expected.ViewportId || !found.Views.SetEquals(expected.Views))
                {
                    throw new IOException("The normalized 3DM changed the visibility or block membership of object " + id);
                }
            }
        }
    }
}
