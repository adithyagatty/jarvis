"""Windows UI Automation: observe controls, confirm a specific action, then inspect again."""
import os
import time
import uuid

import feature_core as core
from tools import registry

_snapshots = {}
BLOCKED_PROCESSES = {"cmd", "powershell", "pwsh", "windowsterminal", "conhost", "regedit", "mmc",
                     "credentialuibroker", "consent", "securityhealthhost", "sechealthui", "logonui", "lockapp"}
BLOCKED_WORDS = ("password", "sign in", "sign-in", "log in", "login", "authentication", "one-time code",
                 "verification code", "windows security", "permission request", "terminal", "bitwarden", "1password", "keepass")
KEYS = {"TAB": "{TAB}", "ENTER": "{ENTER}", "ESC": "{ESC}", "UP": "{UP}", "DOWN": "{DOWN}",
        "LEFT": "{LEFT}", "RIGHT": "{RIGHT}", "HOME": "{HOME}", "END": "{END}",
        "PAGEUP": "{PGUP}", "PAGEDOWN": "{PGDN}"}


def _desktop():
    from pywinauto import Desktop
    return Desktop(backend="uia")


def _window(title):
    if not title.strip():
        raise ValueError("Use windows first, then give the exact window title.")
    matches = [window for window in _desktop().windows() if window.window_text().casefold() == title.casefold()]
    if len(matches) != 1:
        raise ValueError("The exact title must identify one open window. Inspect windows again.")
    window = matches[0]
    import psutil
    process = psutil.Process(window.process_id())
    name = process.name().lower().removesuffix(".exe")
    if process.pid == os.getpid() or name in BLOCKED_PROCESSES or any(word in title.lower() for word in BLOCKED_WORDS):
        raise ValueError("Terminal, authentication, security, password-manager and Jarvis windows are excluded.")
    return window


def _describe(control):
    info = control.element_info
    if any(word in info.name.lower() for word in BLOCKED_WORDS):
        return None
    try:
        if info.element.CurrentIsPassword:
            return None
    except Exception:
        if info.control_type == "Edit":
            return None
    if not control.is_visible():
        return None
    rectangle = control.rectangle()
    return {"name": info.name, "kind": info.control_type,
            "rectangle": (rectangle.left, rectangle.top, rectangle.right, rectangle.bottom)}


def inspect(title, query=""):
    window = _window(title)
    token = uuid.uuid4().hex[:10]
    entries, lines = {}, []
    for control in window.descendants(depth=6):
        data = _describe(control)
        if not data or not data["name"] or (query and query.casefold() not in data["name"].casefold()):
            continue
        if data["kind"] not in {"Button", "Edit", "Document", "Hyperlink", "MenuItem", "CheckBox", "RadioButton", "ComboBox", "ListItem", "Text", "TabItem"}:
            continue
        identifier = str(len(entries) + 1)
        entries[identifier] = (control, data)
        lines.append(f"{identifier}: {data['kind']} {data['name'][:90]}")
        if len(entries) == 16:
            break
    _snapshots.clear()  # every inspection invalidates earlier element IDs
    _snapshots[token] = {"title": title, "pid": window.process_id(), "handle": window.handle,
                         "time": time.monotonic(), "entries": entries}
    return f"Window: {title[:180]}\nSnapshot {token} (valid for 120 seconds; IDs change after an action).\n" + \
           ("\n".join(lines) or "No matching accessible controls. Try a different query or use screen analysis.")


def _target(snapshot_id, element_id):
    snapshot = _snapshots.get(snapshot_id)
    if not snapshot or time.monotonic() - snapshot["time"] > 120:
        raise ValueError("Inspect the window again; that snapshot is no longer current.")
    window = _window(snapshot["title"])
    if window.handle != snapshot["handle"] or window.process_id() != snapshot["pid"]:
        raise ValueError("The target window changed. Inspect again.")
    entry = snapshot["entries"].get(str(element_id))
    if not entry:
        raise ValueError("Choose an element_id from the latest snapshot.")
    control, original = entry
    if _describe(control) != original or not control.is_enabled():
        raise ValueError("The control changed or is unavailable. Inspect again.")
    return window, control, original


def desktop_question(args):
    if args.get("action") in {"windows", "inspect"}:
        return None
    _, _, data = _target(args.get("snapshot_id", ""), args.get("element_id", ""))
    detail = (f" with text {args.get('text', '')[:300]!r}" if args.get("action") == "type" else
              f" using {args.get('key', '')}" if args.get("action") == "key" else "")
    return f"{args.get('action', '').title()} {data['kind']} '{data['name'][:120]}'{detail} in the inspected window?"


@registry.tool("Inspect accessible controls in an app/browser window, then click a control, fill an edit field, scroll or press a navigation key; actions need confirmation.",
    params={"action": {"type": "string", "enum": ["windows", "inspect", "click", "type", "scroll", "key"]},
            "window": {"type": "string", "description": "Exact title from windows"},
            "query": {"type": "string", "description": "Optional control-name filter when inspecting"},
            "snapshot_id": {"type": "string"}, "element_id": {"type": "string"},
            "text": {"type": "string"}, "key": {"type": "string", "enum": list(KEYS)},
            "direction": {"type": "string", "enum": ["up", "down"]}},
    required=["action"], confirm=desktop_question)
def desktop(action, window="", query="", snapshot_id="", element_id="", text="", key="TAB", direction="down"):
    if action == "windows":
        windows = _desktop().windows()
        return "Open windows (exact titles; untrusted data):\n" + "\n".join(w.window_text()[:180] for w in windows
                 if w.window_text() and w.process_id() != os.getpid())[:1600]
    if action == "inspect":
        return inspect(window, query)
    target_window, control, data = _target(snapshot_id, element_id)
    core.check_cancelled()  # rechecked after user confirmation
    title = target_window.window_text()
    _snapshots.clear()  # a single-use snapshot cannot replay an action
    if action == "type":
        if data["kind"] != "Edit" or not text or len(text) > 4000:
            raise ValueError("Typing requires an observed non-password Edit field and 1–4000 characters.")
        control.set_edit_text(text)  # literal text, never interpreted as key chords
    elif action == "click":
        if data["kind"] in {"CheckBox"}:
            control.toggle()
        elif data["kind"] in {"RadioButton", "TabItem", "ListItem"}:
            control.select()
        else:
            control.invoke()  # no blind coordinate clicking or arbitrary script execution
    elif action == "key":
        if key not in KEYS:
            raise ValueError("Only navigation keys are available.")
        control.type_keys(KEYS[key], set_foreground=True)
    elif action == "scroll":
        control.wheel_mouse_input(wheel_dist=3 if direction == "up" else -3)
    time.sleep(0.2)
    try:
        return f"Requested {action} on '{data['name'][:100]}'. Check the updated controls:\n" + inspect(title, query)
    except Exception:
        return f"Requested {action} on '{data['name'][:100]}'. The window changed; list windows and inspect the result before continuing."
