"""Persistent reminders, stable-file/process watchers and quiet PC health alerts."""
import datetime as dt
from pathlib import Path
import threading
import uuid

import config
import feature_core as core
import tools
from tools import registry

_lock = threading.RLock()


def job_question(args):
    return f"Cancel background job {args.get('job_id')}?" if args.get("action") == "cancel" else None


def folder_state(path):
    return {p.name: [p.stat().st_size, p.stat().st_mtime_ns] for p in path.iterdir()
            if p.is_file() and not p.is_symlink() and not p.name.startswith(".")
            and p.suffix.lower() not in {".part", ".tmp", ".crdownload", ".download"}}


@registry.tool("Set persistent dated/daily reminders, watch a folder for completed new files, watch a process finish, manage jobs or PC alerts.",
    params={"action": {"type": "string", "enum": ["remind", "watch_folder", "watch_process", "list", "cancel", "alerts"]},
            "label": {"type": "string"}, "at": {"type": "string", "description": "ISO local date/time or HH:MM for daily reminder"},
            "repeat": {"type": "string", "enum": ["once", "daily"]},
            "path": {"type": "string"}, "process": {"type": "string", "description": "Process name or PID"},
            "job_id": {"type": "string"}, "enabled": {"type": "boolean"}},
    required=["action"], confirm=job_question)
def background(action, label="", at="", repeat="once", path="", process="", job_id="", enabled=True):
    with _lock:
        if action == "list":
            jobs = core.records("jobs")
            return "Background jobs:\n" + ("\n".join(f"{key}: {job['kind']} — {job['label']} — {job['status']}"
                   for key, job in list(jobs.items())[:15]) or "None saved.")
        if action == "cancel":
            job = core.load("jobs", job_id)
            if not job:
                raise ValueError("Unknown job ID.")
            job["status"] = "cancelled"
            core.save("jobs", job_id, job)
            return f"Cancelled job {job_id}."
        if action == "alerts":
            core.save("settings", "pc_alerts", enabled)
            return f"PC health alerts {'enabled' if enabled else 'disabled'}."
        job = {"kind": action, "label": label.strip()[:300] or action.replace("_", " "), "status": "active"}
        if action == "remind":
            current = core.now()
            if repeat == "daily":
                clock = dt.time.fromisoformat(at)
                due = dt.datetime.combine(current.date(), clock, tzinfo=current.tzinfo)
                if due <= current:
                    due += dt.timedelta(days=1)
            else:
                due = dt.datetime.fromisoformat(at)
                if due.tzinfo is None:
                    due = due.replace(tzinfo=current.tzinfo)
                if due <= current:
                    raise ValueError("Choose a future date/time for a one-time reminder.")
            job.update(due=due.isoformat(), repeat=repeat)
        elif action == "watch_folder":
            folder = core.scoped_path(path)
            if not folder.is_dir():
                raise ValueError("Choose a folder to watch.")
            job.update(path=str(folder), seen=folder_state(folder), pending={})
        elif action == "watch_process":
            import psutil
            if process.isdigit():
                selected = psutil.Process(int(process))
            else:
                candidates = [p for p in psutil.process_iter(["name"]) if
                              (p.info["name"] or "").casefold().removesuffix(".exe") == process.casefold().removesuffix(".exe")]
                if len(candidates) != 1:
                    raise ValueError("The process name must match exactly one process; use a PID when several are running.")
                selected = candidates[0]
            job.update(pid=selected.pid, created=selected.create_time())
        else:
            raise ValueError("Unsupported background job.")
        token = uuid.uuid4().hex[:10]
        core.save("jobs", token, job)
        return f"Saved job {token}: {job['label']}. " + (f"Next reminder: {job['due']}. " if "due" in job else "") + \
               "It survives restarts and resumes when Jarvis runs; notifications require Jarvis to be running."


class BackgroundService:
    def __init__(self):
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self._run, name="assistant-background", daemon=True)
        self._alerted = set()
        self._last_health = None

    def start(self):
        self.thread.start()

    def stop(self):
        self.stop_event.set()
        if self.thread.is_alive():
            self.thread.join(timeout=2)

    def _run(self):
        while not self.stop_event.wait(config.BACKGROUND_POLL_SECONDS):
            try:
                self.tick()
            except Exception as error:
                print(f"[background] {type(error).__name__}: {error}")

    def tick(self):
        current = core.now()
        notices = []
        with _lock:
            for key, job in core.records("jobs").items():
                if job["status"] != "active":
                    continue
                try:
                    if job["kind"] == "remind" and dt.datetime.fromisoformat(job["due"]) <= current:
                        notices.append(f"Reminder: {job['label']}.")
                        if job["repeat"] == "daily":
                            due = dt.datetime.fromisoformat(job["due"])
                            while due <= current:
                                due += dt.timedelta(days=1)
                            job["due"] = due.isoformat()
                        else:
                            job["status"] = "completed"
                    elif job["kind"] == "watch_folder":
                        state = folder_state(core.scoped_path(job["path"]))
                        for name, stamp in state.items():
                            if job["seen"].get(name) == stamp:
                                continue
                            if job["pending"].get(name) == stamp:
                                notices.append(f"{job['label']}: file ready, {name}.")
                                job["seen"][name] = stamp
                                job["pending"].pop(name, None)
                            else:
                                job["pending"][name] = stamp
                        job["pending"] = {name: stamp for name, stamp in job["pending"].items() if name in state}
                        job["seen"] = {name: stamp for name, stamp in job["seen"].items() if name in state}
                    elif job["kind"] == "watch_process":
                        import psutil
                        try:
                            process = psutil.Process(job["pid"])
                            running = process.is_running() and process.create_time() == job["created"]
                        except psutil.NoSuchProcess:
                            running = False
                        if not running:
                            notices.append(f"{job['label']}: the watched process finished.")
                            job["status"] = "completed"
                    core.save("jobs", key, job)
                except (OSError, ValueError) as error:
                    job.update(status="needs_attention", error=str(error))
                    core.save("jobs", key, job)
                    notices.append(f"Background job {key} needs attention: {error}")
        for message in notices:
            tools.notify(message)
        if self._last_health is None or (current - self._last_health).total_seconds() >= 60:
            self._last_health = current
            self.health()

    def health(self):
        if not core.load("settings", "pc_alerts", config.PC_ALERTS_ENABLED):
            return
        import psutil
        conditions = {}
        battery = psutil.sensors_battery()
        if battery and not battery.power_plugged and battery.percent <= config.BATTERY_ALERT_PERCENT:
            conditions["battery"] = f"Battery is low: {battery.percent:.0f} percent."
        disk = psutil.disk_usage(config.HOME.anchor)
        if disk.percent >= config.DISK_ALERT_PERCENT:
            conditions["disk"] = f"Your system drive is {disk.percent:.0f} percent full."
        try:
            import subprocess
            output = subprocess.run(["nvidia-smi", "--query-gpu=temperature.gpu", "--format=csv,noheader,nounits"],
                                    capture_output=True, text=True, timeout=3, creationflags=tools.NO_WINDOW)
            temperature = max(float(value) for value in output.stdout.splitlines())
            if temperature >= config.GPU_ALERT_CELSIUS:
                conditions["gpu"] = f"GPU temperature is high: {temperature:.0f} degrees Celsius."
        except (OSError, ValueError, subprocess.TimeoutExpired):
            pass
        for key, message in conditions.items():
            if key not in self._alerted:
                tools.notify(message)
        self._alerted = set(conditions)  # quiet while unchanged; re-arm after recovery
