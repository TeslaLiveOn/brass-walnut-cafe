"""The assistant's brain: instant commands first, the local AI for everything else."""
import json, os, re, shutil, subprocess, time, urllib.parse, urllib.request
from difflib import SequenceMatcher
from pathlib import Path

DATA = Path(os.environ.get("BUDDY_HOME", Path.home() / ".local/share/buddy"))
CONF, NOTES = DATA / "settings.json", DATA / "notes.md"
OLLAMA = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
DEFAULTS = {"name": "Boole", "model": "qwen3.5:2b-q4_K_M", "speak": True}
SITES = {"youtube": "https://www.youtube.com", "github": "https://github.com", "claude": "https://claude.ai",
         "google": "https://www.google.com", "gmail": "https://mail.google.com", "facebook": "https://www.facebook.com",
         "reddit": "https://www.reddit.com", "amazon": "https://www.amazon.com", "netflix": "https://www.netflix.com"}
APPS = {"browser": "firefox", "internet": "firefox", "web browser": "firefox", "the internet": "firefox",
        "code editor": "vscodium", "editor": "vscodium", "vs code": "vscodium", "file manager": "files",
        "my files": "files", "command line": "terminal", "console": "terminal"}


def settings():
    try: return {**DEFAULTS, **json.loads(CONF.read_text())}
    except (OSError, ValueError): return dict(DEFAULTS)


def save_settings(**kw):
    DATA.mkdir(parents=True, exist_ok=True)
    CONF.write_text(json.dumps({**settings(), **kw}, indent=1))


def start(cmd):
    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def out(cmd, timeout=10):
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return f"error: {e}"


def installed_apps():
    from gi.repository import Gio
    return [(a.get_display_name(), a) for a in Gio.AppInfo.get_all() if a.should_show()]


def open_app(name):
    want = APPS.get(name.lower().strip(), name.lower().strip())
    best, score = None, 0
    for label, app in installed_apps():
        low = label.lower()
        s = 1.0 if low == want else 0.9 if want in low.split() else 0.8 if want in low else SequenceMatcher(None, want, low).ratio()
        if s > score: best, score = (label, app), s
    if not best or score < 0.72: return None
    best[1].launch([], None)
    return f"Opening {best[0]}."


def open_website(address):
    address = address.strip().rstrip(".")
    url = SITES.get(address.lower()) or (address if re.match(r"https?://", address) else "https://" + address.replace(" ", ""))
    host = urllib.parse.urlparse(url).hostname or ""
    if "." not in host: return None
    start(["xdg-open", url]); return f"Opening {host.removeprefix('www.')}."


def search_web(words):
    start(["xdg-open", "https://duckduckgo.com/?q=" + urllib.parse.quote_plus(words)])
    return f"Searching the web for {words}."


def remember(fact):
    DATA.mkdir(parents=True, exist_ok=True)
    with NOTES.open("a") as f: f.write(f"- {fact.strip()}\n")
    return "Okay, I'll remember that."


def volume(arg):
    out(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"])
    out(["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", arg])


def quick(text):
    """Common requests, answered at once without the AI. Returns None when the AI should handle it."""
    t = re.sub(r"[.!?,]+$", "", text.strip()); low = t.lower()
    me = settings()["name"].lower()
    heard = "boole|bool|boule|bull|buhl|boo" if me == "boole" else re.escape(me)   # what the microphone may hear
    low = re.sub(rf"^(hey |ok |okay )?({heard})[, ]+", "", low)
    m = re.fullmatch(r"(?:change your name to|call yourself|your (?:new )?name is(?: now)?) (.{1,20})", low)
    if m: save_settings(name=m[1].title()); return f"Okay, I'm {m[1].title()} now."
    low = re.sub(r"^(please |can you |could you |would you |will you )+", "", low).removesuffix(" please").strip()
    has = lambda *w: all(x in low for x in w)
    if re.fullmatch(r"(get|go|take me|hop|jump|get me) (on|to|onto|on to)? ?(the )?(internet|web|online)|(go|get) online", low):
        return open_app("firefox") or "I couldn't find the web browser."
    m = re.fullmatch(r"(?:search|google|look up|look for)(?: the web| online| the internet)?(?: for)? (.+)", low)
    if m and "file" not in low: return search_web(m[1])
    m = re.fullmatch(r"(?:open|start|launch|run|go to|take me to|pull up|show me) (?:up )?(?:the |my )?(.+?)(?: app| website| page)?", low)
    if m:
        what = m[1]
        if what in SITES: return open_website(what)
        if re.fullmatch(r"[\w-]+( dot |\.)[\w. -]+", what) and not what.endswith((".py", ".c", ".sh", ".txt")):
            return open_website(what.replace(" dot ", "."))
        if what in ("settings", "wifi", "wi-fi", "wi-fi settings", "wifi settings", "bluetooth", "sound settings"):
            page = "wifi" if "fi" in what else "bluetooth" if "blue" in what else "sound" if "sound" in what else None
            start(["gnome-control-center"] + ([page] if page else [])); return "Opening settings."
        return open_app(what)
    if has("wi") and re.search(r"wi-?\s?fi", low):
        if re.search(r"\b(turn|switch) off|off$|disable", low): out(["nmcli", "radio", "wifi", "off"]); return "Wi-Fi is off."
        if re.search(r"\b(turn|switch) on|on$|enable", low): out(["nmcli", "radio", "wifi", "on"]); return "Wi-Fi is on."
        if re.search(r"connect|join|password|set up", low): start(["gnome-control-center", "wifi"]); return "Here are the Wi-Fi networks. Tap yours and type its password."
    if re.fullmatch(r"(am i|are we) (online|connected)( to the internet)?", low):
        return "Yes, you're online." if out(["nmcli", "networking", "connectivity", "check"]) == "full" else "No, you're not online right now."
    if re.search(r"\bunmute\b", low): out(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "0"]); return "Sound is back on."
    if re.fullmatch(r"mute( the)?( sound| volume)?", low): out(["wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", "1"]); return "Muted."
    m = re.search(r"volume (?:to |at )?(\d{1,3})", low)
    if m: volume(f"{min(int(m[1]), 100)}%"); return f"Volume is at {min(int(m[1]), 100)} percent."
    if re.search(r"(volume|turn it|sound).*\bup\b|\blouder\b", low) and len(low) < 40: volume("10%+"); return "Louder."
    if re.search(r"(volume|turn it|sound).*\bdown\b|\bquieter\b", low) and len(low) < 40: volume("10%-"); return "Quieter."
    if re.fullmatch(r"(what time is it|what's the time|what is the time|time)", low): return time.strftime("It's %-I:%M %p.")
    if re.fullmatch(r"(what day is it|what's the date|what is the date|what's today's date)( today)?", low): return time.strftime("It's %A, %B %-d.")
    if "battery" in low and len(low) < 45:
        try:
            b = next(Path("/sys/class/power_supply").glob("BAT*")); s = (b / "status").read_text().strip().lower()
            return f"The battery is at {(b / 'capacity').read_text().strip()} percent, and it's {s}."
        except (StopIteration, OSError): return "I can't find a battery."
    m = re.fullmatch(r"remember (?:that )?(.+)", t, re.I)
    if m: return remember(m[1])
    if re.fullmatch(r"what do you (remember|know)( about me)?", low):
        return NOTES.read_text().replace("- ", "") if NOTES.exists() else "I haven't saved anything yet."
    if re.fullmatch(r"lock( the)?( screen| computer)?", low): start(["loginctl", "lock-session"]); return "Locking the screen."
    return None


TOOLS = [{"type": "function", "function": {"name": n, "description": d, "parameters": {
    "type": "object", "properties": {p: {"type": "string"}}, "required": [p]}}} for n, d, p in [
    ("open_app", "Open an installed program", "name"),
    ("open_website", "Open a website in the browser", "address"),
    ("search_web", "Open a web search in the browser", "words"),
    ("remember", "Save a fact about the user for later", "fact"),
    ("run_command", "Run one Linux shell command. The user is asked first", "command")]]


def system_prompt():
    notes = NOTES.read_text()[-1500:] if NOTES.exists() else ""
    s = (f"You are {settings()['name']}, a friendly assistant built into this Debian Linux laptop. You work offline. "
         "Your answers are spoken aloud: use plain short sentences, no lists or symbols, unless asked for code. "
         "Use a tool only when the user wants something done on the computer. If you don't know, say so.")
    return s + (f"\nWhat you remember about the user:\n{notes}" if notes else "")


class Brain:
    def __init__(self): self.history = []

    def _post(self, messages, tools, on_text):
        body = {"model": settings()["model"], "messages": messages, "stream": True, "think": False, "keep_alive": "30m",
                "options": {"num_ctx": 4096, "num_thread": max(1, len(physical_cores())), "temperature": 0.5}}
        if tools: body["tools"] = tools
        req = urllib.request.Request(OLLAMA + "/api/chat", json.dumps(body).encode(), {"Content-Type": "application/json"})
        text, calls = "", []
        with urllib.request.urlopen(req, timeout=600) as r:
            for line in r:
                d = json.loads(line)
                if d.get("error"): raise RuntimeError(d["error"])
                m = d.get("message", {})
                if m.get("content"): text += m["content"]; on_text(m["content"])
                calls += m.get("tool_calls") or []
        return text, calls

    def ask(self, text, on_text=lambda s: None, confirm=lambda cmd: False):
        """Answer one message. confirm(command) must return True before any command runs."""
        try: r = quick(text)
        except Exception as e: r = f"I tried, but that didn't work: {e}"
        if r: on_text(r); return r
        self.history = self.history[-10:] + [{"role": "user", "content": text}]
        msgs = [{"role": "system", "content": system_prompt()}] + self.history
        try:
            answer, calls = self._post(msgs, TOOLS, on_text)
            if calls:
                results = [self._tool(c["function"], confirm) for c in calls[:3]]
                if any(c["function"]["name"] == "run_command" for c in calls):
                    msgs += [{"role": "assistant", "content": answer, "tool_calls": calls}]
                    msgs += [{"role": "tool", "tool_name": c["function"]["name"], "content": x} for c, x in zip(calls, results)]
                    answer, _ = self._post(msgs, None, on_text)
                else:
                    answer = (answer + " " + " ".join(results)).strip(); on_text(" ".join(results))
        except OSError: answer = "My AI isn't running yet. Give it a minute after starting the computer, then try again."; on_text(answer)
        except Exception as e: answer = f"Something went wrong: {e}"; on_text(answer)
        self.history.append({"role": "assistant", "content": answer})
        return answer

    def _tool(self, f, confirm):
        a = f.get("arguments") or {}
        if isinstance(a, str): a = json.loads(a)
        v = str(next(iter(a.values()), "")).strip()
        if not v: return "Nothing to do."
        if f["name"] == "run_command":
            if not confirm(v): return "The user said no. The command was not run."
            try:
                r = subprocess.run(["bash", "-c", v], capture_output=True, text=True, timeout=120, cwd=Path.home())
                return ((r.stdout + r.stderr).strip() or "Done, with no output.")[-2000:]
            except subprocess.TimeoutExpired: return "It took too long, so I stopped it."
        fn = {"open_app": open_app, "open_website": open_website, "search_web": search_web, "remember": remember}.get(f["name"])
        return (fn(v) or f"I couldn't find {v}.") if fn else "I don't have that tool."


def physical_cores():
    ids = set()
    for p in Path("/sys/devices/system/cpu").glob("cpu[0-9]*/topology"):
        try: ids.add(((p / "physical_package_id").read_text(), (p / "core_id").read_text()))
        except OSError: pass
    return ids or {0}
