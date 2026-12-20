"""CI only (0.9 Voice ID), on Windows:
1. downloads numpy + onnxruntime through extras.install (pinned SHA-256s) and the WeSpeaker model
   (prints its SHA-256 so it can be pinned),
2. makes speech with Windows' own voices (David, Zira, Mark), 16 kHz WAV,
3. runs wake.ps1 on a "hi rovy" WAV with -SaveAudio, checks the HEARD line and the saved wake audio,
4. enrolls voice A, checks A's other sentences and the saved wake word score above B's."""
import hashlib
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
from windowsagent import extras as EX  # noqa: E402

app = Path(tempfile.mkdtemp(prefix="rovy-vid-"))
t0 = time.time()
EX.install(app)  # the real path: all three files, pinned size + SHA-256
print("EXTRAS OK", round(time.time() - t0, 1), "s", EX.installed(app))
EX.activate(app)
dest = EX.model_path(app, EX.VOICE_ID[2].name)
print("MODEL", dest.stat().st_size, hashlib.sha256(dest.read_bytes()).hexdigest())
assert EX.installed(app)

from windowsagent import voiceid as V  # noqa: E402  (needs numpy from the extras)

PS_SAY = r'''
param([string]$Voice, [string]$Text, [string]$Out)
Add-Type -AssemblyName System.Speech
$s = New-Object System.Speech.Synthesis.SpeechSynthesizer
$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Name -like "*$Voice*" } | Select-Object -First 1
if ($v) { $s.SelectVoice($v.VoiceInfo.Name) } else { Write-Output "NOVOICE $Voice" }
$fmt = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000, [System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen, [System.Speech.AudioFormat.AudioChannel]::Mono)
$s.SetOutputToWaveFile($Out, $fmt)
$s.Speak($Text)
$s.Dispose()
'''
work = Path(tempfile.mkdtemp(prefix="rovy-say-"))
say_ps = work / "say.ps1"
say_ps.write_text(PS_SAY, "utf-8")
voices = subprocess.run(["powershell", "-NoProfile", "-Command", "Add-Type -AssemblyName System.Speech; "
                         "(New-Object System.Speech.Synthesis.SpeechSynthesizer).GetInstalledVoices() | % { $_.VoiceInfo.Name }"],
                        capture_output=True, text=True).stdout.split("\n")
voices = [v.strip() for v in voices if v.strip()]
print("VOICES", voices)


def say(voice, text, name):
    out = work / name
    r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(say_ps),
                        "-Voice", voice, "-Text", text, "-Out", str(out)], capture_output=True, text=True)
    if "NOVOICE" in r.stdout:
        print("no voice", voice)
    return out


A, B = ("David", "Zira")
LINES = ["Hi Rovy, aaj ka kaam batao.", "Rovy, mera latest mail check karo.", "Hey Rovy, kal subah ka plan kya hai?",
         "Please open the downloads folder and find the newest file.", "What is the weather in Jaipur today?"]
a_wavs = [say(A, t, f"a{i}.wav") for i, t in enumerate(LINES)]
b_wavs = [say(B, t, f"b{i}.wav") for i, t in enumerate(LINES)]

# wake.ps1 on a WAV, with audio saving (the real Voice ID path)
wake_wav = say(A, "hi rovy", "wake.wav")
pad = work / "wake-in.wav"  # silence around it so the recognizer finds the end
import wave  # noqa: E402
with wave.open(str(wake_wav)) as w:
    params, frames = w.getparams(), w.readframes(w.getnframes())
with wave.open(str(pad), "wb") as w:
    w.setparams(params)
    w.writeframes(b"\0" * 16000 + frames + b"\0" * 32000)
save = work / "saved"
save.mkdir()
ps = Path(__file__).resolve().parents[1] / "windowsagent" / "wake.ps1"
r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps), "-Phrases", "hi rovy|hey rovy",
                    "-Extra", "stop", "-Decoys", "hello|thank you", "-SaveAudio", str(save), "-InputWave", str(pad), "-Once", "1"],
                   capture_output=True, text=True, timeout=60)
print("WAKE OUT", r.stdout.strip().replace("\n", " | "), r.stderr[:300])
from windowsagent.voice import parse_heard  # noqa: E402
heard = [ln for ln in r.stdout.splitlines() if ln.startswith("HEARD ")]
saved_wav = ""
if heard:
    phrase, conf, saved_wav = parse_heard(heard[0])
    print("HEARD", phrase, conf, saved_wav, Path(saved_wav).exists() if saved_wav else None)

emb = V.Embedder(dest)
t1 = time.time()
ea = [emb.embed(V.read_wav(p)) for p in a_wavs]
eb = [emb.embed(V.read_wav(p)) for p in b_wavs]
print("EMBED", round((time.time() - t1) / 10, 3), "s per clip", ea[0].shape)
enrolled = V.average(ea[:3])
same = [V.cosine(enrolled, e) for e in ea[3:]]
diff = [V.cosine(enrolled, e) for e in eb]
res = {"same_voice": [round(x, 3) for x in same], "other_voice": [round(x, 3) for x in diff]}
if saved_wav and Path(saved_wav).exists():
    try:
        res["wake_same"] = round(V.cosine(enrolled, emb.embed(V.read_wav(Path(saved_wav)))), 3)
    except ValueError as e:
        res["wake_same"] = f"too short: {e}"
res["wake_other"] = round(V.cosine(enrolled, emb.embed(V.read_wav(say(B, "hi rovy", "bwake.wav")))), 3)
print("VOICEID", json.dumps(res))
assert min(same) > max(diff), "same voice must score above the other voice"
assert isinstance(res.get("wake_same"), float), "the saved wake word audio must be long enough to check"
assert res["wake_same"] > res["wake_other"], "wake word: same voice must score above the other voice"
for name, th in V.STRICTNESS.items():
    print("THRESHOLD", name, th, "same passes:", all(x >= th for x in same), "wake same passes:", res["wake_same"] >= th,
          "others blocked:", all(x < th for x in diff) and res["wake_other"] < th)
assert bool(heard), "wake.ps1 did not hear 'hi rovy' from the WAV"
print("VOICEID CHECK OK")
