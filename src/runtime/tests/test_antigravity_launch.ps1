# Verify Antigravity CLI discovery, CheckOnly config/roster checks, launch flags, and terminal_almond routing.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Antigravity, [switch]$ExecOnly, [switch]$RosterOnly)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../..'))
$launcher = Join-Path $repo 'src/runtime/antigravity.ps1'
$pathHelper = Join-Path $repo 'src/runtime/antigravity_path.ps1'
$terminalAlmond = Join-Path $repo 'src/runtime/terminal_almond.ps1'
$checkoutPython = Join-Path $repo 'src/engine/.venv/Scripts/python.exe'
$probeExecutable = (Resolve-Path -LiteralPath $Antigravity).Path
$probeDirectory = Join-Path $repo ('data/antigravity-config-' + [guid]::NewGuid().ToString('N'))
$wrapper = Join-Path $probeDirectory 'resolve_agy.ps1'
$probeLaunch = Join-Path $probeDirectory 'launch.json'
$probeTemp = Join-Path $probeDirectory 'tmp'
$probeSession = Join-Path $probeDirectory 'ready.json'
$token = 'a1b2c3d4e5f6a1b2c3d4e5f6a1b2c3d4'
$null = New-Item -ItemType Directory -Path $probeDirectory, $probeTemp -Force

function Get-NetTCPConnection {
    param($State, $ErrorAction)
    [pscustomobject]@{LocalAddress='127.0.0.1'; LocalPort=5501; OwningProcess=12345}
}
function Get-Process {
    param($Id, $ErrorAction)
    [pscustomobject]@{ProcessName='Rhino'}
}
function Test-Path {
    param($LiteralPath, $PathType)
    if ($LiteralPath -eq $checkoutPython) { return $true }
    Microsoft.PowerShell.Management\Test-Path -LiteralPath $LiteralPath -PathType $PathType
}

try {
    # 1. Verify antigravity_path.ps1 resolves the installed agy.exe cleanly.
    . $pathHelper
    $resolved = Resolve-AlmondAntigravity -PreferredPath $probeExecutable
    if ($resolved -ine $probeExecutable) {
        throw "Resolve-AlmondAntigravity returned $resolved instead of $probeExecutable."
    }

    # 2. Check session config without initializing any configured MCP servers.
    $rosterWrapper = Join-Path $probeDirectory 'list_agy.ps1'
    @'
if (($args -join ' ') -ne 'mcp list') { throw 'Unexpected agent launch.' }
Write-Output 'NAME TYPE STATUS COMMAND/URL'
Write-Output 'other_server stdio enabled python.exe'
$global:LASTEXITCODE = 0
'@ | Set-Content -LiteralPath $rosterWrapper -Encoding UTF8
    $parameters = @{
        Port=5501; AlmondVersion='0.7.0rc2'; RhinoPid=12345; WorkDir=$probeDirectory;
        SessionPath=$probeSession; SessionToken=$token; TempRoot=$probeTemp;
        AntigravityPath=$rosterWrapper
    }
    $checkRaw = (& $launcher @parameters -RhinoTerminal -CheckOnly 6>$null) -join "`n"
    $checkJson = ($checkRaw -split "`r?`n(?=\{)" | Select-Object -First 1)
    # Remove trailing non-JSON status lines if present
    $braceEnd = $checkRaw.LastIndexOf('}')
    if ($braceEnd -lt 0) { throw "CheckOnly did not output JSON summary: $checkRaw" }
    $summary = $checkRaw.Substring(0, $braceEnd + 1) | ConvertFrom-Json

    if ($summary.server -ne 'rhino_session') { throw 'Expected server name rhino_session.' }
    $cfg = $summary.mcp_config.mcpServers.rhino_session
    if ($cfg.command -ne $checkoutPython) { throw "Unexpected command: $($cfg.command)" }
    if ($cfg.timeoutSeconds -ne 600) { throw "Unexpected timeoutSeconds: $($cfg.timeoutSeconds)" }
    if (($cfg.args -join ' ') -notmatch '--response-mode include_text') {
        throw 'Expected --response-mode include_text in mcp_config args.'
    }
    if ($cfg.env.PYTHONUTF8 -ne '1' -or $cfg.env.PYTHONIOENCODING -ne 'utf-8') {
        throw 'Expected UTF-8 env vars in mcp_config.'
    }
    if ($summary.launch_args -notcontains '--add-dir' -or $summary.launch_args -notcontains '--settings') {
        throw 'Expected --add-dir and --settings in RhinoTerminal CheckOnly launch_args.'
    }
    $expectedRoot = Join-Path $probeTemp ("antigravity\$token")
    if (Test-Path -LiteralPath $expectedRoot -PathType Container) {
        throw 'CheckOnly left temporary antigravity workspace behind.'
    }
    # The real launch must leave a pre-existing generation intact.
    $null = New-Item -ItemType Directory -Path $expectedRoot
    $sentinel = Join-Path $expectedRoot 'existing.txt'
    Set-Content -LiteralPath $sentinel -Value 'already present'
    $occupied = $false
    try {
        & $launcher @parameters 6>$null | Out-Null
    } catch {
        if ($_.Exception.Message -notmatch 'session directory already exists') { throw }
        $occupied = $true
    }
    if (-not $occupied -or (Get-Content -LiteralPath $sentinel -Raw).Trim() -ne 'already present') {
        throw 'The launcher must preserve a pre-existing directory.'
    }
    Remove-Item -LiteralPath $expectedRoot -Recurse -Force

    # 3. Verify global rhino_session collision is rejected without launching.
    $conflictWrapper = Join-Path $probeDirectory 'conflict_agy.ps1'
    @'
if ($args.Count -ge 2 -and $args[0] -eq 'mcp' -and $args[1] -eq 'list') {
    Write-Output 'NAME           TYPE   STATUS   COMMAND/URL'
    Write-Output 'rhino_session  stdio  enabled  python.exe'
    $global:LASTEXITCODE = 0
    return
}
throw 'Should not launch when global rhino_session conflicts.'
'@ | Set-Content -LiteralPath $conflictWrapper -Encoding UTF8
    $conflictThrown = $false
    try {
        & $launcher -Port 5501 -AlmondVersion '0.7.0rc2' -RhinoPid 12345 -WorkDir $probeDirectory `
            -SessionPath $probeSession -SessionToken $token -TempRoot $probeTemp `
            -AntigravityPath $conflictWrapper -CheckOnly 6>$null | Out-Null
    } catch {
        if ($_.Exception.Message -match 'rhino_session already exists') { $conflictThrown = $true }
        else { throw }
    }
    if (-not $conflictThrown) { throw 'Expected rejection when global agy mcp list contains rhino_session.' }

    # Verify a freshly installed CLI with no global MCP definitions.
    if (-not $ExecOnly) {
        $emptyWrapper = Join-Path $probeDirectory 'empty_agy.ps1'
        @'
if (($args -join ' ') -ne 'mcp list') { throw 'Unexpected agent launch.' }
Write-Output 'No MCP servers configured.'
$global:LASTEXITCODE = 0
'@ | Set-Content -LiteralPath $emptyWrapper -Encoding UTF8
        $empty = (& $launcher -Port 5501 -AlmondVersion '0.7.0rc2' -RhinoPid 12345 -WorkDir $probeDirectory `
            -SessionPath $probeSession -SessionToken $token -TempRoot $probeTemp `
            -AntigravityPath $emptyWrapper -CheckOnly 6>$null) -join "`n"
        $summary = $empty.Substring(0, $empty.LastIndexOf('}') + 1) | ConvertFrom-Json
        if ($summary.global_servers.Count -ne 0 -or $summary.server -ne 'rhino_session') {
            throw 'An empty global roster must allow the document MCP configuration.'
        }
        if ($RosterOnly) { return }
    }

    # 4. Verify launch arguments across RhinoTerminal new/resume/exec and separate window modes.
    $snapshotScript = Join-Path $probeDirectory 'snapshot_settings.ps1'
    @'
# Capture CLI args and the temporary settings/mcp_config contents during execution.
param()
if ($args.Count -ge 2 -and $args[0] -eq 'mcp' -and $args[1] -eq 'list') {
    Write-Output 'NAME         TYPE   STATUS   COMMAND/URL'
    Write-Output 'rhinobeyond  stdio  enabled  C:\example\python.exe'
    $global:LASTEXITCODE = 0
    return
}
$settingsSnapshot = $null
$recordSnapshot = $null
for ($i = 0; $i -lt $args.Count - 1; $i++) {
    if ($args[$i] -eq '--settings' -and (Microsoft.PowerShell.Management\Test-Path -LiteralPath $args[$i+1] -PathType Leaf)) {
        $settingsSnapshot = Get-Content -LiteralPath $args[$i+1] -Raw -Encoding UTF8 | ConvertFrom-Json
    }
    if ($args[$i] -ceq '--conversation') {
        $record = Join-Path $fixtureHistory ($args[$i+1] + '.json')
        $recordSnapshot = Get-Content -LiteralPath $record -Raw -Encoding UTF8 | ConvertFrom-Json
    }
}
if ($verifyOverlap) {
    $dir = $args[1]
    $config = Join-Path $dir '.agents/mcp_config.json'
    $original = Get-Content -LiteralPath $config -Raw
    $rejected = $false
    try {
        & $launcherUnderTest @mockParams -CheckOnly 6>$null | Out-Null
    } catch {
        if ($_.Exception.Message -notmatch 'already in use') { throw }
        $rejected = $true
    }
    if (-not $rejected -or (Get-Content -LiteralPath $config -Raw) -cne $original) {
        throw 'Overlapping launch must preserve the active MCP configuration.'
    }
}
if ($replaceConfig) {
    [IO.File]::WriteAllText((Join-Path $args[1] '.agents/mcp_config.json'), $authoredConfig)
    [IO.File]::WriteAllText((Join-Path $args[1] 'cli_settings.json'), $authoredSettings)
}
$messages = @($input)
[pscustomobject]@{
    args = @($args)
    settings = $settingsSnapshot
    record = $recordSnapshot
    messages = $messages
} | ConvertTo-Json -Depth 6 -Compress | Set-Content -LiteralPath $probeLaunch -Encoding UTF8
$global:LASTEXITCODE = 0
'@ | Set-Content -LiteralPath $wrapper -Encoding UTF8

    $sessionId = '12345678-1234-1234-1234-123456789abc'
    $fixtureHistory = Join-Path $probeDirectory 'fixture-history'
    $null = New-Item -ItemType Directory -Path $fixtureHistory
    $fixtureRecord = Join-Path $fixtureHistory ($sessionId + '.json')
    $priorTurn = 'existing offline conversation turn'
    @{id=$sessionId; turn=$priorTurn} | ConvertTo-Json -Compress | Set-Content -LiteralPath $fixtureRecord -Encoding UTF8
    $fixtureHash = (Get-FileHash -LiteralPath $fixtureRecord).Hash
    $launcherUnderTest = $launcher
    $mockParams = @{
        Port=5501; AlmondVersion='0.7.0rc2'; RhinoPid=12345; WorkDir=$probeDirectory;
        SessionPath=$probeSession; SessionToken=$token; TempRoot=$probeTemp;
        AntigravityPath=$wrapper
    }
    $verifyOverlap = $false
    $replaceConfig = $false
    if (-not $ExecOnly) {
        $verifyOverlap = $true
        $mockParams.SessionToken = [guid]::NewGuid().ToString('N')
        & $launcher @mockParams -RhinoTerminal 6>$null
        $verifyOverlap = $false
        Remove-Item -LiteralPath $probeLaunch -Force
    }
    foreach ($case in @(
        @{Name='RhinoTerminal new'; Flags=@{RhinoTerminal=$true}; ExpectSettings=$true; MustContain=@('--add-dir','--settings'); MustNotContain=@('--continue','--conversation','--print=')},
        @{Name='RhinoTerminal resume picker'; Flags=@{RhinoTerminal=$true; Resume=$true}; ExpectSettings=$true; MustContain=@('--add-dir','--settings','--continue'); MustNotContain=@('--conversation')},
        @{Name='RhinoTerminal resume id'; Flags=@{RhinoTerminal=$true; Resume=$true; ResumeSessionId=$sessionId}; ExpectSettings=$true; MustContain=@('--add-dir','--settings','--conversation',$sessionId); MustNotContain=@('--continue')},
        @{Name='Separate window new'; Flags=@{}; ExpectSettings=$false; MustContain=@('--add-dir'); MustNotContain=@('--settings','--continue','--conversation')},
        @{Name='Separate window resume'; Flags=@{Resume=$true; ResumeSessionId=$sessionId}; ExpectSettings=$false; MustContain=@('--add-dir','--conversation',$sessionId); MustNotContain=@('--settings')}
    )) {
        $flags = $case.Flags
        $mockParams.SessionToken = [guid]::NewGuid().ToString('N')
        & $launcher @mockParams @flags 6>$null
        $actual = Get-Content -LiteralPath $probeLaunch -Raw -Encoding UTF8 | ConvertFrom-Json
        Remove-Item -LiteralPath $probeLaunch -Force
        $workspace = Join-Path $probeTemp ("antigravity\" + $mockParams.SessionToken)
        $configFile = Join-Path $workspace '.agents/mcp_config.json'
        $settingsFile = Join-Path $workspace 'cli_settings.json'
        $leaseFile = "$workspace.lock"
        if ((Test-Path -LiteralPath $leaseFile -PathType Any) -or -not (Test-Path -LiteralPath $configFile -PathType Leaf)) {
            throw 'After exit the launch lease must be gone and the exposed MCP config preserved.'
        }
        if ((Test-Path -LiteralPath $settingsFile -PathType Leaf) -ne $case.ExpectSettings) {
            throw "Unexpected preserved settings file after $($case.Name)."
        }
        $preserved = Get-Content -LiteralPath $configFile -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($preserved.mcpServers.rhino_session.args -notcontains $mockParams.SessionToken) {
            throw 'Preserved config belongs to a different generation.'
        }
        # Diagnosis on the same binding does not change the preserved workspace.
        $configHash = (Get-FileHash -LiteralPath $configFile).Hash
        & $launcher @mockParams @flags -CheckOnly 6>$null | Out-Null
        if ((Get-FileHash -LiteralPath $configFile).Hash -ne $configHash -or (Test-Path -LiteralPath $leaseFile -PathType Any)) {
            throw 'CheckOnly changed retained files or left a launch lease.'
        }
        if ($flags.ContainsKey('ResumeSessionId')) {
            if ($actual.record.id -cne $sessionId -or $actual.record.turn -cne $priorTurn -or
                (Get-FileHash -LiteralPath $fixtureRecord).Hash -ne $fixtureHash) {
                throw 'Resume must select the exact synthetic conversation and preserve its existing record.'
            }
        } elseif ($null -ne $actual.record) {
            throw 'An explicit conversation was opened without specifying its ID.'
        }
        foreach ($tokenArg in $case.MustContain) {
            if ($actual.args -notcontains $tokenArg) {
                throw "Missing expected arg '$tokenArg' for $($case.Name). Actual: $($actual.args -join ' ')"
            }
        }
        foreach ($tokenArg in $case.MustNotContain) {
            if ($actual.args -contains $tokenArg) {
                throw "Unexpected arg '$tokenArg' for $($case.Name). Actual: $($actual.args -join ' ')"
            }
        }
        if ($case.ExpectSettings) {
            if ($null -eq $actual.settings -or $actual.settings.altScreenMode -ne 'never') {
                throw "Expected altScreenMode='never' in --settings for $($case.Name)."
            }
        } elseif ($null -ne $actual.settings) {
            throw "Did not expect --settings for $($case.Name)."
        }
    }

    if (-not $ExecOnly) {
        $replaceConfig = $true
        $mockParams.SessionToken = [guid]::NewGuid().ToString('N')
        $authoredConfig = '{"mcpServers":{"fixture":{"command":"offline-example"}}}'
        $authoredSettings = '{"altScreenMode":"Never"}'
        & $launcher @mockParams -RhinoTerminal 6>$null 3>$null
        $preservedRoot = Join-Path $probeTemp ("antigravity\" + $mockParams.SessionToken)
        $changedConfig = Join-Path $preservedRoot '.agents/mcp_config.json'
        $changedSettings = Join-Path $preservedRoot 'cli_settings.json'
        if ([IO.File]::ReadAllText($changedConfig) -cne $authoredConfig -or
            [IO.File]::ReadAllText($changedSettings) -cne $authoredSettings) {
            throw 'Launcher must preserve replacements after the CLI exits.'
        }
    }

    # One large multiline prompt must travel as a single stdin event, not an argument.
    $prompt = "도면 검토`r`n" + ('x' * 40000)
    if ($ExecOnly) {
        $mockParams.SessionToken = [guid]::NewGuid().ToString('N')
        & $launcher @mockParams -Exec 6>$null
        $actual = Get-Content -LiteralPath $probeLaunch -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($actual.messages.Count -ne 1 -or $actual.args -notcontains '--input-format' -or
            @($actual.args | Where-Object { $_ -like '--print=*' }).Count -ne 0) {
            throw 'Exec must send one prompt over stdin without a print argument.'
        }
        $message = $actual.messages[0] | ConvertFrom-Json
        if ($message.event -ne 'user' -or $message.message.content -cne $prompt) {
            throw 'Exec altered the user prompt.'
        }
        return
    }
    $inputFile = Join-Path $probeDirectory 'prompt.txt'
    [IO.File]::WriteAllText($inputFile, $prompt, [Text.UTF8Encoding]::new($false))
    $shell = (Microsoft.PowerShell.Management\Get-Process -Id $PID -ErrorAction Stop).Path
    $execArgs = "-NoProfile -NonInteractive -File `"$PSCommandPath`" -Antigravity `"$probeExecutable`" -ExecOnly"
    $child = Start-Process -FilePath $shell -ArgumentList $execArgs -RedirectStandardInput $inputFile `
        -NoNewWindow -Wait -PassThru
    if ($child.ExitCode) { throw 'Exec stdin regression check failed.' }

    # 5. Verify terminal_almond.ps1 argument validation/routing without a live Rhino pipe.
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($terminalAlmond, [ref]$null, [ref]$null)
    if ($null -eq $ast) { throw 'Failed to parse terminal_almond.ps1.' }
    foreach ($badArgs in @(
        @('unknown'),
        @('agy', 'unknown'),
        @('agy', 'resume', 'not-a-uuid'),
        @('-Client', 'codex', 'agy')
    )) {
        $output = & powershell.exe -NoProfile -NonInteractive -File $terminalAlmond -PipeName 'missing-pipe' -AccessToken 'tok' @badArgs 2>&1
        $joined = ($output -join "`n")
        if ($joined -notmatch 'Almond 시작 실패:') {
            throw "Expected validation failure for terminal_almond args ($($badArgs -join ' ')), got: $joined"
        }
    }
    foreach ($validArgs in @(
        @(),
        @('agy'),
        @('agy', 'resume'),
        @('agy', 'resume', $sessionId)
    )) {
        $output = & powershell.exe -NoProfile -NonInteractive -File $terminalAlmond -PipeName 'missing-pipe' -AccessToken 'tok' @validArgs 2>&1
        $joined = ($output -join "`n")
        if ($joined -match 'Count|사용법:|세션 ID는') {
            throw "Unexpected argument/strict-mode failure for valid terminal_almond args ($($validArgs -join ' ')): $joined"
        }
    }

    Write-Output 'Antigravity CLI resolution and offline launcher fixtures passed.'
} finally {
    foreach ($path in @($wrapper, $probeLaunch)) {
        if (Test-Path -LiteralPath $path -PathType Leaf) { Remove-Item -LiteralPath $path -Force }
    }
    if (Test-Path -LiteralPath $probeDirectory -PathType Container) {
        Remove-Item -LiteralPath $probeDirectory -Recurse -Force -ErrorAction SilentlyContinue
    }
}
