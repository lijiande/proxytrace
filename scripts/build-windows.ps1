[CmdletBinding()]
param(
    [string]$Python = 'python.exe',
    [string]$OutputPath
)

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $OutputPath) {
    $version = & $Python -c 'from pathlib import Path; import runpy, sys; print(runpy.run_path(sys.argv[1])["__version__"])' (Join-Path $projectRoot 'proxytrace\__init__.py')
    if ($LASTEXITCODE -ne 0 -or $version -notmatch '^\d+\.\d+\.\d+$') { throw 'Invalid version' }
    $OutputPath = Join-Path $projectRoot "dist\ProxyTrace-v$version-windows-x64.zip"
}
$outputFile = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputPath)
if (Test-Path -LiteralPath $outputFile) {
    throw "Output already exists: $outputFile"
}

$pythonLicense = & $Python -c 'import sys; from pathlib import Path; print(Path(sys.base_prefix, "LICENSE.txt"))'
if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $pythonLicense -PathType Leaf)) {
    throw 'Use a Windows Python installation with its LICENSE.txt and PyInstaller installed.'
}

$tempRoot = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).ProviderPath
$buildPath = Join-Path $tempRoot ('proxytrace-build-' + [guid]::NewGuid().ToString('N'))
$null = New-Item -ItemType Directory -Path $buildPath

try {
    $distribution = Join-Path $buildPath 'dist'
    $pyInstallerArgs = @(
        '--noconfirm', '--onedir', '--name', 'ProxyTrace',
        '--distpath', $distribution,
        '--workpath', (Join-Path $buildPath 'work'),
        '--specpath', $buildPath,
        (Join-Path $projectRoot 'run.py')
    )
    & $Python -m PyInstaller @pyInstallerArgs
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE."
    }

    $bundle = Join-Path $distribution 'ProxyTrace'
    foreach ($name in @('ProxyTrace管理.bat', '启动.vbs', '停止.vbs', 'LICENSE', 'README.md', 'README.en.md')) {
        Copy-Item -LiteralPath (Join-Path $projectRoot $name) -Destination $bundle
    }
    Copy-Item -LiteralPath $pythonLicense -Destination (Join-Path $bundle 'LICENSE-Python.txt')
    $bundleDocs = Join-Path $bundle 'docs'
    $null = New-Item -ItemType Directory -Path $bundleDocs
    Copy-Item -LiteralPath (Join-Path $projectRoot 'docs\screenshot.png') -Destination $bundleDocs

    $null = [IO.Directory]::CreateDirectory((Split-Path -Parent $outputFile))
    Compress-Archive -LiteralPath $bundle -DestinationPath $outputFile
    Write-Output $outputFile
}
finally {
    $buildDirectory = Get-Item -LiteralPath $buildPath
    if ($buildDirectory.FullName -eq $buildPath -and $buildDirectory.Parent.FullName -eq $tempRoot -and
        -not ($buildDirectory.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
        Remove-Item -LiteralPath $buildPath -Recurse -Force
    }
}
