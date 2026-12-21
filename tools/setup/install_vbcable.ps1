# Installe VB-Cable (micro virtuel gratuit de VB-Audio) automatiquement.
# Telecharge le pack officiel sur vb-audio.com, l'installe en mode admin, puis propose de redemarrer.
$ErrorActionPreference = 'Stop'

function Test-Cable {
    $dev = Get-CimInstance Win32_SoundDevice -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -like '*VB-Audio Virtual Cable*' -or $_.Name -like '*VB-Audio*CABLE*' }
    return [bool]$dev
}

if (Test-Cable) {
    Write-Host 'VB-Cable est deja installe. Rien a faire.' -ForegroundColor Green
    exit 0
}

$tmp = Join-Path $env:TEMP 'voxshift_vbcable'
if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
New-Item -ItemType Directory -Path $tmp | Out-Null
$zip = Join-Path $tmp 'vbcable.zip'

$ok = $false
foreach ($v in 46, 45, 43) {
    $url = "https://download.vb-audio.com/Download_CABLE/VBCABLE_Driver_Pack$v.zip"
    try {
        Write-Host "Telechargement de VB-Cable (pack $v)..."
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
        $ok = $true
        break
    } catch {
        Write-Host "  pack $v indisponible, j'essaie le suivant..."
    }
}
if (-not $ok) {
    Write-Host 'Impossible de telecharger VB-Cable. Va sur vb-audio.com/Cable pour le prendre a la main.' -ForegroundColor Red
    exit 1
}

Expand-Archive -Path $zip -DestinationPath $tmp -Force
$arch = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'ARM64' } else { 'x64' }
$setup = Get-ChildItem $tmp -Recurse -Filter "VBCABLE_Setup_$arch.exe" | Select-Object -First 1
if (-not $setup) {
    $setup = Get-ChildItem $tmp -Recurse -Filter '*Setup*64*.exe' | Select-Object -First 1
}
if (-not $setup) {
    Write-Host 'Programme d installation introuvable dans le pack.' -ForegroundColor Red
    exit 1
}

Write-Host ''
Write-Host 'Installation : Windows va te demander l autorisation (clique OUI),' -ForegroundColor Yellow
Write-Host 'puis peut-etre "Installer ce logiciel de peripherique ?" (clique INSTALLER).' -ForegroundColor Yellow
Start-Process -FilePath $setup.FullName -ArgumentList '-i', '-h' -Verb RunAs -Wait
Start-Sleep -Seconds 3

if (-not (Test-Cable)) {
    # L'installation silencieuse n'a pas suffi : on ouvre l'installateur normal
    Write-Host ''
    Write-Host 'Une fenetre VB-Audio va s ouvrir : clique sur le gros bouton "Install Driver".' -ForegroundColor Yellow
    Start-Process -FilePath $setup.FullName -Verb RunAs -Wait
    Start-Sleep -Seconds 3
}

if (Test-Cable) {
    Write-Host ''
    Write-Host 'VB-Cable est installe !' -ForegroundColor Green
    $r = Read-Host 'Il faut redemarrer le PC pour qu il marche. Redemarrer maintenant ? (o/n)'
    if ($r -match '^[oOyY]') { Restart-Computer }
    else { Write-Host 'OK, pense a redemarrer avant d utiliser VoxShift.' }
} else {
    Write-Host ''
    Write-Host 'VB-Cable ne semble pas installe. Redemarre le PC puis relance ce fichier.' -ForegroundColor Red
    Write-Host 'Si ca ne marche toujours pas, installe-le a la main depuis vb-audio.com/Cable.'
}
