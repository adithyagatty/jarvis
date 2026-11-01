"""Work tracking: notes which app and window is in front (a browser tab, the file open in your code
editor, a document...) and turns it into a daily report. Only window titles and how long they were in
front are recorded: no keystrokes, screenshots or page contents, and nothing leaves this PC.
Logs live in activity/<date>.jsonl; reports are written to Documents\\Jarvis reports."""
import ctypes
import ctypes.wintypes
import datetime
import json
import os
import re
import sys
import threading
from collections import Counter, defaultdict

import config
import tools
from tools import registry

SAMPLE_SECONDS = 5
MAX_SPAN_SECONDS = 300   # long stretches are saved in 5-minute pieces, so a crash loses little
PRIVATE = "(private)"
IS_WINDOWS = sys.platform == "win32"

# Categories in a fixed order: each keeps its colour in the report whatever its rank.
CATEGORY_ORDER = ["Coding", "Research & browsing", "AI assistants", "Communication", "Documents",
                  "Entertainment", "Other"]
APP_CATEGORIES = {   # process name (without .exe) -> category; browsers go by the tab's title instead
    "Coding": {"code", "cursor", "antigravity", "windsurf", "zed", "pycharm64", "idea64", "devenv",
               "sublime_text", "notepad++", "studio64", "windowsterminal", "wt", "cmd", "powershell", "pwsh"},
    "AI assistants": {"claude", "chatgpt", "copilot"},
    "Communication": {"ms-teams", "teams", "outlook", "olk", "slack", "whatsapp", "zoom", "discord", "telegram"},
    "Documents": {"winword", "excel", "powerpnt", "onenote", "acrobat", "acrord32", "notepad", "obsidian", "notion"},
}
BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc"}
SITE_CATEGORIES = [  # words in a browser tab's title -> category (first match wins)
    ("Communication", ("gmail", "outlook", "inbox", "microsoft teams", "slack", "whatsapp")),
    ("Entertainment", ("youtube", "netflix", "prime video", "hotstar", "instagram", "spotify")),
    ("Coding", ("github", "stack overflow", "localhost", "127.0.0.1", "docs.python", "mdn web docs", "npm")),
    ("AI assistants", ("chatgpt", "claude", "gemini", "copilot", "perplexity")),
]
EDITORS = {"code", "cursor", "antigravity", "windsurf", "zed", "pycharm64", "idea64", "sublime_text", "notepad++"}
APP_NAMES = {"code": "VS Code", "msedge": "Edge", "chrome": "Chrome", "firefox": "Firefox", "claude": "Claude",
             "chatgpt": "ChatGPT", "ms-teams": "Teams", "olk": "Outlook", "winword": "Word", "excel": "Excel",
             "powerpnt": "PowerPoint", "windowsterminal": "Terminal", "explorer": "File Explorer",
             "antigravity": "Antigravity", "jarvis": "Jarvis", "pycharm64": "PyCharm", "idea64": "IntelliJ IDEA"}
_DASH = re.compile(r"\s+[-–—]\s+")
_tracker = None


# ------------------------------------------------------------------ reading the screen

class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.wintypes.UINT), ("dwTime", ctypes.wintypes.DWORD)]


def idle_seconds() -> float:
    """Seconds since the last key press or mouse move."""
    info = _LASTINPUTINFO(ctypes.sizeof(_LASTINPUTINFO), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info))
    return ((ctypes.windll.kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000


def active_window() -> tuple[str, str] | None:
    """(app, window title) of the window in front, or None."""
    import psutil
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    buf = ctypes.create_unicode_buffer(user32.GetWindowTextLengthW(hwnd) + 1)
    user32.GetWindowTextW(hwnd, buf, len(buf))
    pid = ctypes.wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == os.getpid():
        return "jarvis", "Jarvis"
    try:
        app = psutil.Process(pid.value).name().lower().removesuffix(".exe")
    except psutil.Error:
        return None
    if app == "applicationframehost":  # Microsoft Store apps: the title is the app's name
        app = buf.value.lower() or app
    return app, buf.value


def categorize(app: str, title: str) -> str:
    if app in BROWSERS:
        lowered = title.lower()
        for category, words in SITE_CATEGORIES:
            if any(w in lowered for w in words):
                return category
        return "Research & browsing"
    for category, apps in APP_CATEGORIES.items():
        if app in apps:
            return category
    return "Other"


def page_title(app: str, title: str) -> str:
    """A browser tab's title without the browser's own name, e.g. 'gold price - Google Search'."""
    parts = _DASH.split(title)
    if len(parts) > 1:
        parts = parts[:-1]  # "... - Google Chrome"
    if app == "msedge" and len(parts) > 1 and re.fullmatch(r"Personal|Work|Profile \d+", parts[-1]):
        parts = parts[:-1]
    return re.sub(r"\s+and \d+ more pages?$", "", " - ".join(parts)).strip()


def search_query(page: str) -> str:
    match = re.fullmatch(r"(.+?) - (?:Google Search|Search|Bing)|(.+?) at DuckDuckGo", page)
    return (match.group(1) or match.group(2)).strip() if match else ""


def code_place(app: str, title: str) -> tuple[str, str] | None:
    """(project, file) from a code editor's title, e.g. 'main.py - jarvis - Visual Studio Code'."""
    parts = _DASH.split(title.lstrip("●• ").strip())
    if app in ("pycharm64", "idea64"):  # JetBrains: "project – file"
        return (parts[0], parts[-1] if len(parts) > 1 else "") if parts[0] else None
    if len(parts) >= 3:
        return parts[-2].removesuffix(" (Workspace)"), parts[0]
    if len(parts) == 2:
        return parts[0], ""
    return None


def app_name(app: str) -> str:
    return APP_NAMES.get(app, app.replace("_", " ").title())


# ------------------------------------------------------------------ the tracker

class ActivityTracker:
    """Samples the window in front every few seconds (skipping time you're away) and appends
    one JSON line per stretch of activity to today's log."""

    def __init__(self) -> None:
        self._span = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="activity", daemon=True)

    def start(self) -> None:
        global _tracker
        if not (config.TRACK_ACTIVITY and IS_WINDOWS):
            return
        _forget_old_logs()
        _tracker = self
        self._thread.start()

    def stop(self) -> None:
        if self._thread.is_alive():
            self._stop.set()
            self._thread.join(timeout=2)

    def save_now(self) -> None:
        """Writes the stretch in progress, so a report asked for right now includes it."""
        with self._lock:
            self._save()

    def _run(self) -> None:
        last_check = datetime.datetime.now()
        while not self._stop.wait(SAMPLE_SECONDS):
            now = datetime.datetime.now()
            try:
                self._sample(now)
            except Exception as e:  # never let tracking take Jarvis down
                print(f"[activity] {e}")
            if config.DAILY_REPORT_TIME:
                due = datetime.datetime.combine(now.date(), datetime.time.fromisoformat(config.DAILY_REPORT_TIME))
                if last_check < due <= now:  # only when Jarvis was running as the time came
                    threading.Thread(target=_daily_report, name="daily-report", daemon=True).start()
            last_check = now
        self.save_now()

    def _sample(self, now: datetime.datetime) -> None:
        window = None if idle_seconds() > config.IDLE_MINUTES * 60 else active_window()
        if window and window[0] == "lockapp":  # the lock screen
            window = None
        t = now.timestamp()
        with self._lock:
            span = self._span
            if span and (window is None or (window[0], _shown_title(*window)) != (span["app"], span["title"])
                         or t - span["end"] > SAMPLE_SECONDS * 3 or t - span["start"] >= MAX_SPAN_SECONDS
                         or datetime.date.fromtimestamp(span["start"]) != now.date()):
                self._save()
            if window is None:
                return
            if self._span is None:
                app, title = window
                self._span = {"start": t - SAMPLE_SECONDS, "end": t, "app": app,
                              "title": _shown_title(app, title), "category": categorize(app, title)}
            else:
                self._span["end"] = t

    def _save(self) -> None:
        span, self._span = self._span, None
        if not span or span["end"] <= span["start"]:
            return
        start = datetime.datetime.fromtimestamp(span["start"])
        record = {"start": start.isoformat(timespec="seconds"), "seconds": round(span["end"] - span["start"]),
                  "app": span["app"], "title": span["title"], "category": span["category"]}
        config.ACTIVITY_DIR.mkdir(parents=True, exist_ok=True)
        with (config.ACTIVITY_DIR / f"{start.date().isoformat()}.jsonl").open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")


def _shown_title(app: str, title: str) -> str:
    """The title as logged: hidden for private windows and password managers."""
    text = f"{app} {title}".lower()
    return PRIVATE if any(word in text for word in config.ACTIVITY_PRIVATE) else title[:200]


def _forget_old_logs() -> None:
    cutoff = datetime.date.today() - datetime.timedelta(days=config.ACTIVITY_KEEP_DAYS)
    for path in config.ACTIVITY_DIR.glob("*.jsonl"):
        try:
            if datetime.date.fromisoformat(path.stem) < cutoff:
                path.unlink()
        except ValueError:
            pass


# ------------------------------------------------------------------ summarising a day

def duration(seconds: float) -> str:
    minutes = round(seconds / 60)
    if minutes < 1:
        return "under a minute"
    hours, minutes = divmod(minutes, 60)
    return f"{hours} h {minutes} min" if hours and minutes else f"{hours} h" if hours else f"{minutes} min"


def load(day: datetime.date) -> list[dict]:
    path = config.ACTIVITY_DIR / f"{day.isoformat()}.jsonl"
    spans = []
    if path.exists():
        for line in path.read_text(encoding="utf-8").splitlines():
            try:
                spans.append(json.loads(line))
            except ValueError:
                pass  # a line being written right now
    return spans


def summarize(day: datetime.date) -> dict | None:
    """Totals for a day: by category and app, coding projects and files, searches and pages,
    and when each category was in use (for the timeline)."""
    if _tracker and day == datetime.date.today():
        _tracker.save_now()
    spans = load(day)
    if not spans:
        return None
    totals = {name: Counter() for name in ("categories", "apps", "projects", "files", "searches", "pages")}
    periods = defaultdict(list)
    for span in spans:
        seconds, app, title, category = span["seconds"], span["app"], span["title"], span["category"]
        if app == "jarvis":
            category = "Other"
        totals["categories"][category] += seconds
        totals["apps"][app_name(app)] += seconds
        if title != PRIVATE and app in BROWSERS:
            page = page_title(app, title)
            query = search_query(page)
            if query:
                totals["searches"][query] += seconds
            elif page:
                totals["pages"][page] += seconds
        if title != PRIVATE and app in EDITORS:
            place = code_place(app, title)
            if place:
                totals["projects"][place[0]] += seconds
                if place[1]:
                    totals["files"][f"{place[1]} · {place[0]}"] += seconds
        start = datetime.datetime.fromisoformat(span["start"])
        periods[category].append([start, start + datetime.timedelta(seconds=seconds)])
    for category, spans_in in periods.items():  # join stretches less than 2 minutes apart
        spans_in.sort()
        merged = [spans_in[0]]
        for start, end in spans_in[1:]:
            if (start - merged[-1][1]).total_seconds() <= 120:
                merged[-1][1] = max(merged[-1][1], end)
            else:
                merged.append([start, end])
        periods[category] = merged
    every = [p for ps in periods.values() for p in ps]
    return {"day": day, "total": sum(totals["categories"].values()), "first": min(p[0] for p in every),
            "last": max(p[1] for p in every), "periods": dict(periods), **totals}


def describe(summary: dict) -> str:
    """A compact plain-text version, for Jarvis to speak from and the LLM to write the summary from."""
    def top(counter: Counter, n: int) -> str:
        return ", ".join(f"{name} ({duration(s)})" for name, s in counter.most_common(n))
    lines = [f"{summary['day']:%A %d %B}: {duration(summary['total'])} active, from "
             f"{summary['first']:%I:%M %p} to {summary['last']:%I:%M %p}.".replace(" 0", " "),
             f"By category: {top(summary['categories'], 7)}."]
    if summary["projects"]:
        lines.append(f"Coding projects: {top(summary['projects'], 4)}. Files: {top(summary['files'], 5)}.")
    if summary["searches"]:
        lines.append(f"Searches: {'; '.join(q for q, _ in summary['searches'].most_common(6))}.")
    if summary["pages"]:
        lines.append(f"Most-viewed pages: {top(summary['pages'], 5)}.")
    lines.append(f"Apps: {top(summary['apps'], 5)}.")
    return "\n".join(lines)


def narrative(facts: str) -> str:
    """A few friendly sentences about the day, written by the local LLM ("" if it can't be reached)."""
    from ollama import Client
    prompt = ("Here is a log of how someone spent their day on their computer:\n" + facts +
              "\n\nWrite them a short, friendly end-of-day summary in 3 or 4 sentences: what they mainly "
              "worked on, what they researched, and one practical observation about how they spent their "
              "time. Speak to them as 'you'. Plain text only: no lists, headings or markdown.")
    client = Client(host=config.OLLAMA_HOST)
    options = dict(model=config.MODEL, prompt=prompt, keep_alive="30m",
                   options={"num_ctx": config.CONTEXT_TOKENS, "temperature": 0.4})
    try:
        try:
            reply = client.generate(think=False, **options)
        except Exception as e:
            if "think" not in str(e).lower():
                raise
            reply = client.generate(**options)
        return re.sub(r"<think>.*?</think>", "", reply.response or "", flags=re.S).strip()
    except Exception as e:
        print(f"[activity] couldn't write the summary: {e}")
        return ""


def build_report(day: datetime.date):
    """Writes the day's HTML report. Returns (path, facts, story), or (None, message, "")."""
    import daily_report
    summary = summarize(day)
    if not summary:
        return None, f"No work was recorded for {day:%A %d %B}. Jarvis tracks while it's running.", ""
    facts = describe(summary)
    story = narrative(facts)
    config.REPORTS_DIR.mkdir(parents=True, exist_ok=True)
    path = config.REPORTS_DIR / f"{day.isoformat()}.html"
    path.write_text(daily_report.render(summary, story), encoding="utf-8")
    return path, facts, story


def parse_day(text: str) -> datetime.date:
    """'today', 'yesterday', a weekday ('monday' = the most recent one) or a date like 2026-11-01."""
    today = datetime.date.today()
    text = (text or "today").strip().lower()
    if text == "yesterday":
        return today - datetime.timedelta(days=1)
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    if text in days:
        return today - datetime.timedelta(days=(today.weekday() - days.index(text)) % 7)
    try:
        return datetime.date.fromisoformat(text)
    except ValueError:
        return today


def _daily_report() -> None:
    path, facts, story = build_report(datetime.date.today())
    if path:
        os.startfile(path)
        tools.notify(f"Here's your end-of-day report. {story or ''} The full report is open in your browser.")


@registry.tool("Report what the user worked on in a day (coding, research, browsing, apps, time spent) and open "
               "the full report. Use for 'what did I do today', 'give me my work report', 'how long did I code'.",
               params={"day": {"type": "string", "description": "today, yesterday, a weekday, or a date like 2026-11-01"}})
def work_report(day: str = "today") -> str:
    path, facts, story = build_report(parse_day(day))
    if path is None:
        return facts
    os.startfile(path)
    return f"{facts}\nSummary: {story}\nThe full report is now open in the browser."
