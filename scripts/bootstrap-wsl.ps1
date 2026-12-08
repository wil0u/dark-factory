param(
    [ValidatePattern('^DarkFactory(?:-[A-Za-z0-9_-]+)?$')]
    [string]$Distribution = 'DarkFactory',
    [string]$RootfsPath,
    [ValidatePattern('^[a-fA-F0-9]{64}$')]
    [string]$RootfsSha256
)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$installDirectory = Join-Path $env:LOCALAPPDATA "DarkFactory\runtime\$Distribution"
$existing = ((& wsl.exe --list --quiet) -replace "`0", '') -split "`r?`n" | ForEach-Object { $_.Trim() }
if ($LASTEXITCODE -ne 0) { throw 'WSL 2 is required. Install it with wsl --install, then restart Windows.' }
if ($existing -contains $Distribution) {
    $marker = & wsl.exe --distribution $Distribution --user root --exec cat /etc/dark-factory-managed
    if ($LASTEXITCODE -ne 0 -or ($marker -join '').Trim() -ne 'v1') {
        throw 'This distribution was not created by Dark Factory. It will not be modified.'
    }
} else {
    if (-not $RootfsPath) {
        $downloadDirectory = Join-Path $env:LOCALAPPDATA 'DarkFactory\downloads'
        New-Item -ItemType Directory -Force -Path $downloadDirectory | Out-Null
        $baseUrl = 'https://releases.ubuntu.com/noble/'
        $listing = (Invoke-WebRequest -UseBasicParsing -Uri $baseUrl).Content
        $architecture = if ($env:PROCESSOR_ARCHITECTURE -eq 'ARM64') { 'arm64' } else { 'amd64' }
        $pattern = 'href="(ubuntu-24\.04(?:\.[0-9]+)?-wsl-' + $architecture + '\.wsl)"'
        $matchesFound = [regex]::Matches($listing, $pattern)
        if ($matchesFound.Count -eq 0) { throw 'No official Ubuntu 24.04 WSL image found. Supply RootfsPath and RootfsSha256.' }
        $filename = $matchesFound[$matchesFound.Count - 1].Groups[1].Value
        $RootfsPath = Join-Path $downloadDirectory $filename
        $sums = (Invoke-WebRequest -UseBasicParsing -Uri ($baseUrl + 'SHA256SUMS')).Content
        $checksumLine = ($sums -split "`n" | Where-Object { $_.Trim().EndsWith($filename) } | Select-Object -First 1)
        if (-not $checksumLine) { throw 'Official image checksum not found.' }
        $RootfsSha256 = ($checksumLine -split '\s+')[0]
        if (-not (Test-Path -LiteralPath $RootfsPath)) {
            Invoke-WebRequest -UseBasicParsing -Uri ($baseUrl + $filename) -OutFile $RootfsPath
        }
    }
    if (-not $RootfsSha256) { throw 'A SHA256 checksum is required for a supplied rootfs.' }
    if ((Get-FileHash -LiteralPath $RootfsPath -Algorithm SHA256).Hash -ne $RootfsSha256) { throw 'Rootfs checksum mismatch.' }
    New-Item -ItemType Directory -Force -Path $installDirectory | Out-Null
    & wsl.exe --import $Distribution $installDirectory $RootfsPath --version 2
    if ($LASTEXITCODE -ne 0) { throw 'WSL import failed. Existing distributions have not been changed.' }
    'v1' | & wsl.exe --distribution $Distribution --user root --exec tee /etc/dark-factory-managed | Out-Null
}
$script = @'
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
apt-get update
apt-get install -y podman uidmap slirp4netns fuse-overlayfs dbus-user-session python3 git ca-certificates
id darkfactory >/dev/null 2>&1 || useradd --create-home --shell /bin/bash darkfactory
grep -q '^darkfactory:' /etc/subuid || echo 'darkfactory:100000:65536' >> /etc/subuid
grep -q '^darkfactory:' /etc/subgid || echo 'darkfactory:100000:65536' >> /etc/subgid
cat > /etc/wsl.conf <<'EOF'
[boot]
systemd=true
[automount]
enabled=false
mountFsTab=false
[interop]
enabled=false
appendWindowsPath=false
[user]
default=darkfactory
EOF
printf 'v1\n' > /etc/dark-factory-managed
'@
$encodedScript = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($script.Replace("`r`n", "`n")))
& wsl.exe --distribution $Distribution --user root --exec bash -c 'printf %s "$1" | base64 -d | bash' sh $encodedScript
if ($LASTEXITCODE -ne 0) { throw 'Runtime provisioning failed.' }
# Terminate only our dedicated distro, never wsl --shutdown (which affects every distro).
& wsl.exe --terminate $Distribution
& wsl.exe --distribution $Distribution --user root --exec loginctl enable-linger darkfactory
if ($LASTEXITCODE -ne 0) { throw 'systemd/lingering unavailable. Update WSL and rerun provisioning.' }
$runtimeUid = (& wsl.exe --distribution $Distribution --user root --exec id -u darkfactory).Trim()
& wsl.exe --distribution $Distribution --user darkfactory --exec env "XDG_RUNTIME_DIR=/run/user/$runtimeUid" podman info
if ($LASTEXITCODE -ne 0) { throw 'Rootless Podman is not operational. No non-isolated fallback will be used.' }
Write-Output 'Runtime prepared. Transfer the images/ and scripts/ directories into the distro to build agent images.'
