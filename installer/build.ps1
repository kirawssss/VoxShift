# Fabrique dist\VoxShift-vX.Y.Z.zip (mises a jour) et dist\VoxShift-Setup.exe a partir du dernier commit.
$ErrorActionPreference = 'Stop'
$root = Split-Path $PSScriptRoot
$version = [regex]::Match((git -C $root show HEAD:app/version.py | Out-String), 'VERSION = "([^"]+)"').Groups[1].Value
$dist = Join-Path $root 'dist'
New-Item -ItemType Directory -Force $dist | Out-Null
$zip = Join-Path $dist "VoxShift-v$version.zip"
git -C $root archive --format=zip --prefix=VoxShift/ -o $zip HEAD
if ($LASTEXITCODE) { throw 'git archive a echoue' }
$csc = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
& $csc /nologo /target:winexe /optimize+ /utf8output /codepage:65001 "/out:$dist\VoxShift-Setup.exe" `
    "/win32icon:$root\assets\voxshift.ico" "/win32manifest:$PSScriptRoot\app.manifest" "/resource:$zip,app.zip" `
    /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll "$PSScriptRoot\Setup.cs"
if ($LASTEXITCODE) { throw 'compilation echouee' }
Get-ChildItem $dist | Select-Object Name, Length
