[CmdletBinding()]
param(
    [string[]]$TestArgs = @(), [switch]$Development, [string]$DotNet = '',
    [string]$PythonExecutable = '', [string]$ScratchDirectory = ''
)
$ErrorActionPreference = 'Stop'
& (Join-Path $PSScriptRoot '../runtime/use_offline_environment.ps1') -Development:$Development -DotNet $DotNet -PythonExecutable $PythonExecutable -ScratchDirectory $ScratchDirectory
$python = $env:RHINOBEYOND_TEST_PYTHON
# Keep Windows test paths short and isolate concurrent runs.
do {
    $pytestTemporary = Join-Path $env:TEMP ('p' + [guid]::NewGuid().ToString('N').Substring(0, 8))
} while (Test-Path -LiteralPath $pytestTemporary)
$suites = @((Join-Path $PSScriptRoot 'tests'), (Join-Path $PSScriptRoot '../runtime/tests'))
& $python -B -X utf8 -m pytest -c (Join-Path $PSScriptRoot 'pytest.ini') @suites --basetemp $pytestTemporary @TestArgs
if ($LASTEXITCODE) { throw 'MCP tests failed.' }
