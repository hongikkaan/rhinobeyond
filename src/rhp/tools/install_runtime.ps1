# Preserve the documented installation command for existing checkouts.
[CmdletBinding()]
param([switch]$VerifyOnly)
& (Join-Path $PSScriptRoot '../../bridge/tools/install_runtime.ps1') @PSBoundParameters
