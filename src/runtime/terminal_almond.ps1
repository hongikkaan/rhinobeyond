# Invoked only by the Rhino Terminal's local almond function. No new Rhino,
# global settings edits, model saves or privilege/approval changes.
[CmdletBinding(PositionalBinding=$false)]
param(
    [Parameter(Mandatory=$true)][string]$PipeName,
    [Parameter(Mandatory=$true)][string]$AccessToken,
    [switch]$CheckOnly,
    [ValidateSet('','codex','antigravity','agy')][string]$Client = '',
    [Parameter(Position=0)][string]$Action,
    [Parameter(Position=1)][string]$SessionId,
    [Parameter(Position=2)][string]$ExtraArg
)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
$lease=$null; $slot=$null; $attached=$false; $previous=@{}
$sharedLeases=@()
$sessionToken=[Guid]::NewGuid().ToString('N')
$utf8=New-Object Text.UTF8Encoding($false)

function Request($Message) {
    $Message.access_token=$AccessToken
    $pipe=New-Object IO.Pipes.NamedPipeClientStream('.', $PipeName, [IO.Pipes.PipeDirection]::InOut, [IO.Pipes.PipeOptions]::Asynchronous)
    try {
        $pipe.Connect(5000)
        $writer=New-Object IO.StreamWriter($pipe,$utf8,1024,$true)
        $reader=New-Object IO.StreamReader($pipe,$utf8,$false,1024,$true)
        try {
            $writer.WriteLine(($Message | ConvertTo-Json -Depth 6 -Compress)); $writer.Flush()
            $read=$reader.ReadLineAsync()
            if(-not $read.Wait(30000)){throw 'Rhino 응답 시간이 초과됐습니다. Rhino의 실행 중인 명령/알림창을 확인하세요.'}
            $answer=$read.Result | ConvertFrom-Json
            if(-not $answer.ok){throw $answer.error}
            return $answer.result
        } finally {$writer.Dispose();$reader.Dispose()}
    } finally {$pipe.Dispose()}
}
. (Join-Path $PSScriptRoot 'slots.ps1')
try {
    $tokens = @(@($Action, $SessionId, $ExtraArg) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) })
    $normalizedFlagClient = if ($Client) {
        if ($Client -ieq 'agy') { 'antigravity' } else { $Client.ToLowerInvariant() }
    } else { '' }
    $resolvedClient = if ($normalizedFlagClient) { $normalizedFlagClient } else { 'codex' }
    $rest = @($tokens)
    if ($tokens.Count -gt 0 -and $tokens[0] -iin @('codex', 'antigravity', 'agy')) {
        $posClient = if ($tokens[0] -ieq 'codex') { 'codex' } else { 'antigravity' }
        if ($normalizedFlagClient -and $normalizedFlagClient -ne $posClient) {
            throw '클라이언트 지정(-Client와 명령 인자)이 서로 다릅니다. codex 또는 agy/antigravity 중 하나만 지정하세요.'
        }
        $resolvedClient = $posClient
        if ($tokens.Count -gt 1) {
            $rest = @($tokens[1..($tokens.Count - 1)])
        } else {
            $rest = @()
        }
    }
    $resume = $false
    $resumeSessionId = ''
    if ($rest.Count -gt 0) {
        if ($rest[0] -ine 'resume' -or $rest.Count -gt 2) {
            throw '사용법: almond [codex|agy] (새 대화), almond [codex|agy] resume (이전 대화 선택), almond [codex|agy] resume 세션UUID'
        }
        $resume = $true
        if ($rest.Count -eq 2) { $resumeSessionId = [string]$rest[1] }
    }
    if ($resumeSessionId -and $resumeSessionId -notmatch '^[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$') {
        throw '세션 ID는 오류 메시지나 종료 화면에 나온 UUID를 입력하세요. 목록은 almond resume 또는 almond agy resume.'
    }
    $info=Request @{action='describe'}
    if(-not $info.PSObject.Properties['storage_protocol'] -or $info.storage_protocol -ne 2){
        throw '현재 RhinoTerminal은 공유 저장소 연결을 지원하지 않습니다. 새 플러그인을 등록한 뒤 이 Rhino를 정상 재시작하세요.'
    }
    $python=Get-AlmondPython
    # Already loaded 5-slot hosts have no capability field. Keep their requests
    # within A-E until that Rhino is normally restarted; active work is untouched.
    $hostSlots=if($info.PSObject.Properties['supported_slots']){[string]$info.supported_slots}else{'ABCDE'}
    $gate=Enter-AlmondGate
    try {$slot=Enter-AlmondSlot -DataRoot (Get-AlmondSlotDataRoot) -Slots $hostSlots}
    finally {$gate.ReleaseMutex();$gate.Dispose()}
    $port=5501+'ABCDEFGHIJ'.IndexOf($slot.Target)
    $raw=& $python -B -X utf8 (Join-Path $PSScriptRoot 'project.py') --model $info.model_path --slot $slot.Target --token $sessionToken --create
    if($LASTEXITCODE -ne 0){throw '공유 저장소의 연결 폴더를 준비하지 못했습니다.'}
    $project=($raw -join "`n") | ConvertFrom-Json
    foreach($name in @('launcher.lock','rhino.lock','mcp.lock')){
        $sharedLeases+=Open-AlmondLease (Join-Path $project.storage $name) -Shared
    }
    $lease=Open-AlmondLease (Join-Path $project.session_dir 'launcher.lock')
    foreach($name in @('rhino.lock','mcp.lock')) {$probe=Open-AlmondLease (Join-Path $project.session_dir $name);$probe.Dispose()}
    $config=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'settings.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($resolvedClient -eq 'antigravity') {
        . (Join-Path $PSScriptRoot 'antigravity_path.ps1')
        $preferredAgy = if ($config.PSObject.Properties['antigravity_exe']) { [string]$config.antigravity_exe } else { 'auto' }
        $cliExe = Resolve-AlmondAntigravity -PreferredPath $preferredAgy
    } else {
        . (Join-Path $PSScriptRoot 'codex_path.ps1')
        $cliExe = Resolve-AlmondCodex -PreferredPath $config.codex_exe
    }
    # Set the guard before sending: a lost response may still have attached.
    $attached=$true
    $ready=Request @{action='attach';storage_protocol=2;slot=$slot.Target;port=$port;session_token=$sessionToken;
        model_path=$project.model_path;document_serial=$info.document_serial;storage=$project.storage;session_dir=$project.session_dir}
    if($ready.pid -ne $info.pid -or $ready.process_start_ticks -ne $info.process_start_ticks){throw 'Rhino 프로세스가 바뀌었습니다.'}
    if($ready.ready_path -ine $project.ready_path -or $ready.session_dir -ine $project.session_dir){throw '연결 세대의 저장 경로가 다릅니다.'}
    Set-AlmondEnvironment $project.project_dir $previous
    $workspaceDir = if ($project.PSObject.Properties['workspace_dir'] -and $project.workspace_dir) {
        $project.workspace_dir
    } else {
        $project.project_dir
    }
    Write-Host "Almond 연결: $($project.model_path)"
    if ($workspaceDir -ine $project.project_dir) {
        Write-Host "Workspace: $workspaceDir"
    }
    Write-Host "DB: $($project.state_db)"
    Write-Host '산출물: 선택한 Plan의 .almond/produced/날짜_이름 폴더. 도구에는 상대경로를 사용하세요.'
    if ($resolvedClient -eq 'antigravity') {
        Write-Host '연결 중에는 다른 문서를 열거나 이름을 바꾸지 마세요. 끝낼 때 Antigravity에서 /exit.'
        Write-Host '이전 대화는 /exit 후 PowerShell에서 almond agy resume. Antigravity 안의 /resume은 MCP 잠금과 충돌합니다.'
        & (Join-Path $PSScriptRoot 'antigravity.ps1') -Port $port -AlmondVersion $config.almond_version `
            -RhinoPid $ready.pid -RhinoStartTicks $ready.process_start_ticks -AntigravityPath $cliExe `
            -StateDb $project.state_db -WorkDir $workspaceDir -ProjectRoot $project.project_dir `
            -SessionPath $project.ready_path -SessionToken $sessionToken -TempRoot $project.temp `
            -CheckOnly:$CheckOnly -RhinoTerminal -Resume:$resume -ResumeSessionId $resumeSessionId
        if (-not $CheckOnly) {
            Write-Host '이 패널에서 이어가기: almond agy resume 또는 almond agy resume 세션UUID'
        }
    } else {
        Write-Host '연결 중에는 다른 문서를 열거나 이름을 바꾸지 마세요. 끝낼 때 Codex에서 /exit.'
        Write-Host '이전 대화는 /exit 후 PowerShell에서 almond resume. Codex 안의 /resume은 MCP 잠금과 충돌합니다.'
        & (Join-Path $PSScriptRoot 'codex.ps1') -Port $port -AlmondVersion $config.almond_version `
            -RhinoPid $ready.pid -RhinoStartTicks $ready.process_start_ticks -CodexPath $cliExe `
            -StateDb $project.state_db -WorkDir $workspaceDir -ProjectRoot $project.project_dir `
            -SessionPath $project.ready_path -SessionToken $sessionToken -CheckOnly:$CheckOnly `
            -RhinoTerminal -Resume:$resume -ResumeSessionId $resumeSessionId
        if (-not $CheckOnly) {
            Write-Host '이 패널에서 이어가기: almond resume 또는 almond resume 세션UUID'
        }
    }
} catch {
    Write-Host ("Almond 시작 실패: " + $_.Exception.Message) -ForegroundColor Red
} finally {
    if($attached){
        # Stop returns before an idle listener's accept loop has drained. Retain
        # this launcher's slot and role leases while retrying the same generation.
        $detached=$false
        $detachDeadline=[DateTime]::UtcNow.AddSeconds(10)
        $detachError='Rhino의 남은 작업 또는 MCP 종료를 기다리는 중입니다.'
        do {
            try {
                $detachResult=Request @{action='detach';session_token=$sessionToken}
                $detached=($detachResult.detached -eq $true)
            } catch {$detachError=$_.Exception.Message}
            if(-not $detached){Start-Sleep -Milliseconds 100}
        } while(-not $detached -and [DateTime]::UtcNow -lt $detachDeadline)
        if(-not $detached){Write-Warning ("연결 해제 확인 필요: " + $detachError + ' Rhino 호스트가 자기 잠금을 계속 보유합니다.')}
    }
    Restore-AlmondEnvironment $previous
    if($slot){$slot.Mutex.ReleaseMutex();$slot.Mutex.Dispose()}
    if($lease){$lease.Dispose()}
    foreach($sharedLease in $sharedLeases){$sharedLease.Dispose()}
    if($attached -and $detached){
        & $python -B -X utf8 (Join-Path $PSScriptRoot 'storage_cleanup.py') --storage $project.storage
        if($LASTEXITCODE){Write-Warning '종료된 연결 기록 정리는 다음 시작 때 다시 확인합니다.'}
    }
}
