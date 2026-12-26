namespace RhinoBeyond.Engine
{
    internal static class RuntimeEnvironment
    {
        internal static string PythonExecutable(string directory) => Path.Combine(directory, "launcher-marker.txt");
        internal static string RuntimeDirectory(string assemblyPath) => throw new NotSupportedException();
    }
}

namespace Rhino
{
    public class DocumentEventArgs : EventArgs { public RhinoDoc? Document { get; init; } }
    public class DocumentSaveEventArgs : EventArgs { }
    public class RhinoDoc
    {
        public static RhinoDoc? ActiveDoc { get; private set; }
        public string Path { get; init; } = "";
        public uint RuntimeSerialNumber { get; init; }
        public static event EventHandler<DocumentEventArgs>? ActiveDocumentChanged, CloseDocument;
        public static event EventHandler<DocumentSaveEventArgs>? EndSaveDocument;
        public static void Select(RhinoDoc doc)
        {
            ActiveDoc = doc;
            ActiveDocumentChanged?.Invoke(null, new() { Document = doc });
        }
        public static void Save() => EndSaveDocument?.Invoke(null, new());
        public static void Close() => CloseDocument?.Invoke(null, new() { Document = ActiveDoc });
    }
    public static class RhinoApp
    {
        public static event EventHandler Closing { add { } remove { } }
        public static void WriteLine(string format, string value) { }
    }
}

namespace Rhino.UI
{
    public interface IPanel { }
    public enum PanelType { PerDoc }
    public enum ShowPanelReason { Show }
    public static class Panels
    {
        public static void RegisterPanel(params object[] args) { }
        public static T? GetPanel<T>(RhinoDoc doc) where T : class => null;
        public static void OpenPanel(Guid id, bool open) { }
    }
}
namespace Rhino.Commands
{
    public enum Result { Success, Failure }
    public enum RunMode { Normal }
    public abstract class Command
    {
        public object PlugIn => this;
        public abstract string EnglishName { get; }
        protected abstract Result RunCommand(RhinoDoc doc, RunMode mode);
    }
}

namespace Eto.Drawing
{
    public record Size(int Width, int Height);
    public record Padding(int Width);
}
namespace Eto.Forms
{
    using Eto.Drawing;
    public class Panel : IDisposable
    {
        public bool Visible { get; set; } = true;
        public object? Content { get; set; }
        public Size? MinimumSize { get; set; }
        protected virtual void Dispose(bool disposing) { }
        public void Dispose() => Dispose(true);
    }
    public enum WrapMode { Word }
    public class Label { public string? Text { get; set; } public WrapMode Wrap { get; set; } }
    public class Button
    {
        public string? Text { get; set; }
        public bool Enabled { get; set; }
        public event EventHandler Click { add { } remove { } }
    }
    public class DynamicLayout
    {
        public Padding? Padding { get; set; }
        public Size? Spacing { get; set; }
        public void Add(object item, bool xscale = false) { }
    }
    public class TableCell { public TableCell(object child, bool scaleWidth) { } }
    public class TableRow { public TableRow(TableCell cell) { } public bool ScaleHeight { get; set; } }
    public class TableLayout : DynamicLayout { public TableLayout(params TableRow[] rows) { } }
    public class Navigation : EventArgs { public Uri? Uri { get; init; } public bool Cancel { get; set; } }
    public class WebView : Panel
    {
        public static readonly List<WebView> Created = new();
        public WebView() => Created.Add(this);
        public bool BrowserContextMenuEnabled { get; set; }
        public bool Disposed { get; private set; }
        public int Navigations { get; private set; }
        public string? Filters { get; set; }
        Uri? url;
        public Uri? Url
        {
            get => url;
            set { url = value; Navigations++; }
        }
        public event EventHandler<Navigation>? DocumentLoaded, DocumentLoading;
        public event EventHandler OpenNewWindow { add { } remove { } }
        public bool Allows(Uri uri)
        {
            var args = new Navigation { Uri = uri };
            DocumentLoading?.Invoke(this, args);
            return !args.Cancel;
        }
        // Simulate a completion already queued before the native view was removed.
        public void Complete(Uri uri) => DocumentLoaded?.Invoke(this, new Navigation { Uri = uri });
        protected override void Dispose(bool disposing) => Disposed = true;
    }
}
