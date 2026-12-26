#nullable enable
using System;
using System.Collections.Generic;
using System.Linq;
using Rhino;

namespace RhinoBeyondBridge;

// One document selection per Rhino event, independent of docked panel count.
internal sealed class DashboardCoordinator
{
    readonly HashSet<BeyondDashboardPanel> panels = new();
    readonly DashboardDocumentSession documents;
    long generation;

    internal DashboardCoordinator(DashboardDocumentSession documents) => this.documents = documents;

    internal void Attach(BeyondDashboardPanel panel)
    {
        if (panels.Add(panel) && panels.Count == 1)
        {
            RhinoDoc.ActiveDocumentChanged += Changed;
            RhinoDoc.EndSaveDocument += Saved;
            RhinoDoc.CloseDocument += Closing;
        }
        Refresh();
    }

    internal void Detach(BeyondDashboardPanel panel)
    {
        if (!panels.Remove(panel)) return;
        panel.Clear("Dashboard 종료됨");
        if (panels.Count == 0) Stop();
    }

    internal void Stop()
    {
        generation++;
        RhinoDoc.ActiveDocumentChanged -= Changed;
        RhinoDoc.EndSaveDocument -= Saved;
        RhinoDoc.CloseDocument -= Closing;
        foreach (var panel in panels.ToArray()) panel.Clear("Dashboard 종료됨");
        panels.Clear();
        documents.Dispose();
    }

    void Changed(object? sender, DocumentEventArgs e) => Refresh();
    void Saved(object? sender, DocumentSaveEventArgs e) => Refresh();
    void Closing(object? sender, DocumentEventArgs e)
    {
        if (e.Document != null && e.Document.RuntimeSerialNumber == documents.Context?.SerialNumber)
            Select(null, 0, false);
    }

    internal void Refresh(bool reselect = false)
    {
        if (panels.Count == 0) return;
        var doc = RhinoDoc.ActiveDoc;
        var current = documents.Context;
        var changed = current?.SerialNumber != (doc?.RuntimeSerialNumber ?? 0) ||
            !string.Equals(current?.DocumentPath, doc?.Path, StringComparison.OrdinalIgnoreCase);
        Select(doc?.Path, doc?.RuntimeSerialNumber ?? 0, reselect || changed);
    }

    void Select(string? path, uint serial, bool reselect)
    {
        var previous = documents.Runtime;
        var context = documents.Select(path, serial, reselect);
        var runtime = documents.Runtime;
        if (runtime == null || !ReferenceEquals(previous, runtime))
        {
            generation++;
            foreach (var panel in panels.ToArray())
                panel.Clear(runtime == null ? context.Status : "Dashboard 시작 중…");
        }
        if (runtime == null) return;
        long version = generation;
        foreach (var panel in panels.ToArray())
            if (Current(panel, runtime, version))
                panel.ShowCurrent(runtime, version, context.DocumentFileName);
    }

    internal bool Current(BeyondDashboardPanel panel, DashboardRuntime runtime, long version) =>
        version == generation && panels.Contains(panel) && ReferenceEquals(documents.Runtime, runtime);
}
