$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$installerPath = Join-Path $env:TEMP 'Bluff-Docker-Desktop-Installer.exe'
Write-Output 'Downloading official Docker Desktop installer...'
Invoke-WebRequest -Uri 'https://desktop.docker.com/win/main/amd64/Docker%20Desktop%20Installer.exe' -OutFile $installerPath
$signature = Get-AuthenticodeSignature -LiteralPath $installerPath
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Docker Inc') {
    throw "Installer signature validation failed: $($signature.Status)"
}
Write-Output "Verified installer publisher: $($signature.SignerCertificate.Subject)"
Write-Output 'Installing Docker Desktop per user with the WSL 2 backend...'
$installation = Start-Process -FilePath $installerPath -ArgumentList 'install','--user','--quiet','--accept-license','--backend=wsl-2' -WindowStyle Hidden -Wait -PassThru
Write-Output "Installer exit code: $($installation.ExitCode)"
if ($installation.ExitCode -notin @(0, 3010)) { throw 'Docker installation failed' }
if ($installation.ExitCode -eq 3010) { Write-Output 'Installer reports a system restart is required.' }
