# Crée les raccourcis VoxShift sur le Bureau et dans le menu Démarrer (sans console).
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('Programs'))) {
    $s = $ws.CreateShortcut((Join-Path $dir 'VoxShift.lnk'))
    $s.TargetPath = Join-Path $root '.venv\Scripts\pythonw.exe'
    $s.Arguments = '"' + (Join-Path $root 'app\main.py') + '"'
    $s.WorkingDirectory = $root
    $s.IconLocation = Join-Path $root 'assets\voxshift.ico'
    $s.Description = 'VoxShift - voice changer IA'
    $s.Save()
}
Write-Host 'Raccourcis crees.'
