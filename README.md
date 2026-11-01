# Jarvis — a local voice assistant for Windows

Say "Hey Jarvis", give a command, and it acts on your PC using a local LLM. Everything runs on your laptop, with no cloud.

## What it can do

- Open and close apps (anything in your Start menu, including Microsoft Store apps)
- Open websites or search the web
- Play/pause, skip tracks, mute, or set an exact volume
- Report CPU, memory, battery and GPU usage
- Find files in Desktop, Documents and Downloads, then open them ("open the second one")
- Track what you work on and give you a daily work report ("what did I work on today?")
- Run your own pre-approved commands (lock screen, git pull, start a dev server)
- Set timers and reminders, save quick notes, and explain what's on your clipboard
- Answer general questions in a sentence or two
- Explain what is on your screen, read visible text, and help with on-screen errors using the local vision model

## How it works

```
Mic → Silero VAD + openWakeWord / Whisper ("hey jarvis", CPU) → faster-whisper (speech → text, CPU)
    → Qwen3.5 4B via Ollama (picks a tool, GPU) → tool runs → Windows voice replies
```

The speech models run on the CPU so the whole 6 GB GPU is free for the LLM.

## Requirements

- Windows 11 and Python 3.11 (python.org installer, tick "Add python.exe to PATH")
- Ollama for Windows: https://ollama.com/download
- An NVIDIA GPU with about 6 GB of VRAM (CPU-only works too, just slower)
- A microphone. A headset stops Jarvis from hearing its own voice.

## Setup

1. Install Python 3.11 and Ollama.
2. Double-click `setup.bat`. It creates a virtual environment, installs the packages and downloads the wake-word, speech and LLM models (about 3–4 GB in total).
3. Test by typing first: run `run.bat --text`, then try "open notepad", "what's my battery at", "set volume to 30", "find my budget spreadsheet".
4. Voice mode: run `run.bat`, wait for "Jarvis online", say "Hey Jarvis", wait for the beep, then speak.
   - `run.bat --push-to-talk` lets you press Enter instead of using the wake word.
   - `run.bat --wake-test` shows, for each phrase you say, what Jarvis heard and whether it would wake.
   - You can say the command in the same breath: "Hey Jarvis, open notepad".
   - After waking, a chat window opens at the bottom right. It shows what you said, every tool Jarvis runs
     with its result, and Jarvis's replies. Jarvis keeps listening (if it misses something it says so and
     keeps going) until you say "close" / "goodbye" or click ✕. Drag the window by its header.
   - Type in the chat window's message box instead of talking whenever you like.
   - Click the mic button in the chat header to turn the mic off: Jarvis then ignores all sound (videos,
     other people) and only reads what you type. Saying "Hey Jarvis" later turns it back on.
   - Click **■ Stop** (shown while Jarvis talks), press Esc in the message box, or send a new
     message to cut Jarvis off mid-sentence.
   - Desktop icon: double-click **Jarvis** on your desktop to start Jarvis with the chat open. If it's
     already running, the icon just opens the chat. Its log window starts minimised; close it to quit.
     Recreate the icon with `.venv\Scripts\python.exe desktop_shortcut.py`.
   - `run.bat --list-mics` shows your microphones (set `MIC_DEVICE` in `config.py`).
   - Press Ctrl+C in the terminal to quit Jarvis completely.

## Multi-step tasks and attachments

Jarvis now plans complex requests, works through a checklist, and checks each step before marking it
complete. The checklist appears above the conversation with pending, working, completed, blocked and
cancelled states. Simple questions and single commands keep their short flow. Explicit requests such as
"first check my CPU and memory, then save a note with the result" always get a checklist.

- Click **＋** beside the message box, or press **Ctrl+O**, to select images or files. Review the filenames
  and thumbnails, remove any with **×**, type your request, then send. You can send attachments alone.
- Supported: PNG/JPEG/WebP/BMP/GIF/TIFF images, text and common code files, CSV/TSV/JSON, PDF, DOCX and XLSX.
  Up to five files, including at most two images, and 20 MB per file. Images use the local `VISION_MODEL`.
- Files are read as data, never executed or opened in Word/Excel. Spreadsheet formulas are shown as text,
  not recalculated. Scanned PDFs need OCR elsewhere or an image of the relevant page.
- Large documents are previewed, then read in sections with `read_attachment`. Extraction stops at
  120,000 characters and reports that limit. Jarvis must not claim to have read unseen sections.
- Attachments are available for their message only. Attach them again for a follow-up that needs their
  content. They are sent only to loopback/local Ollama. Original files are not copied into the project;
  excerpts and generated answers can appear in the local conversation and tool log.
- **■ Stop**, **Esc** in the composer, closing the chat, or sending a new message stops further task actions.
  A model request or tool already running may finish first. Completed actions are not undone.
- A failed check gets at most one retry; successful side effects are not repeated within that step.
  Denying a confirmation stops the task. A blocked dependency stops later steps and explains the reason.

Try: "Compare these two documents and summarize their differences", "Read this screenshot and explain
the error", or "Check system usage, then save a short note with the numbers".

Planning adds no new PC permissions: Jarvis still uses its registered tools and pre-approved commands.
It can explain a screen, but cannot click/type through arbitrary app interfaces, send email, or read
web search results. Completion checks use tool results, a separate tool-free model assessment, and a
direct file check for saved notes; launching an app is not proof that work inside it was completed.

`AGENTIC_ENABLED`, `MAX_PLAN_STEPS`, `MAX_TOOL_STEPS`, `MAX_STEP_ATTEMPTS`, and attachment limits are in
`config.py`. The default context is now 8192 tokens for plans/source excerpts; lower it to 4096 if GPU
memory is tight. Re-run `setup.bat` after updating to install the PDF, DOCX and XLSX readers.

Run regression checks with `.venv\Scripts\python.exe -m unittest discover -s tests -v`.

## Settings (`config.py`)

| Setting | What it does |
|---|---|
| `MODEL` | Which Ollama model is the brain |
| `APP_ALIASES` | Nicknames for apps ("vs code" → Visual Studio Code) |
| `CUSTOM_COMMANDS` | The only shell commands Jarvis may run. Set `"confirm": True` for anything risky |
| `SEARCH_FOLDERS` | Where `find_files` looks |
| `WAKE_THRESHOLD`, `WAKE_WHISPER_CHECK` | Wake-word sensitivity, and the speech-recognition check that handles any accent |
| `VAD_THRESHOLD`, `MIN_SPEECH_RMS`, `END_SILENCE` | Microphone tuning |
| `SHOW_CHAT_WINDOW` | The chat window that shows the conversation and every tool Jarvis runs |
| `TRACK_ACTIVITY`, `DAILY_REPORT_TIME`, `IDLE_MINUTES` | Work tracking on/off, when the end-of-day report comes, what counts as away |
| `ACTIVITY_PRIVATE`, `ACTIVITY_KEEP_DAYS` | Windows logged without their title, and how long logs are kept |
| `TTS_VOICE_CONTAINS`, `TTS_RATE` | Which Windows voice and how fast |
| `SCREEN_ANALYSIS_ENABLED`, `VISION_MODEL`, `SCREEN_MAX_SIZE` | Turn screen reading on/off, choose a vision model, and set image size |

## Work reports

While Jarvis is running it notes which app and window is in front every few seconds: browser tab titles,
your searches, and the file and project open in your code editor. Time with no keyboard or mouse for
`IDLE_MINUTES`, and the lock screen, isn't counted.

- Ask "what did I work on today?", "how long did I code yesterday?" or "give me my report for Friday":
  Jarvis answers and opens the full report in your browser.
- At `DAILY_REPORT_TIME` (18:30) Jarvis gives you the day's report by itself.
- Reports are saved in `Documents\Jarvis reports`: time per category, a timeline of your day, coding
  projects and files, searches and pages, apps, and a short summary written by the local LLM.
- Privacy: no keystrokes, screenshots or page contents are recorded, only app names, window titles and
  times, kept in the `activity` folder on this PC for `ACTIVITY_KEEP_DAYS`. Incognito/InPrivate windows
  and password managers are logged without a title. Set `TRACK_ACTIVITY = False` to turn tracking off.
- Jarvis only tracks while it runs, so start it when you begin work (the desktop icon).

## Screen understanding

Ask "what's on my screen?", "explain this error on my screen", "read the text on my screen", or
"look at my screen and tell me what to do next". Jarvis takes one screenshot and explains it using
the local vision model. The installed `qwen3.5:4b` supports images, so no extra model download is needed.

- The primary monitor is captured by default; ask about "all monitors" to include every display.
- Jarvis briefly hides its own chat window during capture so it sees the app underneath.
- Images stay in memory, are not saved to activity logs, and are sent only to a localhost/loopback Ollama
  endpoint. Use a locally installed vision model for `VISION_MODEL`.
- This is on-demand reading, not continuous monitoring or mouse/keyboard automation. It can explain
  visible buttons and suggest steps; its existing app, file, media and pre-approved command tools still work.
- Small text can be hard to read. Maximise the relevant app, zoom in, or adjust `SCREEN_MAX_SIZE`.
- If updating an existing install, run `.venv\Scripts\python.exe -m pip install -r requirements.txt`.
  Restart Jarvis to load the new tool. `SCREEN_ANALYSIS_ENABLED = False` disables it.

## Connect your own apps (`my_tools.py`)

Any function decorated with `@registry.tool` becomes something Jarvis can do. The file includes a commented example that calls a local API. Keep each description to one clear sentence and keep the total under about 15 tools, because a 4B model gets less reliable as the list grows.

## Safety design

- Jarvis can't write its own shell commands. It can only pick a name from `CUSTOM_COMMANDS`.
- Closing apps, and commands marked `confirm`, need a spoken "yes" first.
- `open_path` refuses to launch programs and scripts (.exe, .bat, .ps1 and so on).
- Apps are closed politely (no force-kill), so they can ask you to save work.
- Run Jarvis as your normal user, not as administrator.

## Troubleshooting

- **"I can't reach Ollama"**: start the Ollama app (tray icon) or run `ollama serve`.
- **Slow replies**: run `ollama ps`; the PROCESSOR column should say 100% GPU. Close GPU-heavy apps and keep `CONTEXT_TOKENS` at 4096.
- **Wakes up randomly**: raise `WAKE_THRESHOLD` to 0.6–0.7. **Never wakes**: run `run.bat --wake-test` to see what it hears, keep `WAKE_WHISPER_CHECK = True`, and check the mic with `--list-mics`.
- **Cuts you off mid-sentence**: raise `END_SILENCE` to 1.2. **Never stops recording**: raise `VAD_THRESHOLD` to 0.7.
- **Picks the wrong tool**: make that tool's description more specific, or try `granite4.1:3b` as `MODEL`.
- **Wrong app opens**: add a nickname to `APP_ALIASES`.

## Ideas for next steps

- A more natural voice with Piper or Kokoro instead of the built-in Windows voice
- Interrupting Jarvis while it's talking
- Starting Jarvis at login with Task Scheduler
