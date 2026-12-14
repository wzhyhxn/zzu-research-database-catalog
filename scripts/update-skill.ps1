[CmdletBinding(DefaultParameterSetName = 'ClientLocal', SupportsShouldProcess)]
param(
    [Parameter(Mandatory, ParameterSetName = 'ClientVersion')]
    [Parameter(Mandatory, ParameterSetName = 'DirectoryVersion')]
    [ValidatePattern('^v[0-9]+\.[0-9]+\.[0-9]+$')]
    [string] $Version,

    [Parameter(Mandatory, ParameterSetName = 'ClientLocal')]
    [Parameter(Mandatory, ParameterSetName = 'DirectoryLocal')]
    [switch] $Local,

    [Parameter(Mandatory, ParameterSetName = 'ClientVersion')]
    [Parameter(Mandatory, ParameterSetName = 'ClientLocal')]
    [ValidateSet('codex', 'agy', 'gemini', 'opencode', 'kimi', 'claude', 'codebuddy')]
    [string] $Client,

    [Parameter(ParameterSetName = 'ClientVersion')]
    [Parameter(ParameterSetName = 'ClientLocal')]
    [string] $ProjectRoot,

    [Parameter(Mandatory, ParameterSetName = 'DirectoryVersion')]
    [Parameter(Mandatory, ParameterSetName = 'DirectoryLocal')]
    [string] $SkillsDir,

    [Parameter(ParameterSetName = 'ClientVersion')]
    [Parameter(ParameterSetName = 'DirectoryVersion')]
    [ValidatePattern('^[0-9a-fA-F]{40}$')]
    [string] $ExpectedCommit,

    [string] $RepositoryUrl = 'https://github.com/wzhyhxn/zzu-research-database-catalog.git'
)

$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$skillName = 'zzu-research-database-catalog'
$skillPath = ".agents/skills/$skillName"

if ($PSCmdlet.ParameterSetName -like 'Client*') {
    if ($ProjectRoot) {
        $project = Get-Item -LiteralPath $ProjectRoot
        if (-not $project.PSIsContainer -or $project.PSProvider.Name -ne 'FileSystem') {
            throw 'ProjectRoot must be an existing filesystem directory.'
        }
        $relative = switch ($Client) {
            'claude'    { '.claude/skills' }
            'codebuddy' { '.codebuddy/skills' }
            default     { '.agents/skills' }
        }
        $SkillsDir = Join-Path $project.FullName $relative
    } else {
        $SkillsDir = switch ($Client) {
            'codex'     { Join-Path $HOME '.agents/skills' }
            'agy'       { Join-Path $HOME '.gemini/config/skills' }
            'gemini'    { Join-Path $HOME '.gemini/skills' }
            'opencode'  {
                $configHome = $env:XDG_CONFIG_HOME
                if (-not $configHome) { $configHome = Join-Path $HOME '.config' }
                Join-Path $configHome 'opencode/skills'
            }
            'kimi'      { Join-Path $HOME '.kimi/skills' }
            'claude'    { Join-Path $HOME '.claude/skills' }
            'codebuddy' { Join-Path $HOME '.codebuddy/skills' }
        }
    }
}

$provider = $null
$drive = $null
$skills = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath(
    $SkillsDir, [ref]$provider, [ref]$drive
)
if ($provider.Name -ne 'FileSystem') { throw 'SkillsDir must be a filesystem directory.' }

# Windows TEMP can contain 8.3 aliases. Get-ChildItem returns long paths, so
# expand the existing prefix before computing the stage, backup and target.
# The remaining directories may not exist yet, especially during -WhatIf.
function Get-CatalogDirectoryPath([string] $Directory) {
    if (Test-Path -LiteralPath $Directory) {
        return (Get-Item -LiteralPath $Directory -Force).FullName
    }
    $parent = [IO.Path]::GetDirectoryName($Directory)
    if (-not $parent) { throw 'Cannot resolve the installation directory.' }
    return [IO.Path]::Combine((Get-CatalogDirectoryPath $parent), [IO.Path]::GetFileName($Directory))
}

$skills = Get-CatalogDirectoryPath $skills
$skills = $skills.TrimEnd([char[]]@('/', '\'))
$config = Split-Path -Parent $skills
if (-not $config -or $skills -eq [IO.Path]::GetPathRoot($skills).TrimEnd([char[]]@('/', '\'))) {
    throw 'Choose a skills directory below a filesystem root.'
}
$target = Join-Path $skills $skillName
if ($Local -and $target -eq [IO.Path]::GetFullPath((Join-Path $repo $skillPath))) {
    throw 'The local source is already in the requested project. Choose a separate installation directory.'
}
$label = if ($Local) { 'local-working-tree' } else { $Version }
if (-not $PSCmdlet.ShouldProcess($target, "Install $skillName ($label)")) { return }

function Get-CatalogDigest([string] $FileName) {
    # Windows PowerShell 5.1 may not autoload the Get-FileHash function.
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try {
        $stream = [System.IO.File]::OpenRead($FileName)
        try { return [System.BitConverter]::ToString($sha.ComputeHash($stream)) }
        finally { $stream.Dispose() }
    } finally { $sha.Dispose() }
}

function Invoke-Git {
    & git @args
    if ($LASTEXITCODE -ne 0) { throw "Git failed (exit $LASTEXITCODE)." }
}

$random = [Guid]::NewGuid().ToString('N')
$stage = Join-Path $config "$skillName-update-$random"
$backupRoot = Join-Path $config "skill-backups/$skillName"
$backup = $null

foreach ($path in @($config, $skills, $target, (Join-Path $config 'skill-backups'), $backupRoot)) {
    if (Test-Path -LiteralPath $path) {
        $item = Get-Item -LiteralPath $path -Force
        if (-not $item.PSIsContainer -or ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw "Expected a regular directory: $path"
        }
    }
}

New-Item -ItemType Directory -Path $skills -Force | Out-Null
New-Item -ItemType Directory -Path $stage -Force | Out-Null

try {
    $newSkill = Join-Path $stage $skillName
    $commit = 'local'

    if ($Local) {
        $localSource = Join-Path $repo $skillPath
        if (-not (Test-Path -LiteralPath $localSource -PathType Container)) {
            throw "Local skill directory not found: $localSource"
        }
        Copy-Item -LiteralPath $localSource -Destination $newSkill -Recurse -Force
        # Remove any Python cache directories from staged copy
        Get-ChildItem -LiteralPath $newSkill -Recurse -Directory -Filter '__pycache__' -Force |
            ForEach-Object {
                $cache = (Resolve-Path -LiteralPath $_.FullName).ProviderPath
                if (-not $cache.StartsWith($newSkill + [IO.Path]::DirectorySeparatorChar, [StringComparison]::Ordinal) -or
                    ($_.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
                    throw 'Unexpected cache path.'
                }
                Remove-Item -LiteralPath $cache -Recurse -Force
            }
        if ((Test-Path -LiteralPath (Join-Path $repo '.git')) -and (Get-Command git -ErrorAction SilentlyContinue)) {
            $prevPref = $ErrorActionPreference
            $ErrorActionPreference = 'Continue'
            try {
                $head = (& git -C $repo rev-parse HEAD 2>$null)
                if ($LASTEXITCODE -eq 0 -and $head) { $commit = $head.Trim() + '-local' }
            } finally {
                $ErrorActionPreference = $prevPref
            }
        }
    } else {
        if (-not (Get-Command git -ErrorAction SilentlyContinue)) { throw 'Git is required for -Version installs.' }
        $tag = "refs/tags/$Version"
        & git -C $repo show-ref --verify --quiet $tag 2>$null
        if ($LASTEXITCODE -ne 0) {
            if (-not $RepositoryUrl) {
                throw "Local tag $Version not found. Create the tag locally or pass -RepositoryUrl."
            }
            $repo = Join-Path $stage 'source'
            Invoke-Git clone --quiet --depth 1 --branch $Version --single-branch $RepositoryUrl $repo
        }
        $commit = (Invoke-Git -C $repo rev-parse --verify "$tag^{commit}").Trim()
        if ($ExpectedCommit -and $commit -ne $ExpectedCommit) {
            throw "Tag $Version does not match the expected commit."
        }
        $entries = @(Invoke-Git -C $repo ls-tree -r $commit -- $skillPath)
        if (-not $entries.Count -or @($entries | Where-Object { $_ -notmatch '^100(644|755) blob ' }).Count) {
            throw 'The release contains no skill files or has non-regular entries.'
        }
        $zip = Join-Path $stage 'skill.zip'
        $extract = Join-Path $stage 'unpacked'
        Invoke-Git -C $repo archive --format=zip "--output=$zip" $commit -- $skillPath
        Expand-Archive -LiteralPath $zip -DestinationPath $extract
        $newSkill = Join-Path $extract $skillPath
    }

    foreach ($relative in @('SKILL.md', 'scripts/catalog.py', 'assets/catalog.jsonl', 'assets/snapshot.json', 'references/data-model.md')) {
        if (-not (Test-Path -LiteralPath (Join-Path $newSkill $relative) -PathType Leaf)) {
            throw "Package is missing $relative."
        }
    }

    $marker = '.catalog-version.json'
    $incoming = @{ version = $label; commit = $commit }
    if (Test-Path -LiteralPath $target) {
        $incomingFiles = @(Get-ChildItem -LiteralPath $newSkill -Recurse -File -Force |
            Where-Object { $_.Name -ne $marker -and $_.FullName -notmatch '[\\/]__pycache__[\\/]|\.py[co]$' })
        $currentFiles = @(Get-ChildItem -LiteralPath $target -Recurse -File -Force |
            Where-Object { $_.Name -ne $marker -and $_.FullName -notmatch '[\\/]__pycache__[\\/]|\.py[co]$' })
        $changes = @($incomingFiles | Where-Object {
            $rel = $_.FullName.Substring($newSkill.Length + 1)
            $cur = Join-Path $target $rel
            -not (Test-Path -LiteralPath $cur -PathType Leaf) -or
                (Get-CatalogDigest $cur) -ne (Get-CatalogDigest $_.FullName)
        })
        $markerPath = Join-Path $target $marker
        $sameVersion = $false
        if (Test-Path -LiteralPath $markerPath -PathType Leaf) {
            try {
                $old = Get-Content -Raw -LiteralPath $markerPath -Encoding UTF8 | ConvertFrom-Json
                $sameVersion = ($old.version -eq $label -and $old.commit -eq $commit)
            } catch { $sameVersion = $false }
        }
        if ($sameVersion -and -not $changes.Count -and $incomingFiles.Count -eq $currentFiles.Count) {
            [pscustomobject]@{ version = $label; commit = $commit; installed = $target; backup = $null; changed = $false }
            return
        }
    }

    $incoming | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $newSkill $marker) -Encoding UTF8

    if (Test-Path -LiteralPath $target) {
        New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
        $backup = Join-Path $backupRoot ("backup-" + (Get-Date -Format 'yyyyMMdd-HHmmss') + '-' + $random.Substring(0, 8))
        Move-Item -LiteralPath $target -Destination $backup
    }
    try {
        Move-Item -LiteralPath $newSkill -Destination $target
    } catch {
        if ($backup -and -not (Test-Path -LiteralPath $target)) {
            Move-Item -LiteralPath $backup -Destination $target
        }
        throw
    }
    [pscustomobject]@{ version = $label; commit = $commit; installed = $target; backup = $backup; changed = $true }
} finally {
    if (Test-Path -LiteralPath $stage) {
        $resolved = (Resolve-Path -LiteralPath $stage).ProviderPath
        if ((Split-Path -Parent $resolved) -eq $config -and
            (Split-Path -Leaf $resolved) -eq "$skillName-update-$random") {
            Remove-Item -LiteralPath $resolved -Recurse -Force
        }
    }
}
