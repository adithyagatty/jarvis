"""The Jarvis chat window. It opens when you say "Hey Jarvis" (or click the desktop icon) and shows
what you said, every tool Jarvis runs with its result, and Jarvis's replies. You can type to Jarvis
and stop it mid-sentence. It stays open, listening, until you click ✕ or say "close".
Tk runs on its own thread, so every method is safe to call from anywhere."""
import colorsys
import ctypes
import ctypes.wintypes
import datetime
import gc
import math
import queue
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

from attachments import ChatInput, FILE_TYPES, validate_path
import config

WIDTH, HEIGHT, HEADER = 400, 580, 64   # sizes at 100% display scaling
MAX_ALPHA = 1.0                        # fully opaque once faded in
BG, FIELD = (17, 19, 24), (30, 33, 41)
FONT, MONO = "Segoe UI", "Consolas"
PLACEHOLDER = "Type a message…"
HINT_ON = "Always listening · say “close” or click ✕ to stop"
HINT_OFF = "Mic off · Jarvis only reads what you type · click ✕ to close"
NO_ACTIVATE = 0x08000000               # window style: showing or clicking it doesn't steal focus
STATUS = {"listening": "Listening…", "thinking": "Thinking…", "speaking": "Speaking…", "working": "Working…",
          "planning": "Planning…", "checking": "Checking results…"}


def _hex(rgb) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(c))) for c in rgb)


def _mix(rgb, other, amount: float):
    return tuple(a + (b - a) * amount for a, b in zip(rgb, other))


def _hue(h: float, s: float = 0.65, v: float = 1.0):
    return tuple(c * 255 for c in colorsys.hsv_to_rgb(h % 1.0, s, v))


def _shorten(text: str, limit: int) -> str:
    text = (text or "").strip()
    return text if len(text) <= limit else text[:limit].rsplit(" ", 1)[0] + " …"


def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    points = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
              x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return canvas.create_polygon(points, smooth=True, **kw)


class _MonitorInfo(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.wintypes.DWORD), ("rcMonitor", ctypes.wintypes.RECT),
                ("rcWork", ctypes.wintypes.RECT), ("dwFlags", ctypes.wintypes.DWORD)]


def _work_area(x: int, y: int, width: int, height: int) -> tuple[int, int, int, int]:
    """Usable bounds of the nearest monitor, including monitors left/above the primary one."""
    user32 = ctypes.windll.user32
    user32.MonitorFromRect.argtypes = [ctypes.POINTER(ctypes.wintypes.RECT), ctypes.wintypes.DWORD]
    user32.MonitorFromRect.restype = ctypes.wintypes.HANDLE
    user32.GetMonitorInfoW.argtypes = [ctypes.wintypes.HANDLE, ctypes.POINTER(_MonitorInfo)]
    user32.GetMonitorInfoW.restype = ctypes.wintypes.BOOL
    rect = ctypes.wintypes.RECT(x, y, x + width, y + height)
    monitor = user32.MonitorFromRect(ctypes.byref(rect), 2)  # MONITOR_DEFAULTTONEAREST
    info = _MonitorInfo()
    info.cbSize = ctypes.sizeof(info)
    if monitor and user32.GetMonitorInfoW(monitor, ctypes.byref(info)):
        area = info.rcWork
    else:
        area = ctypes.wintypes.RECT()
        if not user32.SystemParametersInfoW(0x30, 0, ctypes.byref(area), 0):
            raise OSError("Couldn't read the screen work area")
    return area.left, area.top, area.right, area.bottom


def _clamp_position(x: int, y: int, width: int, height: int,
                    area: tuple[int, int, int, int]) -> tuple[int, int]:
    """Keep the window inside the work area; oversized windows keep their header reachable."""
    left, top, right, bottom = area
    return max(left, min(x, right - width)), max(top, min(y, bottom - height))


class ChatWindow:
    def __init__(self) -> None:
        self.enabled = config.SHOW_CHAT_WINDOW and sys.platform == "win32"
        self.closed = threading.Event()         # set when you click ✕
        self.stop_speaking = threading.Event()  # set when you click Stop (or press Esc in the message box)
        self.task_cancelled = threading.Event()  # checked between model requests and tool executions
        self.confirming = threading.Event()
        self.mic_on = threading.Event()         # cleared while you've turned the mic off with its button
        self.mic_on.set()
        self._typed: queue.Queue = queue.Queue()
        self._queue: queue.Queue = queue.Queue()
        self._level = 0.0
        self._thread = threading.Thread(target=self._run, name="chat-window", daemon=True)
        if self.enabled:
            self._thread.start()

    def open(self, focus: bool = False) -> None:
        """Shows the window; focus=True also puts the cursor in the message box."""
        self.closed.clear()
        self._put("open", focus)

    def close(self) -> None:
        self._put("close")

    def status(self, state: str, detail: str = "") -> None:
        """state is listening, thinking, working or speaking; detail replaces the default wording."""
        self._put("status", state, detail)

    def add(self, kind: str, text: str) -> None:
        """kind is you, jarvis, tool, result or note."""
        self._put("add", kind, text)

    def level(self, loudness: float) -> None:
        """Mic loudness while listening, so the orb reacts to your voice."""
        self._level = loudness

    def set_mic(self, on: bool) -> None:
        """Turns listening to the microphone on or off, like the mic button in the window."""
        if on:
            self.mic_on.set()
        else:
            self.mic_on.clear()
        self._put("mic")

    def take_message(self, timeout: float = 0.0) -> ChatInput | None:
        """Take a message and its attachments together; never mix files between queued messages."""
        end = time.monotonic() + timeout
        while True:
            try:
                value = self._typed.get(timeout=0.1) if timeout else self._typed.get_nowait()
                return value if isinstance(value, ChatInput) else ChatInput(value)
            except queue.Empty:
                if not timeout or time.monotonic() >= end or self.closed.is_set():
                    return None

    def take_typed(self, timeout: float = 0.0) -> str:
        """Read a confirmation; attachments remain queued for the next ordinary request."""
        message = self.take_message(timeout)
        if message and message.paths:
            self._typed.put(message)
            return ""
        return message.text if message else ""

    def interrupted(self) -> bool:
        """True once you've closed the window or typed a message, so listening should stop."""
        return self.closed.is_set() or not self._typed.empty()

    def agent_event(self, kind: str, name: str, detail) -> None:
        """Agent hook: shows each tool call and its result as it happens."""
        if kind == "plan":
            self._put("plan", detail)
        elif kind == "phase":
            self.status(name)
        elif kind == "tool":
            args = ", ".join(f"{k}={v!r}" for k, v in (detail or {}).items()) if isinstance(detail, dict) else str(detail)
            self.add("tool", f"{name}({args})")
            self.status("working", f"Running {name.replace('_', ' ')}…")
        else:
            self.add("result", str(detail))
            self.status("thinking")

    def shutdown(self) -> None:
        if self.enabled and self._thread.is_alive():
            self._put("quit")
            self._thread.join(timeout=1)

    @contextmanager
    def hidden_for_capture(self):
        """Hide the overlay briefly so screen analysis sees the apps underneath it."""
        if not self.enabled:
            yield
            return
        ready = threading.Event()
        self._put("capture_hide", ready)
        try:
            if not ready.wait(timeout=2):
                raise RuntimeError("The chat window did not respond to the screenshot request")
            time.sleep(0.12)  # let the desktop compositor paint the uncovered app
            yield
        finally:
            self._put("capture_restore")

    def _put(self, *message) -> None:
        if self.enabled:
            self._queue.put(message)

    # ------------------------------------------------------------ Tk thread

    def _run(self) -> None:
        try:
            self._mainloop()
        except Exception as e:  # the window is a nicety; never take Jarvis down with it
            print(f"[chat window] turned off: {e}")
            self.enabled = False
        finally:
            gc.collect()  # free Tk on its own thread; freeing it from another thread errors at exit

    def _mainloop(self) -> None:
        import tkinter as tk
        user32 = ctypes.windll.user32
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)  # sharp text on scaled displays
        except Exception:
            pass
        previous = user32.GetForegroundWindow()

        root = tk.Tk()
        root.title("Jarvis")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.attributes("-alpha", 0.0)
        root.configure(bg=_hex(BG))
        area = _work_area(0, 0, 1, 1)
        s = min(root.winfo_fpixels("1i") / 96, (area[2] - area[0]) / WIDTH,
                (area[3] - area[1]) / HEIGHT)
        w, h, head = int(WIDTH * s), int(HEIGHT * s), int(HEADER * s)
        root.geometry(f"{w}x{h}")
        ui = {"visible": False, "alpha": 0.0, "look": "listening", "level": 0.0, "drag": None,
              "used": False, "placeholder": False, "previous": None, "state": "listening", "detail": "",
              "next_bounds_check": 0.0}

        # header: orb, title, status, Stop (while speaking) and ✕
        header = tk.Canvas(root, width=w, height=head, bg=_hex(BG), highlightthickness=0)
        header.pack(side="top", fill="x")
        header.create_text(int(64 * s), int(25 * s), anchor="w", text="Jarvis", fill="#ffffff",
                           font=(FONT + " Semibold", 12))
        status = header.create_text(int(64 * s), int(45 * s), anchor="w", text="", fill="#9ca3af", font=(FONT, 9))
        close_btn = header.create_text(w - int(28 * s), head // 2, text="✕", fill="#9ca3af",
                                       font=(FONT, 12), tags="close")
        sx2, sy = w - int(88 * s), head // 2
        _round_rect(header, sx2 - int(70 * s), sy - int(13 * s), sx2, sy + int(13 * s), int(13 * s),
                    fill="#3b1d24", outline="", tags="stop", state="hidden")
        header.create_text(sx2 - int(35 * s), sy, text="■  Stop", fill="#fca5a5",
                           font=(FONT + " Semibold", 9), tags="stop", state="hidden")
        header.create_line(0, head - 1, w, head - 1, fill="#262a33")
        mx, my = w - int(64 * s), head // 2

        def draw_mic() -> None:  # a microphone; red with a slash when off
            header.delete("mic")
            on = self.mic_on.is_set()
            colour, thin = ("#9ca3af" if on else "#f87171"), max(1, int(1.6 * s))
            header.create_oval(mx - 15 * s, my - 15 * s, mx + 15 * s, my + 15 * s,
                               fill=_hex(BG) if on else "#3b1d24", outline="", tags="mic")
            _round_rect(header, mx - 4 * s, my - 9 * s, mx + 4 * s, my + 2 * s, 4 * s, fill=colour, outline="", tags="mic")
            header.create_arc(mx - 7 * s, my - 7 * s, mx + 7 * s, my + 5 * s, start=180, extent=180, style="arc",
                              outline=colour, width=thin, tags="mic")
            header.create_line(mx, my + 5 * s, mx, my + 9 * s, fill=colour, width=thin, tags="mic")
            header.create_line(mx - 4 * s, my + 9 * s, mx + 4 * s, my + 9 * s, fill=colour, width=thin, tags="mic")
            if not on:
                header.create_line(mx - 8 * s, my - 9 * s, mx + 8 * s, my + 9 * s, fill=colour,
                                   width=max(2, int(2 * s)), tags="mic")

        draw_mic()

        # bottom: message box, then a hint
        footer = tk.Label(root, text=HINT_ON, bg=_hex(BG), fg="#6b7280", font=(FONT, 8), pady=int(6 * s))
        footer.pack(side="bottom", fill="x")
        box = tk.Frame(root, bg=_hex(FIELD))
        box.pack(side="bottom", fill="x", padx=int(14 * s), pady=(int(6 * s), 0))
        attach_btn = tk.Label(box, text="＋", bg=_hex(FIELD), fg="#a78bfa", font=(FONT, 16),
                              cursor="hand2", padx=int(8 * s))
        attach_btn.pack(side="left")
        entry = tk.Entry(box, bg=_hex(FIELD), fg="#6b7280", insertbackground="#f3f4f6", bd=0, relief="flat",
                         highlightthickness=0, font=(FONT, 10))
        entry.pack(side="left", fill="x", expand=True, padx=(int(12 * s), 0), ipady=int(9 * s))
        send_btn = tk.Label(box, text="➤", bg=_hex(FIELD), fg="#a78bfa", font=(FONT, 12), cursor="hand2",
                            padx=int(10 * s))
        send_btn.pack(side="right")

        attachment_bar = tk.Frame(root, bg=_hex(BG))
        pending_files: list[str] = []
        pending_images = []  # keep thumbnail PhotoImages alive until the message is sent

        # the conversation log
        log = tk.Text(root, bg=_hex(BG), fg="#e5e7eb", bd=0, highlightthickness=0, wrap="word",
                      padx=int(18 * s), pady=int(6 * s), cursor="arrow", insertwidth=0,
                      selectbackground="#374151", state="disabled")
        log.pack(side="top", fill="both", expand=True)
        plan_panel = tk.Frame(root, bg=_hex(FIELD))
        plan_title = tk.Label(plan_panel, text="Task checklist", bg=_hex(FIELD), fg="#c4b5fd",
                              font=(FONT + " Semibold", 9), anchor="w", padx=8, pady=4)
        plan_title.pack(fill="x")
        plan_text = tk.Text(plan_panel, height=5, wrap="word", bg=_hex(FIELD), fg="#d1d5db",
                            bd=0, highlightthickness=0, padx=8, pady=4, font=(FONT, 9), state="disabled")
        plan_text.pack(fill="x")
        for status_name, colour in {"pending": "#9ca3af", "in_progress": "#7dd3fc", "completed": "#86efac",
                                    "blocked": "#fca5a5", "cancelled": "#fbbf24"}.items():
            plan_text.tag_configure(status_name, foreground=colour)

        def draw_plan(steps) -> None:
            if not steps:
                plan_panel.pack_forget()
                return
            plan_panel.pack(side="top", fill="x", padx=int(14 * s), pady=int(6 * s), before=log)
            done = sum(step["status"] == "completed" for step in steps)
            plan_title.configure(text=f"Task checklist · {done}/{len(steps)} checked")
            marks = {"pending": "○", "in_progress": "▶", "completed": "✓", "blocked": "!", "cancelled": "–"}
            plan_text.configure(state="normal")
            plan_text.delete("1.0", "end")
            active_line = "1.0"
            for index, step in enumerate(steps, 1):
                state = step["status"]
                if state == "in_progress":
                    active_line = plan_text.index("end-1c")
                plan_text.insert("end", f"{marks.get(state, '○')} {index}. {step['title']}\n", state)
                if state in {"blocked", "in_progress"} and step.get("detail"):
                    plan_text.insert("end", f"   {_shorten(step['detail'], 150)}\n", state)
            plan_text.configure(state="disabled")
            plan_text.see(active_line)
        styles = {
            "label_you": dict(foreground="#7dd3fc", font=(FONT + " Semibold", 9), spacing1=int(12 * s)),
            "you": dict(foreground="#f3f4f6", font=(FONT, 11)),
            "label_jarvis": dict(foreground="#c4b5fd", font=(FONT + " Semibold", 9), spacing1=int(12 * s)),
            "jarvis": dict(foreground="#e5e7eb", font=(FONT, 11)),
            "tool": dict(foreground="#fbbf24", font=(MONO, 9), spacing1=int(8 * s), lmargin1=int(6 * s),
                         lmargin2=int(24 * s)),
            "result": dict(foreground="#9ca3af", font=(MONO, 9), lmargin1=int(6 * s), lmargin2=int(24 * s)),
            "note": dict(foreground="#6b7280", font=(FONT, 9, "italic"), spacing1=int(8 * s)),
            "divider": dict(foreground="#4b5563", font=(FONT, 8), justify="center", spacing1=int(14 * s),
                            spacing3=int(2 * s)),
        }
        for tag, style in styles.items():
            log.tag_configure(tag, **style)
        root.update()

        hwnd = int(root.wm_frame(), 16)
        user32.SetWindowPos.argtypes = [ctypes.wintypes.HWND, ctypes.wintypes.HWND,
                                       ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                       ctypes.wintypes.UINT]
        user32.SetWindowPos.restype = ctypes.wintypes.BOOL

        def move_window(x: int, y: int) -> None:
            x, y = _clamp_position(x, y, w, h, _work_area(x, y, w, h))
            # Native coordinates also work on monitors with negative origins. Tk's negative
            # geometry offsets instead count from the right/bottom of the screen.
            if (x, y) != (root.winfo_x(), root.winfo_y()):
                user32.SetWindowPos(hwnd, None, x, y, 0, 0, 0x0015)  # no size/z-order/focus change

        move_window(area[2] - w - int(16 * s), area[3] - h - int(16 * s))
        user32.SetWindowRgn(hwnd, ctypes.windll.gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1,
                                                                          int(22 * s), int(22 * s)), True)

        def click_through(on: bool) -> None:  # while hidden, clicks go to the windows underneath
            style = user32.GetWindowLongW(hwnd, -20) | 0x80 | 0x80000 | NO_ACTIVATE  # tool, layered, no-activate
            user32.SetWindowLongW(hwnd, -20, style | 0x20 if on else style & ~0x20)

        click_through(True)
        if previous:
            user32.SetForegroundWindow(previous)  # give focus back to the terminal

        def write(kind: str, text: str) -> None:
            now = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
            log.configure(state="normal")
            if kind in ("you", "jarvis"):
                log.insert("end", f"{'You' if kind == 'you' else 'Jarvis'}  ·  {now}\n", f"label_{kind}")
                log.insert("end", text.strip() + "\n", kind)
            elif kind == "tool":
                log.insert("end", f"⚙  {text}\n", "tool")
            elif kind == "result":
                log.insert("end", f"↳  {_shorten(text, 400)}\n", "result")
            elif kind == "divider":
                log.insert("end", f"{text}\n", "divider")
            else:
                log.insert("end", f"{text}\n", "note")
            log.configure(state="disabled")
            log.see("end")

        def placeholder(show: bool) -> None:
            if show and not entry.get():
                entry.insert(0, PLACEHOLDER)
                entry.configure(fg="#6b7280")
                ui["placeholder"] = True
            elif not show and ui["placeholder"]:
                entry.delete(0, "end")
                entry.configure(fg="#f3f4f6")
                ui["placeholder"] = False

        def focus_input(_event=None) -> None:
            """Typing needs keyboard focus, so let the window take it for as long as you're typing."""
            foreground = user32.GetForegroundWindow()
            if foreground != hwnd:
                ui["previous"] = foreground
            user32.SetWindowLongW(hwnd, -20, user32.GetWindowLongW(hwnd, -20) & ~NO_ACTIVATE)
            # Windows only lets the active app hand over focus, so share its input queue for a moment
            other, mine = user32.GetWindowThreadProcessId(foreground, None), ctypes.windll.kernel32.GetCurrentThreadId()
            attached = other != mine and user32.AttachThreadInput(other, mine, True)
            user32.SetForegroundWindow(hwnd)
            if attached:
                user32.AttachThreadInput(other, mine, False)
            entry.focus_force()

        def leave_input(_event=None) -> None:
            user32.SetWindowLongW(hwnd, -20, user32.GetWindowLongW(hwnd, -20) | NO_ACTIVATE)
            placeholder(True)

        def give_focus_back() -> None:
            if user32.GetForegroundWindow() == hwnd and ui["previous"]:
                user32.SetForegroundWindow(ui["previous"])
            leave_input()

        def send(_event=None) -> str:
            text = "" if ui["placeholder"] else entry.get().strip()
            if text or pending_files:
                entry.delete(0, "end")
                if not self.confirming.is_set() or pending_files:
                    self.task_cancelled.set()  # stop the previous task before handling this message
                self._typed.put(ChatInput(text, tuple(pending_files)))
                pending_files.clear()
                draw_attachments()
            return "break"

        def draw_attachments() -> None:
            from PIL import Image, ImageTk
            for child in attachment_bar.winfo_children():
                child.destroy()
            pending_images.clear()
            if not pending_files:
                attachment_bar.pack_forget()
                return
            attachment_bar.pack(side="bottom", fill="x", padx=int(14 * s), pady=(int(5 * s), 0))
            for filename in pending_files:
                row = tk.Frame(attachment_bar, bg=_hex(FIELD))
                row.pack(fill="x", pady=1)
                try:
                    with Image.open(filename) as image:
                        image.thumbnail((24, 24))
                        thumbnail = ImageTk.PhotoImage(image.copy(), master=root)
                    pending_images.append(thumbnail)
                    tk.Label(row, image=thumbnail, bg=_hex(FIELD)).pack(side="left", padx=4)
                except (OSError, ValueError):
                    pass
                tk.Label(row, text=_shorten(Path(filename).name, 40), bg=_hex(FIELD), fg="#d1d5db",
                         font=(FONT, 8), anchor="w").pack(side="left", fill="x", expand=True, padx=4)

                def remove(path=filename):
                    pending_files.remove(path)
                    draw_attachments()

                tk.Button(row, text="×", command=remove, bg=_hex(FIELD), fg="#9ca3af", bd=0,
                          cursor="hand2").pack(side="right", padx=4)

        def attach_files(_event=None) -> str:
            from tkinter import filedialog
            focus_input()
            filenames = filedialog.askopenfilenames(parent=root, title="Attach images or files to Jarvis",
                                                    filetypes=FILE_TYPES)
            for filename in filenames:
                if len(pending_files) >= config.MAX_ATTACHMENTS:
                    write("note", f"Attach at most {config.MAX_ATTACHMENTS} files per message.")
                    break
                try:
                    path = str(validate_path(filename))
                    if path not in pending_files:
                        pending_files.append(path)
                except (ValueError, OSError) as error:
                    write("note", str(error))
            draw_attachments()
            entry.focus_force()
            return "break"

        def show_status() -> None:
            state, muted = ui["state"], not self.mic_on.is_set()
            if state == "listening" and muted:
                header.itemconfigure(status, text="Mic off · type to Jarvis")
                ui["look"] = "muted"
            else:
                header.itemconfigure(status, text=ui["detail"] or STATUS.get(state, ""))
                ui["look"] = state
            busy = state in {"speaking", "thinking", "planning", "checking", "working"}
            header.itemconfigure("stop", state="normal" if busy else "hidden")
            footer.configure(text=HINT_OFF if muted else HINT_ON)

        def toggle_mic(_event=None) -> str:
            if self.mic_on.is_set():
                self.mic_on.clear()
            else:
                self.mic_on.set()
            draw_mic()
            show_status()
            return "break"

        def on_stop(_event=None) -> str:
            self.stop_speaking.set()
            self.task_cancelled.set()
            header.itemconfigure(status, text="Stopping after current operation…")
            return "break"

        def on_close(_event=None) -> str:
            self.task_cancelled.set()
            self.closed.set()
            ui["visible"] = False
            give_focus_back()
            return "break"

        def press(event) -> None:
            if {"close", "stop", "mic"} & set(header.gettags("current")):
                return
            ui["drag"] = (event.x_root - root.winfo_x(), event.y_root - root.winfo_y())

        def drag(event) -> None:
            if ui["drag"]:
                dx, dy = ui["drag"]
                move_window(event.x_root - dx, event.y_root - dy)

        header.tag_bind("close", "<Button-1>", on_close)
        header.tag_bind("close", "<Enter>", lambda e: header.itemconfigure(close_btn, fill="#ffffff"))
        header.tag_bind("close", "<Leave>", lambda e: header.itemconfigure(close_btn, fill="#9ca3af"))
        header.tag_bind("stop", "<Button-1>", on_stop)
        header.tag_bind("mic", "<Button-1>", toggle_mic)
        header.bind("<ButtonPress-1>", press)
        header.bind("<B1-Motion>", drag)
        header.bind("<ButtonRelease-1>", lambda e: ui.update(drag=None))
        entry.bind("<Button-1>", focus_input, add="+")
        entry.bind("<FocusIn>", lambda e: placeholder(False))
        entry.bind("<FocusOut>", leave_input)
        entry.bind("<Return>", send)
        entry.bind("<Escape>", on_stop)
        entry.bind("<Control-o>", attach_files)
        attach_btn.bind("<Button-1>", attach_files)
        send_btn.bind("<Button-1>", send)
        placeholder(True)

        def tick() -> None:
            while not self._queue.empty():
                op, *args = self._queue.get_nowait()
                if op == "quit":
                    root.destroy()
                    return
                if op == "capture_hide":
                    root.withdraw()
                    root.update_idletasks()
                    args[0].set()
                elif op == "capture_restore":
                    root.deiconify()
                elif op == "open":
                    move_window(root.winfo_x(), root.winfo_y())
                    if ui["used"]:
                        now = datetime.datetime.now().strftime("%I:%M %p").lstrip("0")
                        write("divider", f"New conversation  ·  {now}")
                    ui.update(visible=True, used=True, state="listening", detail="")
                    show_status()
                    click_through(False)
                    if args[0]:
                        root.after(80, focus_input)
                elif op == "close":
                    ui["visible"] = False
                    give_focus_back()
                elif op == "status":
                    ui["state"], ui["detail"] = args
                    self._level = 0.0
                    show_status()
                elif op == "mic":
                    draw_mic()
                    show_status()
                elif op == "add":
                    write(*args)
                elif op == "plan":
                    draw_plan(args[0])
            target = MAX_ALPHA if ui["visible"] else 0.0
            if ui["alpha"] != target:
                alpha = ui["alpha"]
                ui["alpha"] = target if abs(target - alpha) < 0.03 else alpha + (target - alpha) * 0.35
                root.attributes("-alpha", ui["alpha"])
                if ui["alpha"] == 0.0:
                    click_through(True)
            if ui["alpha"] > 0:
                now = time.monotonic()
                if not ui["drag"] and now >= ui["next_bounds_check"]:
                    move_window(root.winfo_x(), root.winfo_y())
                    ui["next_bounds_check"] = now + 1.0  # recover after monitor/resolution changes
                ui["level"] = ui["level"] * 0.6 + 0.4 * min(1.0, max(0.0, (self._level - 500) / 4500))
                _draw_orb(header, ui["look"], ui["level"], 34 * s, head / 2, 12 * s, s)
            root.after(33, tick)

        root.after(33, tick)
        root.mainloop()


def _draw_orb(canvas, look: str, level: float, cx: float, cy: float, r: float, scale: float) -> None:
    canvas.delete("orb")
    t = time.monotonic()
    hue = 0.70 + 0.12 * math.sin(t * 0.5)  # drifts between blue and purple; blobs add cyan and pink

    def circle(radius: float, rgb) -> None:
        canvas.create_oval(cx - radius, cy - radius, cx + radius, cy + radius, fill=_hex(rgb), outline="", tags="orb")

    if look == "muted":  # a still, grey orb: not listening
        circle(r * 0.9, (52, 56, 66))
        circle(r * 0.55, (88, 93, 106))
        return
    if look in ("thinking", "working", "planning", "checking"):  # spinning rings while busy
        circle(r * 0.5, _mix(_hue(hue), BG, 0.6))
        for ring, (speed, extent, shift) in enumerate(((280, 110, 0.0), (-200, 80, 0.2))):
            radius = r * (1.15 - 0.35 * ring)
            for half in (0, 180):
                canvas.create_arc(cx - radius, cy - radius, cx + radius, cy + radius,
                                  start=(t * speed + half) % 360, extent=extent, style="arc",
                                  outline=_hex(_hue(hue + shift)), width=max(2, int(2.5 * scale)), tags="orb")
        return
    # listening follows your voice; speaking gets a talking rhythm
    energy = level if look == "listening" else 0.25 + 0.35 * abs(math.sin(t * 7.0) * math.sin(t * 2.3))
    for layer in range(4):  # soft glow: big and dim outside, small and bright inside
        radius = r * (0.75 + 0.5 * energy + 0.05 * math.sin(t * 3 + layer)) * (1.45 - 0.15 * layer)
        circle(radius, _mix(_hue(hue + 0.05 * layer), BG, 0.82 - 0.17 * layer))
    for blob in range(3):  # coloured blobs swirling in the middle
        angle = t * (1.6 + energy * 3) + blob * 2 * math.pi / 3
        spread = r * 0.25 * (1 + energy)
        bx, by = cx + spread * math.cos(angle), cy + spread * math.sin(angle)
        radius = r * 0.42 * (1 + 0.3 * energy)
        canvas.create_oval(bx - radius, by - radius, bx + radius, by + radius,
                           fill=_hex(_hue(hue + 0.16 * (blob - 1), 0.6)), outline="", tags="orb")
    circle(r * 0.16, _mix((255, 255, 255), _hue(hue), 0.25))
