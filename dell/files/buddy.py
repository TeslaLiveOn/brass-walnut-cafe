#!/usr/bin/python3
"""The assistant window: big touch-friendly talk button, chat, and a yes/no before any command."""
import sys, threading
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import gi
gi.require_version("Gtk", "4.0"); gi.require_version("Adw", "1")
from gi.repository import Adw, Gdk, GLib, Gtk, Pango
import brain, voice
CSS = b""".talk{font-size:22px;font-weight:700;padding:20px;border-radius:40px}.me,.ai{padding:12px 16px;border-radius:16px;font-size:17px}
.me{background:alpha(@accent_bg_color,.25)}.ai{background:alpha(currentColor,.08)}entry{font-size:17px;min-height:46px}"""


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title=brain.settings()["name"], default_width=520, default_height=720)
        self.brain, self.mouth, self.busy, self.stop = brain.Brain(), voice.Mouth(), False, threading.Event()
        view, head = Adw.ToolbarView(), Adw.HeaderBar()
        self.speak = Gtk.ToggleButton(icon_name="audio-volume-high-symbolic", active=brain.settings()["speak"], tooltip_text="Speak answers aloud")
        self.speak.connect("toggled", self.on_speak); head.pack_end(self.speak); view.add_top_bar(head)
        self.chat = Gtk.Box(orientation=1, spacing=10, margin_start=14, margin_end=14, margin_top=10, margin_bottom=10)
        self.scroll = Gtk.ScrolledWindow(vexpand=True, hscrollbar_policy=2, child=self.chat); view.set_content(self.scroll)
        foot = Gtk.Box(orientation=1, spacing=10, margin_start=14, margin_end=14, margin_top=8, margin_bottom=14)
        self.talk = Gtk.Button(label="🎤  Tap to talk"); self.talk.add_css_class("talk"); self.talk.add_css_class("suggested-action")
        self.talk.connect("clicked", self.on_talk); self.entry = Gtk.Entry(placeholder_text="Or type here", hexpand=True)
        self.entry.connect("activate", self.on_type); foot.append(self.talk); foot.append(self.entry); view.add_bottom_bar(foot)
        self.set_content(view); self.set_focus(self.talk)
        self.add("ai", f"Hi, I'm {brain.settings()['name']}. Try saying: get on the internet, open YouTube, or turn it up.")

    def add(self, who, text):
        l = Gtk.Label(label=text, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, xalign=0, selectable=True, halign=2 if who == "me" else 1)
        l.add_css_class(who); self.chat.append(l)
        GLib.timeout_add(60, lambda: self.scroll.get_vadjustment().set_value(1e9)); return l

    def on_speak(self, b):
        brain.save_settings(speak=b.get_active()); b.set_icon_name("audio-volume-high-symbolic" if b.get_active() else "audio-volume-muted-symbolic")
        if not b.get_active(): self.mouth.stop()

    def set_busy(self, on, label="🎤  Tap to talk"): self.busy = on; self.talk.set_label(label)

    def on_type(self, e):
        t = e.get_text().strip()
        if t and not self.busy: e.set_text(""); self.send(t)

    def on_talk(self, _):
        self.mouth.stop()
        if self.busy: self.stop.set(); return
        if not voice.ready(): self.add("ai", "My ears aren't set up yet. Run the setup again. You can still type to me."); return
        self.stop.clear(); self.set_busy(True, "🔴  Listening… tap to stop")
        def work():
            try:
                raw = voice.listen(self.stop); GLib.idle_add(self.talk.set_label, "Understanding…")
                text = voice.to_text(raw) if raw else ""
            except Exception as x: text = ""; GLib.idle_add(self.add, "ai", f"The microphone had a problem: {x}")
            def done():
                self.set_busy(False)
                if text: self.send(text)
                else: self.add("ai", "I didn't catch that. Tap and try again.")
            GLib.idle_add(done)
        threading.Thread(target=work, daemon=True).start()

    def send(self, text):
        self.mouth.stop(); self.add("me", text); self.set_busy(True, "Thinking…"); label = self.add("ai", "…"); parts = []
        def on_text(s): parts.append(s); GLib.idle_add(label.set_label, "".join(parts)); GLib.idle_add(lambda: self.scroll.get_vadjustment().set_value(1e9))
        def work():
            answer = self.brain.ask(text, on_text, self.confirm); GLib.idle_add(label.set_label, answer or "…"); GLib.idle_add(self.set_busy, False)
            if brain.settings()["speak"]:
                try: self.mouth.say(answer)
                except Exception: pass
        threading.Thread(target=work, daemon=True).start()

    def confirm(self, cmd):
        """Called from the worker thread. Shows the exact command and waits for a tap."""
        ev, ans = threading.Event(), [False]
        def show():
            d = Adw.MessageDialog(transient_for=self, modal=True, heading="Run this command?", body=cmd)
            d.add_response("no", "No"); d.add_response("yes", "Yes, run it"); d.set_default_response("no"); d.set_close_response("no")
            d.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)
            d.connect("response", lambda _d, r: (ans.__setitem__(0, r == "yes"), ev.set())); d.present()
        GLib.idle_add(show); ev.wait(); return ans[0]


class App(Adw.Application):
    def do_activate(self):
        p = Gtk.CssProvider(); p.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_display(Gdk.Display.get_default(), p, 600)
        (self.get_active_window() or Window(self)).present()

if __name__ == "__main__": App(application_id="cafe.brasswalnut.Buddy").run()
