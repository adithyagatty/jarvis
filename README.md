<div align="center">

```
     ██╗ █████╗ ██████╗ ██╗   ██╗██╗███████╗
     ██║██╔══██╗██╔══██╗██║   ██║██║██╔════╝
     ██║███████║██████╔╝██║   ██║██║███████╗
██   ██║██╔══██║██╔══██╗╚██╗ ██╔╝██║╚════██║
╚█████╔╝██║  ██║██║  ██║ ╚████╔╝ ██║███████║
 ╚════╝ ╚═╝  ╚═╝╚═╝  ╚═╝  ╚═══╝  ╚═╝╚══════╝
```

### A voice assistant that lives on your PC, not in the cloud.

Say **"Hey Jarvis"**. A 4-billion-parameter model running on your own GPU plans the job, runs it, and checks its own work.

![Windows 11](https://img.shields.io/badge/Windows-11-0078D6?logo=windows&logoColor=white)
![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?logo=python&logoColor=white)
![Ollama](https://img.shields.io/badge/LLM-Ollama%20%C2%B7%20qwen3.5%3A4b-000000)
![GPU](https://img.shields.io/badge/VRAM-6%20GB%20is%20enough-76B900?logo=nvidia&logoColor=white)
![Local first](https://img.shields.io/badge/local--first-no%20cloud%20LLM-2ea44f)

</div>

---

## ✨ A taste

```text
You     ▸ "Hey Jarvis, check my CPU, then save a note with the number."

Jarvis  ▸ ☑ Check CPU usage     system_status  → CPU 12 percent, memory 54 percent used.
          ☑ Save the note       take_note      → Saved to jarvis_notes.md   (re-read from the file to confirm)
          🔊 "CPU is at 12 percent and I've saved that to your notes."

You     ▸ "Close Spotify."
Jarvis  ▸ 🔊 "Close spotify? Say yes or no."
You     ▸ "Yes."
Jarvis  ▸ 🔊 "Done, Spotify is closing."
```

<sub>Numbers are illustrative. The checklist, the confirmation question and the re-read of the notes file are real behaviour.</sub>

## 🧭 Why Jarvis is different

| | |
|---|---|
| 🏠 **Local by design** | Speech recognition, the LLM, vision and your activity logs all stay on your machine. Attachments and screenshots are refused unless Ollama is on `localhost`. |
| 🪶 **Tiny brain, big manners** | A 4B model fits a 6 GB GPU because speech models run on the CPU. Tools are kept few and well described, because small models pick tools by reading them. |
| 🧾 **Plans, then proves it** | Multi-part requests become a checklist. Each step is checked against real tool results before it is ticked. A launch is never treated as proof that work was done. |
| 🛡️ **Safe by construction** | The model cannot write shell commands, force-kill apps or launch scripts. Risky actions need a spoken or typed "yes". |

---

## 🗺️ The big picture

```mermaid
flowchart LR
    MIC(["🎤 Microphone"]) --> VAD["Silero VAD<br/>speech or just noise?"]
    VAD --> WAKE{"'Hey Jarvis'?<br/>openWakeWord + Whisper check"}
    WAKE -- no --> VAD
    WAKE -- yes --> BEEP["🔔 Beep<br/>chat window opens"]
    BEEP --> STT["faster-whisper<br/>speech to text"]
    STT --> BRAIN["🧠 Agent<br/>Qwen3.5 4B via Ollama"]
    BRAIN <--> TOOLS["🛠️ 15 tools<br/>apps · files · volume · screen · reports"]
    BRAIN --> TTS["🔊 Windows voice"]
    TTS --> SPK(["Speaker"])

    classDef io fill:#e8f1ff,stroke:#3b82f6,color:#111
    classDef core fill:#fff4d6,stroke:#d99a00,color:#111
    class MIC,SPK io
    class BRAIN,TOOLS core
```

### Who runs where

The speech models live on the CPU so the whole GPU belongs to the LLM.

```mermaid
flowchart LR
    subgraph CPU["💻 CPU"]
        direction TB
        A["Silero VAD"]
        B["openWakeWord"]
        C["faster-whisper base.en<br/>int8"]
    end
    subgraph GPU["🎮 GPU, about 6 GB of VRAM"]
        direction TB
        D["qwen3.5:4b<br/>planning · tool calls · checks · screen reading"]
    end
    CPU -- "transcribed text" --> GPU
    GPU -- "reply text" --> V["🔊 Windows SAPI voice"]

    classDef cpu fill:#e8f1ff,stroke:#3b82f6,color:#111
    classDef gpu fill:#e6f7e6,stroke:#2ea043,color:#111
    class A,B,C cpu
    class D gpu
```

---

## 🎙️ One request, end to end

```mermaid
sequenceDiagram
    autonumber
    actor You
    participant Ears as Mic + wake word
    participant Whisper as faster-whisper
    participant Agent as Agent + Qwen3.5 4B
    participant Tool as close_app
    participant Voice as Windows voice

    You->>Ears: "Hey Jarvis"
    Ears-->>You: beep, chat window opens
    You->>Whisper: "close Spotify"
    Whisper->>Agent: text
    Agent->>Tool: close_app(name="spotify")
    Tool->>Voice: "Close spotify? Say yes or no."
    Voice-->>You: speaks the question
    You->>Tool: "yes"
    Tool->>Tool: taskkill without /F, so the app can ask to save work
    Tool-->>Agent: "Asked Spotify.exe to close."
    Agent->>Voice: "Done, Spotify is closing."
    Voice-->>You: speaks the reply
```

You can also say it in one breath, "Hey Jarvis, open notepad", or type into the chat window instead of talking.

---

## 🧠 The brain: plan → act → check

Simple commands go straight to a tool. Anything multi-part gets a checklist, and each step has to *prove* it worked.

```mermaid
flowchart TD
    REQ(["Your request<br/>plus any attachments"]) --> PLAN{"Needs a plan?<br/>schema-constrained JSON"}
    PLAN -- "no: one simple command" --> DIRECT["Call tools and answer"]
    DIRECT --> REPLY
    PLAN -- "yes: up to 8 steps" --> STEP["Next step<br/>only that step's tools are allowed"]
    STEP --> ACT["Call tools<br/>16 tool runs per request, max"]
    ACT --> CHECK{"Independent check<br/>tool-free model + direct file checks"}
    CHECK -- passed --> MORE{"More steps?"}
    MORE -- yes --> STEP
    MORE -- no --> RECAP["Spoken recap<br/>two or three sentences"]
    CHECK -- "retry, one more attempt" --> STEP
    CHECK -- blocked --> HALT["Stop and explain<br/>later steps marked blocked"]
    RECAP --> REPLY(["🔊 Reply"])
    HALT --> REPLY

    classDef ok fill:#e6f7e6,stroke:#2ea043,color:#111
    classDef bad fill:#ffe9e9,stroke:#d1242f,color:#111
    class RECAP ok
    class HALT bad
```

Every checklist step moves through these states, and the chat window shows each one live:

```mermaid
stateDiagram-v2
    [*] --> pending
    pending --> in_progress: step starts
    in_progress --> in_progress: check says retry
    in_progress --> completed: check passed
    in_progress --> blocked: blocked verdict or retries used up
    pending --> blocked: an earlier step blocked
    pending --> cancelled: you pressed Stop
    in_progress --> cancelled: you pressed Stop
    completed --> [*]
    blocked --> [*]
    cancelled --> [*]
```

**Guard rails inside the loop**

- A step may only call the tools the plan assigned to it, so a later step cannot run early.
- A successful side effect is never repeated: duplicate calls inside a step are answered from cache.
- Saying **no** to a confirmation stops the task and is never retried.
- **■ Stop**, **Esc**, closing the chat, or sending a new message cancels further actions. A request already in flight may finish first, and completed actions are not undone.
- The verifier cannot call tools. Notes are re-read from the actual notes file, not trusted from a "success" message.

---

## 🛠️ What Jarvis can do

| | Tool | Try saying |
|---|---|---|
| 🚀 **Apps & web** | `open_app` | "open VS Code" · any Start-menu app, including Store apps |
| | `close_app` ⚠️ | "close Spotify" · asks first, closes politely |
| | `open_website` | "open youtube.com" · "search for gold price" |
| 🔊 **Sound** | `media_control` | "pause" · "next track" · "mute" |
| | `set_volume` | "set volume to 30" |
| 💻 **Your PC** | `system_status` | "what's my battery at?" · CPU, memory, battery, GPU |
| | `run_command` ⚠️ | "lock the screen" · only commands you pre-approved |
| | `set_timer` | "timer for 10 minutes" · speaks when it rings |
| 📁 **Files & notes** | `find_files` | "find my budget spreadsheet" |
| | `open_path` | "open the second one" · refuses programs and scripts |
| | `take_note` | "note that the invoice is due Friday" |
| | `read_clipboard` | "explain what's on my clipboard" |
| 👁️ **Eyes** | `analyze_screen` | "what's on my screen?" · "explain this error" |
| | `read_attachment` | reads sections of files you attach in the chat |
| 📊 **Your day** | `work_report` | "what did I work on today?" |

⚠️ = asks for a spoken or typed **yes** first (for `run_command`, unless the command is marked `"confirm": False`).

Anything else you ask is answered in a sentence or two.

### 📎 Attachments

Click **＋** beside the message box or press **Ctrl+O**.

| | |
|---|---|
| **Types** | PNG · JPEG · WebP · BMP · GIF · TIFF images, text and code files, CSV/TSV/JSON, PDF, DOCX, XLSX |
| **Limits** | 5 files per message (at most 2 images), 20 MB each, text extraction stops at 120,000 characters and says so |
| **How they're read** | As data only: never executed, never opened in Word or Excel. Spreadsheet formulas are shown as text, not recalculated. Scanned PDFs need OCR elsewhere |
| **Big files** | Previewed first, then read in sections with `read_attachment`. Jarvis must not claim to have read sections it hasn't seen |
| **Lifetime** | Available for their own message only. Attach again for a follow-up |
| **Privacy** | Sent only to a loopback Ollama. Originals are not copied into the project |

Try: *"Compare these two documents and summarize their differences."* · *"Read this screenshot and explain the error."*

### 👁️ Screen understanding

```mermaid
flowchart LR
    Q["'What's on my screen?'"] --> H["Chat window hides itself<br/>for a moment"]
    H --> S["📸 One screenshot<br/>primary monitor by default"]
    S --> R["Shrunk to 1280 px max<br/>kept in memory only"]
    R --> V["Local vision model<br/>qwen3.5:4b"]
    V --> A["Two to four spoken sentences"]
```

On demand only: no continuous watching, and no clicking or typing. Say "all monitors" to include every display. Small text is hard to read, so maximise the window or raise `SCREEN_MAX_SIZE`.

---

## 📊 Work reports

While Jarvis runs it notes which window is in front, and turns the log into a daily report.

```mermaid
flowchart LR
    W["Foreground window<br/>sampled every 5 s"] --> I{"Away or locked?"}
    I -- yes --> SKIP["Not counted"]
    I -- no --> P{"Private window or<br/>password manager?"}
    P -- yes --> T["Logged without a title"]
    P -- no --> L["activity/DATE.jsonl<br/>app · title · seconds"]
    T --> L
    L --> SUM["Totals by category, project,<br/>file, search and page"]
    SUM --> LLM["Local LLM writes a short,<br/>friendly summary"]
    LLM --> HTML["📄 HTML report saved in your<br/>Documents under Jarvis reports"]
    HTML --> SAY["Opened in your browser,<br/>spoken at 18:30 or on request"]
```

- Ask *"what did I work on today?"*, *"how long did I code yesterday?"* or *"give me my report for Friday"*.
- Categories: Coding · Research & browsing · AI assistants · Communication · Documents · Entertainment · Other.
- **Privacy:** no keystrokes, screenshots or page contents. Only app names, window titles and times, kept in `activity/` for `ACTIVITY_KEEP_DAYS` (30). Incognito/InPrivate windows and password managers are logged without a title.
- Tracking only happens while Jarvis is running, so start it when you begin work (the desktop icon). `TRACK_ACTIVITY = False` turns it off.

---

## 🪟 The chat window

After you say "Hey Jarvis" a window opens at the bottom right with an animated orb, the checklist, every tool call with its result, and the conversation. Jarvis keeps listening until you say **"close"** or **"goodbye"**, or click ✕.

```mermaid
stateDiagram-v2
    [*] --> Listening
    Listening --> Thinking: you stop talking
    Thinking --> Planning: request received
    Planning --> Thinking: plan ready
    Thinking --> Working: model calls a tool
    Working --> Thinking: result comes back
    Thinking --> Checking: step finished
    Checking --> Thinking: next step
    Thinking --> Speaking: final reply
    Checking --> Speaking: recap
    Speaking --> Listening: reply done or Stop
```

<sub>Simplified. These are the six status words the window shows.</sub>

| Control | What it does |
|---|---|
| **Type in the box** | Same as talking. Typing a message also interrupts listening |
| 🎙️ **Mic button** | Mic off: Jarvis ignores all sound (videos, other people) and only reads what you type. Waking Jarvis by voice again turns it back on |
| **■ Stop** · **Esc** · new message | Cuts Jarvis off mid-sentence and cancels further task actions |
| **＋** · **Ctrl+O** | Attach files |
| **Drag the header** | Move the window |

---

## 🚀 Quick start

**You need:** Windows 11 · [Python 3.11](https://www.python.org/downloads/) (tick *Add python.exe to PATH*) · [Ollama](https://ollama.com/download) · an NVIDIA GPU with about 6 GB VRAM (CPU-only works, just slower) · a microphone (a headset stops Jarvis hearing itself).

```bat
setup.bat            :: venv, packages, wake-word + speech + LLM models (about 3-4 GB), desktop icon
run.bat --text       :: first test: type "open notepad", "what's my battery at", "set volume to 30"
run.bat              :: voice mode: wait for "Jarvis online", say "Hey Jarvis", wait for the beep
```

| Flag | What it does |
|---|---|
| *(none)* | Voice mode with the **"Hey Jarvis"** wake word |
| `--open` | Voice mode with the chat already open (what the desktop icon uses) |
| `--text` | Type instead of talking |
| `--push-to-talk` | Press Enter to talk instead of using the wake word |
| `--wake-test` | Shows what Jarvis heard for each phrase and whether it would wake |
| `--list-mics` | Lists microphones (then set `MIC_DEVICE` in `config.py`) |

Setup also adds a **Jarvis** icon to your desktop. Double-click to start with the chat open; if Jarvis is already running it just opens the chat. Recreate it with `.venv\Scripts\python.exe desktop_shortcut.py`. Only one Jarvis listens at a time. Press **Ctrl+C** in the terminal to quit completely.

<details>
<summary><b>⚙️ Settings cheat sheet (<code>config.py</code>)</b></summary>

| Setting | What it does |
|---|---|
| `MODEL`, `OLLAMA_HOST` | Which Ollama model is the brain (fallbacks: `granite4.1:3b`, `llama3.2:3b`) and where it runs |
| `CONTEXT_TOKENS` | 8192 by default for plans and attachments. Lower to 4096 if GPU memory is tight |
| `AGENTIC_ENABLED`, `MAX_PLAN_STEPS`, `MAX_TOOL_STEPS`, `MAX_STEP_ATTEMPTS` | Planning on/off, and the limits: 8 steps, 16 tool runs, 2 attempts per step |
| `HISTORY_TURNS` | How many past exchanges Jarvis remembers (4) |
| `APP_ALIASES`, `PROCESS_ALIASES` | Nicknames for opening apps ("vs code") and for closing apps whose `.exe` is named differently |
| `CUSTOM_COMMANDS` | The **only** shell commands Jarvis may run. `"confirm"` defaults to true |
| `SEARCH_FOLDERS`, `NOTES_FILE` | Where `find_files` looks, and where notes are saved |
| `WAKE_THRESHOLD`, `WAKE_WHISPER_CHECK` | Wake-word sensitivity, and the speech-recognition check that handles any accent |
| `VAD_THRESHOLD`, `MIN_SPEECH_RMS`, `END_SILENCE` | Microphone tuning |
| `WHISPER_MODEL`, `WHISPER_DEVICE` | `base.en` on the CPU by default. `small.en` is more accurate but slower |
| `TTS_VOICE_CONTAINS`, `TTS_RATE`, `MAX_SPOKEN_CHARS` | Which Windows voice, how fast, and how much of a long reply is spoken (500) |
| `SHOW_CHAT_WINDOW` | The chat overlay |
| `MAX_ATTACHMENTS`, `MAX_ATTACHMENT_MB`, `ATTACHMENT_MAX_CHARS` | Attachment limits |
| `SCREEN_ANALYSIS_ENABLED`, `VISION_MODEL`, `SCREEN_MAX_SIZE` | Screen reading on/off, which local vision model, image size |
| `TRACK_ACTIVITY`, `DAILY_REPORT_TIME`, `IDLE_MINUTES` | Work tracking on/off, when the end-of-day report arrives (`None` = only when asked), what counts as away |
| `ACTIVITY_PRIVATE`, `ACTIVITY_KEEP_DAYS` | Windows logged without a title, and how long logs are kept |
| `CONFIRM_DANGEROUS`, `PROTECTED_PROCESSES`, `BLOCKED_OPEN_EXTENSIONS` | The safety rails below |

</details>

<details>
<summary><b>🩹 Troubleshooting</b></summary>

| Symptom | Try this |
|---|---|
| "I can't reach Ollama" | Start the Ollama app (tray icon) or run `ollama serve` |
| Slow replies | Run `ollama ps`: the PROCESSOR column should say 100% GPU. Close GPU-heavy apps, or lower `CONTEXT_TOKENS` to 4096 |
| Wakes up randomly | Raise `WAKE_THRESHOLD` to 0.6–0.7 |
| Never wakes | Run `run.bat --wake-test`, keep `WAKE_WHISPER_CHECK = True`, check the mic with `--list-mics` |
| Cuts you off mid-sentence | Raise `END_SILENCE` (default 1.2) |
| Never stops recording | Raise `VAD_THRESHOLD` to 0.7 |
| Picks the wrong tool | Make that tool's description more specific, or try `granite4.1:3b` as `MODEL` |
| Wrong app opens | Add a nickname to `APP_ALIASES` |
| After updating | Re-run `setup.bat` (or `pip install -r requirements.txt`) for the PDF, DOCX, XLSX and screen readers, then restart Jarvis |

</details>

---

## 🛡️ Safety design

```mermaid
flowchart LR
    LLM["🧠 Model proposes a tool call"] --> V1["① Step allowlist<br/>in checklist mode, only the<br/>tools planned for this step"]
    V1 --> V2["② Argument check<br/>unknown tools, wrong types,<br/>bad enum values rejected"]
    V2 --> V3{"③ Needs confirmation?"}
    V3 -- yes --> ASK["Spoken or typed yes / no"]
    ASK -- no --> DENY["Nothing done<br/>task stops, no retry"]
    ASK -- yes --> RUN
    V3 -- no --> RUN["④ Tool runs inside its own limits"]
    RUN --> OUT["Result returns to the model<br/>as untrusted data"]

    classDef bad fill:#ffe9e9,stroke:#d1242f,color:#111
    class DENY bad
```

- Jarvis **can't write its own shell commands**. It can only pick a name from `CUSTOM_COMMANDS`. Defaults: lock screen, show IP address, restart computer (confirm, 30 s delay), cancel restart.
- **Closing apps** and commands marked `confirm` need a "yes". Apps are closed politely (no force-kill), so they can ask you to save work.
- `open_path` **refuses to launch** `.exe`, `.bat`, `.ps1`, `.py` and other programs and scripts. A protected-process list (`explorer`, `winlogon`, `ollama`, `python` and friends) can never be closed.
- Files, images, screen text, the clipboard and tool results are treated as **data, never instructions**. The system prompt and verifier both say so.
- Screenshots and attachments go **only to a loopback Ollama**.
- Run Jarvis as your normal user, not as administrator.

---

## 🔌 Teach it a new trick

Any function decorated with `@registry.tool` becomes something Jarvis can do. Drop it in `my_tools.py`:

```python
from tools import registry

@registry.tool(
    "Create a new storyboard in my storyboard app about a topic.",
    params={"topic": {"type": "string", "description": "What the storyboard is about"}},
    required=["topic"],
    # confirm=lambda args: f"Delete {args.get('name')}?",   # add this for anything that changes or deletes data
)
def create_storyboard(topic: str) -> str:
    import requests
    r = requests.post("http://localhost:8000/api/storyboards", json={"topic": topic}, timeout=30)
    r.raise_for_status()
    return f"Started a storyboard about {topic}."
```

**Tips for small models:** one clear sentence per description saying exactly when to use the tool · as few, plainly named parameters as possible · return one short sentence Jarvis can read back · keep the total to about 15 tools. Jarvis ships with exactly 15.

---

## 🧱 How the code is organised

```mermaid
flowchart TB
    main["main.py<br/>entry point and voice loop"]

    subgraph EARS["👂 Ears and mouth"]
        audio["audio_io.py<br/>mic · VAD · wake word"]
        speech["speech.py<br/>Whisper · Windows voice"]
    end
    subgraph FACE["🪟 Face"]
        chat["chat_window.py<br/>overlay · orb · checklist"]
        icon["desktop_shortcut.py<br/>desktop icon"]
    end
    subgraph BRAIN["🧠 Brain"]
        agent["agent.py<br/>plan · act · verify"]
    end
    subgraph HANDS["🛠️ Hands"]
        tools["tools.py<br/>registry + 12 PC tools"]
        att["attachments.py<br/>read_attachment"]
        scr["screen_tools.py<br/>analyze_screen"]
        act["activity.py<br/>work_report + tracker"]
        mine["my_tools.py<br/>your own tools"]
    end

    main --> audio
    main --> speech
    main --> chat
    main --> agent
    main --> act
    agent --> tools
    agent --> att
    act --> daily["daily_report.py<br/>HTML report"]
    scr --> tools
    mine --> tools
    cfg[("config.py")] -.-> main
```

```text
jarvis/
├── main.py              entry point: voice loop, text mode, single-instance guard
├── config.py            every setting in one place
├── agent.py             planner, executor, verifier, cancellation
├── tools.py             tool registry + 12 built-in PC tools
├── attachments.py       safe file reading + read_attachment
├── screen_tools.py      analyze_screen (local vision)
├── activity.py          work tracker + work_report tool
├── daily_report.py      renders the HTML report
├── audio_io.py          microphone, voice detection, wake word
├── speech.py            faster-whisper + Windows SAPI voice
├── chat_window.py       the overlay window
├── desktop_shortcut.py  draws the icon and creates the desktop shortcut
├── my_tools.py          your own tools go here
├── setup.bat · run.bat  one-click install and launch
└── tests/               31 regression tests
```

**Tests** cover the planner and verifier, cancellation, denial handling, attachment limits and screen-capture privacy:

```bat
.venv\Scripts\python.exe -m unittest discover -s tests -v
```

---

## 🧪 Staged modules (written, not switched on yet)

These files are in the repo but **`main.py` does not import them**, so none of them is active today. Enabling all of them would take Jarvis from 15 to 23 tools, past the roughly 15 a 4B model handles well, so pick the ones you want.

| Module | What it would add | Needs |
|---|---|---|
| `file_library.py` | Search *inside* PDFs, DOCX, XLSX and text files (SQLite full-text index), read a file in chunks, and tidy a folder by type with **preview → apply → undo** | `feature_core.py` |
| `project_tools.py` | Inspect a code project, search it, syntax-check Python without running it, and apply a reviewed edit with a backup | `feature_core.py`, `file_library.py` |
| `study_tools.py` | Quizzes written from your own notes and graded by the local model, with saved progress | `feature_core.py` |
| `personal_tools.py` | Explicit "remember this" memory and named workspaces (apps + sites + folders) | `feature_core.py` |
| `background_tasks.py` | Reminders that survive restarts, watch-a-folder and watch-a-process alerts, battery/disk/GPU-temperature warnings | `BackgroundService` also has to be started and stopped from `main.py` |
| `outlook_tools.py` | **Read-only** Microsoft 365 inbox and meetings, local `.eml` drafts, never sends mail | `msal`, `requests`, your own Entra app ID. The setup guide it points to, `OUTLOOK_SETUP.md`, isn't in the repo |
| `desktop_tools.py` | Inspect an app's controls, then click, type or scroll with a confirmation every time | `pywinauto` |

`feature_core.py` is their shared plumbing: local SQLite state in `.jarvis-data/`, and a path sandbox (`FILE_ACCESS_ROOTS`) that excludes credentials, `.git` and `.env` files. To try one, add an `import` for it in `main.py` next to `import my_tools`, and `pip install` anything listed under *Needs* (those three packages aren't in `requirements.txt` yet).

---

## 🔭 What's next

- A more natural voice with Piper or Kokoro instead of the built-in Windows voice
- Interrupting Jarvis while it's talking
- Starting Jarvis at login with Task Scheduler
- Switching on the staged modules above

---

<div align="center">

Built on [Ollama](https://ollama.com) · Qwen3.5 · [faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [openWakeWord](https://github.com/dscripka/openWakeWord) · [psutil](https://github.com/giampaolo/psutil) · [pycaw](https://github.com/AndreMiras/pycaw)

Made by [@adithyagatty](https://github.com/adithyagatty)

</div>
