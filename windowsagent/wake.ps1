# WindowsAgent wake word listener. Uses Windows' built-in speech recognizer (System.Speech) with a
# tiny grammar, so nothing is downloaded and it costs almost no CPU. Writes one line per event:
#   READY <recognizer culture>   |   HEARD <phrase>|<confidence>[|<wav path>]   |   ERROR <message>
# 0.9: with -SaveAudio <folder>, the audio of each wake phrase is written there (wake-N.wav, last 3 kept)
# so Voice ID can check it is his voice. -InputWave <file> reads a WAV instead of the mic (CI test).
param([string]$Phrases = "hey jarvis|ok jarvis", [string]$Extra = "stop", [string]$Decoys = "",
      [string]$SaveAudio = "", [string]$InputWave = "", [int]$Once = 0)
# 0.7.2: decoys are ordinary words and phrases. With only the wake words in the grammar, any speech
# (a YouTube video) is matched to the nearest wake word; with decoys it matches a decoy and is dropped.
$ErrorActionPreference = 'Stop'
try {
  Add-Type -AssemblyName System.Speech
  $all = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
  if ($all.Count -eq 0) { [Console]::WriteLine('ERROR no speech recognizer installed'); exit 2 }
  $pick = $null
  foreach ($c in @('en-IN', 'en-US', 'en-GB')) {
    foreach ($r in $all) { if (-not $pick -and $r.Culture.Name -eq $c) { $pick = $r } }
  }
  if (-not $pick) { $pick = $all[0] }
  $engine = New-Object System.Speech.Recognition.SpeechRecognitionEngine($pick)
  $wake = $Phrases.Split('|') | Where-Object { $_.Trim() -ne '' }
  $extra = $Extra.Split('|') | Where-Object { $_.Trim() -ne '' }
  $choices = New-Object System.Speech.Recognition.Choices
  foreach ($w in $wake) {
    $choices.Add($w.Trim())
    foreach ($e in $extra) { $choices.Add(($w.Trim() + ' ' + $e.Trim())) }
  }
  $decoy = @{}
  foreach ($d in ($Decoys.Split('|') | Where-Object { $_.Trim() -ne '' })) {
    $t = $d.Trim()
    if (-not $decoy.ContainsKey($t)) { $decoy[$t] = 1; $choices.Add($t) }
  }
  $gb = New-Object System.Speech.Recognition.GrammarBuilder
  $gb.Culture = $pick.Culture
  $gb.Append($choices)
  $engine.LoadGrammar((New-Object System.Speech.Recognition.Grammar($gb)))
  if ($InputWave -ne '') { $engine.SetInputToWaveFile($InputWave) } else { $engine.SetInputToDefaultAudioDevice() }
  $n = 0
  [Console]::WriteLine('READY ' + $pick.Culture.Name)
  [Console]::Out.Flush()
  while ($true) {
    $res = $engine.Recognize([TimeSpan]::FromSeconds(10))
    if ($res -ne $null -and -not $decoy.ContainsKey($res.Text)) {
      $line = 'HEARD ' + $res.Text + '|' + [string]::Format([Globalization.CultureInfo]::InvariantCulture, '{0:0.00}', $res.Confidence)
      if ($SaveAudio -ne '' -and $res.Audio -ne $null) {
        try {
          $n = ($n + 1) % 3
          $path = Join-Path $SaveAudio ('wake-' + $n + '.wav')
          $fs = [System.IO.File]::Create($path)
          try { $res.Audio.WriteToWaveStream($fs) } finally { $fs.Close() }
          $line = $line + '|' + $path
        } catch { }
      }
      [Console]::WriteLine($line)
      [Console]::Out.Flush()
      if ($Once -ne 0) { exit 0 }
    }
    if ($res -eq $null -and $InputWave -ne '') { exit 0 }
  }
} catch {
  [Console]::WriteLine('ERROR ' + $_.Exception.Message)
  exit 1
}
