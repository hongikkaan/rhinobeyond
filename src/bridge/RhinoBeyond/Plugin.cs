using System.Runtime.InteropServices;
using Rhino;
using Rhino.Commands;
using Rhino.PlugIns;

[assembly: Guid("39EB74F6-8283-4E43-BF26-F0106D891B75")]

namespace RhinoBeyond;

public sealed class RhinoPlugin : PlugIn
{
    internal static RhinoPlugin Instance { get; private set; } = null!;
    internal RhinoHost? Host;
    bool stopping;
    public RhinoPlugin() => Instance = this;

    // Load automatically at Rhino startup so saved documents are discoverable
    // without requiring a manual connect command.
    public override PlugInLoadTime LoadTime => PlugInLoadTime.AtStartup;

    protected override LoadReturnCode OnLoad(ref string errorMessage)
    {
        RhinoApp.Idle += OnStartupIdle;
        return LoadReturnCode.Success;
    }

    void OnStartupIdle(object? sender, EventArgs e)
    {
        if (stopping || Command.InCommand()) return;
        RhinoApp.Idle -= OnStartupIdle;
        if (Host != null) return;
        try
        {
            Host = new RhinoHost();
            RhinoApp.WriteLine(Host.StatusText());
        }
        catch (Exception ex)
        {
            RhinoApp.WriteLine("RhinoBeyond 연결 자동 초기화 실패: " + ex.GetBaseException().Message);
        }
    }

    protected override void OnShutdown()
    {
        if (stopping) return;
        stopping = true;
        RhinoApp.Idle -= OnStartupIdle;
        try { Host?.Dispose(); }
        finally { base.OnShutdown(); }
    }
}

public sealed class DisconnectCommand : Command
{
    public override string EnglishName => "BeyondDisconnect";
    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
    {
        var host = RhinoPlugin.Instance.Host;
        if (host == null) { RhinoApp.WriteLine("RhinoBeyond 연결이 없습니다."); return Result.Success; }
        RhinoApp.WriteLine(host.DisconnectFromRhino());
        return Result.Success;
    }
}
