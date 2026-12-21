# Crée les raccourcis VoxShift sur le Bureau et dans le menu Démarrer (sans console).
# -ExistingOnly : met seulement à jour ceux qui existent déjà et qui ouvrent ce dossier.
param([switch]$ExistingOnly,
      [string[]]$Folders = @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs')))
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$exe = Join-Path $root 'VoxShift.exe'
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in $Folders) {
    $path = Join-Path $dir 'VoxShift.lnk'
    if ($ExistingOnly) {
        if (-not (Test-Path -LiteralPath $path)) { continue }
        if ($ws.CreateShortcut($path).WorkingDirectory.TrimEnd('\') -ne $root) { continue }
    }
    $s = $ws.CreateShortcut($path)
    if (Test-Path -LiteralPath $exe) {
        $s.TargetPath = $exe
        $s.Arguments = ''
    } else {
        $s.TargetPath = Join-Path $root '.venv\Scripts\pythonw.exe'
        $s.Arguments = '"' + (Join-Path $root 'app\main.py') + '"'
    }
    $s.WorkingDirectory = $root
    $s.IconLocation = Join-Path $root 'assets\voxshift.ico'
    $s.Description = 'VoxShift - voice changer IA'
    $s.Save()
}
Write-Host 'Raccourcis crees.'
