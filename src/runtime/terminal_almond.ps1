# Invoked only by the Rhino Terminal's local almond function.
# Launches Codex or Antigravity CLI wired to RhinoBeyond (AlmondRhino) without
# attaching a separate RhinoAlmondBridge document-bound slot, avoiding native
# kernel-event collisions with connect_02-session.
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
$previous=@{}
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

function Find-BeyondHost([int]$RhinoPid, [string]$StartTicks) {
    $hostsDir = Join-Path $PSScriptRoot '..\beyond\data\hosts'
    if (-not (Test-Path -LiteralPath $hostsDir -PathType Container)) { return $null }
    foreach ($file in @(Get-ChildItem -LiteralPath $hostsDir -Filter '*.json' -File -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending)) {
        try {
            $record = Get-Content -LiteralPath $file.FullName -Raw -Encoding UTF8 | ConvertFrom-Json
            if ([int]$record.pid -eq $RhinoPid -and [string]$record.process_start_ticks -eq $StartTicks) {
                return $record
            }
        } catch { continue }
    }
    return $null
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

    $info = Request @{action='describe'}
    $python = Get-AlmondPython
    $dummyToken = '00000000000000000000000000000000'
    $raw = & $python -B -X utf8 (Join-Path $PSScriptRoot 'project.py') --model $info.model_path --slot A --token $dummyToken
    if ($LASTEXITCODE -ne 0) { throw '현재 모델의 프로젝트 경로를 확인하지 못했습니다.' }
    $project = ($raw -join "`n") | ConvertFrom-Json

    $config = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'settings.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($resolvedClient -eq 'antigravity') {
        . (Join-Path $PSScriptRoot 'antigravity_path.ps1')
        $preferredAgy = if ($config.PSObject.Properties['antigravity_exe']) { [string]$config.antigravity_exe } else { 'auto' }
        $cliExe = Resolve-AlmondAntigravity -PreferredPath $preferredAgy
    } else {
        . (Join-Path $PSScriptRoot 'codex_path.ps1')
        $cliExe = Resolve-AlmondCodex -PreferredPath $config.codex_exe
    }

    Set-AlmondEnvironment $project.project_dir $previous
    $workspaceDir = if ($project.PSObject.Properties['workspace_dir'] -and $project.workspace_dir) {
        $project.workspace_dir
    } else {
        $project.project_dir
    }

    Write-Host "RhinoBeyond 연결 대상: $($project.model_path)"
    if ($workspaceDir -ine $project.project_dir) {
        Write-Host "Workspace: $workspaceDir"
    }
    Write-Host "DB: $($project.state_db)"
    $beyondHost = Find-BeyondHost -RhinoPid ([int]$info.pid) -StartTicks ([string]$info.process_start_ticks)
    if ($null -ne $beyondHost) {
        Write-Host "AlmondRhino 호스트 준비됨 (host_id: $($beyondHost.host_id))"
    } else {
        Write-Host '안내: 이 Rhino의 AlmondRhino 호스트 광고가 아직 감지되지 않았습니다. Rhino가 초기화 중이면 잠시 후 connect_01-list_up을 다시 확인하고, 계속 보이지 않으면 install_runtime.ps1 -VerifyOnly로 AtStartup 등록을 점검한 뒤 Rhino를 재시작하세요.' -ForegroundColor Yellow
    }

    if ($resolvedClient -eq 'antigravity') {
        & (Join-Path $PSScriptRoot 'antigravity.ps1') -AntigravityPath $cliExe `
            -WorkDir $workspaceDir -ProjectRoot $project.project_dir -TempRoot $project.temp `
            -CheckOnly:$CheckOnly -RhinoTerminal -Resume:$resume -ResumeSessionId $resumeSessionId
        if (-not $CheckOnly) {
            Write-Host '이 패널에서 이어가기: almond agy resume 또는 almond agy resume 세션UUID'
        }
    } else {
        & (Join-Path $PSScriptRoot 'codex.ps1') -CodexPath $cliExe `
            -WorkDir $workspaceDir -ProjectRoot $project.project_dir `
            -CheckOnly:$CheckOnly -RhinoTerminal -Resume:$resume -ResumeSessionId $resumeSessionId
        if (-not $CheckOnly) {
            Write-Host '이 패널에서 이어가기: almond resume 또는 almond resume 세션UUID'
        }
    }
} catch {
    Write-Host ("Almond 시작 실패: " + $_.Exception.Message) -ForegroundColor Red
} finally {
    Restore-AlmondEnvironment $previous
}
