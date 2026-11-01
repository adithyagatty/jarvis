"""Jarvis settings. Edit this file to customise your assistant."""
from pathlib import Path

HOME = Path.home()

# Local assistant data (preferences, file index, previews, workspaces and job history).
DATA_DIR = Path(__file__).resolve().parent / ".jarvis-data"
LOCAL_TIMEZONE = "Asia/Kolkata"
FILE_ACCESS_ROOTS = [HOME / "Desktop", HOME / "Documents", HOME / "Downloads", HOME / "OneDrive"]
CONTENT_INDEX_MAX_FILES = 2000
CONTENT_INDEX_MAX_CHARS = 100000
CONTENT_INDEX_SECONDS = 20
BACKGROUND_POLL_SECONDS = 5
PC_ALERTS_ENABLED = True
BATTERY_ALERT_PERCENT = 20
DISK_ALERT_PERCENT = 95
GPU_ALERT_CELSIUS = 85
OUTLOOK_CLIENT_ID = ""        # public Microsoft Entra application ID; no client secret is needed
OUTLOOK_TENANT = "common"     # or your Microsoft 365 tenant ID
OUTLOOK_ACCOUNT = ""          # email address, required only when multiple accounts are cached

# --- Brain: local LLM served by Ollama ---------------------------------------
OLLAMA_HOST = "http://localhost:11434"
MODEL = "qwen3.5:4b"         # fits a 6 GB GPU. Fallbacks: "granite4.1:3b", "llama3.2:3b"
CONTEXT_TOKENS = 8192        # room for plans and attachments; lower to 4096 if GPU memory is tight
TEMPERATURE = 0.2
DISABLE_THINKING = True      # thinking mode is slower; simple commands don't need it
MAX_TOOL_STEPS = 16          # total tool executions per request, including retries and checks
HISTORY_TURNS = 4            # how many past exchanges Jarvis remembers
AGENTIC_ENABLED = True       # let the model plan complex requests, execute steps and check results
MAX_PLAN_STEPS = 8
MAX_STEP_ATTEMPTS = 2        # try a different approach after a failed check
AGENT_REQUEST_TIMEOUT = 90   # seconds per model request; Stop prevents subsequent actions

# --- Chat attachments -------------------------------------------------------
MAX_ATTACHMENTS = 5
MAX_IMAGE_ATTACHMENTS = 2
MAX_ATTACHMENT_MB = 20       # per file; files are read, never executed
ATTACHMENT_MAX_CHARS = 120000
ATTACHMENT_PREVIEW_CHARS = 1200
ATTACHMENT_IMAGE_SIZE = 1600

# --- Screen understanding (on request, using local Ollama) --------------------
SCREEN_ANALYSIS_ENABLED = True
VISION_MODEL = MODEL         # must support images; qwen3.5:4b already does
SCREEN_MAX_SIZE = 1280       # maximum image width/height sent to the model; raise for small text
SCREEN_ANALYSIS_TIMEOUT = 120 # seconds; the first image may take longer while the model loads

# --- Wake word (openWakeWord) ------------------------------------------------
WAKE_WORD_MODEL = "hey_jarvis"
WAKE_THRESHOLD = 0.5         # raise (0.6-0.7) if it wakes by accident, lower if it misses you
WAKE_WHISPER_CHECK = True    # also catch "Jarvis" with speech recognition: works with any accent.
                             # Test your voice with: run.bat --wake-test

# --- Speech-to-text (faster-whisper) -----------------------------------------
WHISPER_MODEL = "base.en"    # "small.en" is more accurate but slower
WHISPER_DEVICE = "cpu"       # your i7 handles this and keeps the GPU free for the LLM
WHISPER_COMPUTE_TYPE = "int8"

# --- Microphone --------------------------------------------------------------
SAMPLE_RATE = 16000
MIC_DEVICE = None            # None = Windows default. See: python main.py --list-mics
SPEECH_START_TIMEOUT = 5.0   # seconds to wait for you to start talking after the beep
END_SILENCE = 1.2            # seconds of silence that ends your sentence
MAX_RECORD_SECONDS = 15
MIN_SPEECH_RMS = 300         # sounds quieter than this are never counted as speech
VAD_THRESHOLD = 0.5          # how sure the voice detector must be that a sound is speech (0-1)

# --- Chat window ---------------------------------------------------------------
SHOW_CHAT_WINDOW = True      # after "Hey Jarvis", a window shows what you said, each tool Jarvis runs and
                             # its replies; Jarvis keeps listening until you say "close" or click ✕

# --- Voice reply (built-in Windows voice) ------------------------------------
TTS_RATE = 1                 # -10 (slow) to 10 (fast)
TTS_VOICE_CONTAINS = ""      # e.g. "Zira" or "David"; blank = system default
MAX_SPOKEN_CHARS = 500       # longer replies are printed in full but only partly spoken

# --- Safety ------------------------------------------------------------------
CONFIRM_DANGEROUS = True     # spoken yes/no before closing apps or running "confirm" commands
PROTECTED_PROCESSES = {      # Jarvis will never close these
    "explorer", "svchost", "csrss", "winlogon", "wininit", "lsass", "services", "system",
    "smss", "dwm", "conhost", "fontdrvhost", "registry", "sihost", "taskhostw", "ctfmon",
    "runtimebroker", "searchhost", "startmenuexperiencehost", "shellexperiencehost",
    "python", "pythonw", "ollama", "ollama app",
}
BLOCKED_OPEN_EXTENSIONS = {  # open_path won't launch these directly
    ".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".jse", ".wsf", ".hta", ".msi",
    ".com", ".scr", ".lnk", ".reg", ".jar", ".pif",
    ".py", ".pyw", ".pyc", ".vbe", ".wsh", ".cpl", ".msc", ".application", ".url",
}

# --- Work tracking -----------------------------------------------------------
# While Jarvis runs it notes which app and window is in front (browser tab titles, the file open in
# your code editor...) to build daily work reports. Only titles and times are kept, on this PC.
TRACK_ACTIVITY = True
DAILY_REPORT_TIME = "18:30"  # Jarvis gives you the day's report at this time; None = only when you ask
IDLE_MINUTES = 5             # no keyboard or mouse for this long counts as away (not tracked)
ACTIVITY_PRIVATE = [         # windows whose app or title contains any of these are logged without a title
    "incognito", "inprivate", "private browsing", "password", "bitwarden", "1password", "keepass",
]
ACTIVITY_KEEP_DAYS = 30      # older activity logs are deleted
ACTIVITY_DIR = Path(__file__).resolve().parent / "activity"
REPORTS_DIR = HOME / "Documents" / "Jarvis reports"

# --- Files -------------------------------------------------------------------
SEARCH_FOLDERS = [
    HOME / "Desktop", HOME / "Documents", HOME / "Downloads",
    HOME / "OneDrive" / "Desktop", HOME / "OneDrive" / "Documents",
]
MAX_FILES_SCANNED = 60000
NOTES_FILE = HOME / "Documents" / "jarvis_notes.md"

# --- Apps --------------------------------------------------------------------
# Spoken nickname -> Start-menu name, .exe or URI. Everything else is matched
# against your Start menu automatically, so you only need nicknames here.
APP_ALIASES = {
    "vs code": "Visual Studio Code",
    "vscode": "Visual Studio Code",
    "settings": "ms-settings:",
    "command prompt": "cmd.exe",
    "cmd": "cmd.exe",
    "explorer": "explorer.exe",
    "file explorer": "explorer.exe",
}
# Spoken name -> process name, for closing apps whose .exe has a different name.
PROCESS_ALIASES = {
    "word": "winword",
    "powerpoint": "powerpnt",
    "vs code": "code",
    "edge": "msedge",
    "teams": "ms-teams",
}

# --- Custom commands ---------------------------------------------------------
# The ONLY shell commands Jarvis can run. The LLM picks a name; it can never
# write its own command. "confirm" defaults to True if you leave it out.
CUSTOM_COMMANDS = {
    "lock screen": {"cmd": "rundll32.exe user32.dll,LockWorkStation", "confirm": False},
    "show ip address": {"cmd": "ipconfig", "confirm": False},
    "restart computer": {"cmd": "shutdown /r /t 30", "confirm": True},
    "cancel restart": {"cmd": "shutdown /a", "confirm": False},
    # Examples for your own projects:
    # "start dev server": {"cmd": "npm run dev", "cwd": r"C:\Projects\my-app",
    #                      "background": True, "confirm": False},
    # "git pull": {"cmd": "git pull", "cwd": r"C:\Projects\my-app", "confirm": True},
}
