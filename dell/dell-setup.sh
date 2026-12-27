#!/bin/bash
# Sets up the talking AI assistant on Debian 13 with GNOME.
# Safe to run again: it skips whatever is already done.
set -uo pipefail
DATA="$HOME/.local/share/buddy"; HERE="$(cd "$(dirname "$0")" && pwd)"; LOG="$HOME/boole-setup.log"; FAILED=()
BASE=https://raw.githubusercontent.com/TeslaLiveOn/brass-walnut-cafe/main/dell
MODEL=qwen3.5:2b-q4_K_M
say() { printf '\n\033[1;36m== %s\033[0m\n' "$*"; }
step() { local n=$1; shift; say "$n"; if "$@" >>"$LOG" 2>&1; then echo "   done"; else echo "   PROBLEM (details in boole-setup.log)"; FAILED+=("$n"); tail -n 6 "$LOG" | cut -c1-200 | sed 's/^/      /'; fi; }
[ "$(id -u)" -ne 0 ] || { echo "Run this without sudo."; exit 1; }
if grep -q 'boot=live' /proc/cmdline; then echo "You are running from the USB stick. Install Debian on the Dell first, then run this."; exit 1; fi
# Keep the computer awake while this runs, because going to sleep cuts off downloads.
if [ -z "${BOOLE_AWAKE:-}" ] && command -v gnome-session-inhibit >/dev/null && [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then
    export BOOLE_AWAKE=1; exec gnome-session-inhibit --inhibit suspend --reason "Setting up Boole" bash "$0" "$@"
fi
curl -fsI --max-time 20 https://github.com >/dev/null 2>&1 || wget -q --spider --timeout=20 https://github.com || { echo "The Dell is not on the internet yet. Connect to Wi-Fi first."; exit 1; }
[ "${1:-}" = brain ] || echo "This downloads about 6 GB in total and can take a while. You can stop and run it again."
echo "It will ask for the password you made for this computer. Nothing shows while you type it."
if ! sudo -v; then
    echo; echo "This account isn't allowed to install software yet. Do this once:"
    echo "   su -c '/usr/sbin/usermod -aG sudo $USER'      (type the root password)"
    echo "Then restart the Dell and run this again."; exit 1
fi
( while sleep 50; do sudo -n true 2>/dev/null || exit; kill -0 $$ 2>/dev/null || exit; done ) & KEEP=$!; trap 'kill $KEEP 2>/dev/null' EXIT
mkdir -p "$DATA"
packages() { sudo apt-get update && sudo DEBIAN_FRONTEND=noninteractive apt-get install -y python3-gi gir1.2-gtk-4.0 gir1.2-adw-1 python3-venv python3-pip alsa-utils pipewire-bin wireplumber network-manager git cmake g++ make curl zstd flatpak pciutils zram-tools fonts-noto-color-emoji xdg-utils; }
# Squeezes idle memory so 6 GB goes further.
memory() { printf 'ALGO=zstd\nPERCENT=50\nPRIORITY=100\n' | sudo tee /etc/default/zramswap && sudo systemctl restart zramswap; }
app() {
    for f in brain.py voice.py buddy.py; do
        if [ -f "$HERE/files/$f" ]; then cp "$HERE/files/$f" "$DATA/$f"; else curl -fsSL "$BASE/files/$f" -o "$DATA/$f"; fi || return 1
    done
    mkdir -p "$HOME/.local/share/applications" "$HOME/.local/bin"
    printf '[Desktop Entry]\nType=Application\nName=Boole\nComment=Talk to your computer\nExec=/usr/bin/python3 %s/buddy.py\nIcon=audio-input-microphone\nCategories=Utility;\nStartupNotify=true\n' "$DATA" > "$HOME/.local/share/applications/cafe.brasswalnut.Buddy.desktop"
    command -v gsettings >/dev/null && gsettings set org.gnome.shell favorite-apps "['cafe.brasswalnut.Buddy.desktop', 'firefox-esr.desktop', 'org.gnome.Nautilus.desktop', 'org.gnome.Terminal.desktop', 'com.vscodium.codium.desktop']" || true
}
ears() {
    [ -x "$DATA/whisper/build/bin/whisper-cli" ] || { rm -rf "$DATA/whisper"; git clone --depth 1 https://github.com/ggml-org/whisper.cpp "$DATA/whisper" && cmake -S "$DATA/whisper" -B "$DATA/whisper/build" -DCMAKE_BUILD_TYPE=Release -DWHISPER_BUILD_TESTS=OFF && cmake --build "$DATA/whisper/build" -j2 --target whisper-cli; } || return 1
    [ -s "$DATA/whisper/models/ggml-base.en.bin" ] || (cd "$DATA/whisper" && sh ./models/download-ggml-model.sh base.en)
    [ -s "$DATA/whisper/models/ggml-base.en.bin" ]
}
mouth() {
    [ -x "$DATA/venv/bin/python" ] || python3 -m venv "$DATA/venv" || return 1
    "$DATA/venv/bin/pip" install -q piper-tts && mkdir -p "$DATA/voices" && "$DATA/venv/bin/python" -m piper.download_voices en_US-lessac-medium --data-dir "$DATA/voices"
}
# Gets a big file over shaky Wi-Fi. The whole file is saved and checked before anything is unpacked.
# If it drops, it carries on from where it was, and it takes turns between the two official places.
fetch() { # file, address, second address
    local file=$1 try code url tty=/dev/null; { : >/dev/tty; } 2>/dev/null && tty=/dev/tty
    for try in $(seq "${TRIES:-200}"); do
        zstd -tq "$file" 2>/dev/null && return 0
        url=$2; [ $((try % 2)) -eq 0 ] && url=$3
        echo "   Downloading, try $try. Have $(( $(stat -c %s "$file" 2>/dev/null || echo 0) / 1000000 )) MB so far."
        code=$(curl -fL --http1.1 -C - -w '%{http_code}' --connect-timeout 30 --speed-limit 1000 --speed-time 45 --progress-bar -o "$file" "$url" 2>"$tty")
        zstd -tq "$file" 2>/dev/null && return 0
        [ "$code" = 416 ] && rm -f "$file"   # all there but damaged, so get a fresh one
        sleep "${PAUSE:-5}"
    done
    return 1
}
engine() {
    local base=https://github.com/ollama/ollama/releases tag file sum
    # If an earlier try was cut off, the program can be there without its background service, so check for both.
    if ! command -v ollama >/dev/null || ! systemctl cat ollama.service 2>/dev/null | grep -q '^ExecStart='; then
        [ "$(df --output=avail -k "$DATA" | tail -1)" -gt 8000000 ] || { echo "Not enough free disk space. It needs 8 GB."; return 1; }
        # Remember the version, so a later run carries on with the same file.
        [ -s "$DATA/engine-version" ] || curl -fsSIL --retry 5 -o /dev/null -w '%{url_effective}' "$base/latest" | sed -n 's#.*/tag/##p' > "$DATA/engine-version"
        tag=$(cat "$DATA/engine-version"); file="$DATA/engine-$tag.tar.zst"
        [ -n "$tag" ] || { echo "Could not find the AI engine's version."; return 1; }
        fetch "$file" "https://ollama.com/download/ollama-linux-amd64.tar.zst?version=${tag#v}" "$base/download/$tag/ollama-linux-amd64.tar.zst" || { echo "The AI engine download did not finish. Run the same line again and it carries on."; return 1; }
        sum=$(curl -fsSL --retry 5 "$base/download/$tag/sha256sum.txt" | awk '$2 ~ /ollama-linux-amd64\.tar\.zst$/ {print $1}')
        if [ -z "$sum" ]; then echo "No published checksum found; the file passed its own built-in check."
        elif ! echo "$sum  $file" | sha256sum -c -; then rm -f "$file" "$DATA/engine-version"; echo "The download was damaged. Run the same line again."; return 1; fi
        # Same layout as the official installer, minus the NVIDIA parts this computer can't use.
        sudo rm -rf /usr/local/lib/ollama
        zstd -dc "$file" | sudo tar -xf - -C /usr/local --exclude='*cuda*' || return 1
        id ollama >/dev/null 2>&1 || sudo useradd -r -s /bin/false -U -m -d /usr/share/ollama ollama || return 1
        printf '[Unit]\nDescription=Ollama Service\nAfter=network-online.target\n\n[Service]\nExecStart=/usr/local/bin/ollama serve\nUser=ollama\nGroup=ollama\nRestart=always\nRestartSec=3\n\n[Install]\nWantedBy=default.target\n' | sudo tee /etc/systemd/system/ollama.service || return 1
        rm -f "$file" "$DATA/engine-version" "$DATA/ollama-install.sh"
    fi
    sudo mkdir -p /etc/systemd/system/ollama.service.d
    printf '[Service]\nEnvironment="OLLAMA_MAX_LOADED_MODELS=1"\nEnvironment="OLLAMA_NUM_PARALLEL=1"\nEnvironment="OLLAMA_FLASH_ATTENTION=1"\nEnvironment="OLLAMA_KV_CACHE_TYPE=q8_0"\n' | sudo tee /etc/systemd/system/ollama.service.d/dell.conf
    sudo systemctl daemon-reload && sudo systemctl enable ollama && sudo systemctl restart ollama
    echo "   Starting the Ollama server. This can take a couple of minutes."
    for _ in $(seq 180); do curl -fs http://127.0.0.1:11434/api/version && { echo "   The Ollama server is answering."; return 0; }; sleep 1; done
    echo "   The Ollama server did not answer. Here is why:"
    sudo journalctl -u ollama -n 6 --no-pager -o cat; return 1
}
# This one also carries on where it left off.
brain() {
    curl -fs http://127.0.0.1:11434/api/version >/dev/null || { echo "   Skipped, because it needs step 6 first."; return 1; }
    for _ in $(seq 30); do ollama pull "$MODEL" && return 0; sleep "${PAUSE:-10}"; done; return 1
}
coding() {
    "$DATA/venv/bin/pip" install -q aider-install || return 1
    # Slow Wi-Fi: wait longer, and pick up again if the download drops.
    export UV_HTTP_TIMEOUT=600 UV_CONCURRENT_DOWNLOADS=2
    for _ in 1 2 3; do "$DATA/venv/bin/aider-install"; [ -x "$HOME/.local/bin/aider" ] && break; sleep 5; done
    [ -x "$HOME/.local/bin/aider" ] || return 1
    cat > "$HOME/.local/bin/code-boole" <<'X'
#!/bin/bash
# AI coding in the terminal. Use:  code-boole myproject
export OLLAMA_API_BASE=http://127.0.0.1:11434 PATH="$HOME/.local/bin:$PATH"
M=$(python3 -c "import json,os;print(json.load(open(os.path.expanduser('~/.local/share/buddy/settings.json')))['model'])" 2>/dev/null || echo qwen3.5:2b-q4_K_M)
mkdir -p "$HOME/projects/${1:-playground}" && cd "$HOME/projects/${1:-playground}" || exit 1
[ -d .git ] || git init -q
exec aider --model "ollama_chat/$M" --map-tokens 0 --no-show-model-warnings --no-gitignore --analytics-disable
X
    chmod +x "$HOME/.local/bin/code-boole"
    grep -q 'HOME/.local/bin' "$HOME/.bashrc" 2>/dev/null || echo 'export PATH="$HOME/.local/bin:$PATH"' >> "$HOME/.bashrc"
}
editor() { sudo flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo && sudo flatpak install -y flathub com.vscodium.codium; }
bigger() {
    cat > "$HOME/.local/bin/boole-brains" <<'X'
#!/usr/bin/python3
"""Tries the bigger AI, times both, and keeps the bigger one only if it is quick enough."""
import json, subprocess, sys, urllib.request
sys.path.insert(0, __import__("os").path.expanduser("~/.local/share/buddy")); import brain
SMALL, BIG = "qwen3.5:2b-q4_K_M", "qwen3.5:4b-q4_K_M"
def speed(m):
    b = json.dumps({"model": m, "prompt": "Tell me about dogs in three sentences.", "stream": False, "think": False, "options": {"num_ctx": 4096, "num_thread": len(brain.physical_cores())}}).encode()
    d = json.load(urllib.request.urlopen(urllib.request.Request(brain.OLLAMA + "/api/generate", b), timeout=900)); return d["eval_count"] / d["eval_duration"] * 1e9
print("Downloading the bigger AI (3.3 GB)..."); subprocess.run(["ollama", "pull", BIG], check=True)
s, b = speed(SMALL), speed(BIG); keep = BIG if b >= 3.5 else SMALL
print(f"Small: {s:.1f} word-pieces a second.  Bigger: {b:.1f}."); brain.save_settings(model=keep); print("Keeping the", "bigger, smarter one." if keep == BIG else "small one. The bigger one is too slow here.")
X
    chmod +x "$HOME/.local/bin/boole-brains"
}
# "bash dell-setup.sh brain" does only the AI engine and brain, and shows everything as it goes.
if [ "${1:-}" = brain ]; then
    say "1 of 2: The AI engine"
    if ! engine 2>&1 | tee -a "$LOG"; then say "The engine didn't go in. Send Claude a picture of this."; exit 1; fi
    say "2 of 2: The AI's brain (1.9 GB)"
    if ! brain; then say "The brain didn't finish. Run the same line again and it carries on."; exit 1; fi
    say "Testing the brain. The first answer is slow."
    if ollama run "$MODEL" --think=false "Say hello to William in one short sentence."; then say "ALL DONE. Open Boole from the bar of icons and tap the big button."; exit 0; fi
    say "It's all installed, but the test didn't answer. Send Claude a picture of this."; exit 1
fi
step "1 of 9: Basic parts" packages
step "2 of 9: Making memory go further" memory
step "3 of 9: Your assistant" app
step "4 of 9: Hearing (this builds for several minutes)" ears
step "5 of 9: Speaking" mouth
step "6 of 9: The AI engine (a big download)" engine
say "7 of 9: The AI's brain (1.9 GB)"; brain || FAILED+=("The AI's brain")
step "8 of 9: AI coding in the terminal" coding; bigger
step "9 of 9: The code editor" editor
echo; echo "Memory: $(awk '/MemTotal/{printf "%.1f GB",$2/1048576}' /proc/meminfo)   Wi-Fi: $(lspci 2>/dev/null | grep -i network | cut -d: -f3- | head -1)"
if [ ${#FAILED[@]} -eq 0 ]; then say "ALL DONE. Open Boole from the bar of icons and tap the big button."
else say "Mostly done. These need another try:"; printf '   - %s\n' "${FAILED[@]}"; echo "Run the same line again. If it still fails, show Claude the file boole-setup.log"; exit 1; fi
