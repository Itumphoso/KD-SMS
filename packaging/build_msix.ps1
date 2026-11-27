[CmdletBinding()]
param(
    [string]$Configuration = "onedir",
    [string]$OutputDirectory = "dist\msix",
    [string]$Publisher = "CN=KD-SMS-Local"
)
$ErrorActionPreference = "Stop"

# Build a full-trust desktop executable first; MSIX alone cannot launch a .py file.
$root = Split-Path -Parent $PSScriptRoot
Push-Location $root
try {
    $sdkRoots = @("${env:ProgramFiles(x86)}\Windows Kits\10\bin", "$env:ProgramFiles\Windows Kits\10\bin")
    $sdkBin = $sdkRoots | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $sdkBin) { throw "Windows SDK not found. Install the Windows 10/11 SDK." }
    $makeappx = Get-ChildItem $sdkBin -Filter makeappx.exe -Recurse | Sort-Object FullName -Descending | Select-Object -First 1
    $signtool = Get-ChildItem $sdkBin -Filter signtool.exe -Recurse | Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $makeappx -or -not $signtool) { throw "makeappx.exe and signtool.exe are required from the Windows SDK." }

    python -m pip install -r requirements.txt pyinstaller
    $bundleArgs = @("--noconfirm", "--clean", "--name", "KD-SMS", "--windowed", "main.py")
    if ($Configuration -eq "onedir") { $bundleArgs += "--onedir" } else { $bundleArgs += "--onefile" }
    python -m PyInstaller @bundleArgs

    $stage = Join-Path $root "dist\msix-stage"
    $output = Join-Path $root $OutputDirectory
    Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
    New-Item $stage -ItemType Directory -Force | Out-Null
    $appSource = Join-Path $root "dist\KD-SMS"
    if ($Configuration -eq "onefile") { $appSource = Join-Path $root "dist\KD-SMS.exe" }
    if (-not (Test-Path $appSource)) { throw "PyInstaller output not found: $appSource" }
    if ($Configuration -eq "onedir") {
        Copy-Item (Join-Path $appSource "*") $stage -Recurse -Force
    } else {
        Copy-Item $appSource (Join-Path $stage "KD-SMS.exe")
    }

    $assets = Join-Path $stage "Assets"
    New-Item $assets -ItemType Directory -Force | Out-Null
    # Minimal valid PNG placeholders for the manifest logo declarations.
    $png = [Convert]::FromBase64String("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+/l9sAAAAASUVORK5CYII=")
    foreach ($name in @("StoreLogo.png", "Square150x150Logo.png", "Square44x44Logo.png")) { [IO.File]::WriteAllBytes((Join-Path $assets $name), $png) }
    Copy-Item (Join-Path $PSScriptRoot "AppxManifest.xml") (Join-Path $stage "AppxManifest.xml")

    $certPath = Join-Path $output "KD-SMS-Local.pfx"
    New-Item $output -ItemType Directory -Force | Out-Null
    if (-not (Test-Path $certPath)) {
        $cert = New-SelfSignedCertificate -Type Custom -Subject $Publisher -KeyUsage DigitalSignature -FriendlyName "KD SMS local test" -CertStoreLocation "Cert:\CurrentUser\My" -TextExtension @("2.5.29.37={text}1.3.6.1.5.5.7.3.3")
        $password = ConvertTo-SecureString "KD-SMS-local-test" -AsPlainText -Force
        Export-PfxCertificate -Cert $cert -FilePath $certPath -Password $password | Out-Null
        Export-Certificate -Cert $cert -FilePath (Join-Path $output "KD-SMS-Local.cer") | Out-Null
    }
    $manifestPath = Join-Path $stage "AppxManifest.xml"
    [xml]$manifest = Get-Content $manifestPath
    $manifest.Package.Identity.Publisher = $Publisher
    $manifest.Save($manifestPath)
    $msix = Join-Path $output "KD-SMS.msix"
    & $makeappx.FullName pack /d $stage /p $msix /o
    if ($LASTEXITCODE -ne 0) { throw "makeappx failed with exit code $LASTEXITCODE" }
    $password = ConvertTo-SecureString "KD-SMS-local-test" -AsPlainText -Force
    & $signtool.FullName sign /fd SHA256 /f $certPath /p "KD-SMS-local-test" $msix
    if ($LASTEXITCODE -ne 0) { throw "signtool failed with exit code $LASTEXITCODE" }
    Import-Certificate -FilePath (Join-Path $output "KD-SMS-Local.cer") -CertStoreLocation "Cert:\CurrentUser\TrustedPeople" | Out-Null
    Add-AppxPackage -Path $msix
    Write-Host "Installed $msix"
    Write-Warning "A self-signed package does not itself grant restricted cellularMessaging access. Windows/OEM policy and capability authorization may still be required."
} finally {
    Pop-Location
}
