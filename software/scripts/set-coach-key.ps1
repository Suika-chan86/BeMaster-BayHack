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
$Host.UI.RawUI.WindowTitle = "BeMaster - Local ModelBest API key setup"
Write-Host "BeMaster | MiniCPM voice coach" -ForegroundColor Green
Write-Host "Paste your ModelBest MAP API key below and press Enter. Input will be masked."
Write-Host "The key is stored locally in data/map.key (plaintext, ignored by Git)."
$secret = Read-Host "MAP API key" -AsSecureString
try {
    $value = [System.Net.NetworkCredential]::new("", $secret).Password.Trim()
    if ($value -notmatch '^[!-~]+$') { throw "Invalid key format." }
    [System.IO.Directory]::CreateDirectory($directory) | Out-Null
    [System.IO.File]::WriteAllText($path, $value, [System.Text.UTF8Encoding]::new($false))
    Write-Output "Saved locally. Reopen the voice coach to use the new key."
} finally {
    $secret.Dispose()
    Remove-Variable -Name value -ErrorAction SilentlyContinue
}
