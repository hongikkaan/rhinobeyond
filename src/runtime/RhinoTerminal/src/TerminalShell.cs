#nullable enable
using System;
using System.IO;

namespace RhinoTerminal;

internal static class TerminalShell
{
    // Only the shell follows project context. Document storage stays beside the .3dm.
    public static string StartDirectory(string? model)
    {
        var folder = Path.GetDirectoryName(model);
        if (!Directory.Exists(folder)) return Environment.GetFolderPath(Environment.SpecialFolder.UserProfile);
        var node = new DirectoryInfo(folder);
        for (int depth = 0; depth <= 5 && node != null; depth++, node = node.Parent)
        {
            if (!node.Exists || node.Attributes.HasFlag(FileAttributes.ReparsePoint)) break;
            bool Has(string name) => Directory.Exists(Path.Combine(node.FullName, name));
            if (Has("PROJECT_CONTEXT") || (Has("(data)") && Has("Knowledge-Base")) ||
                (Has("modeling") && File.Exists(Path.Combine(node.FullName, "orchestrate", "status.json"))))
                return node.FullName;
        }
        return folder;
    }

    // Windows PowerShell may ignore the PTY's cwd. Keep the child's native cwd and
    // inherited PWD aligned with PowerShell at every interactive file prompt.
    public const string Bootstrap = """
        Set-Location -LiteralPath $env:RHINO_TERMINAL_START -ErrorAction Stop
        Remove-Item Env:RHINO_TERMINAL_START
        $u = New-Object System.Text.UTF8Encoding($false)
        [Console]::InputEncoding = $u
        [Console]::OutputEncoding = $u
        $OutputEncoding = $u
        function global:prompt {
            if ($PWD.Provider.Name -eq 'FileSystem') {
                $env:PWD = $PWD.ProviderPath
                try { [Environment]::CurrentDirectory = $env:PWD } catch {}
            }
            "PS $PWD$('>' * ($nestedPromptLevel + 1)) "
        }
        Write-Host 'Rhino Terminal | PowerShell'
        Write-Host 'RhinoBeyond 연결은 Rhino 시작 시 자동 준비됩니다. codex 또는 agy를 바로 실행하세요.'
        """;
}
