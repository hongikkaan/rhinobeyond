[CmdletBinding()]
param(
    [switch]$Development, [string]$DotNet = '', [switch]$RequireDotNet,
    [string]$PythonExecutable = '', [string]$ScratchDirectory = ''
)
& (Join-Path $PSScriptRoot '../runtime/use_offline_environment.ps1') @PSBoundParameters
