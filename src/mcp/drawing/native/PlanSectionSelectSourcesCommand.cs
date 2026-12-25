using System;
using System.Collections.Generic;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.Commands;
using Rhino.DocObjects;
using Rhino.Input;
using Rhino.Input.Custom;

namespace RhinoAlmondBridge
{
    public sealed class PlanSectionSelectSourcesCommand : Command
    {
        public override string EnglishName => "PlanSectionSelectSources";

        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            if (doc == null)
                return Result.Failure;

            var selected = doc.Objects.GetSelectedObjects(false, false)
                .Where(o => o != null && !o.IsDeleted && !o.IsInstanceDefinitionGeometry)
                .ToArray();

            if (selected.Length == 0)
            {
                using var getter = new GetObject();
                getter.SetCommandPrompt("Select PlanSection 2D drawing objects");
                getter.EnablePreSelect(true, true);
                getter.SubObjectSelect = false;
                var outcome = getter.GetMultiple(1, 0);
                if (outcome != GetResult.Object)
                    return getter.CommandResult();
                selected = getter.Objects()
                    .Select(objRef => objRef.Object())
                    .Where(o => o != null && !o.IsDeleted && !o.IsInstanceDefinitionGeometry)
                    .ToArray();
            }

            if (selected.Length == 0)
            {
                RhinoApp.WriteLine("PlanSectionSelectSources: No drawing objects selected.");
                return Result.Nothing;
            }

            var resolution = PlanSectionSources.Resolve(doc, selected);
            if (resolution.TotalSourcePaths == 0)
            {
                RhinoApp.WriteLine($"PlanSectionSelectSources: No ps:sources metadata found on {selected.Length} selected object(s).");
                return Result.Nothing;
            }

            if (resolution.LiveObjects.Count > 0)
            {
                doc.Objects.UnselectAll();
                foreach (var source in resolution.LiveObjects)
                    source.Select(true, true, true, false, false, false);
                doc.Views.Redraw();
            }

            RhinoApp.WriteLine(
                $"PlanSectionSelectSources: Selected {resolution.LiveObjects.Count} 3D source object(s) " +
                $"from {selected.Length} drawing object(s); missing={resolution.MissingIds.Count}.");
            return Result.Success;
        }
    }

    public static class PlanSectionSources
    {
        private const string SourcesKey = "ps:sources";

        internal sealed class Resolution
        {
            public int TotalSourcePaths;
            public readonly List<RhinoObject> LiveObjects = new List<RhinoObject>();
            public readonly Dictionary<Guid, HashSet<string>> PathsBySourceId = new Dictionary<Guid, HashSet<string>>();
            public readonly HashSet<string> MissingIds = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        }

        public static JObject Handle(RhinoDoc doc, JObject request)
        {
            try
            {
                if (request == null)
                    throw new ArgumentException("A resolve_plan_section_sources request is required.");
                ObjectObservation.ValidateDocument(doc, request);

                var ids = ObjectObservation.ReadIds(request["object_ids"], 4096, true);
                bool select = false;
                if (request["select"] != null)
                {
                    if (request["select"].Type != JTokenType.Boolean)
                        throw new ArgumentException("select must be a boolean.");
                    select = (bool)request["select"];
                }

                var drawingObjects = new List<RhinoObject>(ids.Length);
                var notFound = new List<string>();
                foreach (var id in ids)
                {
                    var obj = doc.Objects.FindId(id);
                    if (obj == null || obj.IsDeleted || obj.IsInstanceDefinitionGeometry)
                        notFound.Add(id.ToString("D"));
                    else
                        drawingObjects.Add(obj);
                }
                if (notFound.Count > 0)
                    return Error("object_not_found", "Drawing object_ids were not found in the bound document: " + string.Join(", ", notFound));

                var resolution = Resolve(doc, drawingObjects);
                bool selectedApplied = false;
                if (select && resolution.LiveObjects.Count > 0)
                {
                    if (doc.IsHeadless || RhinoDoc.ActiveDoc?.RuntimeSerialNumber != doc.RuntimeSerialNumber)
                        throw new InvalidOperationException("Selecting source objects requires the active non-headless document.");
                    if (Command.InCommand() || doc.UndoRecordingIsActive || doc.UndoActive || doc.RedoActive)
                        throw new InvalidOperationException("Finish the current command or Undo/Redo operation before changing selection.");

                    doc.Objects.UnselectAll();
                    foreach (var source in resolution.LiveObjects)
                    {
                        if (source.Select(true, true, true, false, false, false) == 0)
                            throw new InvalidOperationException($"Rhino could not select source object {source.Id:D}.");
                    }
                    doc.Views.Redraw();
                    selectedApplied = true;
                }

                var sortedLive = resolution.LiveObjects.OrderBy(o => o.Id).ToArray();
                var sourceRows = new JArray();
                var sourceIds = new JArray();
                foreach (var src in sortedLive)
                {
                    string guidText = src.Id.ToString("D");
                    sourceIds.Add(guidText);
                    var layer = doc.Layers.FindIndex(src.Attributes.LayerIndex);
                    var paths = resolution.PathsBySourceId[src.Id].OrderBy(p => p, StringComparer.Ordinal).ToArray();
                    sourceRows.Add(new JObject
                    {
                        ["object_id"] = guidText,
                        ["name"] = src.Name ?? string.Empty,
                        ["layer_path"] = layer?.FullPath ?? string.Empty,
                        ["source_paths"] = new JArray(paths),
                    });
                }

                var missingArray = new JArray(resolution.MissingIds.OrderBy(s => s, StringComparer.OrdinalIgnoreCase));
                return new JObject
                {
                    ["status"] = "success",
                    ["drawing_object_count"] = drawingObjects.Count,
                    ["source_object_ids"] = sourceIds,
                    ["sources"] = sourceRows,
                    ["missing_source_ids"] = missingArray,
                    ["selected"] = selectedApplied,
                };
            }
            catch (ArgumentException ex)
            {
                return Error("invalid_arguments", ex.Message);
            }
            catch (InvalidOperationException ex)
            {
                return Error("plan_section_sources_error", ex.Message);
            }
            catch (Exception ex)
            {
                return Error("plan_section_sources_error", ex.Message);
            }
        }

        internal static Resolution Resolve(RhinoDoc doc, IEnumerable<RhinoObject> drawingObjects)
        {
            var resolution = new Resolution();
            var liveById = new Dictionary<Guid, RhinoObject>();

            foreach (var obj in drawingObjects)
            {
                foreach (var rawPath in ReadSourcePaths(obj.Attributes))
                {
                    if (string.IsNullOrWhiteSpace(rawPath))
                        continue;
                    resolution.TotalSourcePaths++;
                    string trimmed = rawPath.Trim();
                    string rootToken = trimmed.Split('/')[0].Trim();
                    if (!Guid.TryParse(rootToken, out var rootId) || rootId == Guid.Empty)
                    {
                        resolution.MissingIds.Add(trimmed);
                        continue;
                    }

                    if (!liveById.TryGetValue(rootId, out var found))
                    {
                        var candidate = doc.Objects.FindId(rootId);
                        if (candidate != null && !candidate.IsDeleted && !candidate.IsInstanceDefinitionGeometry &&
                            candidate.Attributes.Space == ActiveSpace.ModelSpace)
                        {
                            found = candidate;
                            liveById[rootId] = found;
                            resolution.LiveObjects.Add(found);
                        }
                    }

                    if (found != null)
                    {
                        if (!resolution.PathsBySourceId.TryGetValue(found.Id, out var pathSet))
                        {
                            pathSet = new HashSet<string>(StringComparer.Ordinal);
                            resolution.PathsBySourceId[found.Id] = pathSet;
                        }
                        pathSet.Add(trimmed);
                    }
                    else
                    {
                        resolution.MissingIds.Add(rootId.ToString("D"));
                    }
                }
            }
            return resolution;
        }

        internal static IEnumerable<string> ReadSourcePaths(ObjectAttributes attributes)
        {
            if (attributes == null)
                return Array.Empty<string>();

            var dictionary = ObjectObservation.ExistingDictionary(attributes);
            if (dictionary != null && dictionary.TryGetValue(SourcesKey, out var stored) && stored != null)
            {
                if (stored is string single)
                    return new[] { single };
                if (stored is IEnumerable<string> many)
                    return many.ToArray();
            }

            // Legacy fallback for drawings generated before ps:sources moved to UserDictionary.
            string legacy = attributes.GetUserString(SourcesKey);
            if (!string.IsNullOrWhiteSpace(legacy))
            {
                try
                {
                    if (JToken.Parse(legacy) is JArray array)
                        return array.Where(t => t.Type == JTokenType.String).Select(t => (string)t).ToArray();
                }
                catch
                {
                    // Ignore malformed legacy UserText.
                }
            }
            return Array.Empty<string>();
        }

        private static JObject Error(string code, string message) => new JObject
        {
            ["status"] = "error",
            ["error_code"] = code,
            ["message"] = message,
        };
    }
}
