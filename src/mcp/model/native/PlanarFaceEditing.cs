using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using Newtonsoft.Json.Linq;
using Rhino;
using Rhino.DocObjects;
using Rhino.Geometry;

namespace RhinoAlmondBridge
{
    /// <summary>Bounded planar-face extension using ScriptExecutor's existing Undo scope.</summary>
    public static class PlanarFaceEditing
    {
        private static readonly Type SharedDictionaryType = typeof(Rhino.DocObjects.Custom.UserDictionary).Assembly
            .GetType("Rhino.DocObjects.Custom.SharedUserDictionary", throwOnError: true);
        // ON_UserStringList class ID from OpenNURBS opennurbs_userdata.cpp.
        private static readonly Guid UserStringListId = new Guid("CE28DE29-F4C5-4FAA-A50A-C3A6849B6329");

        private const int MaxEdits = 32;
        private const string StaleFace =
            "이전 상태에서 조회한 면을 입력해 이 항목을 적용하지 않았습니다. 조작할 면을 다시 조회하세요.";
        private const string PreparationFailed = "face_edit_batch_preparation_failed";
        private const string StaleBatch = "face_edit_batch_stale";
        private const string ReplacementFailed = "face_edit_batch_replace_failed";

        private enum PreparePolicy { Stop, Skip }

        private sealed class PreparedEdit : IDisposable
        {
            internal Guid Id;
            internal uint BeforeCrc;
            internal uint AfterCrc;
            internal Brep Replacement;
            public void Dispose() => Replacement?.Dispose();
        }

        private static void ValidateTarget(RhinoDoc doc, JObject request)
        {
            string expected = (string)request["expected_model_path"];
            if (doc == null || String.IsNullOrWhiteSpace(doc.Path) || String.IsNullOrWhiteSpace(expected) ||
                !Path.IsPathRooted(expected) || !String.Equals(Path.GetFullPath(doc.Path),
                    Path.GetFullPath(expected), StringComparison.OrdinalIgnoreCase))
                throw new ArgumentException("The face-edit target differs from the bound model.");
            if (doc.IsReadOnly) throw new ArgumentException("The bound document is read-only.");
            var editor = EditingContext.Observe(doc);
            if (editor["stable"]?.Type != JTokenType.Boolean || !(bool)editor["stable"] || (string)editor["mode"] != "model")
                throw new ArgumentException("The active editor's Replace/Undo/save/cancel contract is not yet verified for face edits. Working-object observation alone does not authorize document-level replacement.");
        }

        public static JObject HandleBatch(RhinoDoc doc, JObject request)
        {
            bool started = false;
            try
            {
                // Check the bound document before opening our own Undo record.
                ValidateTarget(doc, request);
                if (request["stop_on_prepare_error"]?.Type != JTokenType.Boolean)
                {
                    throw new ArgumentException("An explicit stop_on_prepare_error boolean is required.");
                }
                var policy = (bool)request["stop_on_prepare_error"] ? PreparePolicy.Stop : PreparePolicy.Skip;
                if (!(request["edits"] is JArray edits) || edits.Count < 1 || edits.Count > MaxEdits ||
                    edits.Any(item => !(item is JObject)))
                {
                    throw new ArgumentException($"edits must contain 1..{MaxEdits} face-edit objects.");
                }

                var ids = new HashSet<Guid>();
                foreach (JObject item in edits)
                {
                    if (!Guid.TryParse((string)item["object_id"], out var id) || id == Guid.Empty || !ids.Add(id))
                    {
                        throw new ArgumentException("Each batch item must target a distinct nonempty object GUID.");
                    }
                    if (item.Properties().Any(p => p.Name != "object_id" && p.Name != "face_index" &&
                        p.Name != "expected_geometry_crc" && p.Name != "translation"))
                    {
                        throw new ArgumentException("Batch items accept object_id, face_index, expected_geometry_crc and translation only.");
                    }
                }

                var response = JObject.FromObject(new ScriptExecutor().ExecuteAction(doc, () =>
                {
                    started = true;
                    return ApplyBatch(doc, edits, policy);
                }));
                if ((string)response["status"] != "success" || response["result_error"] != null)
                {
                    response["mutation_state"] = started ? "unknown" : "not_started";
                }
                else if ((string)response["result"]?["error_code"] is string errorCode)
                {
                    response["status"] = "error";
                    response["error_code"] = errorCode;
                }
                return response;
            }
            catch (Exception error)
            {
                return new JObject {
                    ["status"] = "error", ["error_code"] = "face_edit_batch_error", ["message"] = error.Message,
                    ["mutation_state"] = started ? "unknown" : "not_started"
                };
            }
        }

        private static object ApplyBatch(RhinoDoc doc, JArray edits, PreparePolicy policy)
        {
            var prepared = new PreparedEdit[edits.Count];
            var items = edits.Select(item => new Dictionary<string, object> {
                ["object_id"] = Guid.Parse((string)item["object_id"]).ToString("D"), ["status"] = "not_attempted",
                ["reason"] = "다른 항목의 실패로 이 객체의 교체를 시도하지 않았습니다."
            }).ToArray();
            string errorCode = null;

            try
            {
                for (int i = 0; i < edits.Count; i++)
                {
                    try
                    {
                        prepared[i] = Prepare(doc, (JObject)edits[i]);
                    }
                    catch (Exception error)
                    {
                        items[i]["status"] = "rejected";
                        items[i]["reason"] = error.Message;
                        errorCode = PreparationFailed;
                        if (policy == PreparePolicy.Stop)
                        {
                            return new { error_code = errorCode, items };
                        }
                    }
                }

                // Check all original CRCs before the first write, including those prepared earlier.
                for (int i = 0; i < prepared.Length; i++)
                {
                    var edit = prepared[i];
                    if (edit == null || CurrentCrc(doc, edit.Id) == edit.BeforeCrc)
                    {
                        continue;
                    }
                    edit.Dispose();
                    prepared[i] = null;
                    items[i]["status"] = "rejected";
                    items[i]["reason"] = StaleFace;
                    errorCode ??= StaleBatch;
                    if (policy == PreparePolicy.Stop)
                    {
                        return new { error_code = errorCode, items };
                    }
                }

                for (int i = 0; i < prepared.Length; i++)
                {
                    var edit = prepared[i];
                    if (edit == null)
                    {
                        continue;
                    }
                    // A preceding replacement can run Rhino callbacks. Recheck immediately before each write.
                    if (CurrentCrc(doc, edit.Id) != edit.BeforeCrc)
                    {
                        items[i]["status"] = "rejected";
                        items[i]["reason"] = StaleFace;
                        errorCode = ReplacementFailed;
                        break;
                    }
                    if (!ReplaceOne(doc, edit, items[i]))
                    {
                        errorCode = ReplacementFailed;
                        break;
                    }
                }
                return new { error_code = errorCode, items };
            }
            finally
            {
                foreach (var edit in prepared)
                {
                    edit?.Dispose();
                }
            }
        }

        private static uint? CurrentCrc(RhinoDoc doc, Guid id)
        {
            return doc.Objects.FindId(id)?.Geometry?.DataCRC(0);
        }

        private static bool ReplaceOne(RhinoDoc doc, PreparedEdit edit, Dictionary<string, object> item)
        {
            // Confirm against the document, even when the replace call throws or reports failure.
            string reason = "Rhino에서 객체 교체를 확인하지 못했습니다.";
            try
            {
                if (!doc.Objects.Replace(edit.Id, edit.Replacement))
                {
                    reason = "Rhino가 대상 Brep을 교체하지 못했습니다.";
                }
            }
            catch (Exception error)
            {
                reason = error.Message;
            }

            uint? crc = null;
            try
            {
                crc = CurrentCrc(doc, edit.Id);
            }
            catch (Exception error)
            {
                reason = error.Message;
            }
            if (crc == edit.AfterCrc)
            {
                item["status"] = "applied";
                item["edited"] = true;
                item["previous_geometry_crc"] = edit.BeforeCrc;
                item["geometry_crc"] = edit.AfterCrc;
                item.Remove("reason");
                return true;
            }

            item["status"] = crc == edit.BeforeCrc ? "failed" : "unknown";
            item["reason"] = reason;
            return false;
        }

        private static PreparedEdit Prepare(RhinoDoc doc, JObject request)
        {
            Guid id;
            if (!Guid.TryParse((string)request["object_id"], out id) || id == Guid.Empty)
                throw new ArgumentException("A current model-space object GUID is required.");
            var faceValue = request["face_index"];
            var crcValue = request["expected_geometry_crc"];
            if (faceValue?.Type != JTokenType.Integer || (long)faceValue < 0 || (long)faceValue > Int32.MaxValue ||
                crcValue?.Type != JTokenType.Integer || (long)crcValue < 0 || (long)crcValue > UInt32.MaxValue)
                throw new ArgumentException("A nonnegative face index and uint32 geometry CRC are required.");
            int faceIndex = (int)faceValue;
            uint expectedCrc = (uint)crcValue;
            var values = request["translation"] as JArray;
            if (values == null || values.Count != 3)
                throw new ArgumentException("translation needs three finite document-unit coordinates.");
            foreach (var value in values)
                if ((value.Type != JTokenType.Integer && value.Type != JTokenType.Float) || !Finite((double)value))
                    throw new ArgumentException("translation needs three finite document-unit coordinates.");
            var translation = new Vector3d((double)values[0], (double)values[1], (double)values[2]);
            double tolerance = doc.ModelAbsoluteTolerance;
            if (!Finite(tolerance) || tolerance <= 0 || !translation.IsValid ||
                !Finite(translation.Length) || translation.Length <= tolerance)
                throw new ArgumentException("Face translation must exceed the document's positive absolute tolerance.");

            var obj = doc.Objects.FindId(id);
            if (obj == null || obj.IsDeleted || obj.IsReference || obj.IsInstanceDefinitionGeometry || obj.IsLocked ||
                obj.Attributes.Space != ActiveSpace.ModelSpace)
                throw new ArgumentException("The target must be an editable top-level model-space Brep.");
            RequireUnlockedLayer(doc, obj.Attributes.LayerIndex);
            var original = obj.Geometry as Brep;
            if (original == null)
                throw new ArgumentException("Planar face editing accepts a Brep, not a converted extrusion or block definition.");
            uint beforeCrc = original.DataCRC(0);
            if (beforeCrc != expectedCrc)
            {
                throw new ArgumentException(StaleFace);
            }
            // Count includes native user data that .NET enumeration may expose only as null.
            // Reject unhandled payloads before duplication could silently discard them.
            var dictionary = (original.UserData.Find(SharedDictionaryType) as
                Rhino.DocObjects.Custom.UserDictionary)?.Dictionary;
            int supportedData = (dictionary == null ? 0 : 1) + (original.UserData.Contains(UserStringListId) ? 1 : 0);
            if (original.UserData.Count != supportedData)
            {
                throw new ArgumentException("This face edit cannot preserve custom geometry user data; the original was not edited.");
            }
            RequireSolid(original, "The original");
            if (faceIndex >= original.Faces.Count)
                throw new ArgumentException("face_index is outside the current Brep's face collection.");
            Plane plane;
            if (!original.Faces[faceIndex].TryGetPlane(out plane, tolerance))
                throw new ArgumentException("The selected face must be planar.");
            foreach (int adjacent in original.Faces[faceIndex].AdjacentFaces())
                if (!original.Faces[adjacent].IsPlanar(tolerance))
                    throw new ArgumentException("Every face adjacent to the selected face must be planar.");
            if (Math.Abs(Vector3d.Multiply(plane.Normal, translation)) <= tolerance)
                throw new ArgumentException("Translation must move the selected plane by more than the document tolerance.");
            VerifyVolume(original);
            using (var working = original.DuplicateBrep())
            {
                if (working == null) throw new InvalidOperationException("Could not duplicate the target Brep.");
                var replacement = working.PushPullExtend(faceIndex, Transform.Translation(translation), tolerance);
                try
                {
                    if (replacement == null)
                        throw new InvalidOperationException("Rhino could not extend this planar face. The original is unchanged.");
                    RequireSolid(replacement, "The edited");
                    if (replacement.SolidOrientation != original.SolidOrientation)
                        throw new InvalidOperationException("The face edit changed the solid orientation.");
                    VerifyVolume(replacement);
                    if (GeometryBase.GeometryEquals(original, replacement))
                        throw new InvalidOperationException("The face edit produced no geometry change.");
                    // CommonObject.UserDictionary attaches a dictionary when absent. Read only the
                    // existing source user data; attaching to the detached replacement is safe.
                    if (dictionary != null)
                        replacement.UserDictionary.ReplaceContentsWith(dictionary.Clone());
                    var userStrings = original.GetUserStrings();
                    if (userStrings != null)
                        foreach (string key in userStrings.AllKeys)
                            if (!replacement.SetUserString(key, userStrings[key]))
                                throw new InvalidOperationException("Could not preserve the geometry user strings.");
                    uint afterCrc = replacement.DataCRC(0);
                    if (afterCrc == beforeCrc)
                        throw new InvalidOperationException("The face edit produced no distinguishable geometry change.");
                    if (CurrentCrc(doc, id) != expectedCrc)
                    {
                        throw new InvalidOperationException(StaleFace);
                    }
                    // Replace retains the object GUID and all attributes, including group membership.
                    return new PreparedEdit { Id = id, BeforeCrc = beforeCrc, AfterCrc = afterCrc, Replacement = replacement };
                }
                catch { replacement?.Dispose(); throw; }
            }
        }

        private static bool Finite(double value) => !Double.IsNaN(value) && !Double.IsInfinity(value);

        private static void RequireUnlockedLayer(RhinoDoc doc, int layerIndex)
        {
            var seen = new HashSet<Guid>();
            var layer = doc.Layers.FindIndex(layerIndex);
            while (layer != null)
            {
                if (layer.IsDeleted || layer.IsLocked || !seen.Add(layer.Id))
                    throw new ArgumentException("The target layer and every parent layer must be unlocked and valid.");
                if (layer.ParentLayerId == Guid.Empty) return;
                layer = doc.Layers.FindId(layer.ParentLayerId);
            }
            throw new ArgumentException("The target's layer hierarchy could not be verified.");
        }

        private static void RequireSolid(Brep brep, string label)
        {
            if (!brep.IsValid || !brep.IsSolid || !brep.IsManifold)
                throw new ArgumentException(label + " Brep must be valid, closed and manifold.");
        }

        private static void VerifyVolume(Brep brep)
        {
            using (var mass = VolumeMassProperties.Compute(brep))
            {
                if (mass == null || !Finite(mass.Volume) || Math.Abs(mass.Volume) <= 0)
                {
                    throw new InvalidOperationException("Could not verify a finite, positive solid volume.");
                }
            }
        }
    }
}
