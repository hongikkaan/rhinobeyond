# Shared allocation gate and lifetime slot mutexes. No process is stopped here.
function Enter-RhinoBeyondGate {
    $m=New-Object System.Threading.Mutex($false,'Local\RhinoBeyond_Process_Maintenance')
    $owned=$false
    try {
        try {$owned=$m.WaitOne(2000)} catch [System.Threading.AbandonedMutexException] {$owned=$true}
        if(-not $owned){throw 'RhinoBeyond 시작 또는 정리가 진행 중입니다. 그 창의 작업이 끝난 뒤 다시 실행하세요.'}
        return $m
    } catch {$m.Dispose();throw}
}

function Test-RhinoBeyondSlotAvailable([string]$DataRoot,[string]$Slot) {
    if($Slot.Length -ne 1 -or 'ABCDEFGHIJ'.IndexOf($Slot) -lt 0){throw 'Invalid RhinoBeyond slot. Use A-J.'}
    $port=5501+'ABCDEFGHIJ'.IndexOf($Slot)
    if(@(Get-NetTCPConnection -State Listen -ErrorAction Stop | Where-Object {$_.LocalPort -eq $port}).Count){return $false}
    foreach($name in @('active.json','ready.json')){
        $path=Join-Path (Join-Path $DataRoot $Slot) $name
        if(-not (Test-Path -LiteralPath $path -PathType Leaf)){continue}
        try {
            $r=Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json
            if(-not $r.pid){continue}
            $p=Get-Process -Id $r.pid -ErrorAction SilentlyContinue
            if($p -and $p.ProcessName -eq 'Rhino' -and $p.StartTime.ToUniversalTime().Ticks.ToString() -eq $r.process_start_ticks){return $false}
        } catch {return $false} # Unreadable ownership information is not a free slot.
    }
    return $true
}

function Enter-RhinoBeyondSlot([string]$DataRoot,[string]$Target='Auto',[bool]$CheckOnly=$false,
                         [string]$MutexPrefix='Local\RhinoBeyond_Dedicated_CLI_',
                         [ValidateSet('ABCDE','ABCDEFGHIJ')][string]$Slots='ABCDEFGHIJ') {
    if($CheckOnly -and $Target -eq 'Auto'){throw 'CheckOnly requires an explicit slot A-J.'}
    $Target=$Target.ToUpperInvariant()
    if($Target -ne 'AUTO' -and ($Target.Length -ne 1 -or $Slots.IndexOf($Target) -lt 0)){
        throw 'This Rhino host does not support the requested slot.'
    }
    $choices=if($Target -eq 'AUTO'){@($Slots.ToCharArray() | ForEach-Object {$_.ToString()})}else{@($Target)}
    foreach($slot in $choices){
        $m=New-Object System.Threading.Mutex($false,($MutexPrefix+$slot))
        $owned=$false
        $keep=$false
        try {
            try {$owned=$m.WaitOne(0)} catch [System.Threading.AbandonedMutexException] {$owned=$true}
            if($owned -and ($CheckOnly -or (Test-RhinoBeyondSlotAvailable $DataRoot $slot))){
                $keep=$true
                return [pscustomobject]@{Target=$slot;Mutex=$m}
            }
        } finally {
            if(-not $keep){if($owned){$m.ReleaseMutex()};$m.Dispose()}
        }
    }
    if($Slots -eq 'ABCDE'){
        throw '이 Rhino의 이전 패널이 지원하는 A–E 연결 자리가 모두 사용 중입니다. 추가 연결은 새 Rhino에서 여세요. 이 Rhino도 10개 슬롯을 사용하려면 작업을 저장한 뒤 이 Rhino만 재시작하세요.'
    }
    throw '사용 가능한 RhinoBeyond 연결 자리가 없습니다(최대 10개). 완료한 연결에서 /exit 하세요. 외부 실행기로 연 Rhino가 남아 있으면 해당 Rhino도 저장하고 닫으세요.'
}

function Get-RhinoBeyondSlotDataRoot {
    # Keep existing live-slot markers at the same location across source moves.
    [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../mcp/runtime/data'))
}

function Get-RhinoBeyondPython {
    [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '../engine/.venv/Scripts/python.exe'))
}

function Open-RhinoBeyondLease([string]$Path,[switch]$Shared) {
    $share=if($Shared){[IO.FileShare]::ReadWrite}else{[IO.FileShare]::None}
    try {return [IO.File]::Open($Path,[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::ReadWrite,$share)}
    catch {throw "연결 자원이 사용 중이거나 쓸 수 없습니다. 이전 버전의 저장소 연결도 확인하세요: $Path"}
}

function Set-RhinoBeyondEnvironment([string]$ProjectRoot,[hashtable]$Previous) {
    # Leave library paths with the user's existing settings and native resolver.
    $runtime=@{TERM='xterm-256color';PYTHONUTF8='1';PYTHONIOENCODING='utf-8';PYTHONDONTWRITEBYTECODE='1';
        RHINOBEYOND_PROJECT_ROOT=$ProjectRoot}
    foreach($key in $runtime.Keys){
        $Previous[$key]=[Environment]::GetEnvironmentVariable($key,'Process')
        [Environment]::SetEnvironmentVariable($key,[string]$runtime[$key],'Process')
    }
}

function Restore-RhinoBeyondEnvironment([hashtable]$Previous) {
    foreach($key in $Previous.Keys){
        if($null -eq $Previous[$key]){
            Remove-Item -LiteralPath "Env:$key" -ErrorAction SilentlyContinue
            continue
        }
        [Environment]::SetEnvironmentVariable($key,$Previous[$key],'Process')
    }
}
