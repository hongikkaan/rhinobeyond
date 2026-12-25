using System;
using System.Collections.Generic;
using System.IO;
using Newtonsoft.Json;
using Newtonsoft.Json.Linq;
using Rhino;

namespace RhinoAlmondBridge
{
    /// <summary>
    /// Native request handlers used by an authenticated, document-bound Engine session.
    /// Supported request types:
    ///   {"type": "execute", "script": "C# code..."}
    ///   {"type": "validate", "guids": [...], "structure_type": "beam", ...}
    ///   {"type": "run_definition", "capsule_id": "...", "manifest_path": "...", ...}
    ///   {"type": "export_glb", "guids": [...], "output_path": "..."}
    ///   {"type": "place_furniture", "asset_id": "...", "file_path": "...", ...}
    ///   {"type": "place_drawing_asset", "asset_id": "...", "file_path": "...", ...}
    ///   {"type": "import_hatch_patterns", "file_path": "..."}
    ///   {"type": "apply_drawing_style", "recipe_id": "...", "layers": [...]}
    /// The Engine owns transport, authentication, UI dispatch and completion tracking.
    /// </summary>
    public class BridgeServer : AlmondEngine.IBridgeRequestHandler
    {
        public IReadOnlyDictionary<string, string> LibraryDirectories { get; }
        private StructuralValidator _validator;
        private GhDefinitionRunner _definitionRunner;
        private FurnitureAssetManager _drawingAssetManager;
        private readonly FurnitureAssetManager _diagramAssetManager;
        private DrawingStyleManager _drawingStyleManager;
        private readonly DrawingHatches _drawingHatches;

        public BridgeServer()
        {
            string libDir = ResolveLibraryDirectory("RHINO_MCP_LIBRARY_DIR", "Grasshopperfiles");
            string capsuleDir = ResolveLibraryDirectory("RHINO_MCP_CAPSULE_DIR", "capsules");
            _validator = new StructuralValidator(libDir, capsuleDir);
            _definitionRunner = new GhDefinitionRunner(libDir, capsuleDir);
            string drawingAssetDir = ResolveLibraryDirectory("RHINO_MCP_DRAWING_ASSET_DIR", "DrawingAssetfiles");
            _drawingHatches = new DrawingHatches(drawingAssetDir);
            _drawingAssetManager = FurnitureAssetManager.ForDrawingLibrary(drawingAssetDir);
            string diagramAssetDir = ResolveLibraryDirectory("RHINO_MCP_DIAGRAM_ASSET_DIR", "DiagramAssetfiles");
            _diagramAssetManager = DiagramPlacement.ForLibrary(diagramAssetDir);
            _drawingStyleManager = new DrawingStyleManager();
            LibraryDirectories = new System.Collections.ObjectModel.ReadOnlyDictionary<string, string>(
                new Dictionary<string, string> {
                    ["RHINO_MCP_LIBRARY_DIR"] = libDir,
                    ["RHINO_MCP_CAPSULE_DIR"] = capsuleDir,
                    ["RHINO_MCP_DRAWING_ASSET_DIR"] = drawingAssetDir,
                    ["RHINO_MCP_DIAGRAM_ASSET_DIR"] = diagramAssetDir
                });
        }

        // Match runtime/library_paths.py, used by every real worker launcher.
        // Installing an editable checkout must not redirect personal libraries
        // into the source tree. Offline tests select checkout assets explicitly.
        internal static string ResolveLibraryDirectory(string variable, string name)
        {
            string selected = Environment.GetEnvironmentVariable(variable);
            if (!string.IsNullOrEmpty(selected)) return selected;
            return Path.Combine(
                Environment.GetEnvironmentVariable("LOCALAPPDATA")
                    ?? Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData),
                "Almond", name
            );
        }

        /// <summary>
        /// Routes a JSON request to the appropriate handler based on the "type" field.
        /// </summary>
        public string HandleRequest(AlmondEngine.BridgeDispatchContext context, string json)
        {
            context.ValidateDocument();
            string response = Dispatch(context.Document, json);
            context.ValidateDocument();
            return response;
        }

        private static string PlaceAsset(FurnitureAssetManager library, RhinoDoc doc, JObject request) =>
            JsonConvert.SerializeObject(library.Place(doc, request.ToObject<FurniturePlacementRequest>()));

        private string Dispatch(RhinoDoc doc, string json)
        {
            try
            {
                var jobj = JObject.Parse(json);
                string requestType = jobj.Value<string>("type") ?? "execute";
                string type = requestType.ToLower();
                if (IntersectionTools.TryHandle(doc, type, jobj, out var intersection))
                {
                    return intersection.ToString(Formatting.None);
                }

                switch (type)
                {
                    case "get_rhino_context":
                        return DocumentObservation.HandleContext(doc, jobj);

                    case "get_rhino_viewport_image":
                        return DocumentObservation.HandleViewportImage(doc, jobj);

                    case "get_defined_viewcapture":
                    case "get_current_viewcapture":
                        return ViewCaptureTools.Handle(doc, jobj).ToString(Formatting.None);

                    case "manipulate_view":
                        return ViewManipulation.Handle(doc, jobj).ToString(Formatting.None);

                    case "save_named_view":
                        return NamedViewManagement.Handle(doc, jobj).ToString(Formatting.None);

                    case "get_rhino_objects":
                        return ObjectObservation.Handle(doc, jobj).ToString(Formatting.None);

                    case "capture_rhino_inspection":
                        return InspectionCapture.Handle(doc, jobj).ToString(Formatting.None);

                    case "edit_planar_faces":
                        return PlanarFaceEditing.HandleBatch(doc, jobj).ToString(Formatting.None);

                    case "update_object_metadata":
                        return ObjectMetadataEdit.Handle(doc, jobj).ToString(Formatting.None);

                    case "plan_section":
                        return PlanSectionTool.Handle(doc, jobj).ToString(Formatting.None);

                    case "export_layouts_pdf":
                        return LayoutPdfExport.Handle(doc, jobj).ToString(Formatting.None);

                    case "resolve_plan_section_sources":
                        return PlanSectionSources.Handle(doc, jobj).ToString(Formatting.None);

                    case "manage_layout":
                        return LayoutManagement.ManageLayout(doc, jobj).ToString(Formatting.None);

                    case "manage_detail":
                        return LayoutManagement.ManageDetail(doc, jobj).ToString(Formatting.None);

                    case "cleanup_temp":
                    case "cleanup_step_temp":
                        return StepTempCleanup.Handle(doc, jobj).ToString(Formatting.None);

                    case "save_rhino_document":
                        return DocumentSave.Handle(doc, jobj).ToString(Formatting.None);

                    case "attach_worksession_references":
                        return WorksessionAttachment.Handle(doc, jobj).ToString(Formatting.None);

                    case "analyze_block_reculviely":
                        return BlockAnalysis.Analyze(doc, jobj).ToString(Formatting.None);

                    case "design_component":
                        return ComponentRegistry.Handle(doc, jobj).ToString(Formatting.None);

                    case "drawing_sheet":
                        return JsonConvert.SerializeObject(new { status = "error", error_code = "retired_tool",
                            message = "Sheet database registration has been removed. Existing Layouts are unchanged." });

                    case "component_operation":
                        return ComponentOperations.Handle(doc, jobj).ToString(Formatting.None);

                    case "drawing_asset_extract":
                        return DrawingAssetGeometry.Handle(jobj).ToString(Formatting.None);

                    case "place_drawing_asset":
                        RhinoApp.WriteLine("RhinoAlmondBridge: Placing indexed drawing asset...");
                        return PlaceAsset(_drawingAssetManager, doc, jobj);

                    case "place_diagram_asset":
                        return PlaceAsset(_diagramAssetManager, doc, jobj);

                    case "import_hatch_patterns":
                        RhinoApp.WriteLine("RhinoAlmondBridge: Importing hatch patterns...");
                        string hatchFilePath = jobj.Value<string>("file_path") ?? "";
                        var hatchResult = _drawingHatches.Import(doc, hatchFilePath);
                        return JsonConvert.SerializeObject(hatchResult);

                    case "apply_drawing_style":
                        RhinoApp.WriteLine("RhinoAlmondBridge: Applying drawing layer style...");
                        var drawingStyleRequest = jobj.ToObject<DrawingStyleRequest>();
                        var drawingStyleResult = _drawingStyleManager.Apply(doc, drawingStyleRequest);
                        return JsonConvert.SerializeObject(drawingStyleResult);

                    case "export_glb":
                        RhinoApp.WriteLine("RhinoAlmondBridge: Exporting linked GLB...");
                        var exportRequest = jobj.ToObject<GlbExportRequest>();
                        var exportResult = new GlbExporter().Export(doc, exportRequest);
                        return JsonConvert.SerializeObject(exportResult);

                    case "run_definition":
                        RhinoApp.WriteLine("RhinoAlmondBridge: Running capsule definition...");
                        return _definitionRunner.HandleRequest(doc, jobj);

                    case "validate":
                        RhinoApp.WriteLine("RhinoAlmondBridge: Running structural validation...");
                        var valRequest = jobj.ToObject<ValidationRequest>();
                        var valResult = _validator.Validate(doc, valRequest);
                        RhinoApp.WriteLine($"RhinoAlmondBridge: Validation {valResult.Status}: {valResult.Verdict}");
                        return JsonConvert.SerializeObject(valResult);

                    case "structure_model":
                        return StructureModelExport.Handle(doc, jobj);

                    case "structure_draw":
                        return StructureView.HandleDraw(doc, jobj);

                    case "asset_placements":
                        return AssetPlacementExport.Handle(doc, jobj);

                    case "structure_view":
                        RhinoApp.WriteLine("RhinoAlmondBridge: Structure view (Karamba live)...");
                        return StructureView.Handle(doc, jobj);

                    case "execute":
                        string script = jobj.Value<string>("script") ?? "";
                        var executor = new ScriptExecutor();
                        using (ManagedFiles.Bind(doc, jobj.Value<string>("project_root"), jobj.Value<string>("artifact_dir")))
                            return JsonConvert.SerializeObject(executor.Execute(script, doc));

                    default:
                        return JsonConvert.SerializeObject(new { status = "error", error_code = "unsupported_request",
                            message = "Unsupported bridge request type: " + requestType });
                }
            }
            catch (Exception ex)
            {
                var error = new { status = "error", message = ex.Message, error_trace = ex.ToString() };
                return JsonConvert.SerializeObject(error);
            }
        }
    }
}
