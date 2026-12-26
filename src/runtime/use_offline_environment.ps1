# Run explicitly in a development shell; changes only this process's environment.
[CmdletBinding()]
param(
    [switch]$Development, [string]$DotNet = '', [switch]$RequireDotNet,
    [string]$PythonExecutable = '', [string]$ScratchDirectory = ''
)
$ErrorActionPreference = 'Stop'
$offlineRepo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../..'))
$environmentPath = if ($Development) { 'data\development\.venv\Scripts\python.exe' } else { 'src\engine\.venv\Scripts\python.exe' }
$offlinePython = if ($PythonExecutable) { $PythonExecutable } else { Join-Path $offlineRepo $environmentPath }
if (-not (Test-Path -LiteralPath $offlinePython)) {
    $prepare = if ($Development) { './src/mcp/rebuild_environment.ps1 -Development' } else { './src/mcp/rebuild_environment.ps1' }
    throw "Python environment not found: $offlinePython. Run $prepare in this checkout first."
}
# Do not derive this from TEMP/TMP: repeated calls must not nest the offline path.
# Native Windows fixtures still need short paths when the checkout is deeply nested.
$offlineTempRoot = if ($ScratchDirectory) { $ScratchDirectory } else { Join-Path $offlineRepo 'data/t' }
$offlineData = if ($ScratchDirectory) { Join-Path $ScratchDirectory 'offline' } else { Join-Path $offlineRepo 'data/offline' }
# Prevent .NET first-run configuration from writing Windows user settings.
$env:DOTNET_ADD_GLOBAL_TOOLS_TO_PATH = 'false'
$env:DOTNET_GENERATE_ASPNET_CERTIFICATE = 'false'
$offlineSdk = $null
if ($RequireDotNet -or $DotNet) {
    $candidates = if ($DotNet) { @($DotNet) } else {
        $sdkPaths = [System.Collections.Generic.List[string]]::new()
        $sdkPaths.Add((Join-Path $offlineRepo 'src/rhp/RhinoTerminal/data/sdk/dotnet.exe'))
        $commonGit = (& git -C $offlineRepo rev-parse --path-format=absolute --git-common-dir 2>$null)
        if ($LASTEXITCODE -eq 0 -and $commonGit) {
            $commonGitPath = ($commonGit | Select-Object -First 1).Trim()
            $coreWorktree = (& git --git-dir $commonGitPath config --get core.worktree 2>$null)
            if ($LASTEXITCODE -eq 0 -and $coreWorktree) {
                $wt = ($coreWorktree | Select-Object -First 1).Trim()
                $mainRoot = if ([IO.Path]::IsPathRooted($wt)) { [IO.Path]::GetFullPath($wt) } else { [IO.Path]::GetFullPath((Join-Path $commonGitPath $wt)) }
            } else {
                $mainRoot = Split-Path $commonGitPath -Parent
            }
            if ($mainRoot) {
                $sdkPaths.Add((Join-Path $mainRoot 'src/rhp/RhinoTerminal/data/sdk/dotnet.exe'))
            }
        }
        foreach ($cmd in (Get-Command dotnet.exe -All -CommandType Application -ErrorAction SilentlyContinue)) {
            $sdkPaths.Add($cmd.Source)
        }
        $sdkPaths.ToArray()
    }
    foreach ($candidate in $candidates | Select-Object -Unique) {
        if (-not (Test-Path -LiteralPath $candidate -PathType Leaf)) { continue }
        # --list-sdks is only inventory; global.json must govern the actual selection.
        Push-Location $offlineRepo
        $prevErrorAction = $ErrorActionPreference
        try {
            $ErrorActionPreference = 'Continue'
            $selectedVersion = & $candidate --version 2>$null
        }
        finally {
            $ErrorActionPreference = $prevErrorAction
            Pop-Location
        }
        if ($LASTEXITCODE -eq 0 -and $selectedVersion -match '^8\.0\.\d+$') {
            $offlineSdk = [IO.Path]::GetFullPath($candidate)
            break
        }
    }
    if (-not $offlineSdk) {
        throw "The .NET 8 SDK is required; a runtime-only dotnet is insufficient. Checked: $($candidates -join ', '). Pass -DotNet <SDK/dotnet.exe>."
    }
}
$offlineJson = @'
import json
from pathlib import Path
import sys
import rhinobeyond
from rhinobeyond import paths

repo = Path(sys.argv[1]).resolve()
if Path(rhinobeyond.__file__).resolve() != repo / "src/mcp/__init__.py":
    raise RuntimeError("The editable environment belongs to another checkout.")
data = Path(sys.argv[3]).resolve()
temporary = Path(sys.argv[2]).resolve()
temporary.mkdir(parents=True, exist_ok=True)
environment = {
    "RHINO_MCP_STATE_DB": str(data / "state.sqlite3"),
    "TEMP": str(temporary),
    "TMP": str(temporary),
}
for variable, name in paths.LIBRARY_DIRS.items():
    library = repo / paths.REPO_LIBRARY_PATHS[name]
    if not library.is_dir():
        library = data / "libraries" / name
        library.mkdir(parents=True, exist_ok=True)
    environment[variable] = str(library)
print(json.dumps(environment))
'@ | & $offlinePython -B -X utf8 - $offlineRepo $offlineTempRoot $offlineData
if ($LASTEXITCODE -ne 0) { throw 'Offline environment preparation failed.' }
$offlineValues = $offlineJson | ConvertFrom-Json
# MSBuild wildcard imports need an ordinary drive path. Windows may return an
# extended-length spelling for the same local scratch directory.
if ($offlineValues.TEMP -match '^\\\\\?\\([A-Za-z]:\\.*)$') {
    $offlineValues.TEMP = $Matches[1]
    $offlineValues.TMP = $offlineValues.TEMP
}
foreach ($entry in $offlineValues.PSObject.Properties) {
    [Environment]::SetEnvironmentVariable($entry.Name, [string]$entry.Value, 'Process')
}
if ($offlineSdk) {
    $env:RHINOBEYOND_TEST_DOTNET = $offlineSdk
    $sdkDirectory = Split-Path $offlineSdk -Parent
    $otherPaths = @($env:PATH -split ';' | Where-Object { $_ -and $_ -ne $sdkDirectory })
    $env:PATH = (@($sdkDirectory) + $otherPaths) -join ';'
    Write-Output "Offline test SDK: $offlineSdk ($selectedVersion)"
}
if (-not (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue)) {
    $userPath = [Environment]::GetEnvironmentVariable('Path', 'User')
    foreach ($dir in @($userPath -split ';' | Where-Object { $_ })) {
        $uvCandidate = Join-Path $dir 'uv.exe'
        if (Test-Path -LiteralPath $uvCandidate -PathType Leaf) {
            $env:PATH = "$dir;$env:PATH"
            break
        }
    }
}
$env:RHINOBEYOND_TEST_PYTHON = $offlinePython
$env:FASTMCP_CHECK_FOR_UPDATES = 'off'
Write-Output "Offline test data: $offlineData"
Write-Output "Offline temporary files: $($offlineValues.TEMP)"
