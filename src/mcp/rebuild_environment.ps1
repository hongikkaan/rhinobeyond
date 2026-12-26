[CmdletBinding()]
param([switch]$Development, [switch]$VerifyOnly)
& (Join-Path $PSScriptRoot '../runtime/rebuild_environment.ps1') @PSBoundParameters
