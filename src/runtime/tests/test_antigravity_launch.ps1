# Verify Antigravity CLI discovery, global rhinobeyond validation, launch flags, and terminal_rhinobeyond routing.
[CmdletBinding()]
param([Parameter(Mandatory=$true)][string]$Antigravity, [switch]$ExecOnly, [switch]$RosterOnly)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$repo = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../../..'))
$launcher = Join-Path $repo 'src/runtime/antigravity.ps1'
$pathHelper = Join-Path $repo 'src/runtime/antigravity_path.ps1'
$terminalRhinoBeyond = Join-Path $repo 'src/runtime/terminal_rhinobeyond.ps1'
$probeExecutable = (Resolve-Path -LiteralPath $Antigravity).Path
$probeDirectory = Join-Path $repo ('data/antigravity-config-' + [guid]::NewGuid().ToString('N'))
$wrapper = Join-Path $probeDirectory 'resolve_agy.ps1'
$probeLaunch = Join-Path $probeDirectory 'launch.json'
$probeTemp = Join-Path $probeDirectory 'tmp'
$null = New-Item -ItemType Directory -Path $probeDirectory, $probeTemp -Force

try {
    # 1. Verify antigravity_path.ps1 resolves the installed agy.exe cleanly.
    . $pathHelper
    $resolved = Resolve-RhinoBeyondAntigravity -PreferredPath $probeExecutable
    if ($resolved -ine $probeExecutable) {
        throw "Resolve-RhinoBeyondAntigravity returned $resolved instead of $probeExecutable."
    }

    # 2. Check global rhinobeyond roster validation without writing temp files.
    $rosterWrapper = Join-Path $probeDirectory 'list_agy.ps1'
    @'
if (($args -join ' ') -ne 'mcp list') { throw 'Unexpected agent launch.' }
Write-Output 'NAME         TYPE   STATUS   COMMAND/URL'
Write-Output 'rhinobeyond  stdio  enabled  C:\example\python.exe'
Write-Output 'other_server stdio  enabled  python.exe'
$global:LASTEXITCODE = 0
'@ | Set-Content -LiteralPath $rosterWrapper -Encoding UTF8
    $parameters = @{
        WorkDir=$probeDirectory; TempRoot=$probeTemp; AntigravityPath=$rosterWrapper
    }
    $checkRaw = (& $launcher @parameters -RhinoTerminal -CheckOnly 6>$null) -join "`n"
    $braceEnd = $checkRaw.LastIndexOf('}')
    if ($braceEnd -lt 0) { throw "CheckOnly did not output JSON summary: $checkRaw" }
    $summary = $checkRaw.Substring(0, $braceEnd + 1) | ConvertFrom-Json

    if ($summary.server -ne 'rhinobeyond' -or $summary.mode -ne 'beyond') {
        throw 'Expected server=rhinobeyond and mode=beyond.'
    }
    if ($summary.launch_args -contains '--add-dir') {
        throw 'Launcher must not pass --add-dir for document-bound mcp_config.'
    }
    if ($summary.launch_args -notcontains '--settings') {
        throw 'Expected --settings in RhinoTerminal CheckOnly launch_args.'
    }
    if (Test-Path -LiteralPath (Join-Path $probeTemp 'antigravity') -PathType Container) {
        throw 'CheckOnly left temporary antigravity directory behind.'
    }

    # 3. Verify missing or disabled global rhinobeyond is rejected without launching.
    foreach ($case in @(
        @{Name='missing'; Line='other_server stdio enabled python.exe'; Expect='not configured'},
        @{Name='disabled'; Line='rhinobeyond stdio disabled python.exe'; Expect='disabled'}
    )) {
        $badWrapper = Join-Path $probeDirectory ("bad_" + $case.Name + "_agy.ps1")
        @"
if (`$args.Count -ge 2 -and `$args[0] -eq 'mcp' -and `$args[1] -eq 'list') {
    Write-Output 'NAME         TYPE   STATUS   COMMAND/URL'
    Write-Output '$($case.Line)'
    `$global:LASTEXITCODE = 0
    return
}
throw 'Should not launch when global rhinobeyond is $($case.Name).'
"@ | Set-Content -LiteralPath $badWrapper -Encoding UTF8
        $rejected = $false
        try {
            & $launcher -WorkDir $probeDirectory -TempRoot $probeTemp -AntigravityPath $badWrapper -CheckOnly 6>$null | Out-Null
        } catch {
            if ($_.Exception.Message -match $case.Expect) { $rejected = $true }
            else { throw }
        }
        if (-not $rejected) { throw "Expected rejection when global rhinobeyond is $($case.Name)." }
    }
    if ($RosterOnly) { return }

    # 4. Verify launch arguments across RhinoTerminal new/resume/exec and separate window modes.
    @'
param()
if ($args.Count -ge 2 -and $args[0] -eq 'mcp' -and $args[1] -eq 'list') {
    Write-Output 'NAME         TYPE   STATUS   COMMAND/URL'
    Write-Output 'rhinobeyond  stdio  enabled  C:\example\python.exe'
    $global:LASTEXITCODE = 0
    return
}
$settingsSnapshot = $null
for ($i = 0; $i -lt $args.Count - 1; $i++) {
    if ($args[$i] -eq '--settings' -and (Microsoft.PowerShell.Management\Test-Path -LiteralPath $args[$i+1] -PathType Leaf)) {
        $settingsSnapshot = Get-Content -LiteralPath $args[$i+1] -Raw -Encoding UTF8 | ConvertFrom-Json
    }
}
$messages = @($input)
[pscustomobject]@{
    args = @($args)
    settings = $settingsSnapshot
    messages = $messages
} | ConvertTo-Json -Depth 6 -Compress | Set-Content -LiteralPath $probeLaunch -Encoding UTF8
$global:LASTEXITCODE = 0
'@ | Set-Content -LiteralPath $wrapper -Encoding UTF8

    $sessionId = '12345678-1234-1234-1234-123456789abc'
    $mockParams = @{
        WorkDir=$probeDirectory; TempRoot=$probeTemp; AntigravityPath=$wrapper
    }
    if (-not $ExecOnly) {
        foreach ($case in @(
            @{Name='RhinoTerminal new'; Flags=@{RhinoTerminal=$true}; ExpectSettings=$true; MustContain=@('--settings'); MustNotContain=@('--add-dir','--continue','--conversation')},
            @{Name='RhinoTerminal resume picker'; Flags=@{RhinoTerminal=$true; Resume=$true}; ExpectSettings=$true; MustContain=@('--settings','--continue'); MustNotContain=@('--add-dir','--conversation')},
            @{Name='RhinoTerminal resume id'; Flags=@{RhinoTerminal=$true; Resume=$true; ResumeSessionId=$sessionId}; ExpectSettings=$true; MustContain=@('--settings','--conversation',$sessionId); MustNotContain=@('--add-dir','--continue')},
            @{Name='Separate window new'; Flags=@{}; ExpectSettings=$false; MustContain=@(); MustNotContain=@('--add-dir','--settings','--continue','--conversation')},
            @{Name='Separate window resume'; Flags=@{Resume=$true; ResumeSessionId=$sessionId}; ExpectSettings=$false; MustContain=@('--conversation',$sessionId); MustNotContain=@('--add-dir','--settings')}
        )) {
            $flags = $case.Flags
            & $launcher @mockParams @flags 6>$null
            $actual = Get-Content -LiteralPath $probeLaunch -Raw -Encoding UTF8 | ConvertFrom-Json
            Remove-Item -LiteralPath $probeLaunch -Force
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
    }

    # One large multiline prompt must travel as a single stdin event, not an argument.
    $prompt = "도면 검토`r`n" + ('x' * 40000)
    if ($ExecOnly) {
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

    # 5. Verify terminal_rhinobeyond.ps1 argument validation/routing without a live Rhino pipe.
    $ast = [System.Management.Automation.Language.Parser]::ParseFile($terminalRhinoBeyond, [ref]$null, [ref]$null)
    if ($null -eq $ast) { throw 'Failed to parse terminal_rhinobeyond.ps1.' }
    foreach ($badArgs in @(
        @('unknown'),
        @('agy', 'unknown'),
        @('agy', 'resume', 'not-a-uuid'),
        @('-Client', 'codex', 'agy')
    )) {
        $output = & powershell.exe -NoProfile -NonInteractive -File $terminalRhinoBeyond -PipeName 'missing-pipe' -AccessToken 'tok' @badArgs 2>&1
        $joined = ($output -join "`n")
        if ($joined -notmatch 'RhinoBeyond 시작 실패:') {
            throw "Expected validation failure for terminal_rhinobeyond args ($($badArgs -join ' ')), got: $joined"
        }
    }
    foreach ($validArgs in @(
        @(),
        @('agy'),
        @('agy', 'resume'),
        @('agy', 'resume', $sessionId)
    )) {
        $output = & powershell.exe -NoProfile -NonInteractive -File $terminalRhinoBeyond -PipeName 'missing-pipe' -AccessToken 'tok' @validArgs 2>&1
        $joined = ($output -join "`n")
        if ($joined -match 'Count|사용법:|세션 ID는') {
            throw "Unexpected argument/strict-mode failure for valid terminal_rhinobeyond args ($($validArgs -join ' ')): $joined"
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
