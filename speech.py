"""Speech-to-text (faster-whisper) and text-to-speech (built-in Windows voice)."""
import re
import sys
import threading

import config

# Whisper sometimes "hears" these in silence or background noise.
_HALLUCINATIONS = {"", "you", "thank you", "thanks for watching", "thank you for watching"}


class SpeechToText:
    def __init__(self) -> None:
        from faster_whisper import WhisperModel
        self.model = WhisperModel(config.WHISPER_MODEL, device=config.WHISPER_DEVICE,
                                  compute_type=config.WHISPER_COMPUTE_TYPE)

    def transcribe(self, audio) -> str:
        try:
            segments, _info = self.model.transcribe(audio, language="en", beam_size=1, vad_filter=True,
                                                    condition_on_previous_text=False, hotwords="Jarvis")
            text = " ".join(s.text.strip() for s in segments).strip()
        except RuntimeError as e:  # e.g. the PC ran out of memory: treat it as not heard, don't crash
            print(f"[speech] couldn't transcribe that: {e}")
            return ""
        return "" if text.lower().strip(" .!?,") in _HALLUCINATIONS else text


def clean_for_speech(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", " ", text or "", flags=re.S)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[*_#`>|]", "", text)
    return " ".join(text.split())


class TextToSpeech:
    def __init__(self) -> None:
        self._lock = threading.Lock()  # timers can speak from another thread

    def speak(self, text: str, stop=None) -> bool:
        """Says text aloud. stop() returning True cuts it off. Returns False if it was cut off."""
        text = clean_for_speech(text)
        if not text:
            return True
        print(f"Jarvis: {text}")
        if sys.platform != "win32":
            return True
        spoken = text
        if len(text) > config.MAX_SPOKEN_CHARS:
            spoken = text[:config.MAX_SPOKEN_CHARS].rsplit(" ", 1)[0] + "... the rest is on screen."
        with self._lock:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            try:
                voice = win32com.client.Dispatch("SAPI.SpVoice")
                voice.Rate = config.TTS_RATE
                if config.TTS_VOICE_CONTAINS:
                    voices = voice.GetVoices()
                    for i in range(voices.Count):
                        if config.TTS_VOICE_CONTAINS.lower() in voices.Item(i).GetDescription().lower():
                            voice.Voice = voices.Item(i)
                            break
                if stop is None:
                    voice.Speak(spoken)
                    return True
                voice.Speak(spoken, 1)  # SVSFlagsAsync: returns at once, so we can watch for stop()
                while not voice.WaitUntilDone(50):
                    if stop():
                        voice.Speak("", 3)  # SVSFlagsAsync | SVSFPurgeBeforeSpeak: silence it now
                        return False
                return True
            finally:
                pythoncom.CoUninitialize()
