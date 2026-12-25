using RhinoTerminal;
using System.Diagnostics;
using System.Text;

var root = Directory.CreateTempSubdirectory("RhinoTerminal-");
try
{
    var project = root.CreateSubdirectory("한글 [test] O'Brien");
    var models = project.CreateSubdirectory("modeling");
    var model = Path.Combine(models.FullName, "demo.3dm");
    void ExpectFolder(DirectoryInfo expected)
    {
        if (TerminalShell.StartDirectory(model) != expected.FullName)
            throw new Exception($"Expected {expected.FullName}");
    }
    ExpectFolder(models);
    File.WriteAllText(Path.Combine(project.CreateSubdirectory("orchestrate").FullName, "status.json"), "{}");
    ExpectFolder(project);
    models.CreateSubdirectory("PROJECT_CONTEXT");
    ExpectFolder(models);

    var shell = new TerminalSession();
    var output = new StringBuilder();
    async Task WaitFor(string marker)
    {
        using var timeout = new CancellationTokenSource(TimeSpan.FromSeconds(15));
        while (!output.ToString().Contains(marker))
        {
            try { output.Append(await shell.Output.Reader.ReadAsync(timeout.Token)); }
            catch { throw new Exception($"Missing {marker} in {output}"); }
        }
    }
    try
    {
        shell.Resize(240, 40);
        shell.Start(TerminalShell.StartDirectory(model), TerminalShell.Bootstrap);
        await WaitFor("modeling>");
        await shell.Write("cd ../\r");
        await WaitFor("O'Brien>");
        await shell.Write("if ($env:PWD -eq $PWD.Path -and [Environment]::CurrentDirectory -eq $PWD.Path -and (cmd /d /c cd) -eq $PWD.Path) { 'cwd' + '-ok' }\r");
        await WaitFor("cwd-ok");

        // Only the fixture shell and its descendants belong to this job.
        using var parent = Process.GetProcessById(shell.Pid);
        var childCommand = Convert.ToBase64String(Encoding.Unicode.GetBytes(
            "[IO.File]::WriteAllText('child.pid', [string]$PID); Write-Host child-ready; Start-Sleep 60"));
        await shell.Write($"powershell.exe -NoProfile -EncodedCommand {childCommand}\r");
        await WaitFor("child-ready");
        using var child = Process.GetProcessById(int.Parse(File.ReadAllText(Path.Combine(project.FullName, "child.pid"))));
        if (child.HasExited) throw new Exception("Child was not running before Off");
        shell.Stop();
        shell.Stop();
        var next = new TerminalSession();
        try
        {
            next.Start(project.FullName, TerminalShell.Bootstrap);
            using var deadline = new CancellationTokenSource(TimeSpan.FromSeconds(15));
            await shell.Completion!.WaitAsync(deadline.Token);
            if (!shell.ExitConfirmed || !parent.HasExited) throw new Exception("Completion preceded shell exit");
            await child.WaitForExitAsync(deadline.Token);
            var replay = new StringBuilder();
            while (!replay.ToString().Contains("O'Brien>"))
                replay.Append(await next.Output.Reader.ReadAsync(deadline.Token));
            if (next.Completion!.IsCompleted) throw new Exception("Old Off affected new shell");
        }
        finally
        {
            next.Stop();
            await next.Completion!.WaitAsync(TimeSpan.FromSeconds(5));
            if (!next.ExitConfirmed) throw new Exception("Restarted shell did not exit");
        }
        Console.WriteLine("Off stopped the running child and shell, restart passed");
    }
    finally
    {
        shell.Stop();
        await shell.Completion!.WaitAsync(TimeSpan.FromSeconds(5));
    }
    var starting = new TerminalSession();
    starting.Start(project.FullName, TerminalShell.Bootstrap);
    starting.Stop();
    await starting.Completion!.WaitAsync(TimeSpan.FromSeconds(5));
    Console.WriteLine("Terminal workspace and native child cwd passed");
}
finally
{
    // Windows can briefly retain a directory handle after the process is signaled.
    // Only retry fixture cleanup on sharing violations, never the shell assertions.
    for (var attempt = 0; ; attempt++)
    {
        try { root.Delete(true); break; }
        catch (IOException ex) when ((ex.HResult & 0xffff) == 32 && attempt < 20)
        {
            await Task.Delay(100);
        }
    }
}
