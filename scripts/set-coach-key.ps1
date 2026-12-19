# For a private local checkout. The running Python service re-reads data/map.key on demand.
$ErrorActionPreference = "Stop"
$directory = Join-Path (Split-Path -Parent $PSScriptRoot) "data"
$path = Join-Path $directory "map.key"
if ($env:MAP_API_KEY) {
    throw "MAP_API_KEY is already set and takes precedence over the local key file."
}
if (Test-Path -LiteralPath $path) {
    if ((Read-Host "Replace existing data/map.key? [y/N]") -ne "y") { return }
}
$secret = Read-Host "ModelBest MAP API key (stored in ignored local plaintext data/map.key)" -AsSecureString
try {
    $value = [System.Net.NetworkCredential]::new("", $secret).Password.Trim()
    if ($value -notmatch '^[!-~]+$') { throw "Invalid key format." }
    [System.IO.Directory]::CreateDirectory($directory) | Out-Null
    [System.IO.File]::WriteAllText($path, $value, [System.Text.UTF8Encoding]::new($false))
    Write-Output "Saved locally. Reopen the voice coach and choose MiniCPM."
} finally {
    $secret.Dispose()
    Remove-Variable -Name value -ErrorAction SilentlyContinue
}
