# Uses the fixed local Python runtime. Never edits global Antigravity settings or mcp_config.json.
# Run as a script with &, not by dot-sourcing.
[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [ValidateRange(1024, 65535)]
    [int]$Port,

    [Parameter(Mandatory = $true)]
    [ValidatePattern('^\d+(\.\d+){1,3}([A-Za-z0-9.+-]*)$')]
    [string]$AlmondVersion,

    [Parameter(Mandatory = $true)]
    [ValidateRange(1, 2147483647)]
    [int]$RhinoPid,

    [string]$StateDb,
    [string]$WorkDir = (Get-Location).Path,
    [string]$ProjectRoot = '',
    [string]$Prompt,
    [switch]$CheckOnly,
    [switch]$RhinoTerminal,
    [switch]$Exec,
    [switch]$Resume,
    [string]$ResumeSessionId,
    [string]$RhinoStartTicks,
    [string]$AntigravityPath,
    [Parameter(Mandatory = $true)][string]$SessionPath,
    [Parameter(Mandatory = $true)][string]$SessionToken,
    [Parameter(Mandatory = $true)][string]$TempRoot
)

Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if ($Port -eq 5000) { throw 'Use a session slot port; legacy port 5000 is not supported.' }
if ($Exec -and $Prompt) { throw 'With -Exec, provide the prompt on stdin; do not also use -Prompt.' }
if ($Resume -and ($Exec -or $Prompt)) { throw 'Resume must be an interactive invocation without an initial prompt.' }
if ($ResumeSessionId -and -not $Resume) { throw 'ResumeSessionId requires -Resume.' }
if ($ResumeSessionId -and $ResumeSessionId -notmatch '^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$') {
    throw 'ResumeSessionId must be a session UUID.'
}
if ($SessionToken -notmatch '^[0-9a-fA-F]{32}$') {
    throw 'SessionToken must be a 32-character hex token.'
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
        $attributes = [IO.File]::GetAttributes($directory.FullName)
        if (($attributes -band [IO.FileAttributes]::ReparsePoint) -or
            -not ($attributes -band [IO.FileAttributes]::Directory)) {
            throw 'Antigravity temp path must use ordinary directories.'
        }
        $directory = $directory.Parent
    }
}

$launcher = Join-Path $PSScriptRoot 'mcp_server.py'
if (-not (Test-Path -LiteralPath $launcher -PathType Leaf)) { throw "Missing launcher: $launcher" }
if (-not $AntigravityPath -or $AntigravityPath -ieq 'auto' -or
    -not (Test-Path -LiteralPath $AntigravityPath -PathType Leaf)) {
    . (Join-Path $PSScriptRoot 'antigravity_path.ps1')
    $AntigravityPath = Resolve-AlmondAntigravity -PreferredPath $AntigravityPath
}
. (Join-Path $PSScriptRoot 'slots.ps1')
$pythonPath = Get-AlmondPython
if (-not (Test-Path -LiteralPath $AntigravityPath -PathType Leaf)) { throw "Antigravity executable missing: $AntigravityPath" }
if (-not (Test-Path -LiteralPath $pythonPath -PathType Leaf)) { throw 'The checkout Python runtime is missing. Run src/mcp/rebuild_environment.ps1.' }

$utf8 = New-Object System.Text.UTF8Encoding($false)
$fullWorkDir = [IO.Path]::GetFullPath($WorkDir)
$effectiveProjectRoot = if ($ProjectRoot) { [IO.Path]::GetFullPath($ProjectRoot) } else { $fullWorkDir }
$antigravityTempRoot = Join-Path ([IO.Path]::GetFullPath($TempRoot)) 'antigravity'
$mcpRoot = Join-Path $antigravityTempRoot $SessionToken
$agentsDir = Join-Path $mcpRoot '.agents'
$mcpConfigPath = Join-Path $agentsDir 'mcp_config.json'
$settingsPath = $null
$lease = $null
$printArgs = @('--input-format', 'stream-json', '--output-format', 'stream-json')

Push-Location -LiteralPath $fullWorkDir
$previousInput = [Console]::InputEncoding
$previousOutput = [Console]::OutputEncoding
$previousPipe = $OutputEncoding
$previousProjectRoot = $env:ALMOND_PROJECT_ROOT
$env:ALMOND_PROJECT_ROOT = $effectiveProjectRoot
try {
    [Console]::InputEncoding = $utf8
    [Console]::OutputEncoding = $utf8
    $OutputEncoding = $utf8
    # OS metadata only. This does not initialize Almond or send a Rhino script.
    $listeners = @(Get-NetTCPConnection -State Listen -ErrorAction Stop |
        Where-Object { $_.LocalAddress -eq '127.0.0.1' -and $_.LocalPort -eq $Port })
    if ($listeners.Count -ne 1 -or $listeners[0].OwningProcess -ne $RhinoPid) {
        throw "Port $Port is not uniquely owned by expected Rhino PID $RhinoPid. Run the Rhino script's Status/Inspect actions."
    }
    $rhino = Get-Process -Id $RhinoPid -ErrorAction Stop
    if ($rhino.ProcessName -ne 'Rhino') { throw "PID $RhinoPid is not a Rhino process." }
    if ($RhinoStartTicks -and $rhino.StartTime.ToUniversalTime().Ticks.ToString() -ne $RhinoStartTicks) {
        throw 'Rhino process start time differs from the bound session. PID may have been reused.'
    }

    $serverName = 'rhino_session'
    $globalServers = @(Get-AntigravityMcpServers -CliPath $AntigravityPath)
    foreach ($entry in $globalServers) {
        if ($entry.name -ieq $serverName) {
            throw "Reserved MCP name $serverName already exists in Antigravity config. Remove/rename that conflicting definition manually; this launcher edits no global config."
        }
    }

    $pythonArgs = @('-B', '-X', 'utf8', '-u', $launcher,
        '--port', [string]$Port, '--expected-version', $AlmondVersion,
        '--session', $SessionPath, '--token', $SessionToken,
        '--response-mode', 'include_text')
    if ($StateDb) {
        if (-not [System.IO.Path]::IsPathRooted($StateDb)) {
            throw 'StateDb must be an absolute path so its project identity is unambiguous.'
        }
        $pythonArgs += @('--state-db', $StateDb)
    }

    $serverEnv = [ordered]@{
        PYTHONUTF8 = '1'
        PYTHONIOENCODING = 'utf-8'
        PYTHONDONTWRITEBYTECODE = '1'
        ALMOND_PROJECT_ROOT = $effectiveProjectRoot
    }
    $inheritedVars = @('TEMP', 'TMP', 'TMPDIR', 'LOCALAPPDATA', 'WINDIR',
        'RHINO_MCP_LIBRARY_DIR', 'RHINO_MCP_DRAWING_ASSET_DIR', 'RHINO_MCP_DIAGRAM_ASSET_DIR',
        'RHINO_MCP_GENERATED_ASSET_DIR', 'RHINO_MCP_DRAWING_RECIPE_DIR', 'RHINO_MCP_DRAFTING_DIR',
        'RHINO_MCP_CAPSULE_DIR', 'RHINO_MCP_MATERIAL_DIR', 'RHINO_MCP_CONSTRUCTION_DIR', 'RHINO_MCP_HISTORY_DIR')
    foreach ($varName in $inheritedVars) {
        $varValue = [Environment]::GetEnvironmentVariable($varName, 'Process')
        if (-not [string]::IsNullOrEmpty($varValue)) {
            $serverEnv[$varName] = $varValue
        }
    }

    $mcpConfig = [ordered]@{
        mcpServers = [ordered]@{
            $serverName = [ordered]@{
                command = $pythonPath
                args = @($pythonArgs)
                cwd = $effectiveProjectRoot
                timeoutSeconds = 600
                env = $serverEnv
            }
        }
    }
    # Reserve this generation until agy exits. Never reuse an exposed workspace.
    Assert-DirectoryTree ([IO.Path]::GetDirectoryName($antigravityTempRoot))
    [IO.Directory]::CreateDirectory($antigravityTempRoot) | Out-Null
    Assert-DirectoryTree $antigravityTempRoot
    $lockPath = Join-Path $antigravityTempRoot "$SessionToken.lock"
    try {
        $lease = [IO.FileStream]::new($lockPath, [IO.FileMode]::CreateNew, [IO.FileAccess]::Write,
            [IO.FileShare]::None, 4096, [IO.FileOptions]::DeleteOnClose)
    } catch [IO.IOException] {
        throw 'Antigravity session directory is already in use or could not be reserved.'
    }
    $agyArgs = @('--add-dir', $mcpRoot)
    if ($RhinoTerminal) {
        $settingsPath = Join-Path $mcpRoot 'cli_settings.json'
        $agyArgs += @('--settings', $settingsPath)
    }

    Write-Host "Almond -> Rhino PID $RhinoPid (port $Port) [Antigravity]"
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
            config_path = $mcpConfigPath
            add_dir = $mcpRoot
            settings_path = $settingsPath
            mcp_config = $mcpConfig
            launch_args = @($agyArgs)
            global_servers = @($globalServers)
        } | ConvertTo-Json -Depth 8
        Write-Host 'CHECK ONLY: OS port/PID and global roster checked; proposed config shown but not written. MCP handshakes were NOT checked; Almond was NOT initialized.'
    } else {
        if ([IO.Directory]::Exists($mcpRoot) -or [IO.File]::Exists($mcpRoot)) {
            throw 'Antigravity session directory already exists. Existing files were preserved.'
        }
        New-Item -ItemType Directory -Path $mcpRoot -ErrorAction Stop | Out-Null
        New-Item -ItemType Directory -Path $agentsDir -ErrorAction Stop | Out-Null
        [IO.File]::WriteAllBytes($mcpConfigPath, $utf8.GetBytes(($mcpConfig | ConvertTo-Json -Depth 6)))
        if ($settingsPath) {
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
        # A new CLI invocation has to use this launcher again; ordinary `agy`
        # intentionally has no Almond registration from this script.
        if ($code -ne 0) { throw "Antigravity CLI exited with code $code." }
    }
}
finally {
    try {
        $env:ALMOND_PROJECT_ROOT = $previousProjectRoot
        [Console]::InputEncoding = $previousInput
        [Console]::OutputEncoding = $previousOutput
        $OutputEncoding = $previousPipe
        Pop-Location
    } finally {
        # Only the lock has a retained handle. Leave the client-visible paths alone.
        if ($null -ne $lease) { $lease.Dispose() }
    }
}
