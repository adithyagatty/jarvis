"""Microphone input, wake-word detection and the 'listening' beep."""
import difflib
import queue
import re
import sys
from collections import deque

import numpy as np
import sounddevice as sd

import config

FRAME = 1280  # 80 ms at 16 kHz: the chunk size openWakeWord expects
FRAME_SECONDS = FRAME / config.SAMPLE_RATE
WAKE_PHRASE_GAP = 0.8     # seconds of quiet that end a phrase checked for "Jarvis"
MAX_WAKE_PHRASE = 8.0     # longest stretch of speech checked in one go


def rms(frame: np.ndarray) -> float:
    return float(np.sqrt(np.mean(frame.astype(np.float32) ** 2)))


def list_mics() -> None:
    print(sd.query_devices())
    print("\nSet MIC_DEVICE in config.py to the number of the mic you want.")


def beep() -> None:
    if sys.platform == "win32":
        import winsound
        winsound.Beep(880, 120)


class Microphone:
    """One always-open input stream shared by the wake word and the recorder."""

    def __init__(self) -> None:
        from openwakeword.vad import VAD
        self.vad = VAD()  # Silero voice detector: tells speech apart from fans, typing and hum
        # Audio is queued as it arrives, so nothing is lost while speech recognition is busy.
        self._frames: queue.Queue = queue.Queue()
        self.stream = sd.InputStream(samplerate=config.SAMPLE_RATE, channels=1, dtype="int16",
                                     blocksize=FRAME, device=config.MIC_DEVICE,
                                     callback=lambda data, *_: self._frames.put(data[:, 0].copy()))
        self.stream.start()

    def read(self) -> np.ndarray:
        return self._frames.get()

    def is_speech(self, frame: np.ndarray) -> bool:
        voice = self.vad.predict(frame, frame_size=640)  # run every frame so its memory stays in sync
        return voice >= config.VAD_THRESHOLD and rms(frame) > config.MIN_SPEECH_RMS

    def flush(self) -> None:
        """Drop audio captured while Jarvis was talking or waiting."""
        while not self._frames.empty():
            self._frames.get_nowait()

    def record_utterance(self, on_level=None, start_timeout: float | None = None, stop=None):
        """Record from when you start talking until you pause. Returns float32 audio, or None.
        on_level(loudness) is called for every frame, e.g. to animate the chat window's orb;
        stop() returning True abandons the recording (e.g. you closed the chat window)."""
        start_timeout = start_timeout or config.SPEECH_START_TIMEOUT
        pre_roll = deque(maxlen=4)  # keeps ~0.3 s before the first speech frame
        frames: list = []
        waited = length = silence = 0.0
        while True:
            frame = self.read()
            if stop and stop():
                return None
            if on_level:
                on_level(rms(frame))
            speech = self.is_speech(frame)
            if not frames:  # still waiting for speech to start
                pre_roll.append(frame)
                waited += FRAME_SECONDS
                if speech:
                    frames.extend(pre_roll)
                elif waited >= start_timeout:
                    return None
                continue
            frames.append(frame)
            length += FRAME_SECONDS
            silence = 0.0 if speech else silence + FRAME_SECONDS
            if silence >= config.END_SILENCE or length >= config.MAX_RECORD_SECONDS:
                break
        return np.concatenate(frames).astype(np.float32) / 32768.0

    def close(self) -> None:
        self.stream.stop()
        self.stream.close()


def find_wake_word(text: str) -> tuple[bool, str]:
    """Looks for "Jarvis" (or a near spelling) in the first few words.
    Returns (found, whatever was said after it)."""
    for i, match in enumerate(re.finditer(r"[A-Za-z']+", text or "")):
        if i >= 4:
            break
        if difflib.SequenceMatcher(None, match.group().lower(), "jarvis").ratio() >= 0.75:
            return True, text[match.end():].lstrip(" ,.!?;:-").strip()  # keep a trailing "..."
    return False, ""


class WakeWord:
    """Listens for 'Hey Jarvis'. openWakeWord reacts instantly to voices it was trained on;
    with stt set, every spoken phrase is also checked by speech recognition, which copes
    with any accent and a noisy room."""

    def __init__(self, stt=None) -> None:
        from openwakeword.model import Model
        self.stt = stt
        try:
            self.model = Model(wakeword_models=[config.WAKE_WORD_MODEL], inference_framework="onnx")
        except Exception:
            import openwakeword.utils
            print("Downloading wake-word model...")
            openwakeword.utils.download_models(model_names=[config.WAKE_WORD_MODEL])
            self.model = Model(wakeword_models=[config.WAKE_WORD_MODEL], inference_framework="onnx")

    def wait(self, mic: Microphone, stop=None) -> str | None:
        """Blocks until the wake word is heard. Returns any command said in the same breath,
        or None if stop() returned True first (e.g. the desktop icon was clicked)."""
        self.model.reset()
        mic.flush()
        for score, phrase in self._listen(mic):
            if stop and stop():
                return None
            if score >= config.WAKE_THRESHOLD:
                self.model.reset()
                return ""
            if phrase is not None:
                found, rest = find_wake_word(self.stt.transcribe(phrase))
                if found:
                    self.model.reset()
                    return rest

    def _listen(self, mic: Microphone):
        """Yields (wake score, None) for every frame, and (0, audio) when a spoken phrase ends."""
        pre_roll = deque(maxlen=4)
        frames: list = []
        silence = 0.0
        while True:
            frame = mic.read()
            scores = self.model.predict(frame)
            yield (max(scores.values()) if scores else 0.0), None
            if self.stt is None:
                continue
            speech = mic.is_speech(frame)
            if not frames:
                pre_roll.append(frame)
                if speech:
                    frames.extend(pre_roll)
                continue
            frames.append(frame)
            silence = 0.0 if speech else silence + FRAME_SECONDS
            if silence >= WAKE_PHRASE_GAP or len(frames) * FRAME_SECONDS >= MAX_WAKE_PHRASE:
                yield 0.0, np.concatenate(frames).astype(np.float32) / 32768.0
                frames, silence = [], 0.0
                pre_roll.clear()


def wake_test() -> None:
    """For each phrase you say, show the wake-word score and what speech recognition heard."""
    from speech import SpeechToText
    print("Loading speech recognition...")
    wake = WakeWord(SpeechToText())
    mic = Microphone()
    print(f"Say 'Hey Jarvis' a few times with a pause between (WAKE_THRESHOLD {config.WAKE_THRESHOLD}). "
          "Ctrl+C to stop.\n")
    best = 0.0
    try:
        for score, phrase in wake._listen(mic):
            best = max(best, score)
            if phrase is None:
                continue
            text = wake.stt.transcribe(phrase)
            found, _rest = find_wake_word(text)
            how = "detector" if best >= config.WAKE_THRESHOLD else "speech recognition" if found else ""
            print(f"Heard {text or '(nothing)'!r:42} detector {best:.2f}  -> "
                  + (f"WAKES ({how})" if how else "no wake"), flush=True)
            best = 0.0
    except KeyboardInterrupt:
        pass
    finally:
        mic.close()
