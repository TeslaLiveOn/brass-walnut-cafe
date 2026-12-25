"""Ears (whisper.cpp) and mouth (Piper). Everything stays on this computer."""
import array, os, re, shutil, subprocess, tempfile, threading, wave
from pathlib import Path
DATA = Path(os.environ.get("BUDDY_HOME", Path.home() / ".local/share/buddy"))
WHISPER, WMODEL = DATA / "whisper/build/bin/whisper-cli", DATA / "whisper/models/ggml-base.en.bin"
PY, VOICE = DATA / "venv/bin/python", "en_US-lessac-medium"
RATE, CHUNK = 16000, 1600   # 0.1 second


def loudness(b):
    a = array.array("h", b); return (sum(x * x for x in a) / max(1, len(a))) ** 0.5


def listen(stop: threading.Event, source=None, max_s=30, quiet_s=1.3, on_level=lambda v: None):
    """Record until the person stops talking. Returns raw 16 kHz audio, or b'' if nothing was said."""
    proc = None
    if source is None:
        proc = subprocess.Popen(["arecord", "-q", "-f", "S16_LE", "-r", str(RATE), "-c", "1", "-t", "raw"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        source = proc.stdout
    got, floor, spoke, quiet = [], [], False, 0
    try:
        for i in range(max_s * 10):
            b = source.read(CHUNK * 2)
            if len(b) < CHUNK * 2 or stop.is_set(): break
            v = loudness(b); got.append(b); on_level(v)
            if i < 4: floor.append(v); continue
            limit = max(250, 2.5 * min(floor))
            if v > limit: spoke, quiet = True, 0
            else: quiet += 1
            if spoke and quiet >= quiet_s * 10: break
            if not spoke and i > 80: break
    finally:
        if proc: proc.terminate(); proc.wait()
    return b"".join(got) if spoke else b""


def to_text(raw):
    with tempfile.NamedTemporaryFile(suffix=".wav") as f:
        with wave.open(f.name, "wb") as w: w.setnchannels(1); w.setsampwidth(2); w.setframerate(RATE); w.writeframes(raw)
        r = subprocess.run([WHISPER, "-m", WMODEL, "-f", f.name, "-nt", "-np", "-t", "2", "-l", "en"], capture_output=True, text=True, timeout=120)
    return re.sub(r"\s+", " ", re.sub(r"\[[^\]]*\]|\([^)]*\)", "", r.stdout)).strip()


def clean(text):
    text = re.sub(r"```.*?(```|$)", " I put the code on the screen. ", text, flags=re.S)
    return re.sub(r"\s+", " ", re.sub(r"[*_#`>|]|https?://\S+", " ", text)).strip()


class Mouth:
    def __init__(self): self.proc = None
    def stop(self):
        if self.proc and self.proc.poll() is None: self.proc.terminate()
    def say(self, text):
        self.stop(); text = clean(text)
        if not text or not PY.exists(): return
        with tempfile.TemporaryDirectory() as d:
            wav = f"{d}/a.wav"
            subprocess.run([PY, "-m", "piper", "-m", VOICE, "--data-dir", DATA / "voices", "-f", wav, "--", text], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=180)
            if os.path.exists(wav): self.proc = subprocess.Popen(["pw-play" if shutil.which("pw-play") else "aplay", wav], stderr=subprocess.DEVNULL); self.proc.wait()


def ready(): return WHISPER.exists() and WMODEL.exists()
