[CmdletBinding(DefaultParameterSetName = 'Local', SupportsShouldProcess)]
param(
    [Parameter(Mandatory, ParameterSetName = 'Version')]
    [ValidatePattern('^v[0-9]+\.[0-9]+\.[0-9]+$')]
    [string] $Version,

    [Parameter(ParameterSetName = 'Local')]
    [switch] $Local,

    [Parameter(ParameterSetName = 'Version')]
    [ValidatePattern('^[0-9a-fA-F]{40}$')]
    [string] $ExpectedCommit
)

if ($PSCmdlet.ParameterSetName -eq 'Local' -and -not $Local) {
    $PSBoundParameters['Local'] = $true
}

& (Join-Path $PSScriptRoot 'update-skill.ps1') -Client agy @PSBoundParameters
