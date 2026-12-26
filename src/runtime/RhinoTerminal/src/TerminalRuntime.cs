#nullable enable
using System;
using System.Text;
using System.Threading.Tasks;
using Eto.Forms;
using Rhino;
using EApplication = Eto.Forms.Application;

namespace RhinoTerminal;

// Rhino owns one terminal runtime. Views may be created, hidden or disposed
// without creating or stopping its shell and document-bound RhinoBeyond host.
internal sealed class TerminalRuntime
{
    public static TerminalRuntime Instance { get; } = new();
    const int HistoryLimit = 1048576;
    readonly UITimer timer = new() { Interval = 0.04 };
    readonly StringBuilder output = new();
    TerminalSession? session;
    RhinoBeyondHost? rhinobeyond;
    long outputStart;
    int columns = 90, rows = 28;
    string workingDirectory = "";
    public string Status { get; private set; } = "정지됨 — RhinoTerminal On 또는 새 터미널로 시작";
    public string WorkingDirectory => rhinobeyond?.ProjectDirectory ?? workingDirectory;
    public bool Running => session?.Completion?.IsCompleted == false;
    public bool Ready => Running && session!.Pid > 0;
    public bool HasActiveBinding => rhinobeyond?.HasBinding == true;
    public int Generation { get; private set; }

    TerminalRuntime() => timer.Elapsed += (_, _) => Pump();

    public void Start()
    {
        if (Running) return;
        RhinoBeyondHost.RetryPendingCleanup();
        session?.Stop();
        rhinobeyond?.Dispose();
        rhinobeyond = null;
        var next = new TerminalSession();
        session = next;
        workingDirectory = TerminalShell.StartDirectory(RhinoDoc.ActiveDoc?.Path);
        output.Clear();
        outputStart = 0;
        Generation++;
        Status = "PowerShell 시작 중";
        next.Resize(columns, rows);
        next.Status += text => EApplication.Instance?.AsyncInvoke(() => {
            if (ReferenceEquals(session, next)) Status = text;
        });
        next.Start(workingDirectory, TerminalShell.Bootstrap);
        timer.Start();
    }

    public void Stop()
    {
        var previous = session;
        previous?.Stop();
        rhinobeyond?.Dispose();
        rhinobeyond = null;
        Pump();
        session = null;
        timer.Stop();
        if (previous?.Completion == null) return;
        Status = "터미널 종료 확인 중";
        _ = ReportExit(previous, Generation);
    }

    async Task ReportExit(TerminalSession previous, int generation)
    {
        await previous.Completion!.ConfigureAwait(false);
        EApplication.Instance?.AsyncInvoke(() => {
            if (generation != Generation) return;
            Status = previous.ExitConfirmed ? "종료됨 — RhinoTerminal On 또는 새 터미널로 다시 시작"
                : "셸 종료 미확인 — 이전 작업 상태를 확인하세요";
        });
    }

    public Task Write(string text) => Running ? session!.Write(text) : Task.CompletedTask;

    public void Resize(int cols, int lines)
    {
        columns = Math.Clamp(cols, 20, 500);
        rows = Math.Clamp(lines, 5, 200);
        session?.Resize(columns, rows);
    }

    void Pump()
    {
        // Drain even without a view: TerminalSession's bounded output channel
        // must not block a hidden shell. Keep only a bounded recent replay.
        rhinobeyond?.CheckDocument();
        RhinoBeyondHost.RetryPendingCleanup();
        var read = 0;
        while (read < 32768 && session?.Output.Reader.TryRead(out var chunk) == true)
        {
            output.Append(chunk);
            read += chunk.Length;
        }
        if (output.Length > HistoryLimit)
        {
            var remove = output.Length - HistoryLimit;
            output.Remove(0, remove);
            outputStart += remove;
        }
    }

    public string ReadOutput(ref long position)
    {
        var start = (int)Math.Clamp(position - outputStart, 0, output.Length);
        var text = output.ToString(start, output.Length - start);
        position = outputStart + output.Length;
        return text;
    }
}
