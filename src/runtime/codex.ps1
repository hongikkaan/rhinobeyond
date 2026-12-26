# Uses the fixed local Python runtime and beyond/codex_host.py as rhinobeyond.
# Run as a script with &, not by dot-sourcing. Never edits Codex config.toml.
# This is a CLI-scoped configuration override, not a security sandbox.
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
    [string]$CodexPath
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($Exec -and $Prompt) { throw 'With -Exec, provide the prompt on stdin; do not also use -Prompt.' }
if ($Resume -and ($Exec -or $Prompt)) { throw 'Resume must be an interactive invocation without an initial prompt.' }
if ($ResumeSessionId -and -not $Resume) { throw 'ResumeSessionId requires -Resume.' }
if ($ResumeSessionId -and $ResumeSessionId -notmatch '^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$') {
    throw 'ResumeSessionId must be a session UUID.'
}

# Single-quoted TOML literals avoid embedded double-quote loss in legacy
# Windows PowerShell's native argument passing. Reject unsupported literals.
function ConvertTo-TomlLiteral([string]$Value) {
    if ($Value.Contains("'''") -or $Value.Contains("`r") -or $Value.Contains("`n")) {
        throw 'A launcher path/value contains three consecutive apostrophes or a newline, which is unsupported.'
    }
    if ($Value.Contains("'")) { return "'''" + $Value + "'''" }
    return "'" + $Value + "'"
}

function Get-CodexMcpList([string]$CodexPath, [string[]]$Overrides = @()) {
    $callArgs = @($Overrides) + @('mcp', 'list', '--json')
    $raw = & $CodexPath @callArgs
    if ($LASTEXITCODE -ne 0) { throw 'codex mcp list failed. No interactive Codex session was started.' }
    try { return (($raw -join "`n") | ConvertFrom-Json) }
    catch { throw 'Unexpected output from codex mcp list --json. Check the installed CLI version.' }
}

$beyondHost = Join-Path $PSScriptRoot 'beyond\codex_host.py'
if (-not (Test-Path -LiteralPath $beyondHost -PathType Leaf)) { throw "Missing beyond host: $beyondHost" }
if (-not $CodexPath -or $CodexPath -ieq 'auto' -or
    -not (Test-Path -LiteralPath $CodexPath -PathType Leaf)) {
    . (Join-Path $PSScriptRoot 'codex_path.ps1')
    $CodexPath = Resolve-RhinoBeyondCodex -PreferredPath $CodexPath
}
. (Join-Path $PSScriptRoot 'slots.ps1')
$pythonPath = Get-RhinoBeyondPython
if (-not (Test-Path -LiteralPath $CodexPath -PathType Leaf)) { throw "Codex executable missing: $CodexPath" }
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) { throw 'The checkout Python runtime is missing. Run src/mcp/rebuild_environment.ps1.' }

$effectiveProjectRoot = if ($ProjectRoot) { [IO.Path]::GetFullPath($ProjectRoot) } else { [IO.Path]::GetFullPath($WorkDir) }
Push-Location -LiteralPath $WorkDir
$previousInput = [Console]::InputEncoding
$previousOutput = [Console]::OutputEncoding
$previousPipe = $OutputEncoding
$previousProjectRoot = $env:RHINOBEYOND_PROJECT_ROOT
$env:RHINOBEYOND_PROJECT_ROOT = $effectiveProjectRoot
try {
    [Console]::InputEncoding = New-Object System.Text.UTF8Encoding($false)
    [Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false)
    $OutputEncoding = New-Object System.Text.UTF8Encoding($false)

    $serverName = 'rhinobeyond'
    $overrides = @()
    if ($RhinoTerminal) {
        # Hosted Apps and plugin MCPs are added at runtime and
        # need not appear in `mcp list`. Disable their sources for this process.
        # Ordinary user skills remain available; no config/auth files are edited.
        $overrides += @('-c', 'features.apps=false', '-c', 'features.plugins=false')
    }
    $baseServers = @(Get-CodexMcpList -CodexPath $codexPath -Overrides $overrides)
    foreach ($entry in $baseServers) {
        if ($null -eq $entry) { continue }
        $name = [string]$entry.name
        if ($name -eq $serverName) {
            if ($entry.transport.type -ne 'stdio') {
                throw "Existing MCP '$serverName' uses non-stdio transport ($($entry.transport.type)). Remove/rename it manually; this launcher edits no config."
            }
            continue
        }
        if ($name -notmatch '^[A-Za-z0-9_-]+$') {
            throw "Unsupported MCP name for dotted CLI overrides: $name. No session was started."
        }
        # Explicitly disable other configured MCPs for THIS run; never use mcp_servers={}.
        if ($entry.enabled -eq $false) { continue }
        if ($entry.transport.type -eq 'stdio') {
            $overrides += @('-c', "mcp_servers.$name.command=$(ConvertTo-TomlLiteral ([string]$entry.transport.command))")
        } elseif ($entry.transport.type -eq 'streamable_http') {
            $overrides += @('-c', "mcp_servers.$name.url=$(ConvertTo-TomlLiteral ([string]$entry.transport.url))")
        }
        $overrides += @('-c', "mcp_servers.$name.enabled=false")
    }

    $pythonArgs = @('-B', '-X', 'utf8', '-u', $beyondHost)
    $arrayToml = '[' + (($pythonArgs | ForEach-Object { ConvertTo-TomlLiteral $_ }) -join ',') + ']'
    $overrides += @('-c', "mcp_servers.$serverName.command=$(ConvertTo-TomlLiteral $pythonPath)")
    $overrides += @('-c', "mcp_servers.$serverName.args=$arrayToml")
    $overrides += @('-c', "mcp_servers.$serverName.cwd=$(ConvertTo-TomlLiteral $effectiveProjectRoot)")
    $overrides += @('-c', "mcp_servers.$serverName.enabled=true")
    $overrides += @('-c', "mcp_servers.$serverName.required=true")
    $overrides += @('-c', "mcp_servers.$serverName.startup_timeout_sec=120")
    $overrides += @('-c', "mcp_servers.$serverName.tool_timeout_sec=240")
    $overrides += @('-c', "mcp_servers.$serverName.env.PYTHONUTF8='1'")
    $overrides += @('-c', "mcp_servers.$serverName.env.PYTHONIOENCODING='utf-8'")
    $runtimeEnv = @('TEMP', 'TMP', 'TMPDIR', 'PYTHONDONTWRITEBYTECODE', 'LOCALAPPDATA', 'WINDIR', 'RHINOBEYOND_PROJECT_ROOT',
        'RHINO_MCP_LIBRARY_DIR', 'RHINO_MCP_DRAWING_ASSET_DIR', 'RHINO_MCP_DIAGRAM_ASSET_DIR',
        'RHINO_MCP_GENERATED_ASSET_DIR', 'RHINO_MCP_DRAWING_RECIPE_DIR', 'RHINO_MCP_DRAFTING_DIR',
        'RHINO_MCP_CAPSULE_DIR', 'RHINO_MCP_MATERIAL_DIR', 'RHINO_MCP_CONSTRUCTION_DIR', 'RHINO_MCP_HISTORY_DIR')
    $envToml = '[' + (($runtimeEnv | ForEach-Object { ConvertTo-TomlLiteral $_ }) -join ',') + ']'
    $overrides += @('-c', "mcp_servers.$serverName.env_vars=$envToml")

    # Validate merged config rather than assuming inherited MCPs disappeared.
    $effective = @(Get-CodexMcpList -CodexPath $codexPath -Overrides $overrides)
    $active = @($effective | Where-Object { $_.enabled -ne $false })
    if ($active.Count -ne 1 -or $active[0].name -ne $serverName) {
        throw 'Merged MCP roster was not RhinoBeyond-only. Check managed/plugin/project config. No interactive session was started.'
    }
    Write-Host "RhinoBeyond -> Codex CLI ($effectiveProjectRoot)"

    if ($CheckOnly) {
        $effective | Select-Object name, enabled | ConvertTo-Json -Depth 3
        Write-Host 'CHECK ONLY: Configured MCP roster checked. Runtime-injected tools and MCP handshakes were NOT checked.'
    }
    else {
        if ($Exec) {
            $overrides += @('exec', '--json', '--ephemeral', '-')
        } else {
            $overrides = @('--no-daemon') + $overrides
            if ($RhinoTerminal) {
                # Keep panel scrollback reachable while Codex is open.
                $overrides += '--no-alt-screen'
            }
            if ($Resume) {
                $overrides += @('resume', '--cd', $WorkDir)
                if ($ResumeSessionId) { $overrides += @($ResumeSessionId) }
            }
        }
        if ($Prompt) { $overrides += @($Prompt) }
        & $codexPath @overrides
        $code = $LASTEXITCODE
        if ($code -ne 0) { throw "Codex exited with code $code." }
    }
}
finally {
    $env:RHINOBEYOND_PROJECT_ROOT = $previousProjectRoot
    [Console]::InputEncoding = $previousInput
    [Console]::OutputEncoding = $previousOutput
    $OutputEncoding = $previousPipe
    Pop-Location
}
