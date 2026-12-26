using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;

namespace RhinoBeyondBridge
{
    /// <summary>
    /// Attaches reference .3dm files to the active document's Worksession without modal RDK dialogs.
    /// </summary>
    public static class WorksessionAttachment
    {
        private static readonly HashSet<string> AllowedFields = new HashSet<string>(StringComparer.Ordinal)
        {
            "type", "file_paths", "expected_model_path"
        };

        public static JObject Handle(RhinoDoc doc, JObject request)
        {
            bool started = false;
            try
            {
                if (request == null || request.Properties().Any(p => !AllowedFields.Contains(p.Name)))
                    return Reject("invalid_arguments", "Unexpected field in attach_worksession_references request.", false);

                if (doc == null || RhinoDoc.ActiveDoc == null ||
                    doc.RuntimeSerialNumber != RhinoDoc.ActiveDoc.RuntimeSerialNumber)
                    return Reject("no_active_document", "The bound document is not active.", false);

                if (doc.IsHeadless || String.IsNullOrWhiteSpace(doc.Path))
                    return Reject("unsaved_document", "Worksession attachment requires a saved active document.", false);

                if (doc.IsReadOnly)
                    return Reject("read_only_document", "The bound document is read-only.", false);

                var expectedToken = request["expected_model_path"];
                if (expectedToken == null || expectedToken.Type != JTokenType.String ||
                    String.IsNullOrWhiteSpace((string)expectedToken) || !Path.IsPathRooted((string)expectedToken))
                    return Reject("invalid_arguments", "expected_model_path must be a rooted path.", false);

                string activePath = Path.GetFullPath(doc.Path);
                if (!String.Equals(activePath, Path.GetFullPath((string)expectedToken), StringComparison.OrdinalIgnoreCase))
                    return Reject("document_mismatch", "The active document differs from expected_model_path.", false);

                JObject editing = EditingContext.Observe(doc);
                if (editing["stable"]?.Type != JTokenType.Boolean || !(bool)editing["stable"] ||
                    (string)editing["mode"] != "model")
                {
                    var reply = Reject("editing_context_unstable", "Finish active commands or editing contexts before attaching worksession references.", false);
                    reply["editing"] = editing;
                    return reply;
                }

                if (!(request["file_paths"] is JArray filePathsToken) || filePathsToken.Count == 0)
                    return Reject("invalid_arguments", "file_paths must be a nonempty array of rooted .3dm paths.", false);

                var targets = new List<string>();
                var seenTargets = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
                foreach (var item in filePathsToken)
                {
                    if (item.Type != JTokenType.String || String.IsNullOrWhiteSpace((string)item))
                        return Reject("invalid_arguments", "Each file_paths entry must be a nonempty path string.", false);
                    string raw = (string)item;
                    if (!Path.IsPathRooted(raw))
                        return Reject("invalid_arguments", $"Worksession attachment path must be rooted: {raw}", false);
                    string normalized = Path.GetFullPath(raw);
                    if (!String.Equals(Path.GetExtension(normalized), ".3dm", StringComparison.OrdinalIgnoreCase))
                        return Reject("invalid_arguments", $"Worksession attachment must be a .3dm file: {raw}", false);
                    if (seenTargets.Add(normalized))
                        targets.Add(normalized);
                }

                RenderDialogGuard.SuppressMissingSupportPrompts();

                var worksession = doc.Worksession;
                if (worksession?.Document?.RuntimeSerialNumber != doc.RuntimeSerialNumber)
                    return Reject("worksession_unavailable", "Rhino did not return the active document's Worksession.", false);

                var attachedBefore = ReadAttachedSet(worksession);
                var alreadyAttached = new List<string>();
                var missingOnDisk = new List<string>();
                var toAttach = new List<string>();

                foreach (string target in targets)
                {
                    if (String.Equals(target, activePath, StringComparison.OrdinalIgnoreCase))
                        continue;
                    if (attachedBefore.Contains(target))
                    {
                        alreadyAttached.Add(target);
                        continue;
                    }
                    if (!File.Exists(target))
                    {
                        missingOnDisk.Add(target);
                        continue;
                    }
                    toAttach.Add(target);
                }

                foreach (string target in toAttach)
                {
                    started = true;
                    string escaped = target.Replace("\"", "\"\"");
                    RhinoApp.RunScript($"_-Worksession _Attach \"{escaped}\" _Enter", false);
                }

                var attachedAfter = ReadAttachedSet(doc.Worksession);
                var attached = new List<string>();
                var failed = new List<string>();
                foreach (string target in toAttach)
                {
                    if (attachedAfter.Contains(target))
                        attached.Add(target);
                    else
                        failed.Add(target);
                }

                if (attached.Count > 0)
                    doc.Views.Redraw();

                var warnings = new JArray();
                JToken worksessionFiles = WorksessionObservation.Read(doc, warnings);

                bool hasErrors = failed.Count > 0 || missingOnDisk.Count > 0;
                string mutationState = attached.Count > 0
                    ? (hasErrors ? "partial" : "completed")
                    : (started ? "unknown" : "not_started");

                var response = new JObject
                {
                    ["status"] = hasErrors ? "error" : "success",
                    ["attached"] = new JArray(attached),
                    ["already_attached"] = new JArray(alreadyAttached),
                    ["missing_on_disk"] = new JArray(missingOnDisk),
                    ["failed"] = new JArray(failed),
                    ["worksession_files"] = worksessionFiles,
                    ["mutation_state"] = mutationState
                };

                if (hasErrors)
                {
                    response["error_code"] = failed.Count > 0 ? "worksession_attach_failed" : "worksession_files_missing";
                    response["message"] = BuildErrorMessage(attached.Count, failed, missingOnDisk);
                }
                if (warnings.Count > 0)
                    response["warnings"] = warnings;

                return response;
            }
            catch (Exception ex)
            {
                var reply = Reject("worksession_attach_error", ex.Message, started);
                reply["requires_reconciliation"] = started;
                return reply;
            }
        }

        private static HashSet<string> ReadAttachedSet(Rhino.DocObjects.Worksession worksession)
        {
            var set = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var paths = worksession?.ModelPaths;
            if (paths == null)
                return set;
            foreach (var path in paths)
            {
                if (!String.IsNullOrWhiteSpace(path) && Path.IsPathRooted(path))
                    set.Add(Path.GetFullPath(path));
            }
            return set;
        }

        private static string BuildErrorMessage(int attachedCount, List<string> failed, List<string> missing)
        {
            var parts = new List<string>();
            if (missing.Count > 0)
                parts.Add($"Missing worksession file(s): {String.Join(", ", missing)}");
            if (failed.Count > 0)
                parts.Add($"Rhino did not attach: {String.Join(", ", failed)}");
            if (attachedCount > 0)
                parts.Add($"{attachedCount} file(s) attached before failure.");
            return String.Join(" ", parts);
        }

        private static JObject Reject(string code, string message, bool started) => new JObject
        {
            ["status"] = "error",
            ["error_code"] = code,
            ["message"] = message,
            ["attached"] = new JArray(),
            ["already_attached"] = new JArray(),
            ["missing_on_disk"] = new JArray(),
            ["failed"] = new JArray(),
            ["worksession_files"] = JValue.CreateNull(),
            ["mutation_state"] = started ? "unknown" : "not_started"
        };
    }
}
