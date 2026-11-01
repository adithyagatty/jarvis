"""Everything Jarvis can do on your PC.

Each function decorated with @registry.tool becomes a tool the LLM can call.
Keep descriptions short and specific: small models pick tools by reading them.
"""
from __future__ import annotations

import datetime
import difflib
import json
import math
import os
import subprocess
import sys
import threading
import webbrowser
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Callable, Optional
from urllib.parse import quote_plus

import config

IS_WINDOWS = sys.platform == "win32"
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NEW_CONSOLE = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)

notify: Callable[[str], None] = print  # main.py swaps in the voice so timers can speak
_last_results: list[Path] = []         # files from the last find_files, so "open number 2" works


# ----------------------------------------------------------------- registry

@dataclass
class Tool:
    name: str
    description: str
    params: dict
    required: list
    func: Callable[..., str]
    confirm: Optional[Callable[[dict], Optional[str]]] = None  # returns a yes/no question, or None


class Registry:
    def __init__(self) -> None:
        self.tools: dict[str, Tool] = {}

    def tool(self, description: str, params: dict | None = None, required: list | None = None,
             confirm: Callable[[dict], Optional[str]] | None = None):
        def decorator(func):
            self.tools[func.__name__] = Tool(func.__name__, description, params or {},
                                             required or [], func, confirm)
            return func
        return decorator

    def names(self) -> set[str]:
        return set(self.tools)

    def schemas(self) -> list[dict]:
        return [{"type": "function", "function": {
                    "name": t.name, "description": t.description,
                    "parameters": {"type": "object", "properties": t.params, "required": t.required}}}
                for t in self.tools.values()]

    def run(self, name: str, args, ask: Callable[[str], bool]) -> str:
        tool = self.tools.get(name)
        if tool is None:
            return f"Error: there is no tool called {name}."
        args = {k: v for k, v in args.items() if k in tool.params} if isinstance(args, Mapping) else {}
        missing = [p for p in tool.required if p not in args]
        if missing:
            return f"Error: missing {', '.join(missing)}."
        for key, value in args.items():
            schema = tool.params[key]
            kind = schema.get("type")
            valid = {"string": isinstance(value, str), "boolean": isinstance(value, bool),
                     "integer": isinstance(value, int) and not isinstance(value, bool),
                     "number": isinstance(value, (int, float)) and not isinstance(value, bool)
                               and math.isfinite(value)}
            if kind in valid and not valid[kind]:
                return f"Error: {key} must be a {kind}."
            if "enum" in schema and value not in schema["enum"]:
                return f"Error: invalid {key}; choose one of {schema['enum']}."
        try:
            if tool.confirm and config.CONFIRM_DANGEROUS:
                question = tool.confirm(args)
                if question and not ask(question):
                    return "The user said no, so nothing was done."
            return str(tool.func(**args))[:2000]
        except Exception as e:  # report errors to the LLM instead of crashing
            return f"Error: {e}"


registry = Registry()


# ------------------------------------------------------------------ helpers

def _windows_only() -> None:
    if not IS_WINDOWS:
        raise RuntimeError("this tool only works on Windows")


def _best_match(query: str, options) -> str | None:
    """Exact match, then 'contains', then all words present, then fuzzy."""
    q = " ".join(str(query).lower().split())
    keys = list(options)
    if not q or not keys:
        return None
    if q in keys:
        return q
    for test in (lambda k: q in k, lambda k: all(w in k for w in q.split())):
        hits = [k for k in keys if test(k)]
        if hits:
            return min(hits, key=len)
    close = difflib.get_close_matches(q, keys, n=1, cutoff=0.6)
    return close[0] if close else None


def _home_folder(name: str) -> Path:
    """Prefer the OneDrive copy of Desktop/Documents when Windows redirected it there."""
    for base in (Path.home() / "OneDrive", Path.home()):
        if (base / name).exists():
            return base / name
    return Path.home() / name


@lru_cache(maxsize=1)
def installed_apps() -> dict[str, tuple[str, str]]:
    """Start-menu apps as {lower-case name: (display name, AppID)}. Includes Store apps."""
    if not IS_WINDOWS:
        return {}
    script = "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=30,
                             creationflags=NO_WINDOW).stdout.lstrip("\ufeff").strip()
        items = json.loads(out) if out else []
    except Exception as e:
        print(f"[tools] Couldn't read the Start menu: {e}")
        return {}
    if isinstance(items, dict):
        items = [items]
    return {i["Name"].lower(): (i["Name"], i["AppID"]) for i in items if i.get("Name") and i.get("AppID")}


def _running_processes() -> dict[str, str]:
    import psutil
    names: dict[str, str] = {}
    for proc in psutil.process_iter(["name"]):
        exe = proc.info.get("name") or ""
        stem = Path(exe).stem.lower()
        if stem and stem not in config.PROTECTED_PROCESSES:
            names.setdefault(stem, exe)
    return names


def _lookup_command(name: str):
    commands = {k.lower(): (k, v) for k, v in config.CUSTOM_COMMANDS.items()}
    return commands.get(str(name).strip().lower())


def _command_question(args: dict) -> str | None:
    found = _lookup_command(args.get("name", ""))
    if found is None:
        return None  # unknown command: run_command reports the error without running anything
    key, spec = found
    return f"Run {key}?" if spec.get("confirm", True) else None


# -------------------------------------------------------------------- tools

@registry.tool("Open (launch) an app on this PC, e.g. chrome, spotify, vs code, settings, calculator.",
               params={"name": {"type": "string", "description": "The app's name as the user said it"}},
               required=["name"])
def open_app(name: str) -> str:
    _windows_only()
    spoken = str(name).strip()
    target = config.APP_ALIASES.get(spoken.lower(), spoken)
    apps = installed_apps()
    key = _best_match(target, apps)
    if key:
        display, app_id = apps[key]
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{app_id}"])
        return f"Opened {display}."
    if target != spoken:  # an alias pointing at an .exe or URI, e.g. "ms-settings:"
        os.startfile(target)
        return f"Opened {spoken}."
    return f"Couldn't find an app called {spoken} in the Start menu."


@registry.tool("Close a running app by name. The user is asked to confirm first.",
               params={"name": {"type": "string", "description": "The app's name as the user said it"}},
               required=["name"], confirm=lambda a: f"Close {a.get('name')}?")
def close_app(name: str) -> str:
    _windows_only()
    spoken = str(name).strip().lower()
    running = _running_processes()
    key = _best_match(config.PROCESS_ALIASES.get(spoken, spoken), running)
    if not key:
        return f"{name} doesn't seem to be running."
    exe = running[key]
    # No /F: apps get a normal close request, so they can ask to save work.
    result = subprocess.run(["taskkill", "/IM", exe], capture_output=True, text=True, creationflags=NO_WINDOW)
    if result.returncode == 0:
        return f"Asked {exe} to close."
    return f"Couldn't close {exe}: {(result.stderr or result.stdout).strip()[:200]}"


@registry.tool("Open a website (e.g. youtube.com) or search the web in the default browser.",
               params={"target": {"type": "string", "description": "A web address, or what to search for"}},
               required=["target"])
def open_website(target: str) -> str:
    text = str(target).strip()
    if text and " " not in text and "." in text:
        url = text if text.lower().startswith(("http://", "https://")) else "https://" + text
        label = text
    else:
        url = "https://www.google.com/search?q=" + quote_plus(text)
        label = f"a search for {text}"
    if not url.lower().startswith(("http://", "https://")):
        return "Error: only web links are allowed."
    webbrowser.open(url)
    return f"Opened {label} in the browser."


_MEDIA_KEYS = {"play_pause": (0xB3, 1), "next": (0xB0, 1), "previous": (0xB1, 1),
               "mute_toggle": (0xAD, 1), "volume_up": (0xAF, 5), "volume_down": (0xAE, 5)}


@registry.tool("Media and sound keys: play or pause, next or previous track, mute, or nudge volume up or down.",
               params={"action": {"type": "string", "enum": list(_MEDIA_KEYS)}},
               required=["action"])
def media_control(action: str) -> str:
    _windows_only()
    import ctypes
    if action not in _MEDIA_KEYS:
        return f"Error: action must be one of {', '.join(_MEDIA_KEYS)}."
    vk, presses = _MEDIA_KEYS[action]
    for _ in range(presses):
        ctypes.windll.user32.keybd_event(vk, 0, 1, 0)      # key down (extended key)
        ctypes.windll.user32.keybd_event(vk, 0, 1 | 2, 0)  # key up
    return f"Done: {action.replace('_', ' ')}."


@registry.tool("Set the system volume to an exact percentage.",
               params={"level": {"type": "integer", "description": "Volume from 0 to 100"}},
               required=["level"])
def set_volume(level) -> str:
    _windows_only()
    from ctypes import POINTER, cast
    from comtypes import CLSCTX_ALL
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    pct = max(0, min(100, int(float(level))))
    speakers = AudioUtilities.GetSpeakers()
    endpoint = getattr(speakers, "EndpointVolume", None)  # newer pycaw
    if endpoint is None:                                   # older pycaw
        interface = speakers.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
        endpoint = cast(interface, POINTER(IAudioEndpointVolume))
    endpoint.SetMute(0, None)
    endpoint.SetMasterVolumeLevelScalar(pct / 100, None)
    return f"Volume set to {pct} percent."


@registry.tool("Report CPU, memory, battery and GPU usage.")
def system_status() -> str:
    import psutil
    parts = [f"CPU {psutil.cpu_percent(interval=0.5):.0f} percent",
             f"memory {psutil.virtual_memory().percent:.0f} percent used"]
    battery = psutil.sensors_battery()
    if battery:
        parts.append(f"battery {battery.percent:.0f} percent{' and charging' if battery.power_plugged else ''}")
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total,temperature.gpu",
                              "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5,
                             creationflags=NO_WINDOW).stdout.strip().splitlines()[0]
        util, used, total, temp = (x.strip() for x in out.split(","))
        parts.append(f"GPU {util} percent busy using {used} of {total} megabytes, at {temp} degrees")
    except Exception:
        pass  # no NVIDIA GPU or driver tools
    return ", ".join(parts) + "."


_SKIP_DIRS = {"node_modules", ".git", "__pycache__", ".venv", "venv", "appdata"}


def _search_roots() -> list[Path]:
    roots, seen = [], set()
    for folder in config.SEARCH_FOLDERS:
        path = Path(folder)
        if path.exists() and path.resolve() not in seen:
            seen.add(path.resolve())
            roots.append(path)
    return roots


def _iter_files(roots):
    count = 0
    for root in roots:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if not d.startswith((".", "$")) and d.lower() not in _SKIP_DIRS]
            for name in filenames:
                count += 1
                if count > config.MAX_FILES_SCANNED:
                    return
                yield Path(dirpath, name)


@registry.tool("Find files in the user's Desktop, Documents and Downloads whose names contain the keywords. "
               "Use one or two short keywords, optionally a file type like pptx or pdf.",
               params={"query": {"type": "string", "description": "Keywords from the file name, e.g. 'budget xlsx'"}},
               required=["query"])
def find_files(query: str) -> str:
    words = str(query).lower().split()
    if not words:
        return "Error: give me part of the file name."
    roots = _search_roots()
    hits = []
    for path in _iter_files(roots):
        if all(w in path.name.lower() for w in words):
            try:
                hits.append((path.stat().st_mtime, path))
            except OSError:
                pass
    hits.sort(key=lambda h: h[0], reverse=True)
    _last_results[:] = [p for _, p in hits[:5]]
    if not hits:
        where = ", ".join(r.name for r in roots) or "the search folders"
        return f"No files matching '{query}' in {where}."
    lines = [f"{i}. {p.name} (in {p.parent.name}, modified {datetime.datetime.fromtimestamp(t):%d %b %H:%M})"
             for i, (t, p) in enumerate(hits[:5], 1)]
    return (f"Found {len(hits)} match(es), newest first:\n" + "\n".join(lines)
            + "\nTo open one, call open_path with its number.")


_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5}


@registry.tool("Open a file or folder with its default app. Accepts a full path, a folder name like "
               "'downloads' or 'documents', or the number of a result from the last find_files.",
               params={"target": {"type": "string", "description": "Path, folder name, or result number"}},
               required=["target"])
def open_path(target) -> str:
    _windows_only()
    text = str(target).strip().strip('"').rstrip(".")
    folders = {n: _home_folder(n.title()) for n in ("desktop", "documents", "downloads", "pictures", "music", "videos")}
    folders["home"] = Path.home()
    number = int(text) if text.isdigit() else _ORDINALS.get(text.lower())
    if number is not None:
        if not 1 <= number <= len(_last_results):
            return "Error: no search result with that number. Use find_files first."
        path = _last_results[number - 1]
    elif text.lower() in folders:
        path = folders[text.lower()]
    else:
        path = Path(os.path.expandvars(os.path.expanduser(text)))
    if not path.exists():
        return f"Error: {path} doesn't exist."
    if path.is_file() and path.suffix.lower() in config.BLOCKED_OPEN_EXTENSIONS:
        return "Error: for safety I don't open programs or scripts. Use open_app or a custom command."
    os.startfile(str(path))
    return f"Opened {path.name or path}."


@registry.tool("Run one of the user's pre-approved commands by its exact name.",
               params={"name": {"type": "string", "enum": list(config.CUSTOM_COMMANDS),
                                "description": "Name of the command"}},
               required=["name"], confirm=_command_question)
def run_command(name: str) -> str:
    found = _lookup_command(name)
    if found is None:
        return f"Error: no command called '{name}'. Available: {', '.join(config.CUSTOM_COMMANDS)}."
    key, spec = found
    cwd = spec.get("cwd")
    if spec.get("background"):
        subprocess.Popen(spec["cmd"], shell=True, cwd=cwd, creationflags=NEW_CONSOLE)
        return f"Started {key} in a new window."
    result = subprocess.run(spec["cmd"], shell=True, cwd=cwd, capture_output=True, text=True,
                            errors="replace", timeout=spec.get("timeout", 60), creationflags=NO_WINDOW)
    output = ((result.stdout or "") + (result.stderr or "")).strip()
    status = "finished" if result.returncode == 0 else f"failed with code {result.returncode}"
    return f"{key} {status}." + (f" Output (end):\n{output[-1200:]}" if output else "")


@registry.tool("Set a countdown timer or reminder that speaks when it finishes.",
               params={"minutes": {"type": "number", "description": "Length in minutes (0.5 = 30 seconds)"},
                       "label": {"type": "string", "description": "What it's for (optional)"}},
               required=["minutes"])
def set_timer(minutes, label: str = "") -> str:
    mins = float(minutes)
    if not 0 < mins <= 24 * 60:
        return "Error: timers must be between a few seconds and 24 hours."
    what = str(label).strip()

    def ring() -> None:
        if IS_WINDOWS:
            import winsound
            winsound.MessageBeep()
        notify(f"Time's up{': ' + what if what else ''}.")

    timer = threading.Timer(mins * 60, ring)
    timer.daemon = True
    timer.start()
    if mins < 1:
        secs = max(1, round(mins * 60))
        length = f"{secs} second{'' if secs == 1 else 's'}"
    else:
        length = f"{mins:g} minute{'' if mins == 1 else 's'}"
    return f"Timer set for {length}{' for ' + what if what else ''}."


@registry.tool("Save a short note to the user's notes file.",
               params={"text": {"type": "string", "description": "The note"}},
               required=["text"])
def take_note(text: str) -> str:
    path = Path(config.NOTES_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    with path.open("a", encoding="utf-8") as f:
        f.write(f"- {stamp}  {str(text).strip()}\n")
    return f"Saved to {path.name}."


@registry.tool("Read the text currently on the clipboard, e.g. to explain or summarise it.")
def read_clipboard() -> str:
    import pyperclip
    text = pyperclip.paste() or ""
    if not text.strip():
        return "The clipboard is empty or doesn't contain text."
    return "Clipboard text:\n" + text[:3000]
