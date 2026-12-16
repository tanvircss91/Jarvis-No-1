#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ═══════════════════════════════════════════════════════════════════
# JARVIS V12 — COMPLETE, RUNNABLE VERSION (fixed + new features)
# ═══════════════════════════════════════════════════════════════════
#
# চালানোর নিয়ম (Terminal / CMD / PowerShell):
#
#   1) একবার install:
#        pip install requests psutil pyperclip pywin32 pyttsx3 pillow
#      (voice command চাইলে অতিরিক্ত:  pip install SpeechRecognition pyaudio)
#
#   2) চালান:
#        python tanvir.py              → AUTO VOICE MODE (মাইক দিয়ে কথা বলুন, MALE voice)
#        python tanvir.py --text       → শুরুতেই typing mode
#        python tanvir.py --cmd "fun fact"   → একটা command চালিয়ে বন্ধ
#
#   MODE বদলানো (চলতে চলতে):
#        voice mode এ বলুন:   "Jarvis start typing mode on"  → টাইপ মোড
#        typing mode এ লিখুন: "jarvis voice mode on"          → আবার voice মোড
#
#   AI features (code/story/email/facts) এর জন্য Ollama লাগবে:
#        ollama serve      (এবং একবার:  ollama pull llama3)
#   অন্য model চাইলে:  set JARVIS_MODEL=mistral   (Windows CMD)
#
# ═══════════════════════════════════════════════════════════════════

import argparse
import ast
import colorsys
import json
import operator
import os
import queue
import random
import re
import secrets
import shutil
import socket
import string
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from xml.sax.saxutils import escape as xml_escape
from datetime import date, datetime, timedelta

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

try:
    import requests
except ImportError:
    print("requests library নেই। চালান:  pip install requests")
    sys.exit(1)

try:
    import psutil
except ImportError:
    psutil = None

# ───────────────────────── CONFIG ─────────────────────────
OLLAMA_URL = os.environ.get("JARVIS_OLLAMA_URL", "http://localhost:11434/api/generate")
OLLAMA_MODEL = os.environ.get("JARVIS_MODEL", "llama3")
DEFAULT_CITY = os.environ.get("JARVIS_CITY", "")  # খালি = IP দিয়ে auto-detect
DATA_DIR = os.environ.get("JARVIS_DATA") or os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "jarvis_data"
)
os.makedirs(DATA_DIR, exist_ok=True)

IS_WINDOWS = os.name == "nt"
HTTP_HEADERS = {"User-Agent": "JarvisV12/1.0 (personal assistant script)"}
BN_RE = re.compile(r"[\u0980-\u09FF]")


# ───────────────────────── HELPERS ─────────────────────────
def desktop_dir():
    home = os.path.expanduser("~")
    for p in (os.path.join(home, "Desktop"), os.path.join(home, "OneDrive", "Desktop")):
        if os.path.isdir(p):
            return p
    return home


def safe_name(text, limit=30):
    return re.sub(r"[^a-zA-Z0-9]", "_", text[:limit]) or "file"


def open_file(path):
    try:
        if IS_WINDOWS:
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        print(f"[OPEN ERR] {e}")


def open_in_notepad(path):
    try:
        if IS_WINDOWS:
            subprocess.Popen(["notepad.exe", path])
        else:
            open_file(path)
    except Exception as e:
        print(f"[NOTEPAD ERR] {e}")


def clip_get():
    try:
        import pyperclip
        return pyperclip.paste()
    except Exception:
        pass
    try:
        import tkinter as tk
        r = tk.Tk()
        r.withdraw()
        t = r.clipboard_get()
        r.destroy()
        return t
    except Exception:
        return None


def clip_set(text):
    try:
        import pyperclip
        pyperclip.copy(text)
        return True
    except Exception:
        pass
    try:
        import tkinter as tk
        r = tk.Tk()
        r.withdraw()
        r.clipboard_clear()
        r.clipboard_append(text)
        r.update()
        r.destroy()
        return True
    except Exception:
        return False


# ── Safe calculator (eval ছাড়া) ──
_OPS = {
    ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
    ast.Div: operator.truediv, ast.Pow: operator.pow, ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}
_UNARY = {ast.USub: operator.neg, ast.UAdd: operator.pos}


def safe_eval(expr):
    def _ev(n):
        if isinstance(n, ast.Expression):
            return _ev(n.body)
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            l, r = _ev(n.left), _ev(n.right)
            if isinstance(n.op, ast.Pow) and abs(r) > 1000:
                raise ValueError("exponent too large")
            return _OPS[type(n.op)](l, r)
        if isinstance(n, ast.UnaryOp) and type(n.op) in _UNARY:
            return _UNARY[type(n.op)](_ev(n.operand))
        raise ValueError("unsupported expression")
    return _ev(ast.parse(expr, mode="eval"))


# ───────────────────────── SPEAKER ─────────────────────────
class Speaker:
    """একটা আলাদা thread-এ speech চালায় (Windows COM thread-safe করার জন্য)।
    Default: MALE voice (David / Mark / George ...)।"""

    MALE_KEYWORDS = ["david", "mark", "george", "james", "richard", "guy", "ravi",
                     "sean", "daniel", "fred", "alex", "bashkar", "bhaskar",
                     "pradeep", "+m", "male"]
    FEMALE_KEYWORDS = ["zira", "hazel", "susan", "helen", "female", "eva", "catherine",
                       "linda", "heera", "sabina", "samantha", "karen", "victoria",
                       "moira", "tessa", "aria", "jenny", "emma", "michelle", "+f"]

    def __init__(self, enabled=True):
        self.q = queue.Queue()
        self.backend = None
        self.low_pitch = False
        self.voice_info = "Voice disabled."
        self.ready = threading.Event()
        if not enabled:
            self.ready.set()
            return
        threading.Thread(target=self._run, daemon=True).start()
        self.ready.wait(8)

    @classmethod
    def _is_female(cls, name):
        n = name.lower()
        return any(k in n for k in cls.FEMALE_KEYWORDS)

    @classmethod
    def _pick_voice(cls, names):
        """(index, is_real_male) — male না পেলে female না এমন voice, তাও না পেলে (None, False)"""
        for i, n in enumerate(names):
            if not cls._is_female(n) and any(k in n.lower() for k in cls.MALE_KEYWORDS):
                return i, True
        for i, n in enumerate(names):
            if not cls._is_female(n):
                return i, False
        return None, False

    def _init_sapi(self):
        import pythoncom
        pythoncom.CoInitialize()
        import win32com.client
        v = win32com.client.Dispatch("SAPI.SpVoice")
        voices = v.GetVoices()
        names = [voices.Item(i).GetDescription() for i in range(voices.Count)]
        idx, real_male = self._pick_voice(names)
        if idx is not None:
            v.Voice = voices.Item(idx)
        v.Rate = 3
        if real_male:
            self.voice_info = f"Male voice: {names[idx]}"
        else:
            self.low_pitch = True   # male voice নেই → pitch নিচু করে ভারী করো
            self.voice_info = ("Male voice not found, using a deeper pitch. "
                               "Windows Settings > Time & Language > Speech থেকে "
                               "'Microsoft David' / 'Mark' install করুন।")
        self.backend = "sapi"
        return v

    def _init_pyttsx3(self):
        import pyttsx3
        eng = pyttsx3.init()
        voices = eng.getProperty("voices")
        names = [f"{v.name} {v.id}" for v in voices]
        idx, real_male = self._pick_voice(names)
        if idx is not None:
            eng.setProperty("voice", voices[idx].id)
        eng.setProperty("rate", 175)
        self.voice_info = (f"Male voice: {voices[idx].name}" if real_male else
                           "Male voice not found, using default voice. Install a male TTS voice.")
        self.backend = "pyttsx3"
        return eng

    def _run(self):
        engine = None
        for init in (self._init_sapi, self._init_pyttsx3):
            try:
                engine = init()
                break
            except Exception:
                engine = None
        if engine is None:
            self.voice_info = "No speech engine found (text only). Install: pip install pywin32 pyttsx3"
        self.ready.set()
        while True:
            item = self.q.get()
            try:
                if item is None:
                    break
                if isinstance(item, tuple):          # ("pause", seconds)
                    time.sleep(item[1])
                elif engine is not None:
                    if self.backend == "sapi":
                        if self.low_pitch:
                            engine.Speak(f'<pitch absmiddle="-4">{xml_escape(item)}</pitch>', 8)
                        else:
                            engine.Speak(item)
                    else:
                        engine.say(item)
                        engine.runAndWait()
            except Exception as e:
                print(f"[VOICE ERR] {e}")
            finally:
                self.q.task_done()

    def say(self, text):
        if self.backend:
            self.q.put(text)

    def pause(self, seconds):
        if self.backend:
            self.q.put(("pause", seconds))

    def wait(self, timeout=60):
        end = time.time() + timeout
        while self.backend and self.q.unfinished_tasks and time.time() < end:
            time.sleep(0.1)


# ───────────────────────── DATA TABLES ─────────────────────────
CURRENCY_WORDS = {
    "usd": "USD", "dollar": "USD", "dollars": "USD", "ডলার": "USD",
    "bdt": "BDT", "taka": "BDT", "tk": "BDT", "টাকা": "BDT",
    "eur": "EUR", "euro": "EUR", "euros": "EUR",
    "gbp": "GBP", "pound": "GBP", "pounds": "GBP",
    "inr": "INR", "rupee": "INR", "rupees": "INR",
    "jpy": "JPY", "yen": "JPY",
}

# word -> (canonical, category, factor_to_base)   (temperature আলাদা)
UNIT_WORDS = {}
for _names, _canon, _cat, _f in [
    (("km", "kilometer", "kilometers", "kilometre", "kilometres"), "km", "len", 1000.0),
    (("mile", "miles"), "mile", "len", 1609.344),
    (("meter", "meters", "metre", "metres"), "meter", "len", 1.0),
    (("feet", "foot", "ft"), "feet", "len", 0.3048),
    (("cm", "centimeter", "centimeters"), "cm", "len", 0.01),
    (("inch", "inches"), "inch", "len", 0.0254),
    (("kg", "kilogram", "kilograms", "kilo"), "kg", "mass", 1.0),
    (("pound", "pounds", "lb", "lbs"), "pound", "mass", 0.45359237),
    (("gram", "grams"), "gram", "mass", 0.001),
    (("ounce", "ounces", "oz"), "ounce", "mass", 0.028349523),
    (("liter", "liters", "litre", "litres"), "liter", "vol", 1.0),
    (("gallon", "gallons"), "gallon", "vol", 3.785411784),
    (("ml", "milliliter", "milliliters"), "ml", "vol", 0.001),
    (("celsius", "°c"), "celsius", "temp", 0),
    (("fahrenheit", "°f"), "fahrenheit", "temp", 0),
    (("kelvin",), "kelvin", "temp", 0),
]:
    for _n in _names:
        UNIT_WORDS[_n] = (_canon, _cat, _f)

UNIT_LABEL = {
    "km": "km", "mile": "miles", "meter": "meters", "feet": "feet", "cm": "cm",
    "inch": "inches", "kg": "kg", "pound": "pounds", "gram": "grams",
    "ounce": "ounces", "liter": "liters", "gallon": "gallons", "ml": "ml",
    "celsius": "°C", "fahrenheit": "°F", "kelvin": "K",
}
UNIT_DEFAULT_TO = {
    "km": "mile", "mile": "km", "meter": "feet", "feet": "meter", "cm": "inch",
    "inch": "cm", "kg": "pound", "pound": "kg", "gram": "ounce", "ounce": "gram",
    "liter": "gallon", "gallon": "liter", "ml": "liter",
    "celsius": "fahrenheit", "fahrenheit": "celsius", "kelvin": "celsius",
}

WEBSITES = {
    "youtube": "https://www.youtube.com", "google": "https://www.google.com",
    "facebook": "https://www.facebook.com", "gmail": "https://mail.google.com",
    "github": "https://github.com", "stackoverflow": "https://stackoverflow.com",
    "wikipedia": "https://www.wikipedia.org", "whatsapp": "https://web.whatsapp.com",
    "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
    "instagram": "https://www.instagram.com", "linkedin": "https://www.linkedin.com",
    "twitter": "https://x.com", "netflix": "https://www.netflix.com",
    "spotify": "https://open.spotify.com", "telegram": "https://web.telegram.org",
    "messenger": "https://www.messenger.com", "reddit": "https://www.reddit.com",
    "amazon": "https://www.amazon.com", "tiktok": "https://www.tiktok.com",
    "maps": "https://maps.google.com", "google maps": "https://maps.google.com",
    "yt": "https://www.youtube.com", "fb": "https://www.facebook.com",
}

CRYPTO = {   # word -> (coingecko id, label, binance symbol)
    "btc": ("bitcoin", "Bitcoin", "BTC"), "bitcoin": ("bitcoin", "Bitcoin", "BTC"),
    "eth": ("ethereum", "Ethereum", "ETH"), "ethereum": ("ethereum", "Ethereum", "ETH"),
    "doge": ("dogecoin", "Dogecoin", "DOGE"), "dogecoin": ("dogecoin", "Dogecoin", "DOGE"),
    "bnb": ("binancecoin", "BNB", "BNB"), "solana": ("solana", "Solana", "SOL"),
    "xrp": ("ripple", "XRP", "XRP"), "ripple": ("ripple", "XRP", "XRP"),
    "cardano": ("cardano", "Cardano", "ADA"), "litecoin": ("litecoin", "Litecoin", "LTC"),
    "ltc": ("litecoin", "Litecoin", "LTC"),
}
WIN_APPS = {
    "notepad": "notepad.exe", "calculator": "calc.exe", "paint": "mspaint.exe",
    "cmd": "cmd.exe", "command prompt": "cmd.exe", "task manager": "taskmgr.exe",
    "explorer": "explorer.exe", "file explorer": "explorer.exe",
    "settings": "ms-settings:", "control panel": "control.exe",
    "word": "winword", "excel": "excel", "powerpoint": "powerpnt",
    "chrome": "chrome", "edge": "msedge", "vs code": "code", "vscode": "code",
    "snipping tool": "snippingtool", "google chrome": "chrome",
    "microsoft edge": "msedge", "visual studio code": "code", "ms word": "winword",
    "ms excel": "excel", "ms powerpoint": "powerpnt", "calc": "calc.exe",
}

JOKES = [
    "Why do programmers prefer dark mode? Because light attracts bugs!",
    "Why did the computer go to the doctor? Because it caught a virus!",
    "I would tell you a UDP joke, but you might not get it.",
    "There are only 10 kinds of people: those who understand binary and those who don't.",
    "Why was the math book sad? It had too many problems!",
    "A SQL query walks into a bar, walks up to two tables and asks: can I join you?",
]

COMMENT_STYLE = {
    ".py": ("# ", ""), ".sh": ("# ", ""), ".js": ("// ", ""), ".ts": ("// ", ""),
    ".jsx": ("// ", ""), ".java": ("// ", ""), ".cpp": ("// ", ""), ".cs": ("// ", ""),
    ".dart": ("// ", ""), ".css": ("/* ", " */"), ".sql": ("-- ", ""),
    ".html": ("<!-- ", " -->"), ".php": None,
}

# (regex, language, extension) — order গুরুত্বপূর্ণ
LANG_PATTERNS = [
    (r"\btypescript\b|\bts\b", "typescript", ".ts"),
    (r"\breact\b|\bjsx\b", "react javascript jsx", ".jsx"),
    (r"\bjavascript\b|\bjs\b", "javascript", ".js"),
    (r"\bhtml\b", "html", ".html"),
    (r"\bcss\b", "css", ".css"),
    (r"c\+\+|\bcpp\b", "c++", ".cpp"),
    (r"\bc#|\bc sharp\b|\bcsharp\b", "c sharp", ".cs"),
    (r"\bjava\b", "java", ".java"),
    (r"\bphp\b", "php", ".php"),
    (r"\bsql\b", "sql", ".sql"),
    (r"\bbash\b|\bshell\b", "bash shell script", ".sh"),
    (r"\bflutter\b|\bdart\b", "flutter dart", ".dart"),
    (r"\bpython\b|\bpy\b", "python", ".py"),
]


# ═══════════════════════════════════════════════════════════════════
#                          JARVIS V12
# ═══════════════════════════════════════════════════════════════════
class JarvisV12:
    def __init__(self, speak_enabled=True, lang="en-US"):
        self.lang = lang
        self.speaker = Speaker(enabled=speak_enabled)
        self.lock = threading.Lock()
        self._stop = threading.Event()
        self._threads = []
        self.reminders = self._load_json("reminders.json", [])
        self.voice_mode = False
        self._setup_voice()
        threading.Thread(target=self._reminder_loop, daemon=True).start()

    # ══════════════ CORE ══════════════
    def speak(self, text):
        text = str(text)
        print(f"[JARVIS] {text}")
        clean = re.sub(r"[*_`#]", "", text)
        self.speaker.say(clean)

    def _bg(self, fn):
        t = threading.Thread(target=fn, daemon=True)
        self._threads.append(t)
        t.start()

    def join_background(self, timeout=90):
        end = time.time() + timeout
        for t in list(self._threads):
            t.join(max(0, end - time.time()))

    def _load_json(self, name, default):
        try:
            with open(os.path.join(DATA_DIR, name), "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return default

    def _save_json(self, name, data):
        path = os.path.join(DATA_DIR, name)
        tmp = path + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            os.replace(tmp, path)
        except Exception as e:
            print(f"[SAVE ERR] {e}")

    def _open_edge(self, url):
        """Edge এ খোলো, না পেলে default browser এ।"""
        if IS_WINDOWS:
            for p in (
                r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
                r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
            ):
                if os.path.exists(p):
                    try:
                        subprocess.Popen([p, url])
                        return
                    except Exception:
                        break
        webbrowser.open(url)

    def ollama(self, prompt, temperature=0.5, num_predict=200, timeout=30):
        """Ollama কে প্রশ্ন করো। উত্তর text অথবা None।"""
        try:
            resp = requests.post(OLLAMA_URL, json={
                "model": OLLAMA_MODEL, "prompt": prompt, "stream": False,
                "options": {"temperature": temperature, "num_predict": num_predict},
            }, timeout=timeout)
            if resp.status_code == 200:
                return resp.json().get("response", "").strip() or None
            print(f"[OLLAMA] HTTP {resp.status_code}: {resp.text[:150]}")
        except Exception as e:
            print(f"[OLLAMA ERR] {e}")
        return None

    def ask_ollama(self, question):
        """যেকোনো প্রশ্নের উত্তর (নাম আগের মতোই রাখা হয়েছে)"""
        self.answer_question(question)

    # ── প্রশ্নের উত্তর: Wikipedia / Ollama / DuckDuckGo — voice এ বলে, browser খোলে না ──
    _QA_START = (r"^(who is|who was|who's|who are|what is|what's|what are|what was|"
                 r"tell me about|define|meaning of|how old is|explain|where is|when was|when is)\s+")

    def _clean_topic(self, q):
        t = re.sub(self._QA_START, "", q.strip().lower())
        t = re.sub(r"^(a|an|the)\s+", "", t)
        return t.strip(" ?!.,")

    @staticmethod
    def _speakable(text, n=2):
        text = re.sub(r"\([^)]*\)", "", text)
        text = re.sub(r"\s+", " ", text).strip()
        parts = re.split(r"(?<=[.!?।])\s+", text)
        return " ".join(parts[:n])

    def _ddg_answer(self, topic):
        try:
            r = requests.get("https://api.duckduckgo.com/", params={
                "q": topic, "format": "json", "no_html": 1, "skip_disambig": 1},
                headers=HTTP_HEADERS, timeout=8)
            if r.status_code == 200:
                d = r.json()
                for key in ("AbstractText", "Answer"):
                    val = d.get(key)
                    if isinstance(val, str) and val.strip():
                        return val.strip()
        except Exception as e:
            print(f"[DDG ERR] {e}")
        return ""

    def _lookup_answer(self, q):
        """Wikipedia → DuckDuckGo। পেলে speak-করার-মতো text, না পেলে ''"""
        topic = self._clean_topic(q)
        if not topic:
            return ""
        lang = "bn" if BN_RE.search(q) else "en"
        text = self._wiki_summary(topic, lang)
        if text and re.search(r"may (also )?refer to", text[:250]):
            text = ""
        if not text:
            text = self._ddg_answer(topic)
        return self._speakable(text) if text else ""

    def answer_question(self, question):
        q = question.strip()
        wiki_first = bool(re.match(self._QA_START, q.lower())) and len(self._clean_topic(q).split()) <= 6

        def _a():
            if wiki_first:
                t = self._lookup_answer(q)
                if t:
                    self.speak(t)
                    return
            extra = " Reply in Bangla." if BN_RE.search(q) else ""
            ans = self.ollama(
                "You are JARVIS, a friendly voice assistant. Answer briefly "
                f"(max 3 sentences).{extra}\nQuestion: {q}",
                temperature=0.5, num_predict=200, timeout=40)
            if ans:
                self.speak(ans)
                return
            if not wiki_first:
                t = self._lookup_answer(q)
                if t:
                    self.speak(t)
                    return
            self.speak("Sorry Tanvir boss, I could not find an answer for that. "
                       "Say search, and then your question, and I will search Google for you.")
        self._bg(_a)

    # ══════════════ 💰 CRYPTO PRICE ══════════════
    def crypto_price(self, cmd):
        word = next((w for w in re.findall(r"[a-z]+", cmd) if w in CRYPTO), "bitcoin")
        cid, label, sym = CRYPTO[word]
        nums = re.findall(r"\d+(?:\.\d+)?", cmd.replace(",", ""))
        amount = float(nums[0]) if nums else 1.0
        amt = f"{amount:g} {label} is" if nums else f"{label} price is"

        def _p():
            try:
                r = requests.get("https://api.coingecko.com/api/v3/simple/price", params={
                    "ids": cid, "vs_currencies": "usd,bdt", "include_24hr_change": "true"},
                    headers=HTTP_HEADERS, timeout=10)
                d = r.json()[cid]
                usd, bdt = d["usd"] * amount, d.get("bdt", 0) * amount
                chg = d.get("usd_24h_change")
                msg = f"{amt} {usd:,.2f} US dollars"
                if bdt:
                    msg += f", about {bdt:,.0f} taka"
                msg += "."
                if chg is not None:
                    msg += f" In the last 24 hours it is {'up' if chg >= 0 else 'down'} {abs(chg):.1f} percent."
                self.speak(msg)
                return
            except Exception as e:
                print(f"[CRYPTO ERR] {e}")
            try:
                r = requests.get("https://api.binance.com/api/v3/ticker/price",
                                 params={"symbol": sym + "USDT"}, headers=HTTP_HEADERS, timeout=10)
                usd = float(r.json()["price"]) * amount
                self.speak(f"{amt} {usd:,.2f} US dollars.")
            except Exception as e:
                print(f"[CRYPTO ERR2] {e}")
                self.speak("Sorry Tanvir boss, I could not get the crypto price. Please check your internet!")
        self._bg(_p)

    # ══════════════ 🔊 MALE VOICE ══════════════
    def _setup_voice(self):
        self.speaker.ready.wait(8)
        print(f"[VOICE] {self.speaker.voice_info}")

    _setup_female_voice = _setup_voice   # পুরোনো নামও কাজ করবে

    # ══════════════ 🎨 IMAGE GENERATION ══════════════
    def generate_image(self, cmd):
        prompt = re.sub(
            r"\b(generate|create|make)\b|\b(an?|the)\b(?=\s+(image|picture))|"
            r"\bhd image\b|\bimage of\b|\bpicture of\b|\bimage\b|\bpicture\b|"
            r"\bdraw\b|\bshow me\b|\brealistic\b|\banime\b|\bcartoon\b|"
            r"\bpainting\b|\b3d\b|ছবি বানাও|ছবি দেখাও|আঁকো",
            "", cmd, flags=re.IGNORECASE
        )
        prompt = re.sub(r"\s+", " ", prompt).strip(" ,.-")

        if not prompt:
            self.speak("What image should I create? Say: generate image [description]!")
            return

        styles = {
            "anime":     "anime style, vibrant colors, detailed illustration, Studio Ghibli",
            "realistic": "photorealistic, 8k ultra detailed, professional photography, DSLR",
            "cartoon":   "cartoon style, colorful, fun illustration, Disney style",
            "painting":  "oil painting, artistic masterpiece, impressionist style",
            "3d":        "3D render, Cinema 4D, Octane render, detailed, volumetric lighting",
        }
        style_key = next((s for s in styles if s in cmd.lower()), None)
        style_suffix = styles[style_key] if style_key else "high quality, detailed, beautiful"
        full_prompt = f"{prompt}, {style_suffix}"

        self.speak(f"Creating {'HD ' + style_key + ' style ' if style_key else ''}"
                   f"image of {prompt}! Give me a moment!")

        def _gen():
            # Method 1: Pollinations AI (free, no API key)
            try:
                encoded = urllib.parse.quote(full_prompt)
                seed = random.randint(1, 99999)
                size = 1024 if style_key else 768
                url = (f"https://image.pollinations.ai/prompt/{encoded}"
                       f"?width={size}&height={size}&seed={seed}&nologo=true&enhance=true")
                self.speak("Downloading your AI image! Almost ready!")
                resp = requests.get(url, timeout=60, headers=HTTP_HEADERS)
                if resp.status_code == 200 and len(resp.content) > 5000:
                    out_path = os.path.join(
                        desktop_dir(),
                        f"jarvis_img_{safe_name(prompt)}_{datetime.now():%H%M%S}.jpg")
                    with open(out_path, "wb") as f:
                        f.write(resp.content)
                    open_file(out_path)
                    self.speak("Wow! Your image is ready and opened! It looks amazing!")
                    return
                raise Exception(f"Bad response {resp.status_code}")
            except Exception as e:
                print(f"[IMG ERR] {e}")

            # Method 2: Bing Image Creator (browser fallback)
            try:
                q = urllib.parse.quote(full_prompt)
                self._open_edge(f"https://www.bing.com/images/create?q={q}")
                self.speak("Opened Bing Image Creator! Your image will be ready soon!")
            except Exception:
                self.speak("Could not generate image. Please check internet!")

        self._bg(_gen)

    # ══════════════ 📚 DETAILED INFO ══════════════
    def _wiki_summary(self, topic, lang="en"):
        base = f"https://{lang}.wikipedia.org"
        candidates = [topic.strip()]
        try:
            r = requests.get(f"{base}/w/api.php", params={
                "action": "opensearch", "search": topic, "limit": 1, "format": "json"},
                headers=HTTP_HEADERS, timeout=8)
            if r.status_code == 200:
                data = r.json()
                if len(data) > 1 and data[1]:
                    candidates.insert(0, data[1][0])
        except Exception as e:
            print(f"[WIKI SEARCH ERR] {e}")
        for t in candidates:
            try:
                r = requests.get(
                    f"{base}/api/rest_v1/page/summary/"
                    f"{urllib.parse.quote(t.replace(' ', '_'), safe='')}",
                    headers=HTTP_HEADERS, timeout=8)
                if r.status_code == 200:
                    text = r.json().get("extract", "")
                    if text:
                        return text
            except Exception as e:
                print(f"[WIKI ERR] {e}")
        return ""

    def get_detailed_info(self, topic):
        self.speak(f"Let me find everything about {topic} for you!")

        def _fetch():
            wiki_text = self._wiki_summary(topic, "en")
            if wiki_text:
                sentences = re.split(r"(?<=[.!?])\s+", wiki_text)
                self.speak(" ".join(sentences[:3]))
                print(f"\n[WIKI — {topic}]\n{wiki_text[:600]}\n")

            facts = self.ollama(
                f"Give me 5 interesting facts about '{topic}'. Be specific and "
                f"educational. Format: Fact 1: ... Fact 2: ...",
                temperature=0.5, num_predict=300, timeout=40)
            if facts:
                self.speak(f"Here are some interesting facts! {facts}")
            elif not wiki_text:
                self._open_edge("https://www.google.com/search?q=" + urllib.parse.quote(topic))
                self.speak(f"Opened Google search for {topic}!")

        self._bg(_fetch)

    def bangla_topic_info(self, topic):
        self.speak(f"{topic} সম্পর্কে তথ্য খুঁজছি!")

        def _fetch():
            text = self._wiki_summary(topic, "bn")
            if text:
                parts = text.split("।")
                self.speak("।".join(parts[:2]) + "।")
                print(f"\n[বাংলা WIKI]\n{text[:400]}\n")
                return
            ans = self.ollama(
                f"'{topic}' সম্পর্কে বাংলায় ৩টি গুরুত্বপূর্ণ তথ্য দাও। সহজ ও সংক্ষিপ্ত করো।",
                temperature=0.5, num_predict=200, timeout=30)
            if ans:
                self.speak(ans)
            else:
                self._open_edge("https://bn.wikipedia.org/wiki/" +
                                urllib.parse.quote(topic.replace(" ", "_")))
                self.speak(f"{topic} সম্পর্কে Wikipedia খুলছি!")

        self._bg(_fetch)

    # ══════════════ 💻 CODE → NOTEPAD ══════════════
    def generate_code_notepad(self, cmd):
        low = cmd.lower()
        detected_lang, detected_ext = "python", ".py"
        for pat, lang, ext in LANG_PATTERNS:
            if re.search(pat, low):
                detected_lang, detected_ext = lang, ext
                break

        task = re.sub(
            r"\b(write|generate|create|make|please)\b|\bcode\b|code লেখো|কোড লেখো|লেখো",
            " ", low)
        for pat, _, _ in LANG_PATTERNS:
            task = re.sub(pat, " ", task)
        task = re.sub(r"\s+", " ", task).strip()
        while True:  # শুরুর filler শব্দ সরাও
            new = re.sub(r"^(for|a|an|the|me|of|to)\b\s*", "", task)
            if new == task:
                break
            task = new
        task = task.strip(" ,.-")

        if not task:
            self.speak("What code should I write? Say: write python code for [description]!")
            return

        self.speak(f"Writing {detected_lang} code for {task}! Opening it automatically!")

        def header(code):
            style = COMMENT_STYLE.get(detected_ext)
            if not style:
                return code
            pre, post = style
            lines = [f"Generated by JARVIS V12", f"Task: {task}",
                     f"Language: {detected_lang}", f"Date: {datetime.now():%d/%m/%Y %H:%M}"]
            head = "\n".join(f"{pre}{l}{post}" for l in lines) + "\n\n"
            if code.startswith("#!"):
                first, _, rest = code.partition("\n")
                return first + "\n" + head + rest
            return head + code

        def open_result(path, ok_msg):
            opened_vscode = False
            code_cmd = shutil.which("code")
            candidates = [
                os.path.expandvars(r"%LOCALAPPDATA%\Programs\Microsoft VS Code\Code.exe"),
                r"C:\Program Files\Microsoft VS Code\Code.exe",
            ]
            if code_cmd:
                candidates.insert(0, code_cmd)
            for vs in candidates:
                if os.path.exists(vs):
                    try:
                        subprocess.Popen([vs, path], shell=False)
                        opened_vscode = True
                        break
                    except Exception:
                        pass
            if IS_WINDOWS:
                subprocess.Popen(["notepad.exe", path])
            elif not opened_vscode:
                open_file(path)
            where = "VS Code and Notepad" if opened_vscode else "Notepad"
            self.speak(f"{ok_msg} Opened in {where}! File saved on your Desktop!")

        def _gen():
            prompt = (
                f"Write complete, working {detected_lang} code for: {task}\n\n"
                f"Rules:\n- Write ONLY the code\n- Add helpful comments\n"
                f"- Make it complete and runnable\n- Use best practices\n\nCode:"
            )
            code = self.ollama(prompt, temperature=0.2, num_predict=900, timeout=90)
            if code:
                m = re.search(r"```[A-Za-z0-9+#_-]*\n(.*?)```", code, re.S)
                code = m.group(1) if m else code.replace("```", "")
                code = code.strip()
                out_path = os.path.join(
                    desktop_dir(),
                    f"jarvis_{safe_name(task)}_{datetime.now():%H%M%S}{detected_ext}")
                with open(out_path, "w", encoding="utf-8") as f:
                    f.write(header(code))
                open_result(out_path, f"Done Boss! {detected_lang} code written!")
                return

            # ── Ollama offline: template ──
            if detected_lang == "python":
                template = (
                    f"# JARVIS V12 — Python Template\n# Task: {task}\n\n"
                    f"def main():\n    # TODO: implement {task}\n"
                    f"    print('Hello from JARVIS!')\n\n"
                    f"if __name__ == '__main__':\n    main()\n")
            elif detected_lang == "html":
                template = (
                    f"<!DOCTYPE html>\n<html lang='en'>\n<head>\n"
                    f"    <meta charset='UTF-8'>\n"
                    f"    <meta name='viewport' content='width=device-width'>\n"
                    f"    <title>{task}</title>\n    <style>\n"
                    f"        body {{ font-family: Arial; padding: 20px; }}\n"
                    f"    </style>\n</head>\n<body>\n    <h1>{task}</h1>\n"
                    f"    <!-- TODO: implement -->\n</body>\n</html>\n")
            else:
                style = COMMENT_STYLE.get(detected_ext) or ("// ", "")
                pre, post = style
                body = "\n".join(f"{pre}{l}{post}" for l in
                                 ["JARVIS V12", f"Task: {task}", "TODO: implement"])
                template = ("<?php\n" + body + "\n" if detected_ext == ".php" else body + "\n")
            out_path = os.path.join(desktop_dir(), f"jarvis_{safe_name(task)}{detected_ext}")
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(template)
            open_in_notepad(out_path)
            self.speak("Ollama is offline! Opened a template in Notepad. "
                       "Start Ollama for full AI code generation!")

        self._bg(_gen)

    # ══════════════ 🌐 LIVE INFO ══════════════
    def _find_currencies(self, cmd):
        found = []
        for m in re.finditer(r"[a-z\u0980-\u09FF]+", cmd):
            w = m.group(0)
            if w in CURRENCY_WORDS:
                cur = CURRENCY_WORDS[w]
                if not found or found[-1][1] != cur:
                    found.append((w, cur))
        # "pound" একা থাকলে ওটা ওজন (lb), GBP না
        if len(found) == 1 and found[0][0] in ("pound", "pounds"):
            return []
        return found

    def is_currency_query(self, cmd):
        found = self._find_currencies(cmd)
        if len(found) >= 2:
            return True
        return len(found) == 1 and bool(re.search(r"exchange rate|convert|\brate\b", cmd))

    def _country_lookup(self, name):
        name = name.strip(" ?!.,").strip()
        if not name:
            return None
        url = f"https://restcountries.com/v3.1/name/{urllib.parse.quote(name)}"
        for full in ("true", "false"):
            try:
                r = requests.get(url, params={"fullText": full}, timeout=8, headers=HTTP_HEADERS)
                if r.status_code == 200 and r.json():
                    return r.json()[0]
            except Exception as e:
                print(f"[COUNTRY ERR] {e}")
        return None

    def get_live_info(self, cmd):
        cmd = cmd.lower()

        if "population" in cmd:
            country = re.sub(r"population of|population|what is the|what is|\bthe\b|\?", "", cmd).strip()
            data = self._country_lookup(country)
            if data:
                self.speak(f"Population of {data['name']['common']} is "
                           f"{data.get('population', 0):,} people!")
                return
            self.ask_ollama(f"Population of {country}?")
            return

        if any(w in cmd for w in ["capital", "currency of", "country info"]):
            country = re.sub(
                r"capital of|capital|currency of|country info|what is the|what is|\bthe\b|\?",
                "", cmd).strip()
            data = self._country_lookup(country)
            if data:
                cur_data = data.get("currencies", {})
                currency = list(cur_data.values())[0]["name"] if cur_data else "Unknown"
                capital = (data.get("capital") or ["Unknown"])[0]
                self.speak(f"{data['name']['common']}: Capital is {capital}. "
                           f"Currency is {currency}. Region: {data.get('region', 'Unknown')}.")
                return
            self.ask_ollama(cmd)
            return

        if self.is_currency_query(cmd) or "exchange rate" in cmd:
            self._currency_convert(cmd)
            return

        self.ask_ollama(cmd)

    def _currency_convert(self, cmd):
        try:
            cmd = cmd.lower()
            nums = re.findall(r"\d+(?:,\d{3})*(?:\.\d+)?", cmd)
            amount = float(nums[0].replace(",", "")) if nums else 1.0

            found = self._find_currencies(cmd)
            if len(found) >= 2:
                from_cur, to_cur = found[0][1], found[1][1]
            elif len(found) == 1:
                from_cur = found[0][1]
                to_cur = "USD" if from_cur == "BDT" else "BDT"
            else:
                from_cur, to_cur = "USD", "BDT"

            resp = requests.get("https://api.exchangerate-api.com/v4/latest/USD", timeout=8)
            if resp.status_code == 200:
                rates = resp.json()["rates"]
                if from_cur not in rates or to_cur not in rates:
                    raise ValueError("currency not supported")
                result = amount / rates[from_cur] * rates[to_cur]
                self.speak(f"{amount:,.2f} {from_cur} equals {result:,.2f} {to_cur}!")
            else:
                self.ask_ollama(cmd)
        except Exception as e:
            print(f"[CURRENCY ERR] {e}")
            self.ask_ollama(cmd)

    # ══════════════ ✍️ EMAIL / 📖 STORY ══════════════
    def ai_email_writer(self, cmd):
        topic = re.sub(r"\b(write|create|draft)\b|\ban?\b\s+email|\bemail\b|\babout\b",
                       " ", cmd, flags=re.IGNORECASE)
        topic = re.sub(r"\s+", " ", topic).strip()
        if not topic:
            self.speak("What email should I write? Say: write email about [topic]!")
            return
        self.speak(f"Writing a professional email about {topic}!")

        def _email():
            text = self.ollama(
                f"Write a professional email about: {topic}\n"
                f"Include Subject, Greeting, Body, and Closing.\nKeep it concise and professional.",
                temperature=0.5, num_predict=400, timeout=60)
            if text:
                out_path = os.path.join(desktop_dir(), f"email_{datetime.now():%H%M%S}.txt")
                with open(out_path, "w", encoding="utf-8") as f:
                    f.write(f"Email: {topic}\n{'=' * 40}\n\n{text}")
                open_in_notepad(out_path)
                self.speak("Email written and opened in Notepad! Check Desktop!")
            else:
                self.speak("Could not write email. Please start Ollama!")

        self._bg(_email)

    def ai_story_generator(self, cmd):
        topic = re.sub(
            r"\b(write|create|tell)\b\s*(me\s+)?(a\s+)?story|\bstory\b|গল্প লেখো|গল্প বলো|গল্প|\babout\b",
            " ", cmd, flags=re.IGNORECASE)
        topic = re.sub(r"\s+", " ", topic).strip()
        if not topic:
            self.speak("What story should I write? Say: write story about [topic]!")
            return
        self.speak(f"Writing a story about {topic}! This will be exciting!")

        def _story():
            story = self.ollama(
                f"Write a short engaging story about '{topic}'. Make it interesting "
                f"with beginning, middle, end. Max 200 words. Be creative and fun!",
                temperature=0.8, num_predict=350, timeout=60)
            if story:
                out_path = os.path.join(desktop_dir(), f"story_{datetime.now():%H%M%S}.txt")
                with open(out_path, "w", encoding="utf-8") as f:
                    f.write(f"Story: {topic}\n{'=' * 40}\n\n{story}")
                open_in_notepad(out_path)
                self.speak(f"Story written and opened in Notepad! Here's the beginning: {story[:100]}")
            else:
                self.speak("Could not write story. Please start Ollama!")

        self._bg(_story)

    # ══════════════ 🎮 TRIVIA ══════════════
    def trivia_quiz(self, cmd):
        category = re.sub(r"\b(trivia|quiz me|quiz|question about|ask me about|ask me a question|ask me)\b",
                          "", cmd, flags=re.IGNORECASE).strip() or "general knowledge"
        self.speak(f"Here is your {category} trivia question! Think carefully!")

        def _quiz():
            result = self.ollama(
                f"Give ONE interesting trivia question about {category}.\n"
                f"Format exactly:\nQuestion: [question]\nAnswer: [answer]\n"
                f"Fun fact: [one cool related fact]",
                temperature=0.7, num_predict=150, timeout=40)
            if not result:
                self.speak("Could not get trivia. Start Ollama for AI quiz!")
                return

            def grab(prefix):
                for line in result.split("\n"):
                    l = line.replace("*", "").strip()
                    if l.lower().startswith(prefix):
                        return l.split(":", 1)[1].strip() if ":" in l else ""
                return ""

            question = grab("question") or result[:150]
            answer = grab("answer")
            fun = grab("fun fact")
            self.speak(f"Question: {question}")
            self.speaker.pause(5)
            self.speak(f"The answer is: {answer}!")
            if fun:
                self.speaker.pause(1)
                self.speak(f"Fun fact: {fun}")

        self._bg(_quiz)

    # ══════════════ 📅 BIRTHDAY ══════════════
    @staticmethod
    def _next_occurrence(day, month, today):
        for year in (today.year, today.year + 1):
            try:
                d = date(year, month, day)
            except ValueError:          # 29 Feb non-leap year
                d = date(year, 3, 1)
            if d >= today:
                return d
        return date(today.year + 1, month, min(day, 28))

    def birthday_reminder(self, cmd):
        cmd = cmd.lower()
        if re.search(r"\b(delete|remove)\b", cmd):
            name = re.sub(r"\b(delete|remove|birthday|birthdays|'s)\b", "", cmd).strip()
            bdays = self._load_json("birthdays.json", [])
            keep = [b for b in bdays if b["name"].lower() != name]
            if len(keep) == len(bdays):
                self.speak(f"I could not find {name or 'that person'} in birthdays!")
            else:
                self._save_json("birthdays.json", keep)
                self.speak(f"Removed {name.title()}'s birthday!")
            return

        if any(w in cmd for w in ["add", "set", "save"]):
            name_m = re.search(r"(?:add|set|save)\s+(.+?)(?:'s)?\s+birthday", cmd)
            date_m = re.search(r"(\d{1,2})[/\-](\d{1,2})", cmd)
            pname = name_m.group(1).strip().title() if name_m else "Friend"
            if date_m:
                d, m = int(date_m.group(1)), int(date_m.group(2))
                try:
                    date(2000, m, d)    # validate (2000 = leap year)
                except ValueError:
                    self.speak("That date is not valid! Say: add [name] birthday 15/6")
                    return
                bdays = self._load_json("birthdays.json", [])
                bdays.append({"name": pname, "day": d, "month": m})
                self._save_json("birthdays.json", bdays)
                self.speak(f"Birthday saved for {pname} on {d}/{m}! I will remind you on that day!")
            else:
                self.speak("Please include date! Say: add [name] birthday 15/6")

        elif any(w in cmd for w in ["show", "list", "upcoming", "check"]):
            bdays = self._load_json("birthdays.json", [])
            if not bdays:
                self.speak("No birthdays saved! Say: add [name] birthday [date]")
                return
            today = date.today()
            upcoming = []
            for b in bdays:
                try:
                    nxt = self._next_occurrence(b["day"], b["month"], today)
                    upcoming.append(((nxt - today).days, b["name"], b["day"], b["month"]))
                except Exception:
                    pass
            upcoming.sort()
            self.speak(f"You have {len(upcoming)} birthdays saved!")
            for days, name, d, m in upcoming[:5]:
                if days == 0:
                    self.speak(f"TODAY is {name}'s birthday! Happy Birthday {name}!")
                elif days == 1:
                    self.speak(f"TOMORROW is {name}'s birthday on {d}/{m}!")
                else:
                    self.speak(f"{name}'s birthday is on {d}/{m} — {days} days left!")
        else:
            self.speak("Say: add [name] birthday 15/6, show birthdays, or delete [name] birthday")

    def _check_birthdays_today(self):
        """startup এ আজকের birthday check করো"""
        try:
            today = date.today()
            for b in self._load_json("birthdays.json", []):
                if b["day"] == today.day and b["month"] == today.month:
                    self.speak(f"Don't forget Boss! Today is {b['name']}'s birthday!")
        except Exception:
            pass

    # ══════════════ 💊 MEDICINE / ⏰ REMINDERS ══════════════
    def _save_reminders(self):
        self._save_json("reminders.json", self.reminders)

    def _reminder_loop(self):
        # শুরুতে অনেক আগের one-shot reminder বাদ দাও
        with self.lock:
            now = datetime.now()
            self.reminders = [
                r for r in self.reminders
                if "at" not in r or datetime.fromisoformat(r["at"]) > now - timedelta(hours=1)
            ]
            self._save_reminders()
        while not self._stop.is_set():
            to_fire = []
            now = datetime.now()
            with self.lock:
                changed = False
                for r in list(self.reminders):
                    try:
                        if "at" in r:
                            if now >= datetime.fromisoformat(r["at"]):
                                to_fire.append(r["message"])
                                self.reminders.remove(r)
                                changed = True
                        else:
                            t = r["time"]
                            today = now.strftime("%Y-%m-%d")
                            if now.hour == t["h"] and now.minute == t["m"] and r.get("last") != today:
                                to_fire.append(r["message"])
                                r["last"] = today
                                changed = True
                                if not r.get("repeat"):
                                    self.reminders.remove(r)
                    except Exception as e:
                        print(f"[REMINDER ERR] {e}")
                if changed:
                    self._save_reminders()
            for msg in to_fire:
                self.speak(f"Reminder! {msg}")
            self._stop.wait(10)

    @staticmethod
    def _parse_clock(text):
        """'at 8 am', '8:30 pm', '20:15' → (h, m) অথবা None"""
        m = re.search(r"\bat\s+(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?", text)
        if not m:
            m = re.search(r"\b(\d{1,2}):(\d{2})\s*(a\.?m\.?|p\.?m\.?)?", text)
        if not m:
            m = re.search(r"\b(\d{1,2})()\s*(a\.?m\.?|p\.?m\.?)", text)
        if not m:
            return None
        h = int(m.group(1))
        mi = int(m.group(2) or 0)
        p = (m.group(3) or "").replace(".", "").lower()
        if p == "pm" and h != 12:
            h += 12
        if p == "am" and h == 12:
            h = 0
        if not (0 <= h <= 23 and 0 <= mi <= 59):
            return None
        return h, mi, m.span()

    def medicine_reminder(self, cmd):
        cmd = cmd.lower()
        meds = [r for r in self.reminders if r.get("kind") == "medicine"]

        if re.search(r"\b(show|list|my)\b.*medicine|medicines", cmd) and not re.search(r"\b(add|set)\b", cmd):
            if not meds:
                self.speak("No medicine reminders set!")
                return
            self.speak(f"You have {len(meds)} medicine reminders!")
            for r in meds:
                self.speak(f"{r['name']} at {r['time']['h']}:{r['time']['m']:02d} every day")
            return

        if re.search(r"\b(delete|remove|clear|cancel)\b", cmd):
            name = re.sub(r"\b(delete|remove|clear|cancel|medicine|medicines|reminder|reminders|all)\b",
                          "", cmd).strip()
            with self.lock:
                before = len(self.reminders)
                self.reminders = [
                    r for r in self.reminders
                    if not (r.get("kind") == "medicine" and (not name or name in r["name"].lower()))
                ]
                removed = before - len(self.reminders)
                self._save_reminders()
            self.speak(f"Removed {removed} medicine reminder{'s' if removed != 1 else ''}!")
            return

        if any(w in cmd for w in ["add", "set", "remind"]):
            clock = self._parse_clock(cmd)
            if clock:
                h, mi, span = clock
                rest = cmd[:span[0]] + " " + cmd[span[1]:]
            else:
                rest = cmd
            med = re.sub(
                r"medicine reminder|add medicine|set medicine|remind me to take|"
                r"\bmedicine\b|\bevery day\b|\bdaily\b|\badd\b|\bset\b|\bremind\b",
                "", rest)
            med = re.sub(r"\s+", " ", med).strip(" ,.-")
            if clock and med:
                msg = f"Time to take your medicine: {med}!"
                with self.lock:
                    self.reminders.append({
                        "time": {"h": h, "m": mi}, "message": msg, "repeat": True,
                        "kind": "medicine", "name": med,
                    })
                    self._save_reminders()
                self.speak(f"Medicine reminder set! I will remind you to take {med} "
                           f"at {h}:{mi:02d} every day!")
                return
        self.speak("Say: add medicine [name] at [time]. Example: add medicine vitamin at 8 am")

    def set_reminder(self, cmd):
        """remind me in 10 minutes to call mom / set timer for 5 minutes / remind me at 5 pm to ..."""
        cmd = cmd.lower()
        now = datetime.now()

        if re.search(r"\b(show|list)\b.*(reminder|timer)s?", cmd) or re.search(r"\b(clear|cancel)\b", cmd):
            if re.search(r"\b(clear|cancel)\b", cmd):
                with self.lock:
                    self.reminders = [r for r in self.reminders if r.get("kind") == "medicine"]
                    self._save_reminders()
                self.speak("All timers and reminders cleared! (Medicine reminders kept.)")
                return
            with self.lock:
                items = list(self.reminders)
            if not items:
                self.speak("No reminders set!")
                return
            self.speak(f"You have {len(items)} reminders!")
            for r in items:
                if "at" in r:
                    self.speak(f"{r['message']} at {datetime.fromisoformat(r['at']):%I:%M %p}")
                else:
                    self.speak(f"{r['message']} daily at {r['time']['h']}:{r['time']['m']:02d}")
            return

        tm = re.search(r"(\d+(?:\.\d+)?)\s*(seconds?|secs?|minutes?|mins?|hours?|hrs?)\b", cmd)
        when = None
        rest = cmd
        if tm:
            n = float(tm.group(1))
            unit = tm.group(2)
            if unit.startswith("s"):
                delta = timedelta(seconds=n)
            elif unit.startswith("m"):
                delta = timedelta(minutes=n)
            else:
                delta = timedelta(hours=n)
            when = now + delta
            rest = cmd[:tm.start()] + " " + cmd[tm.end():]
        else:
            clock = self._parse_clock(cmd)
            if clock:
                h, mi, span = clock
                when = now.replace(hour=h, minute=mi, second=0, microsecond=0)
                if when <= now:
                    when += timedelta(days=1)
                rest = cmd[:span[0]] + " " + cmd[span[1]:]

        if when is None:
            self.speak("Say: remind me in 10 minutes to call mom, or set timer for 5 minutes!")
            return

        m = re.search(r"\bto\s+(.+)$", rest.strip())
        what = m.group(1).strip(" ,.-") if m else ""
        what = re.sub(r"\b(in|after|at|for)\s*$", "", what).strip()
        message = what if what else "Your timer is finished"
        with self.lock:
            self.reminders.append({"at": when.isoformat(timespec="seconds"),
                                   "message": message, "kind": "timer"})
            self._save_reminders()
        self.speak(f"Okay! I will remind you at {when:%I:%M:%S %p}!" if tm else
                   f"Okay! I will remind you at {when:%I:%M %p}!")

    # ══════════════ 📐 UNIT CONVERTER ══════════════
    @staticmethod
    def _to_celsius(v, unit):
        return v if unit == "celsius" else (v - 32) * 5 / 9 if unit == "fahrenheit" else v - 273.15

    @staticmethod
    def _from_celsius(v, unit):
        return v if unit == "celsius" else v * 9 / 5 + 32 if unit == "fahrenheit" else v + 273.15

    def unit_converter(self, cmd):
        cmd = cmd.lower()
        nums = re.findall(r"-?\d+(?:\.\d+)?", cmd)
        if not nums:
            self.speak("Say a number! Example: convert 100 km to miles!")
            return
        val = float(nums[0])

        cmd2 = re.sub(r"\bc to f\b", "celsius to fahrenheit", cmd)
        cmd2 = re.sub(r"\bf to c\b", "fahrenheit to celsius", cmd2)

        units = []
        for m in re.finditer(r"°?[a-z]+", cmd2):
            w = m.group(0)
            if w in UNIT_WORDS:
                canon = UNIT_WORDS[w][0]
                if not units or units[-1] != canon:
                    units.append(canon)
        if not units:
            self.speak("I can convert: km/miles, kg/pounds, celsius/fahrenheit, "
                       "meters/feet, liters/gallons!")
            return

        src = units[0]
        dst = units[1] if len(units) > 1 else UNIT_DEFAULT_TO[src]
        cat_s, cat_d = next(v[1] for k, v in UNIT_WORDS.items() if v[0] == src), \
                       next(v[1] for k, v in UNIT_WORDS.items() if v[0] == dst)
        if cat_s != cat_d:
            self.speak("Those units cannot be converted into each other!")
            return

        if cat_s == "temp":
            res = self._from_celsius(self._to_celsius(val, src), dst)
            self.speak(f"{val:g}{UNIT_LABEL[src]} equals {res:.1f}{UNIT_LABEL[dst]}!")
        else:
            f_src = next(v[2] for v in UNIT_WORDS.values() if v[0] == src)
            f_dst = next(v[2] for v in UNIT_WORDS.values() if v[0] == dst)
            res = val * f_src / f_dst
            self.speak(f"{val:g} {UNIT_LABEL[src]} equals {res:.2f} {UNIT_LABEL[dst]}!")

    # ══════════════ 🎂 AGE ══════════════
    def age_calculator(self, cmd):
        date_m = re.search(r"(\d{1,2})[/\-](\d{1,2})[/\-](\d{2,4})", cmd)
        year_m = re.search(r"\b(\d{4})\b", cmd)

        if date_m:
            d, m, y = (int(date_m.group(1)), int(date_m.group(2)), int(date_m.group(3)))
            if y < 100:
                y += 2000 if y <= date.today().year % 100 else 1900
            try:
                birth = date(y, m, d)
                today = date.today()
                if birth > today:
                    self.speak("That birth date is in the future!")
                    return
                age = today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))
                days_lived = (today - birth).days
                nxt = self._next_occurrence(birth.day, birth.month, today)
                self.speak(f"You are {age} years old! You have lived {days_lived:,} days! "
                           f"Next birthday in {(nxt - today).days} days!")
            except ValueError:
                self.speak("Invalid date! Say: calculate age 15/03/1999")
        elif year_m:
            y = int(year_m.group(1))
            self.speak(f"Someone born in {y} is about {date.today().year - y} years old!")
        else:
            self.speak("Say: calculate age [day/month/year]. Example: calculate age 15/3/2000")

    # ══════════════ 🌟 FUN FACT / 🎭 RIDDLE ══════════════
    def fun_fact(self):
        facts = [
            "Honey never expires! 3000 year old honey was found in Egyptian tombs!",
            "A day on Venus is longer than a year on Venus!",
            "Octopuses have 3 hearts and blue blood!",
            "Your smartphone has more power than NASA computers in 1969!",
            "Bananas are technically berries, but strawberries are not!",
            "A group of flamingos is called a flamboyance!",
            "The shortest war in history lasted only 38 minutes!",
            "A cloud can weigh more than a million pounds!",
            "Cleopatra lived closer to the Moon landing than to the pyramids!",
            "The human body has enough iron to make a 3 inch nail!",
            "A snail can sleep for 3 years!",
            "Sharks are older than trees — they have existed for 400 million years!",
        ]
        self.speak(f"Did you know! {random.choice(facts)}")

    def riddle_game(self):
        riddles = [
            ("I speak without a mouth and hear without ears. I come alive with wind. What am I?", "An echo!"),
            ("The more you take, the more you leave behind. What am I?", "Footsteps!"),
            ("I have cities but no houses. Mountains but no trees. Water but no fish. What am I?", "A map!"),
            ("What has hands but cannot clap?", "A clock!"),
            ("What gets wetter as it dries?", "A towel!"),
            ("I am always in front of you but cannot be seen. What am I?", "The future!"),
            ("What has keys but no locks, space but no room?", "A keyboard!"),
        ]
        q, a = random.choice(riddles)
        self.speak(f"Riddle time! {q}")
        self.speaker.pause(6)
        self.speak(f"The answer is... {a} Did you get it right?")

    # ══════════════ 📋 CLIPBOARD ══════════════
    def clipboard_tools(self, cmd):
        text = clip_get()
        if text is None:
            self.speak("Could not read clipboard! Try: pip install pyperclip")
            return
        if not text.strip():
            self.speak("Clipboard is empty!")
            return

        if any(w in cmd for w in ["word count", "count words", "count"]):
            self.speak(f"Clipboard has {len(text.split())} words, {len(text)} characters, "
                       f"and {len(text.splitlines())} lines!")
        elif "summarize" in cmd:
            self.speak("Summarizing clipboard content!")

            def _sum():
                ans = self.ollama(f"Summarize in 2 sentences: {text[:1000]}",
                                  temperature=0.3, num_predict=100, timeout=40)
                self.speak(ans if ans else "Could not summarize. Start Ollama!")

            self._bg(_sum)
        elif "uppercase" in cmd:
            ok = clip_set(text.upper())
            self.speak("Text converted to UPPERCASE and copied!" if ok else "Could not write clipboard!")
        elif "lowercase" in cmd:
            ok = clip_set(text.lower())
            self.speak("Text converted to lowercase and copied!" if ok else "Could not write clipboard!")
        else:
            self.speak("Say: word count, summarize clipboard, clipboard uppercase, or clipboard lowercase!")

    # ══════════════ 🌐 SPEED TEST ══════════════
    def internet_speed_test(self):
        self.speak("Testing your internet speed! Please wait!")

        def _test():
            try:
                start = time.time()
                resp = requests.get("https://speed.cloudflare.com/__down?bytes=10000000",
                                    timeout=30, stream=True)
                total = 0
                for chunk in resp.iter_content(1024 * 64):
                    total += len(chunk)
                resp.close()
                elapsed = max(time.time() - start, 0.001)
                speed_mbps = (total * 8) / (elapsed * 1_000_000)

                ping_start = time.time()
                requests.get("https://www.google.com", timeout=5)
                ping = (time.time() - ping_start) * 1000

                rating = ("Excellent! Lightning fast!" if speed_mbps > 100 else
                          "Great speed!" if speed_mbps > 50 else
                          "Good speed!" if speed_mbps > 20 else
                          "Decent speed!" if speed_mbps > 5 else
                          "Slow connection!")
                self.speak(f"Download speed: {speed_mbps:.1f} Mbps! Ping: {ping:.0f} ms! {rating}")
            except Exception as e:
                print(f"[SPEED ERR] {e}")
                self.speak("Could not test speed. Opening Speedtest website!")
                self._open_edge("https://www.speedtest.net")

        self._bg(_test)

    # ══════════════ 🎨 COLOR PICKER ══════════════
    def color_picker(self):
        r, g, b = (random.randint(0, 255) for _ in range(3))
        hex_c = f"#{r:02X}{g:02X}{b:02X}"
        h, s, v = colorsys.rgb_to_hsv(r / 255, g / 255, b / 255)
        deg = h * 360
        if v < 0.2:
            name = "Midnight Black"
        elif s < 0.15:
            name = "Snow White" if v > 0.85 else "Silver Gray"
        elif deg < 15 or deg >= 345:
            name = "Ruby Red"
        elif deg < 45:
            name = "Sunset Orange"
        elif deg < 70:
            name = "Golden Yellow"
        elif deg < 160:
            name = "Forest Green"
        elif deg < 185:
            name = "Midnight Teal"
        elif deg < 200:
            name = "Electric Cyan"
        elif deg < 260:
            name = "Ocean Blue"
        elif deg < 290:
            name = "Royal Purple"
        else:
            name = "Rose Pink"
        self.speak(f"Random color: {name}! HEX: {hex_c} | RGB: {r}, {g}, {b}")
        if clip_set(hex_c):
            self.speak("HEX code copied to clipboard!")

    # ══════════════ 📊 SYSTEM REPORT ══════════════
    def system_cleanup_report(self):
        if psutil is None:
            self.speak("psutil is not installed. Run: pip install psutil")
            return
        cpu = psutil.cpu_percent(interval=1)
        ram = psutil.virtual_memory()
        disk = psutil.disk_usage(os.path.abspath(os.sep))
        try:
            bat = psutil.sensors_battery()
        except Exception:
            bat = None
        net = psutil.net_io_counters()
        procs = len(psutil.pids())
        uptime = datetime.now() - datetime.fromtimestamp(psutil.boot_time())
        hours = int(uptime.total_seconds() // 3600)
        mins = int((uptime.total_seconds() % 3600) // 60)
        bat_str = (f"Battery {bat.percent:.0f}% "
                   f"{'charging' if bat.power_plugged else 'on battery'}. " if bat else "")
        status = ("Everything looks great!" if cpu < 50 and ram.percent < 70 else
                  "System is under some load." if cpu < 80 else
                  "System is heavily loaded! Consider closing some apps.")
        self.speak(
            f"Full system report! CPU: {cpu:.0f}%. RAM: {ram.percent:.0f}% used. "
            f"Disk: {disk.percent:.0f}% used. {bat_str}"
            f"PC running for {hours} hours {mins} minutes. {procs} processes running. "
            f"Data sent: {net.bytes_sent // 1024 // 1024} MB, "
            f"received: {net.bytes_recv // 1024 // 1024} MB. {status}")

    # ══════════════ 📝 WORD OF THE DAY ══════════════
    def word_of_the_day(self):
        def _word():
            ans = self.ollama(
                "Give me one interesting English word of the day. "
                "Format exactly: Word: [word] | Meaning: [short meaning] | Example: [example sentence]",
                temperature=0.6, num_predict=80, timeout=25)
            if ans:
                self.speak("Word of the day! " + ans)
                return
            words = [
                ("Ephemeral", "lasting for a very short time"),
                ("Serendipity", "finding good things without looking"),
                ("Resilience", "ability to recover quickly from difficulties"),
                ("Eloquent", "fluent and persuasive in speaking"),
                ("Perseverance", "continued effort despite difficulty"),
                ("Wanderlust", "strong desire to travel and explore"),
                ("Sonder", "realization that each passerby has a complex life"),
            ]
            w, m = random.choice(words)
            self.speak(f"Word of the day: {w}! Meaning: {m}!")

        self._bg(_word)

    # ═══════════════════════════════════════════════════════════
    #                      ✨ NEW FEATURES
    # ═══════════════════════════════════════════════════════════
    def tell_time(self, cmd):
        now = datetime.now()
        if re.search(r"\b(date|day)\b|তারিখ", cmd):
            self.speak(f"Today is {now:%A, %d %B %Y}!")
        else:
            self.speak(f"The time is {now:%I:%M %p}!")

    def weather(self, cmd):
        m = re.search(r"(?:weather|temperature)\s+(?:in|of|for|at)\s+([a-z\s]+)", cmd) or \
            re.search(r"(?:in|of|for)\s+([a-z\s]+?)\s+weather", cmd)
        city = m.group(1).strip() if m else DEFAULT_CITY
        label = city or "your location"
        self.speak(f"Checking weather for {label}!")

        def _w():
            try:
                r = requests.get(f"https://wttr.in/{urllib.parse.quote(city)}?format=j1",
                                 timeout=12, headers=HTTP_HEADERS)
                cur = r.json()["current_condition"][0]
                self.speak(f"Weather in {label}: {cur['weatherDesc'][0]['value']}, "
                           f"{cur['temp_C']} degrees Celsius, feels like {cur['FeelsLikeC']}. "
                           f"Humidity {cur['humidity']}%, wind {cur['windspeedKmph']} km/h.")
            except Exception as e:
                print(f"[WEATHER ERR] {e}")
                self._open_edge("https://www.google.com/search?q=" +
                                urllib.parse.quote(f"weather {city}"))
                self.speak("Could not fetch weather, opened Google instead!")

        self._bg(_w)

    def tell_joke(self):
        def _j():
            try:
                r = requests.get("https://official-joke-api.appspot.com/random_joke", timeout=6)
                d = r.json()
                self.speak(d["setup"])
                self.speaker.pause(2)
                self.speak(d["punchline"])
            except Exception:
                self.speak(random.choice(JOKES))
        self._bg(_j)

    def calculator(self, expr):
        e = expr.lower().replace(",", "")
        pm = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent)\s*of\s*(\d+(?:\.\d+)?)", e)
        try:
            if pm:
                res = float(pm.group(1)) / 100 * float(pm.group(2))
            else:
                e = re.sub(r"multiplied by|times|into", "*", e)
                e = re.sub(r"divided by|over", "/", e)
                e = re.sub(r"to the power of|power of|\^", "**", e)
                e = re.sub(r"\bplus\b", "+", e)
                e = re.sub(r"\bminus\b", "-", e)
                e = e.replace("×", "*").replace("÷", "/")
                e = re.sub(r"(?<=\d)\s*x\s*(?=\d)", "*", e)
                e = re.sub(r"[^0-9+\-*/().%\s]", "", e).strip()
                if not e or not re.search(r"\d", e):
                    raise ValueError("empty")
                res = safe_eval(e)
            res = int(res) if float(res).is_integer() else round(res, 6)
            self.speak(f"The answer is {res:,}!" if isinstance(res, int) else f"The answer is {res}!")
        except ZeroDivisionError:
            self.speak("You cannot divide by zero!")
        except Exception:
            self.speak("Sorry, I could not calculate that. Try: calculate 25 times 4")

    def notes(self, cmd):
        notes = self._load_json("notes.json", [])
        if re.search(r"\b(clear|delete all)\b", cmd):
            self._save_json("notes.json", [])
            self.speak("All notes cleared!")
        elif re.search(r"\b(show|list|read|my)\b", cmd) and not cmd.startswith("add"):
            if not notes:
                self.speak("You have no notes!")
                return
            self.speak(f"You have {len(notes)} notes!")
            for i, n in enumerate(notes, 1):
                self.speak(f"Note {i}: {n['text']}")
        else:
            text = re.sub(r"^(add|save|take|write)\s+(a\s+)?note\s*(that|:)?\s*", "", cmd).strip()
            if not text or text == cmd.strip() and "note" in text and len(text.split()) <= 2:
                self.speak("Say: add note [your note]")
                return
            notes.append({"text": text, "time": f"{datetime.now():%d/%m/%Y %H:%M}"})
            self._save_json("notes.json", notes)
            self.speak("Note saved!")

    def tasks(self, cmd):
        tasks = self._load_json("tasks.json", [])
        if re.search(r"\b(clear|delete all)\b", cmd):
            self._save_json("tasks.json", [])
            self.speak("All tasks cleared!")
        elif re.search(r"\b(done|complete|finish|remove|delete)\b", cmd):
            m = re.search(r"\b(\d+)\b", cmd)
            if m and 1 <= int(m.group(1)) <= len(tasks):
                t = tasks.pop(int(m.group(1)) - 1)
                self._save_json("tasks.json", tasks)
                self.speak(f"Great job! Task completed: {t['text']}")
            else:
                self.speak("Say: done task [number]. Say 'show tasks' to see numbers!")
        elif re.search(r"\b(show|list|my|pending)\b", cmd) and not cmd.startswith("add"):
            if not tasks:
                self.speak("No pending tasks! You are free!")
                return
            self.speak(f"You have {len(tasks)} pending tasks!")
            for i, t in enumerate(tasks, 1):
                self.speak(f"Task {i}: {t['text']}")
        else:
            text = re.sub(r"^(add|new|create)\s+(a\s+)?(task|todo|to-do)\s*(:|to)?\s*", "", cmd).strip()
            if not text:
                self.speak("Say: add task [what to do]")
                return
            tasks.append({"text": text, "time": f"{datetime.now():%d/%m/%Y %H:%M}"})
            self._save_json("tasks.json", tasks)
            self.speak(f"Task added! You now have {len(tasks)} tasks.")

    def open_target(self, cmd):
        name = re.sub(r"^(open|launch)\s+", "", cmd)
        name = re.sub(r"\b(the|app|application|website|site|please)\b", "", name).strip()
        if name in WEBSITES:
            self.speak(f"Opening {name}!")
            self._open_edge(WEBSITES[name])
            return
        if re.fullmatch(r"[\w\-]+(\.[\w\-]+)+(/\S*)?", name):
            self.speak(f"Opening {name}!")
            self._open_edge(name if name.startswith("http") else "https://" + name)
            return
        if name in WIN_APPS:
            if not IS_WINDOWS:
                self.speak("Opening desktop apps is supported on Windows only!")
                return
            try:
                subprocess.Popen(["cmd", "/c", "start", "", WIN_APPS[name]])
                self.speak(f"Opening {name}!")
            except Exception as e:
                print(f"[OPEN ERR] {e}")
                self.speak(f"Could not open {name}!")
            return
        self.speak(f"I don't know {name}, so I will search for it!")
        self._open_edge("https://www.google.com/search?q=" + urllib.parse.quote(name))

    _MEDIA = r"\b(songs?|music|videos?|gaan|gan|remix|mp3|trailer|natok|lofi|mashup|cover)\b"
    _BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/120.0 Safari/537.36")

    def _youtube_play(self, q):
        search_url = "https://www.youtube.com/results?search_query=" + urllib.parse.quote(q)

        def _go():
            url = None
            try:
                r = requests.get("https://www.youtube.com/results", params={"search_query": q},
                                 headers={"User-Agent": self._BROWSER_UA,
                                          "Accept-Language": "en-US,en;q=0.9"}, timeout=10)
                m = re.search(r'"videoId":"([A-Za-z0-9_-]{11})"', r.text)
                if r.status_code == 200 and m:
                    url = f"https://www.youtube.com/watch?v={m.group(1)}"
            except Exception as e:
                print(f"[YT ERR] {e}")
            self._open_edge(url or search_url)
        self._bg(_go)

    def web_search(self, cmd, youtube=None):
        c = cmd.strip().lower()
        is_play = bool(re.match(r"^(please\s+)?play\b", c))
        yt_word = bool(re.search(r"\b(youtube|yt)\b", c))
        if youtube is None:
            youtube = is_play or yt_word or bool(re.search(self._MEDIA, c))
            if re.search(r"\bgoogle\b", c) and not yt_word and not is_play:
                youtube = False
        q = re.sub(r"^(please\s+)?(search|google|find|look\s*up|play)\b\s*(for\s+)?", "", c)
        q = re.sub(r"^(on\s+)?(google|youtube|yt)\b\s*(for\s+)?", "", q)
        q = re.sub(r"\b(on|in|from)\s+(youtube|google|yt)\b", " ", q)
        q = re.sub(r"\b(on|in)\s+the\s+web\b", " ", q)
        if youtube:
            q = re.sub(r"\b(youtube|yt)\b", " ", q)
        q = re.sub(r"\s+", " ", q).strip(" ,.-")
        if not q:
            self.speak("What should I search for?")
            return
        if youtube:
            if is_play:
                self.speak(f"Playing {q} on YouTube!")
                self._youtube_play(q)
            else:
                self.speak(f"Searching YouTube for {q}!")
                self._open_edge("https://www.youtube.com/results?search_query=" + urllib.parse.quote(q))
        else:
            self.speak(f"Searching Google for {q}!")
            self._open_edge("https://www.google.com/search?q=" + urllib.parse.quote(q))

    def screenshot(self):
        path = os.path.join(desktop_dir(), f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png")
        try:
            try:
                from PIL import ImageGrab
                ImageGrab.grab().save(path)
            except ImportError:
                import pyautogui
                pyautogui.screenshot(path)
            self.speak("Screenshot saved on your Desktop!")
        except Exception as e:
            print(f"[SCREENSHOT ERR] {e}")
            self.speak("Could not take screenshot. Install: pip install pillow")

    def password_generator(self, cmd):
        m = re.search(r"\b(\d{1,3})\b", cmd)
        n = min(max(int(m.group(1)), 6), 64) if m else 14
        chars = string.ascii_letters + string.digits + "!@#$%^&*-_"
        while True:
            pw = "".join(secrets.choice(chars) for _ in range(n))
            if (any(c.islower() for c in pw) and any(c.isupper() for c in pw)
                    and any(c.isdigit() for c in pw) and any(c in "!@#$%^&*-_" for c in pw)):
                break
        print(f"[PASSWORD] {pw}")
        copied = clip_set(pw)
        self.speak(f"Generated a strong {n} character password! "
                   + ("It is copied to your clipboard." if copied else "It is shown on screen."))

    def translate(self, cmd):
        m = re.match(r"^translate\s+(.+?)\s+(?:to|into)\s+([a-z]+)$", cmd)
        if not m:
            self.speak("Say: translate [text] to [language]. Example: translate good morning to bangla")
            return
        text, lang = m.group(1), m.group(2)

        def _t():
            ans = self.ollama(f"Translate to {lang}. Reply with ONLY the translation:\n{text}",
                              temperature=0.2, num_predict=120, timeout=40)
            self.speak(ans if ans else "Translation needs Ollama running!")

        self._bg(_t)

    # ═══════════════ ✨ EXTRA NEW FEATURES (V12.1) ═══════════════
    def volume_control(self, c):
        if not IS_WINDOWS:
            self.speak("Volume control is supported on Windows only!")
            return
        import ctypes

        def press(vk, n=1):
            for _ in range(n):
                ctypes.windll.user32.keybd_event(vk, 0, 0, 0)
                ctypes.windll.user32.keybd_event(vk, 0, 2, 0)

        if re.search(r"\b(mute|unmute)\b", c):
            press(0xAD)
            self.speak("Volume mute toggled!")
        elif re.search(r"\b(up|increase|raise|louder|high)\b", c):
            press(0xAF, 5)
            self.speak("Volume increased!")
        elif re.search(r"\b(down|decrease|lower|reduce|low)\b", c):
            press(0xAE, 5)
            self.speak("Volume decreased!")
        else:
            self.speak("Say: volume up, volume down, or mute!")

    def battery_status(self):
        if psutil is None:
            self.speak("psutil is not installed. Run: pip install psutil")
            return
        try:
            bat = psutil.sensors_battery()
        except Exception:
            bat = None
        if not bat:
            self.speak("No battery found. This looks like a desktop PC!")
            return
        self.speak(f"Battery is at {bat.percent:.0f} percent and "
                   f"{'charging' if bat.power_plugged else 'running on battery'}!")

    def ip_info(self):
        def _ip():
            try:
                local = socket.gethostbyname(socket.gethostname())
            except Exception:
                local = "unknown"
            try:
                public = requests.get("https://api.ipify.org", timeout=8).text.strip()
            except Exception:
                public = "unavailable"
            self.speak(f"Your local IP is {local}. Your public IP is {public}.")
        self._bg(_ip)

    def lock_pc(self):
        if IS_WINDOWS:
            import ctypes
            self.speak("Locking your PC, Boss!")
            self.speaker.wait(10)
            ctypes.windll.user32.LockWorkStation()
        else:
            self.speak("Lock PC is supported on Windows only!")

    # ═══════════════════════════════════════════════════════════
    #                   HELP / EXECUTE / RUN
    # ═══════════════════════════════════════════════════════════
    ONLINE_REPLY = "Yes Tanvir boss, I'm online. How can I help you?"

    HELP_TEXT = """
╔══════════════════ JARVIS V12 — COMMANDS ══════════════════╗
 🎨 generate image a beautiful sunset / anime girl / realistic car
 📚 information about black holes   (বাংলায় ... সম্পর্কে বলো)
 💻 write python code for calculator   (html, js, java, c++ ...)
 ✍️  write email about meeting tomorrow
 📖 write story about a dragon
 🎮 trivia science            📝 word of the day
 🎂 add john birthday 15/6 | show birthdays | delete john birthday
 💊 add medicine vitamin at 8 am | show medicines | delete medicine vitamin
 📐 convert 100 km to miles | convert 70 fahrenheit to celsius
 🎂 calculate age 15/3/2000   🌟 fun fact      🎭 riddle
 📋 word count | summarize clipboard | clipboard uppercase/lowercase
 🌐 internet speed            🎨 random color
 📊 full system report
 💱 taka to dollar 1000 | convert 50 usd to bdt | exchange rate
 🌍 population of bangladesh | capital of japan | currency of india
 ── নতুন ──
 🕒 what time is it | what is the date
 🌦  weather in dhaka
 😂 tell me a joke
 🧮 calculate 25 times 4 | what is 20% of 150 | 5*(3+2)
 ⏰ remind me in 10 minutes to call mom | set timer for 5 minutes
    remind me at 5 pm to study | show reminders | clear reminders
 📝 add note buy milk | show notes | clear notes
 ✅ add task finish report | show tasks | done task 1
 🚀 open youtube / notepad / calculator / github.com
 🔎 search google for python | youtube lofi music
 📸 take screenshot           🔐 generate password 16
 🪙 flip a coin | roll a dice 🌐 translate good morning to bangla
 ── V12.1 নতুন ──
 🔊 volume up | volume down | mute        🔋 battery status
 🌐 my ip address   🔒 lock pc            🗣  say hello boss
 💰 btc price | ethereum price | 2 btc to usd
 🙋 who is elon musk | what is photosynthesis  → voice এ উত্তর
 🔎 search python tutorial (Google) | search arijit singh song (YouTube)
 ▶️  play shape of you (YouTube এ সরাসরি)
 🎙  MODE: 'jarvis start typing mode on' (voice→type)\n           'jarvis voice mode on'         (type→voice)
 ❓ অন্য যেকোনো প্রশ্ন → AI (Ollama) উত্তর দেবে
 🚪 exit / quit / bye
╚═══════════════════════════════════════════════════════════╝"""

    def show_help(self):
        print(self.HELP_TEXT)
        self.speak("I printed all my commands on the screen. Just type or say any of them!")

    def _creative_intent(self, c):
        """code / email / story — যেটা আগে বলা হয়েছে সেটাই ধরো"""
        hits = {}
        m = re.search(r"\b(write|generate|create|make)\b.*?\bcode\b|\bcode for\b|কোড লেখো|code লেখো", c)
        if m:
            hits["code"] = m.start()
        m = re.search(r"\b(write|create|draft)\s+(an?\s+)?email\b", c)
        if m:
            hits["email"] = m.start()
        m = re.search(r"\b(write|create|tell)\s+(me\s+)?(a\s+)?story\b|গল্প লেখো|গল্প বলো", c)
        if m:
            hits["story"] = m.start()
        if not hits:
            return None
        # একই শুরুর জায়গা হলে keyword এর অবস্থান দেখো
        kw = {"code": c.find("code") if "code" in c else 10**6,
              "email": c.find("email") if "email" in c else 10**6,
              "story": c.find("story") if "story" in c else 10**6}
        return min(hits, key=lambda k: (kw[k] if kw[k] < 10**6 else hits[k]))

    def execute(self, cmd):
        """True = চালিয়ে যাও, False = বন্ধ করো"""
        raw = (cmd or "").strip().lower()
        raw = re.sub(r"[.!?,]+$", "", raw).strip()
        c = re.sub(r"^(hey |ok |okay |hello |hi )?(jarvis|jarvic|jarvish|jervis|service)\b[,:.!?]?\s*",
                   "", raw).strip()
        if not c:
            if raw:                      # শুধু "jarvis" / "hello jarvis" বললে
                self.speak(self.ONLINE_REPLY)
            return True
        try:
            return self._dispatch(c)
        except Exception as e:
            print(f"[ERROR] {e}")
            traceback.print_exc()
            self.speak("Sorry Boss, something went wrong with that command!")
            return True

    @staticmethod
    def _is_time_query(c):
        if re.search(r"complexity|zone|machine|travel|space|capital|dilation|series|management|limit", c):
            return False
        if len(c.split()) > 7 or " in " in f" {c} ":
            return False
        return bool(re.search(r"\b(time|date)\b", c) or re.search(r"\b(what|which) day\b", c))

    def _dispatch(self, c):
        g = re.sub(r"[^\w\s\u0980-\u09FF']", " ", c)
        g = " ".join(g.split())

        # ── 🙋 greeting / small talk ──
        if re.fullmatch(r"(hi|hii+|hello|helo|hallo|hey|yo)( there| jarvis| boss| tanvir)?|"
                        r"are you there|you there|wake up|হ্যালো|হাই|জার্ভিস", g):
            self.speak(self.ONLINE_REPLY)
            return True
        if re.fullmatch(r"(assalamu? ?alaikum|assalamualaikum|salam|সালাম|আসসালামু আলাইকুম)( jarvis| boss)?", g):
            self.speak("Walaikum assalam Tanvir boss! I'm online. How can I help you?")
            return True
        m = re.fullmatch(r"good (morning|afternoon|evening|night)( jarvis| boss)?", g)
        if m:
            if m.group(1) == "night":
                self.speak("Good night Tanvir boss! Sleep well.")
            else:
                self.speak(f"Good {m.group(1)} Tanvir boss! I'm online. How can I help you?")
            return True
        if re.fullmatch(r"how are you( jarvis| boss| today)?|how r u", g):
            self.speak("I'm doing great Tanvir boss! Ready to help you. What can I do for you?")
            return True
        if re.fullmatch(r"(thanks|thank you|thank you jarvis|thanks jarvis|ধন্যবাদ)( so much| boss)?", g):
            self.speak("You're welcome Tanvir boss!")
            return True

        # ── exit / help ──
        if c in ("exit", "quit", "bye", "goodbye", "stop jarvis", "বিদায়"):
            self.speak("Goodbye Boss! Have a great day!")
            return False
        if c in ("help", "commands", "v12 help", "what can you do", "সাহায্য"):
            self.show_help()
            return True
        if c in ("who are you", "what is your name", "your name"):
            self.speak("I am JARVIS version 12, your personal assistant!")
            return True

        # ── 🎨 IMAGE ──
        if (re.search(r"\b(generate|create|make)\s+(an?\s+)?(hd\s+)?(image|picture)\b|"
                      r"\bdraw\b|\bimage of\b|\bpicture of\b", c)
                or any(w in c for w in ["ছবি বানাও", "ছবি দেখাও", "আঁকো"])):
            self.generate_image(c)
            return True

        # ── 📚 TOPIC INFO ──
        if any(w in c for w in ["information about", "info about", "সম্পর্কে বলো",
                                 "সম্পর্কে তথ্য", "কি জিনিস"]):
            topic = re.sub(r"information about|info about|সম্পর্কে বলো|সম্পর্কে তথ্য|"
                           r"কি জিনিস|বাংলায়|বাংলা", "", c).strip()
            if topic:
                if any(w in c for w in ["বাংলায়", "বাংলা"]):
                    self.bangla_topic_info(topic)
                else:
                    self.get_detailed_info(topic)
            else:
                self.speak("What topic? Say: information about [topic]")
            return True

        # ── 💻 CODE / ✍️ EMAIL / 📖 STORY ──
        intent = self._creative_intent(c)
        if intent == "code":
            self.generate_code_notepad(c)
            return True
        if intent == "email":
            self.ai_email_writer(c)
            return True
        if intent == "story":
            self.ai_story_generator(c)
            return True

        # ── 🎮 TRIVIA ──
        if any(w in c for w in ["trivia", "quiz me", "ask me a question"]):
            self.trivia_quiz(c)
            return True

        # ── 📝 WORD OF THE DAY ──
        if any(w in c for w in ["word of the day", "daily word"]):
            self.word_of_the_day()
            return True

        # ── 🎂 BIRTHDAY ──
        if "birthday" in c:
            self.birthday_reminder(c)
            return True

        # ── 💊 MEDICINE ──
        if any(w in c for w in ["medicine reminder", "add medicine", "set medicine"]) or \
                re.search(r"\b(show|list|delete|remove|clear)\b.*\bmedicines?\b|\bmy medicines?\b", c):
            self.medicine_reminder(c)
            return True

        # ── 🎂 AGE (convert এর আগে, কারণ "calculate age") ──
        if any(w in c for w in ["calculate age", "age calculator"]) or \
                ("how old" in c and re.search(r"\d", c)):
            self.age_calculator(c)
            return True

        # ── 💰 CRYPTO ──
        if re.search(r"\b(" + "|".join(CRYPTO) + r")\b", c) and (
                re.search(r"\b(price|rate|value|worth|convert|usd|bdt|dollar|taka|koto|dam)\b", c)
                or len(c.split()) <= 2):
            self.crypto_price(c)
            return True

        # ── 🌐 LIVE INFO (population / capital / currency) ──
        if any(w in c for w in ["population", "capital of", "currency of", "exchange rate",
                                 "taka to dollar", "dollar to taka"]) or self.is_currency_query(c):
            self.get_live_info(c)
            return True

        # ── 📐 UNIT CONVERT ──
        if any(w in c for w in ["convert", "unit converter"]):
            self.unit_converter(c)
            return True

        # ── 🌟 FUN FACT / 🎭 RIDDLE ──
        if any(w in c for w in ["fun fact", "interesting fact", "did you know"]):
            self.fun_fact()
            return True
        if any(w in c for w in ["riddle", "give me a riddle"]):
            self.riddle_game()
            return True

        # ── 📋 CLIPBOARD ──
        if any(w in c for w in ["word count", "count words", "summarize clipboard",
                                 "clipboard uppercase", "clipboard lowercase"]):
            self.clipboard_tools(c)
            return True

        # ── 🌐 SPEED / 🎨 COLOR / 📊 REPORT ──
        if any(w in c for w in ["internet speed", "speed test", "check speed"]):
            self.internet_speed_test()
            return True
        if any(w in c for w in ["random color", "color picker", "generate color"]):
            self.color_picker()
            return True
        if any(w in c for w in ["full system report", "system report", "pc report"]):
            self.system_cleanup_report()
            return True

        # ═════════ NEW FEATURES ═════════
        if re.search(r"\b(remind me|set (a |an )?(timer|alarm|reminder)|timer for)\b|"
                     r"\b(show|list|clear|cancel)\b.*\b(reminders?|timers?)\b", c):
            self.set_reminder(c)
            return True

        if re.search(r"\bnotes?\b", c) and re.search(r"\b(add|save|take|write|show|list|read|my|clear)\b", c):
            self.notes(c)
            return True
        if re.search(r"\b(tasks?|todos?|to-do)\b", c) and \
                re.search(r"\b(add|new|create|show|list|my|pending|done|complete|finish|remove|delete|clear)\b", c):
            self.tasks(c)
            return True

        if "weather" in c or "আবহাওয়া" in c:
            self.weather(c)
            return True
        if re.search(r"\bjoke\b|জোকস|কৌতুক", c):
            self.tell_joke()
            return True
        if "screenshot" in c:
            self.screenshot()
            return True
        if "password" in c and re.search(r"\b(generate|create|make|random|new)\b", c):
            self.password_generator(c)
            return True
        if re.search(r"\b(flip|toss)\b.*\bcoin\b", c):
            self.speak(f"It's {random.choice(['Heads', 'Tails'])}!")
            return True
        if re.search(r"\b(roll)\b.*\b(dice|die)\b", c):
            self.speak(f"You rolled a {random.randint(1, 6)}!")
            return True
        if c.startswith("translate"):
            self.translate(c)
            return True

        if re.search(r"\b(volume|mute|unmute)\b", c):
            self.volume_control(c)
            return True
        if re.search(r"\bbattery\b", c):
            self.battery_status()
            return True
        if re.search(r"\b(my ip|ip address)\b", c):
            self.ip_info()
            return True
        if re.search(r"\block\s+(my\s+|the\s+)?(pc|computer|laptop|screen)\b", c):
            self.lock_pc()
            return True
        m = re.match(r"^(say|repeat after me)\s+(.+)$", c)
        if m:
            self.speak(m.group(2))
            return True

        if re.match(r"^(please\s+)?(search|google|find|look\s*up|play)\b", c) or \
                (re.search(r"\b(youtube|yt)\b", c) and re.search(r"\b(search|play|find)\b", c)):
            self.web_search(c)
            return True
        if re.match(r"^(open|launch)\s+\S", c):
            self.open_target(c)
            return True

        if self._is_time_query(c) or "সময় কত" in c or "আজকের তারিখ" in c:
            self.tell_time(c)
            return True

        # ── 🧮 CALCULATOR ──
        math_words = r"[+\-*/^%×÷]|\b(plus|minus|times|multiplied by|divided by|over|power of|percent)\b|\d\s*x\s*\d"
        if re.fullmatch(r"[\d\s.+\-*/()^%x×÷,]+", c) and re.search(r"\d", c) and re.search(r"[+\-*/^%x×÷]", c):
            self.calculator(c)
            return True
        m = re.match(r"^(calculate|calc|compute|solve|what is|what's|how much is)\s+(.+)$", c)
        if m and re.search(r"\d", m.group(2)) and re.search(math_words, m.group(2)):
            self.calculator(m.group(2))
            return True

        # ── ❓ বাকি সব → AI ──
        self.ask_ollama(c)
        return True

    # ───────────────────────── INPUT LOOPS ─────────────────────────
    def greet(self):
        h = datetime.now().hour
        part = "morning" if h < 12 else "afternoon" if h < 17 else "evening"
        if self.voice_mode:
            tip = "Voice mode is on. Say start typing mode on, to type your commands."
        else:
            tip = "Typing mode is on. Type help to see all commands, or type voice mode on."
        self.speak(f"Good {part} Boss! JARVIS version 12 is online. {tip}")
        self._check_birthdays_today()

    def listen(self):
        try:
            import speech_recognition as sr
        except ImportError:
            print("SpeechRecognition নেই। চালান:  pip install SpeechRecognition pyaudio")
            return None
        self.speaker.wait()
        r = sr.Recognizer()
        try:
            import pyaudio  # noqa: F401
            have_pyaudio = True
        except ImportError:
            have_pyaudio = False
        if not have_pyaudio:
            audio = self._record_sounddevice(sr)
            if audio is None:
                return None
            if audio == "":
                return ""
            return self._recognize(r, sr, audio)
        try:
            with sr.Microphone() as src:
                r.adjust_for_ambient_noise(src, 0.5)
                print("🎤 Listening...")
                try:
                    audio = r.listen(src, timeout=8, phrase_time_limit=12)
                except sr.WaitTimeoutError:
                    return ""
        except Exception as e:
            print(f"[MIC ERR] {e}")
            return None
        return self._recognize(r, sr, audio)

    def _recognize(self, r, sr, audio):
        try:
            text = r.recognize_google(audio, language=self.lang)
            print(f"You (voice)> {text}")
            return text
        except sr.UnknownValueError:
            return ""
        except sr.RequestError:
            self.speak("Speech service is offline, please type your command.")
            return ""

    def _record_sounddevice(self, sr):
        """PyAudio ছাড়া mic record (sounddevice দিয়ে)। AudioData / "" / None ফেরত দেয়।"""
        try:
            import sounddevice as sd
            from array import array
        except ImportError:
            print("[MIC] চালান:  pip install sounddevice")
            return None
        RATE, BLOCK = 16000, 1600            # 0.1 সেকেন্ডের chunk

        def rms(raw):
            a = array("h")
            a.frombytes(raw)
            return (sum(x * x for x in a) / max(len(a), 1)) ** 0.5

        try:
            with sd.RawInputStream(samplerate=RATE, channels=1, dtype="int16",
                                   blocksize=BLOCK) as st:
                ambient = [rms(bytes(st.read(BLOCK)[0])) for _ in range(5)]
                threshold = max(sum(ambient) / len(ambient) * 3, 400)
                print("🎤 Listening...")
                frames, started, silent = [], False, 0
                t0 = time.time()
                while True:
                    chunk = bytes(st.read(BLOCK)[0])
                    loud = rms(chunk) > threshold
                    if not started:
                        if loud:
                            started = True
                            frames.append(chunk)
                        elif time.time() - t0 > 8:
                            return ""                 # কেউ কথা বলেনি
                    else:
                        frames.append(chunk)
                        silent = 0 if loud else silent + 1
                        if silent >= 8 or len(frames) >= 120:   # 0.8s চুপ / max 12s
                            break
        except Exception as e:
            print(f"[MIC ERR] {e}")
            return None
        return sr.AudioData(b"".join(frames), RATE, 2)

    @staticmethod
    def _mic_problem():
        """None = mic ঠিক আছে, নাহলে সমস্যার কারণ (text)"""
        try:
            import speech_recognition as sr
        except ImportError:
            return ("SpeechRecognition install করা নেই।\n"
                    "      চালান:  pip install SpeechRecognition")
        try:
            names = sr.Microphone.list_microphone_names()
        except AttributeError:
            # PyAudio নেই → sounddevice দিয়ে চেষ্টা করো
            try:
                import sounddevice as sd
                if any(d.get("max_input_channels", 0) > 0 for d in sd.query_devices()):
                    return None
                names = []
            except ImportError:
                return ("Mic library নেই। PyAudio build হচ্ছে না? সমস্যা নেই, চালান:\n"
                        "      pip install sounddevice\n"
                        "      (এটা PyAudio ছাড়াই mic চালাবে)")
            except Exception as e:
                return f"Mic পড়তে সমস্যা: {e}"
        except Exception as e:
            return f"Mic পড়তে সমস্যা: {e}"
        if not names:
            return ("কোনো microphone পাওয়া যায়নি। Mic লাগান, আর "
                    "Windows Settings > Privacy > Microphone এ access ON করুন।")
        return None

    def _mic_ok(self):
        return self._mic_problem() is None

    @staticmethod
    def _mode_request(text):
        """'start typing mode on' → 'text' | 'voice mode on' → 'voice' | নাহলে None"""
        c = (text or "").lower()
        want_text = re.search(r"typing mode|type mode|text mode|keyboard mode|টাইপিং মোড|টাইপ মোড", c)
        want_voice = re.search(r"voice mode|mic mode|microphone mode|ভয়েস মোড", c)
        if bool(want_text) == bool(want_voice):      # কোনোটাই না, অথবা দুটোই
            return None
        if not re.search(r"\b(on|start|enable|activate|switch|turn|go|open|chalu|off|stop|disable|close|exit)\b"
                         r"|চালু|শুরু|বন্ধ", c):
            return None
        off = re.search(r"\b(off|stop|disable|close|exit)\b|বন্ধ", c)
        if want_text:
            return "voice" if off else "text"
        return "text" if off else "voice"

    def _switch_mode(self, mode):
        if mode == "voice":
            problem = self._mic_problem()
            if problem:
                self.voice_mode = False
                print(f"[MIC] {problem}")
                self.speak("Microphone is not available, staying in typing mode.")
                return
            self.voice_mode = True
            self.speak("Voice mode on! I am listening, Boss.")
        else:
            self.voice_mode = False
            self.speak("Typing mode on! Now type your commands, Boss.")
        self.speaker.wait(15)

    def run(self, voice=True):
        self.voice_mode = bool(voice)
        if self.voice_mode:
            problem = self._mic_problem()
            if problem:
                print("\n[MIC] Voice mode চালু করা যায়নি → typing mode এ শুরু হচ্ছে।")
                print(f"      কারণ: {problem}\n")
                self.voice_mode = False
        self.greet()
        while True:
            try:
                if self.voice_mode:
                    cmd = self.listen()
                    if cmd is None:         # mic সমস্যা → typing mode এ যাও
                        self.voice_mode = False
                        self.speak("Microphone problem, so I switched to typing mode.")
                        continue
                else:
                    cmd = input("You> ")
            except (EOFError, KeyboardInterrupt):
                print()
                self.speak("Goodbye Boss!")
                break
            mode = self._mode_request(cmd)
            if mode:
                self._switch_mode(mode)
                continue
            if not self.execute(cmd):
                break
        self.shutdown()

    def shutdown(self):
        self.speaker.wait(20)
        self._stop.set()


def main():
    ap = argparse.ArgumentParser(description="JARVIS V12 assistant")
    ap.add_argument("--voice", action="store_true", help="voice mode (এখন default, আগের মতোই কাজ করবে)")
    ap.add_argument("--text", action="store_true", help="শুরুতেই typing mode এ চালাও")
    ap.add_argument("--lang", default="en-US", help="voice language, e.g. bn-BD")
    ap.add_argument("--no-speak", action="store_true", help="কথা বলা বন্ধ (শুধু text)")
    ap.add_argument("--cmd", help="একটা command চালিয়ে বন্ধ হও")
    args = ap.parse_args()

    jarvis = JarvisV12(speak_enabled=not args.no_speak, lang=args.lang)
    if args.cmd:
        jarvis.execute(args.cmd)
        jarvis.join_background()
        jarvis.shutdown()
        return
    jarvis.run(voice=not args.text)


if __name__ == "__main__":
    main()
