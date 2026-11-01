"""Jarvis: a local voice assistant for Windows.

    python main.py                 voice mode with the "Hey Jarvis" wake word
    python main.py --open          voice mode with the chat window open right away (the desktop icon)
    python main.py --push-to-talk  press Enter, then speak
    python main.py --text          type instead of talking (best for first tests)
    python main.py --list-mics     show microphones
    python main.py --wake-test     show wake-word scores for your voice
"""
import argparse
import platform
import re
import sys
import threading

import config


def _skip_wmi(*_keys):
    raise OSError("skipped")


# Python asks the Windows WMI service for the OS version (the ollama library triggers it on import).
# When WMI is stuck that call never returns and Jarvis freezes at start-up; this uses Python's fallback.
platform._wmi_query = _skip_wmi

YES = {"yes", "yeah", "yep", "sure", "ok", "okay", "confirm", "go", "do"}
NO = {"no", "nope", "cancel", "stop", "don't", "dont", "wait"}
# Saying one of these (optionally with "okay", "thanks", "Jarvis", "please") ends the conversation.
END_PHRASES = {"bye", "goodbye", "good bye", "close", "exit", "quit", "stop", "stop listening", "go to sleep",
               "sleep", "that's all", "that is all", "dismiss", "close the chat", "close chat",
               "close the window", "close window", "close yourself", "you can close", "you can go"}


def is_yes(answer: str | None) -> bool:
    phrase = " ".join(re.findall(r"[a-z']+", (answer or "").lower()))
    phrase = re.sub(r"^(jarvis |please )+", "", phrase)
    phrase = re.sub(r"( please| jarvis)+$", "", phrase)
    return phrase in {"yes", "yeah", "yep", "sure", "ok", "okay", "confirm", "go ahead", "do it",
                      "yes do it", "yes go ahead", "okay do it", "ok do it"}


def wants_to_end(text: str) -> bool:
    words = " ".join(re.sub(r"[^a-z' ]", " ", text.lower()).split())
    words = re.sub(r"^((ok|okay|hey|thanks|thank you) )*(jarvis )?", "", words)
    words = re.sub(r"( (jarvis|please|now|for now))+$", "", words)
    return words in END_PHRASES


def safe_handle(agent, text: str, paths=()) -> str:
    try:
        return agent.handle(text, paths)
    except ValueError as e:
        return str(e)
    except Exception as e:
        msg = str(e).lower()
        if "connect" in msg or "refused" in msg:
            return "I can't reach Ollama. Make sure the Ollama app is running."
        if "model" in msg and "not found" in msg:
            return f"The model {config.MODEL} isn't installed. Run ollama pull {config.MODEL}."
        print(f"[error] {e!r}")
        return "Sorry, something went wrong. The details are in the console."


def start_background_jobs(agent) -> None:
    import tools
    agent.warm_up()                                                   # load the LLM onto the GPU
    threading.Thread(target=tools.installed_apps, daemon=True).start()  # read the Start menu


def run_text_mode(tts) -> None:
    from agent import Agent
    agent = Agent(confirm=lambda q: is_yes(input(f"Jarvis: {q} (yes/no) ")))
    start_background_jobs(agent)
    print("Text mode. Type a command, or 'quit' to exit.")
    while True:
        try:
            line = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if line.lower() in {"quit", "exit"}:
            break
        if line:
            tts.speak(safe_handle(agent, line))


def single_instance():
    """Makes sure only one Jarvis listens at a time. Returns a function that says whether the
    desktop icon was clicked (so the chat should open), or None if Jarvis is already running;
    that copy is then asked to open its chat window instead."""
    if sys.platform != "win32":
        return lambda: False
    import ctypes
    from ctypes import wintypes
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.restype = kernel32.CreateEventW.restype = wintypes.HANDLE
    kernel32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel32.SetEvent.argtypes = [wintypes.HANDLE]
    global _instance_lock  # held until Jarvis exits
    _instance_lock = kernel32.CreateMutexW(None, False, "Local\\JarvisAssistant")
    already_running = ctypes.get_last_error() == 183  # ERROR_ALREADY_EXISTS
    open_chat = kernel32.CreateEventW(None, False, False, "Local\\JarvisAssistantOpenChat")
    if already_running:
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # let it bring its chat window to the front
        kernel32.SetEvent(open_chat)
        return None
    return lambda: kernel32.WaitForSingleObject(open_chat, 0) == 0  # 0 = signalled (and now reset)


def run_voice_mode(tts, push_to_talk: bool, open_requested, open_now: bool) -> None:
    import tools
    from agent import Agent
    from audio_io import Microphone, WakeWord, beep, find_wake_word
    from chat_window import ChatWindow
    from speech import SpeechToText
    from attachments import ChatInput

    chat = ChatWindow()
    import screen_tools
    screen_tools.capture_context = chat.hidden_for_capture
    print("Loading speech recognition...")
    stt = SpeechToText()
    wake = None if push_to_talk else WakeWord(stt if config.WAKE_WHISPER_CHECK else None)
    mic = Microphone()

    def say(text: str) -> None:
        chat.stop_speaking.clear()
        chat.status("speaking")
        # Stop, ✕ or a typed message cuts Jarvis off mid-sentence
        if not tts.speak(text, stop=lambda: chat.stop_speaking.is_set() or chat.interrupted()):
            chat.add("note", "Stopped speaking.")
        mic.flush()  # drop Jarvis's own voice so it doesn't answer itself

    def announce(message: str) -> None:  # timers write into the chat too
        chat.add("jarvis", message)
        tts.speak(message)

    tools.notify = announce

    def listen(start_timeout: float | None = None) -> str | None:
        """What you said, "" if it couldn't make it out, or None if you said nothing
        (or typed a message, or closed the chat window, instead)."""
        chat.status("listening")
        audio = mic.record_utterance(on_level=chat.level, start_timeout=start_timeout,
                                     stop=lambda: chat.interrupted() or not chat.mic_on.is_set())
        if audio is None:
            return None
        chat.status("thinking", "Transcribing…")
        return stt.transcribe(audio)

    def hear() -> str | None:
        text = listen()
        while text and text.endswith(("...", "…")):  # you paused mid-sentence: keep listening
            more = listen(start_timeout=1.5)
            if not more:
                break
            text = f"{text.rstrip('.… ')} {more}"
        return text

    def next_message() -> ChatInput | None:
        """Your next message: typed, or spoken while the mic is on. None if there isn't one yet."""
        typed = chat.take_message()
        if typed:
            return typed
        if chat.mic_on.is_set():
            text = hear()
            return ChatInput(text) if text is not None else None
        chat.status("listening")
        mic.flush()  # do not replay sound collected while the mic was muted
        return chat.take_message(timeout=0.3)

    def confirm(question: str) -> bool:
        chat.confirming.set()
        try:
            chat.add("jarvis", question)
            listening = chat.mic_on.is_set()
            say(f"{question} {'Say' if listening else 'Type'} yes or no.")
            answer = listen() if listening else None
            if answer is None:
                answer = chat.take_typed(timeout=0 if listening else 30)
            print(f"You: {answer or '(nothing)'}")
            chat.add("you", answer or "(no answer)")
            chat.status("thinking")
            return is_yes(answer) and not chat.task_cancelled.is_set() and not chat.closed.is_set()
        finally:
            chat.confirming.clear()

    def conversation(text: str, focus: bool) -> None:
        """Keeps listening (and reading what you type) until you say "close" or click ✕."""
        chat.open(focus)
        message = ChatInput(text)
        while not chat.closed.is_set():
            if open_requested():
                chat.open(focus=True)  # the desktop icon can recover an already-open chat too
            if not message or (not message.text and not message.paths):
                message = next_message()
                if message is None:
                    continue
            text = message.text
            found, rest = find_wake_word(text)  # "Hey Jarvis" again mid-conversation is fine
            if found:
                text = rest
                if not text and not message.paths:
                    message = None
                    continue
            if chat.closed.is_set():
                break
            if not text.strip(" .?!") and not message.paths:
                print("(didn't catch that)")
                chat.add("note", "Didn't catch that. Still listening…")
                message = None
                continue
            print(f"You: {text}")
            from pathlib import Path
            display = text + "".join(f"\nAttached: {Path(path).name}" for path in message.paths)
            chat.add("you", display.strip())
            if wants_to_end(text) and not message.paths:
                chat.add("jarvis", "Goodbye.")
                say("Goodbye.")
                break
            chat.status("thinking")
            chat.task_cancelled.clear()
            reply = safe_handle(agent, text, message.paths)
            chat.add("jarvis", reply)
            say(reply)
            message = None
        chat.close()

    agent = Agent(confirm=confirm, on_event=chat.agent_event,
                  cancelled=lambda: chat.task_cancelled.is_set() or chat.closed.is_set())
    start_background_jobs(agent)
    tts.speak("Jarvis online.")
    try:
        while True:
            focus = open_now
            if open_now:
                first, open_now = "", False
            elif wake:
                print("\nListening for 'Hey Jarvis'...")
                # a command said in the same breath, "", or None when the desktop icon was clicked
                first = wake.wait(mic, stop=open_requested)
                focus = first is None
            else:
                input("\nPress Enter to start talking...")
                first = ""
            beep()
            if not focus:  # woken by voice (or Enter): you're talking, so make sure the mic is on
                chat.set_mic(True)
            conversation(first or "", focus)
            open_requested()  # forget icon clicks made while the chat was already open
            print("(conversation closed)")
    except KeyboardInterrupt:
        pass
    finally:
        mic.close()
        chat.shutdown()


def main() -> None:
    parser = argparse.ArgumentParser(description="Jarvis - local voice assistant")
    parser.add_argument("--text", action="store_true", help="type commands instead of speaking")
    parser.add_argument("--push-to-talk", action="store_true", help="press Enter to talk instead of the wake word")
    parser.add_argument("--list-mics", action="store_true", help="list microphones and exit")
    parser.add_argument("--wake-test", action="store_true", help="show wake-word scores for your voice")
    parser.add_argument("--open", action="store_true", help="open the chat window right away (the desktop icon)")
    args = parser.parse_args()

    if args.list_mics:
        from audio_io import list_mics
        list_mics()
        return
    if args.wake_test:
        from audio_io import wake_test
        wake_test()
        return
    open_requested = None
    if not args.text:
        open_requested = single_instance()
        if open_requested is None:
            print("Jarvis is already running, so its chat window was opened.")
            return

    import tools
    import my_tools  # noqa: F401  (registers your own tools)
    import screen_tools  # noqa: F401  (registers on-demand screen analysis)
    import activity  # registers the work_report tool
    from speech import TextToSpeech

    tts = TextToSpeech()
    tools.notify = tts.speak  # lets timers (and the end-of-day report) speak
    tracker = activity.ActivityTracker()  # notes what you work on, for daily reports
    tracker.start()
    try:
        if args.text:
            run_text_mode(tts)
        else:
            run_voice_mode(tts, args.push_to_talk, open_requested, args.open)
    finally:
        tracker.stop()


if __name__ == "__main__":
    main()
