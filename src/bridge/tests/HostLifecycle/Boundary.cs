using System.Text.Json;

namespace RhinoBeyond.Engine
{
    public static class RuntimeEnvironment
    {
        internal static string Root = "";
        public static string RuntimeDirectory(string path) => Root;
        public static string SlotDirectory(string path) => Root;
        public static string SourceRoot(string path) => Root;
    }

    public sealed class BoundBridge : IDisposable
    {
        internal static bool Drained, FailStart;
        internal static int Disposals;
        public BoundBridge(int port, string path, string token, string model, uint serial) { }
        public bool IsRunning { get; private set; }
        public bool IsDrained => !IsRunning && Drained;
        public void Start()
        {
            if (FailStart) throw new IOException("fixture start failure");
            IsRunning = true;
        }
        public void Stop() => IsRunning = false;
        public void Dispose() => Disposals++;
    }
}

namespace RhinoBeyond
{
    internal sealed class Process : IDisposable
    {
        internal static Process Candidate = new();
        public static Process GetCurrentProcess() => new();
        public static Process GetProcessById(int id) => Candidate;
        public string ProcessName => "python";
        public int Id => 9;
        public IntPtr Handle => IntPtr.Zero;
        public DateTime StartTime => DateTime.UnixEpoch;
        public bool EnableRaisingEvents { get; set; }
        public event EventHandler? Exited;
        public bool HasExited { get; private set; }
        public void Exit() { HasExited = true; Exited?.Invoke(this, EventArgs.Empty); }
        public void Dispose() { }
    }

    internal sealed class ControlPipe : IDisposable
    {
        public static int Open;
        internal ControlPipe(string name, string token, Func<JsonElement, CancellationToken, Task<object>> handle,
            Func<string, Task> disconnected) => Open++;
        public void Dispose() => Open--;
    }
}

namespace Eto.Forms
{
    public class Application
    {
        public static Application Instance { get; } = new();
        public void AsyncInvoke(Action action) => action();
    }
}

namespace Rhino
{
    public static class RhinoApp
    {
        public static int Subscriptions, Notifications;
        public static bool FailIdle;
        public static event EventHandler AppSettingsChanged { add => Subscriptions++; remove => Subscriptions--; }
        static EventHandler? idle;
        public static event EventHandler Idle
        {
            add { if (FailIdle) throw new IOException("fixture event failure"); idle += value; }
            remove => idle -= value;
        }
        public static void WriteLine(string message)
        {
            if (message.Contains("해제를 완료")) Notifications++;
        }
    }
    public class DocumentEventArgs : EventArgs { public RhinoDoc? Document { get; set; } }
    public class DocumentSaveEventArgs : EventArgs { }
    public class RhinoDoc
    {
        public static RhinoDoc? ActiveDoc { get; set; }
        public string Path { get; init; } = "";
        public uint RuntimeSerialNumber => 1;
        public string ModelUnitSystem => "Millimeters";
        public bool Modified => false;
        public bool IsReadOnly => false;
        public static event EventHandler<DocumentEventArgs> ActiveDocumentChanged { add { } remove { } }
        public static event EventHandler<DocumentEventArgs> CloseDocument { add { } remove { } }
        public static event EventHandler<DocumentSaveEventArgs> EndSaveDocument { add { } remove { } }
    }
}
namespace Rhino.Display
{
    public class DisplayModeDescription
    {
        public bool InMenu => false;
        public Guid Id => Guid.Empty;
        public static DisplayModeDescription[] GetDisplayModes() => [];
    }
}
