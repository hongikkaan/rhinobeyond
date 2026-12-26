using Rhino;
using Rhino.PlugIns;

namespace RhinoBeyondBridge
{
    /// <summary>
    /// RhinoBeyondBridge Plugin - MCP Bridge for AI-driven C# RhinoCommon script execution.
    /// Registers panels and prepares native handlers. Only a bound Engine session
    /// may open a transport and dispatch requests to those handlers.
    /// </summary>
    public class RhinoBeyondBridgePlugin : PlugIn, RhinoBeyond.Engine.IBridgeProvider
    {
        private BridgeServer _server;
        private string _libraryError;
        private bool _stopping;
        public RhinoBeyond.Engine.IBridgeRequestHandler RequestHandler => _server
            ?? throw new System.InvalidOperationException(_libraryError ?? "The Bridge is not initialized.");

        public static RhinoBeyondBridgePlugin Instance { get; private set; }

        public RhinoBeyondBridgePlugin()
        {
            Instance = this;
        }

        // Panels and native helpers must exist before a Terminal or beyond
        // session attaches. Loading this plugin does not start a server.
        public override PlugInLoadTime LoadTime => PlugInLoadTime.AtStartup;

        protected override bool ShouldCallWriteDocument(Rhino.FileIO.FileWriteOptions options) => true;

        protected override void WriteDocument(RhinoDoc doc, Rhino.FileIO.BinaryArchiveWriter archive,
            Rhino.FileIO.FileWriteOptions options)
        {
            ComponentSemanticRegistry.Write(doc, archive);
        }

        protected override void ReadDocument(RhinoDoc doc, Rhino.FileIO.BinaryArchiveReader archive,
            Rhino.FileIO.FileReadOptions options)
        {
            ComponentSemanticRegistry.Read(doc, archive, options);
        }

        protected override LoadReturnCode OnLoad(ref string errorMessage)
        {
            RhinoApp.WriteLine("RhinoBeyondBridge: Loading MCP Bridge plugin...");
            Rhino.UI.Panels.RegisterPanel(this, typeof(BeyondLibraryPanel), "RhinoBeyond", Icon("rhinobeyond.ico"));
            Rhino.UI.Panels.RegisterPanel(this, typeof(BeyondResultsPanel), "RhinoBeyond Results", Icon("results.ico"));
            Rhino.UI.Panels.RegisterPanel(this, typeof(RhinoTerminal.TerminalPanel), "Terminal",
                System.Drawing.SystemIcons.Application, Rhino.UI.PanelType.System);

            // The Engine consumes IBridgeProvider after plugin initialization.
            RenderDialogGuard.SuppressMissingSupportPrompts();
            try
            {
                _server = new BridgeServer();
                RhinoApp.WriteLine("RhinoBeyond 준비됨. 외부 beyond 연결은 Rhino 시작 시 자동 준비되며, 터미널은 RhinoTerminal → On을 사용하세요.");
            }
            catch (System.Exception error) when (error is System.IO.IOException || error is System.UnauthorizedAccessException)
            {
                // Keep document archive callbacks available even when library selection blocks dispatch.
                _libraryError = error.Message;
                RhinoApp.WriteLine("RhinoBeyondBridge: " + _libraryError);
            }

            return LoadReturnCode.Success;
        }

        // Panel tab icons, embedded in the assembly (Resources/*.ico, several sizes each).
        private static System.Drawing.Icon Icon(string name)
        {
            try
            {
                using (var stream = typeof(RhinoBeyondBridgePlugin).Assembly.GetManifestResourceStream("RhinoBeyondBridge.Resources." + name))
                    return stream == null ? null : new System.Drawing.Icon(stream);
            }
            catch { return null; }
        }

        protected override void OnShutdown()
        {
            if (_stopping) return;
            _stopping = true;
            try { RhinoTerminal.TerminalPanel.StopAll(); }
            catch (System.Exception ex) { RhinoApp.WriteLine("RhinoTerminal shutdown failed: " + ex.Message); }
            try { BeyondDashboardPanel.StopAll(); }
            catch (System.Exception ex) { RhinoApp.WriteLine("Dashboard shutdown failed: " + ex.Message); }
            try
            {
                BeyondLibraryCommand.StopArchive();
                RhinoApp.WriteLine("RhinoBeyondBridge: Plugin shut down.");
            }
            finally { base.OnShutdown(); }
        }
    }
}
