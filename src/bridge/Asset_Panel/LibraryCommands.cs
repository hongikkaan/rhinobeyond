using System;
using System.Diagnostics;
using System.IO;
using Rhino;
using Rhino.Commands;

namespace RhinoBeyondBridge
{
    public class BeyondLibraryCommand : Command
    {
        public override string EnglishName => "BeyondLibrary";
        private static ArchiveHttpServer _archive;
        internal static byte[] ReadArchive(string route)
        {
            string url = ArchiveUrl;
            return _archive.ReadVerified(route);
        }

        internal static string ArchiveUrl
        {
            get
            {
                if (_archive == null)
                {
                    string directory = Path.Combine(Path.GetDirectoryName(typeof(BeyondLibraryCommand).Assembly.Location), "archive");
                    var server = new ArchiveHttpServer(directory, NativeLibraryCatalogue.ReadSnapshotAsync);
                    try { server.Start(); } catch { server.Dispose(); throw; }
                    _archive = server;
                }
                return _archive.Url;
            }
        }

        internal static void OpenBrowser(string url = null)
        {
            var uri = new Uri(url ?? ArchiveUrl);
            if (uri.Scheme != Uri.UriSchemeHttp && uri.Scheme != Uri.UriSchemeHttps) return;
            Process.Start(new ProcessStartInfo(uri.AbsoluteUri) { UseShellExecute = true });
        }

        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            try
            {
                // Start before opening so a missing bundle produces a useful command error.
                string url = ArchiveUrl;
                OpenPanel(doc,"library");
                RhinoApp.WriteLine("RhinoBeyond Library panel opened. Drag its tab to dock it beside your viewport.");
                return Result.Success;
            }
            catch (Exception ex)
            {
                RhinoApp.WriteLine("BeyondLibrary: {0}", ex.Message);
                RhinoApp.WriteLine("Reinstall the full rhinobeyondbridge package if its archive folder is missing.");
                return Result.Failure;
            }
        }
        internal static void OpenPanel(RhinoDoc doc,string page)
        {
            string url=ArchiveUrl;
            BeyondLibraryPanel.StartPage=page;
            Rhino.UI.Panels.OpenPanel(BeyondLibraryPanel.PanelId,true);
            Rhino.UI.Panels.GetPanel<BeyondLibraryPanel>(doc)?.ShowPage(page);
        }

        internal static void StopArchive()
        {
            _archive?.Dispose();
            _archive = null;
        }
    }
    public sealed class BeyondCommand : Command
    {
        public override string EnglishName => "Beyond";
        protected override Result RunCommand(RhinoDoc doc,RunMode mode) {
            try { BeyondLibraryCommand.OpenPanel(doc,"home");return Result.Success; }
            catch(Exception ex) {RhinoApp.WriteLine(ex.Message);return Result.Failure;}
        }
    }
    public class BeyondLibraryBrowserCommand : Command
    {
        public override string EnglishName => "BeyondLibraryBrowser";

        protected override Result RunCommand(RhinoDoc doc, RunMode mode)
        {
            try { BeyondLibraryCommand.OpenBrowser(); return Result.Success; }
            catch (Exception ex) { RhinoApp.WriteLine("BeyondLibraryBrowser: {0}", ex.Message); return Result.Failure; }
        }
    }
}
