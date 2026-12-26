#nullable enable
using System;
using System.Runtime.InteropServices;
using RuntimeEnvironment = RhinoBeyond.Engine.RuntimeEnvironment;
using Eto.Drawing;
using Eto.Forms;
using Rhino;
using Rhino.Commands;

namespace RhinoBeyondBridge;

// Existing Rhino dock/float UI; the database viewer remains the same local web app.
[Guid("8636a0f8-b78c-4c47-b09f-bae925ddbd64")]
public sealed class BeyondDashboardPanel : Panel, Rhino.UI.IPanel
{
    public static Guid PanelId => typeof(BeyondDashboardPanel).GUID;
    static readonly DashboardCoordinator shared = new(new DashboardDocumentSession(database =>
        new DashboardRuntime(RuntimeEnvironment.RuntimeDirectory(typeof(BeyondDashboardPanel).Assembly.Location),
            database: database)));
    readonly DashboardCoordinator coordinator;
    readonly Panel viewer = new();
    WebView? web;
    const string Starting = "Dashboard 시작 중…";
    readonly Label notice = new() { Text = Starting, Wrap = WrapMode.Word };
    readonly Button retry = new() { Text = "현재 문서 DB 다시 열기" };
    readonly Panel status = new();
    bool disposed, opening;
    int request;
    Uri? loadedAddress;

    public BeyondDashboardPanel() : this(shared) { }

    internal BeyondDashboardPanel(DashboardCoordinator coordinator)
    {
        this.coordinator = coordinator;
        MinimumSize = new Size(480, 240);
        var statusLayout = new DynamicLayout { Padding = new Padding(8), Spacing = new Size(4, 4) };
        statusLayout.Add(notice, xscale: true);
        statusLayout.Add(retry);
        status.Content = statusLayout;
        // Collapse the whole status row once the page loads, with no padding
        // around the viewer. Keep the WebView attached during navigation.
        Content = new TableLayout(
            new TableRow(new TableCell(status, scaleWidth: true)),
            new TableRow(new TableCell(viewer, scaleWidth: true)) { ScaleHeight = true })
        { Padding = new Padding(0), Spacing = new Size(0, 0) };
        retry.Click += (_, _) => Open(reselect: true);
        coordinator.Attach(this);
    }

    void DropView()
    {
        var previous = web;
        web = null;
        loadedAddress = null;
        if (previous == null) return;
        previous.Visible = false;
        viewer.Content = null;
        previous.Dispose();
    }

    void Navigate(DashboardRuntime owner, long version, Uri target)
    {
        DropView();
        var view = new WebView { BrowserContextMenuEnabled = false, Visible = false };
        web = view;
        loadedAddress = target;
        bool Current() => !disposed && ReferenceEquals(view, web) && coordinator.Current(this, owner, version);
        view.DocumentLoading += (_, e) => {
            if (!Current() || e.Uri == null || !owner.AllowsNavigation(e.Uri)) e.Cancel = true;
        };
        view.DocumentLoaded += (_, e) => {
            // The page strips its authentication fragment before the first API response.
            if (!Current() || e.Uri == null || !owner.AllowsNavigation(e.Uri) ||
                e.Uri.PathAndQuery != target.PathAndQuery ||
                (e.Uri.Fragment.Length != 0 && e.Uri.Fragment != target.Fragment)) return;
            status.Visible = false;
            view.Visible = true;
        };
        view.OpenNewWindow += (_, _) => { /* Dashboard stays in its own origin. */ };
        viewer.Content = view;
        view.Url = target;
    }

    internal void Clear(string message)
    {
        request++;
        opening = false;
        DropView();
        ShowStatus(message);
        retry.Enabled = true;
    }

    void ShowStatus(string message)
    {
        if (web != null) web.Visible = false;
        notice.Text = message;
        status.Visible = true;
    }
    internal void Open(bool reselect = false)
    {
        if (!disposed) coordinator.Refresh(reselect);
    }

    internal async void ShowCurrent(DashboardRuntime own, long version, string? file)
    {
        if (disposed || opening) return;
        int attempt = ++request;
        bool Current() => !disposed && attempt == request && coordinator.Current(this, own, version);
        opening = true;
        retry.Enabled = false;
        if (web?.Visible != true) ShowStatus(Starting);
        try
        {
            var url = await own.StartAsync();
            if (!Current()) return;
            var targetUrl = DashboardRuntime.WithDocumentFile(url, file);
            // Showing the same panel must not reset its filters or expanded Steps.
            if (!string.Equals(loadedAddress?.AbsoluteUri, targetUrl.AbsoluteUri, StringComparison.Ordinal) ||
                web?.Url == null || !own.AllowsNavigation(web.Url))
            {
                ShowStatus(Starting);
                Navigate(own, version, targetUrl);
            }
        }
        catch (Exception ex)
        {
            if (Current())
            {
                ShowStatus("Dashboard를 열지 못했습니다. " +
                    (ex is OperationCanceledException ? "시작 시간이 초과됐습니다. 다시 시도하세요." : ex.Message));
            }
        }
        finally { if (attempt == request) { opening = false; if (!disposed) retry.Enabled = true; } }
    }

    protected override void Dispose(bool disposing)
    {
        disposed = true;
        request++;
        if (disposing) coordinator.Detach(this);
        base.Dispose(disposing);
    }

    public void PanelShown(uint documentSerialNumber, Rhino.UI.ShowPanelReason reason)
    {
        if (!disposed) coordinator.Attach(this);
    }
    public void PanelHidden(uint documentSerialNumber, Rhino.UI.ShowPanelReason reason) { }
    public void PanelClosing(uint documentSerialNumber, bool onCloseDocument) => coordinator.Detach(this);

    internal static void StopAll() => shared.Stop();
}

public sealed class BeyondDashboardCommand : Rhino.Commands.Command
{
    static bool panelRegistered;

    public override string EnglishName => "BeyondDashboard";

    void EnsurePanelRegistered()
    {
        if (panelRegistered) return;
        // Rhino discovers public commands through PlugIn.CreateCommands.
        // The feature owns panel registration rather than extending Bridge OnLoad.
        Rhino.UI.Panels.RegisterPanel(PlugIn, typeof(BeyondDashboardPanel), "Dashboard",
            typeof(BeyondDashboardPanel).Assembly, "RhinoBeyondBridge.Resources.rhinobeyond.ico", Rhino.UI.PanelType.PerDoc);
        RhinoApp.Closing += OnRhinoClosing;
        panelRegistered = true;
    }

    static void OnRhinoClosing(object? sender, EventArgs e)
    {
        RhinoApp.Closing -= OnRhinoClosing;
        try { BeyondDashboardPanel.StopAll(); }
        catch (Exception ex) { RhinoApp.WriteLine("BeyondDashboard: {0}", ex.Message); }
    }

    static void OpenPanel(RhinoDoc? doc)
    {
        var existing = doc == null ? null : Rhino.UI.Panels.GetPanel<BeyondDashboardPanel>(doc);
        Rhino.UI.Panels.OpenPanel(BeyondDashboardPanel.PanelId, true);
        // New panels select in their constructor. Explicit reopening resets a
        // manually selected DB back to the active Rhino document's project DB.
        existing?.Open(reselect: true);
    }
    protected override Result RunCommand(RhinoDoc doc, RunMode mode)
    {
        try { EnsurePanelRegistered(); OpenPanel(doc); return Result.Success; }
        catch (Exception ex) { RhinoApp.WriteLine("BeyondDashboard: {0}", ex.Message); return Result.Failure; }
    }
}
