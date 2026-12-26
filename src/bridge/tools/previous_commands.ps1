# Upgrade only. Scope each old command to the GUID that owned it.
function Get-PreviousCommands([ValidateSet('Bridge','Connection')][string]$Component) {
    if ($Component -eq 'Bridge') {
        return @('Almond', 'AlmondLibrary', 'AlmondLibraryBrowser', 'AlmondDashboard',
                 'AlmondPlaceLibraryAsset', 'AlmondStructure', 'AlmondKaramba',
                 'AlmondAnalysisAction', 'AlmondResults',
                 'AlmondMCPStart', 'AlmondMCPStop', 'AlmondMCPStatus')
    }
    return @('almonddisconnect', 'almondconnect', 'AlmondCOS', 'AlmondCOSDisconnect')
}

function Assert-PreviousCommand($Name, $State) {
    # Only the existing installer format is known. Stop on other flags or foreign payloads.
    if ($State.Kind -cne 'String' -or $State.Value -isnot [string] -or
        $State.Value -ine ("2;" + $Name)) {
        throw "Unrecognized previous command cache value for $Name. Inspect it before migration."
    }
}
