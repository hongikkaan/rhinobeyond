param(
    [string]$Model,
    [string]$OutputFolder,
    [string[]]$Clipping,
    [ValidateSet('Keep','Omit')][string]$SmallDetails = 'Keep',
    [ValidateSet('Source','OutputLayer')][string]$SectionWidthSource = 'Source'
)
& (Join-Path $PSScriptRoot '../../../drawing/PlanSection/PlanSectionPDF.ps1') @PSBoundParameters
exit $LASTEXITCODE
