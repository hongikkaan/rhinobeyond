# Uses the globally registered rhinobeyond MCP server (antigravity_host.py).
# Never edits global Antigravity settings or mcp_config.json. Run with &, not by dot-sourcing.
[CmdletBinding()]
param(
    [string]$WorkDir = (Get-Location).Path,
    [string]$ProjectRoot = '',
    [string]$Prompt,
    [switch]$CheckOnly,
    [switch]$RhinoTerminal,
    [switch]$Exec,
    [switch]$Resume,
    [string]$ResumeSessionId,
    [string]$AntigravityPath,
    [string]$TempRoot = ''
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($Exec -and $Prompt) { throw 'With -Exec, provide the prompt on stdin; do not also use -Prompt.' }
if ($Resume -and ($Exec -or $Prompt)) { throw 'Resume must be an interactive invocation without an initial prompt.' }
if ($ResumeSessionId -and -not $Resume) { throw 'ResumeSessionId requires -Resume.' }
if ($ResumeSessionId -and $ResumeSessionId -notmatch '^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$') {
    throw 'ResumeSessionId must be a session UUID.'
}

function Get-AntigravityMcpServers([string]$CliPath) {
    $raw = & $CliPath mcp list
    if ($LASTEXITCODE -ne 0) { throw 'agy mcp list failed. No interactive Antigravity session was started.' }
    $servers = @()
    foreach ($line in @($raw)) {
        $text = [string]$line
        if ([string]::IsNullOrWhiteSpace($text)) { continue }
        if ($text -match '^\s*NAME\s+TYPE\s+STATUS\b') { continue }
        if ($text -match '^\s*(?:No MCP servers|[-=]+)\b') { continue }
        if ($text -match '^\s*(?<name>\S+)\s+(?<type>stdio|http|sse|streamable[_-]?http)\s+(?<status>enabled|disabled)\b') {
            $servers += [pscustomobject]@{
                name = $Matches.name
                type = $Matches.type
                status = $Matches.status
            }
        }
    }
    return $servers
}

function Assert-DirectoryTree([string]$Path) {
    # Never follow a redirected temp directory into another workspace.
    $directory = [IO.DirectoryInfo]::new($Path)
    while ($null -ne $directory) {
        if ($directory.Exists) {
            $attributes = [IO.File]::GetAttributes($directory.FullName)
            if (($attributes -band [IO.FileAttributes]::ReparsePoint) -or
                -not ($attributes -band [IO.FileAttributes]::Directory)) {
                throw 'Antigravity temp path must use ordinary directories.'
            }
        }
        $directory = $directory.Parent
    }
}

if (-not $AntigravityPath -or $AntigravityPath -ieq 'auto' -or
    -not (Test-Path -LiteralPath $AntigravityPath -PathType Leaf)) {
    . (Join-Path $PSScriptRoot 'antigravity_path.ps1')
    $AntigravityPath = Resolve-RhinoBeyondAntigravity -PreferredPath $AntigravityPath
}
if (-not (Test-Path -LiteralPath $AntigravityPath -PathType Leaf)) { throw "Antigravity executable missing: $AntigravityPath" }

$utf8 = New-Object System.Text.UTF8Encoding($false)
$fullWorkDir = [IO.Path]::GetFullPath($WorkDir)
$effectiveProjectRoot = if ($ProjectRoot) { [IO.Path]::GetFullPath($ProjectRoot) } else { $fullWorkDir }
$settingsPath = $null
$settingsDir = $null
$printArgs = @('--input-format', 'stream-json', '--output-format', 'stream-json')

Push-Location -LiteralPath $fullWorkDir
$previousInput = [Console]::InputEncoding
$previousOutput = [Console]::OutputEncoding
$previousPipe = $OutputEncoding
$previousProjectRoot = $env:RHINOBEYOND_PROJECT_ROOT
$env:RHINOBEYOND_PROJECT_ROOT = $effectiveProjectRoot
try {
    [Console]::InputEncoding = $utf8
    [Console]::OutputEncoding = $utf8
    $OutputEncoding = $utf8

    $serverName = 'rhinobeyond'
    $globalServers = @(Get-AntigravityMcpServers -CliPath $AntigravityPath)
    $beyondEntry = @($globalServers | Where-Object { $_.name -ieq $serverName })
    if ($beyondEntry.Count -eq 0) {
        throw "Global Antigravity MCP '$serverName' is not configured. Register src/runtime/beyond/antigravity_host.py as '$serverName' in Antigravity MCP settings first."
    }
    if ($beyondEntry[0].status -ine 'enabled') {
        throw "Global Antigravity MCP '$serverName' is disabled. Run 'agy mcp enable $serverName' first."
    }

    $agyArgs = @()
    if ($RhinoTerminal) {
        $baseTemp = if ($TempRoot) { [IO.Path]::GetFullPath($TempRoot) } else { [IO.Path]::GetTempPath() }
        $antigravityTempRoot = Join-Path $baseTemp 'antigravity'
        $runId = [Guid]::NewGuid().ToString('N')
        $settingsDir = Join-Path $antigravityTempRoot $runId
        $settingsPath = Join-Path $settingsDir 'cli_settings.json'
        $agyArgs += @('--settings', $settingsPath)
    }

    Write-Host "RhinoBeyond -> Antigravity CLI ($fullWorkDir)"
    if ($CheckOnly) {
        if ($Exec) {
            $agyArgs += $printArgs
        } elseif ($Resume) {
            if ($ResumeSessionId) { $agyArgs += @('--conversation', $ResumeSessionId) }
            else { $agyArgs += '--continue' }
        } elseif ($Prompt) {
            $agyArgs += @('--prompt-interactive', $Prompt)
        }
        [ordered]@{
            server = $serverName
            mode = 'beyond'
            settings_path = $settingsPath
            launch_args = @($agyArgs)
            global_servers = @($globalServers)
        } | ConvertTo-Json -Depth 8
        Write-Host 'CHECK ONLY: Global rhinobeyond registration checked; no files written and no Antigravity session started.'
    } else {
        if ($settingsPath) {
            $antigravityTempRoot = [IO.Path]::GetDirectoryName($settingsDir)
            Assert-DirectoryTree ([IO.Path]::GetDirectoryName($antigravityTempRoot))
            [IO.Directory]::CreateDirectory($antigravityTempRoot) | Out-Null
            Assert-DirectoryTree $antigravityTempRoot
            New-Item -ItemType Directory -Path $settingsDir -ErrorAction Stop | Out-Null
            $cliSettings = [ordered]@{ altScreenMode = 'never' }
            [IO.File]::WriteAllBytes($settingsPath, $utf8.GetBytes(($cliSettings | ConvertTo-Json -Compress)))
        }

        if ($Exec) {
            $message = @{ event = 'user'; message = @{ content = [Console]::In.ReadToEnd() } }
            $message | ConvertTo-Json -Depth 3 -Compress | & $AntigravityPath @agyArgs @printArgs
        } else {
            if ($Resume) {
                if ($ResumeSessionId) { $agyArgs += @('--conversation', $ResumeSessionId) }
                else { $agyArgs += '--continue' }
            }
            if ($Prompt) { $agyArgs += @('--prompt-interactive', $Prompt) }
            & $AntigravityPath @agyArgs
        }
        $code = $LASTEXITCODE
        if ($code -ne 0) { throw "Antigravity CLI exited with code $code." }
    }
}
finally {
    $env:RHINOBEYOND_PROJECT_ROOT = $previousProjectRoot
    [Console]::InputEncoding = $previousInput
    [Console]::OutputEncoding = $previousOutput
    $OutputEncoding = $previousPipe
    Pop-Location
}
