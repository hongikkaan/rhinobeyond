using System;
using System.Collections.Generic;
using System.IO;
using Newtonsoft.Json;
using Rhino;
using Rhino.DocObjects;

namespace RhinoAlmondBridge
{
    internal sealed class DrawingHatches
    {
        private readonly string _libraryRoot;

        internal DrawingHatches(string libraryRoot)
        {
            _libraryRoot = Path.GetFullPath(libraryRoot);
        }

        internal HatchPatternImportResult Import(RhinoDoc doc, string filePath)
        {
            var result = new HatchPatternImportResult
            {
                Status = "error",
                Patterns = new List<string>()
            };

            if (string.IsNullOrWhiteSpace(filePath))
            {
                result.Message = "Hatch pattern file path is required.";
                return result;
            }
            string fullPath = Path.GetFullPath(filePath);
            string rootWithSeparator = _libraryRoot.TrimEnd(
                Path.DirectorySeparatorChar,
                Path.AltDirectorySeparatorChar
            ) + Path.DirectorySeparatorChar;
            if (!fullPath.StartsWith(rootWithSeparator, StringComparison.OrdinalIgnoreCase))
            {
                result.Message = "Hatch pattern file is outside its configured library.";
                return result;
            }
            if (!string.Equals(Path.GetExtension(fullPath), ".pat", StringComparison.OrdinalIgnoreCase))
            {
                result.Message = "Only .pat hatch definition files are supported.";
                return result;
            }
            if (!File.Exists(fullPath))
            {
                result.Message = "Hatch pattern file does not exist.";
                return result;
            }

            if (doc == null)
            {
                result.Message = "No active Rhino document.";
                return result;
            }

            try
            {
                HatchPattern[] patterns = HatchPattern.ReadFromFile(fullPath, true);
                if (patterns == null || patterns.Length == 0)
                {
                    result.Message = "No hatch patterns were found in the file.";
                    return result;
                }
                int added = 0;
                foreach (var pattern in patterns)
                {
                    if (pattern == null || string.IsNullOrWhiteSpace(pattern.Name))
                    {
                        continue;
                    }

                    if (doc.HatchPatterns.FindName(pattern.Name) == null)
                    {
                        if (doc.HatchPatterns.Add(pattern) < 0)
                        {
                            continue;
                        }
                        added++;
                    }
                    result.Patterns.Add(pattern.Name);
                }
                result.Status = "success";
                result.Message = $"Imported {added} new hatch patterns ({result.Patterns.Count} available).";
                return result;
            }
            catch (Exception ex)
            {
                result.Message = ex.Message;
                result.ErrorTrace = ex.ToString();
                return result;
            }
        }
    }

    public class HatchPatternImportResult
    {
        [JsonProperty("status")]
        public string Status { get; set; }

        [JsonProperty("message")]
        public string Message { get; set; }

        [JsonProperty("patterns")]
        public List<string> Patterns { get; set; }

        [JsonProperty("error_trace")]
        public string ErrorTrace { get; set; }
    }
}
