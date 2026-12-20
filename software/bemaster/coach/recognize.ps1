# Local Windows PowerShell 5.1 worker. Receives only 16 kHz mono PCM on stdin.
param([switch] $Probe)
$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech
$recognizer = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers() |
    Where-Object { $_.Culture.Name -eq 'zh-CN' } | Select-Object -First 1
if ($null -eq $recognizer) { exit 2 }
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($recognizer)
$stream = [IO.MemoryStream]::new()
try {
    $commands = Get-Content -LiteralPath (Join-Path $PSScriptRoot 'commands.json') -Encoding UTF8 -Raw | ConvertFrom-Json
    $phrases = [string[]]($commands.PSObject.Properties | ForEach-Object { $_.Value })
    $grammar = [System.Speech.Recognition.GrammarBuilder]::new()
    $grammar.Culture = $recognizer.Culture
    $grammar.Append([System.Speech.Recognition.Choices]::new($phrases))
    $engine.LoadGrammar([System.Speech.Recognition.Grammar]::new($grammar))
    if ($Probe) { return }

    [Console]::OpenStandardInput().CopyTo($stream)
    $stream.Position = 0
    $format = [System.Speech.AudioFormat.SpeechAudioFormatInfo]::new(16000, 16, 1)
    $engine.SetInputToAudioStream($stream, $format)
    $match = $engine.Recognize()
    [ordered]@{ text = [string]$match.Text; confidence = [double]$match.Confidence } |
        ConvertTo-Json -Compress
} finally {
    $engine.Dispose()
    $stream.Dispose()
}
