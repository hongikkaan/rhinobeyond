# Compatibility entry point for the original documented Dashboard launcher.
[CmdletBinding()]
param([string]$Database, [switch]$Development, [switch]$NoBrowser, [int]$Port = 0, [switch]$PickFile)

& (Join-Path $PSScriptRoot '../../runtime/dashboard.ps1') @PSBoundParameters
