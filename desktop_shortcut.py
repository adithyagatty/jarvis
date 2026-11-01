"""Puts a "Jarvis" icon on your desktop. Double-click it to start Jarvis with the chat window open;
if Jarvis is already running, it just opens the chat window.

    .venv\\Scripts\\python.exe desktop_shortcut.py
"""
import struct
import zlib
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
ICON = HERE / "jarvis.ico"
SIZES = (256, 64, 48, 32, 16)


def render(size: int) -> np.ndarray:
    """The Jarvis orb on a dark rounded tile, as RGBA bytes (drawn 4x larger, then shrunk, for smooth edges)."""
    big = size * 4
    y, x = np.mgrid[0:big, 0:big].astype(np.float32) + 0.5
    c = big / 2
    rgb = np.zeros((big, big, 3), np.float32)  # premultiplied colour
    alpha = np.zeros((big, big), np.float32)

    def paint(colour, amount) -> None:
        a = np.clip(amount, 0, 1)[..., None]
        rgb[:] = np.array(colour, np.float32) / 255 * a + rgb * (1 - a)
        alpha[:] = a[..., 0] + alpha * (1 - a[..., 0])

    corner, half = big * 0.22, big * 0.47  # rounded-square tile
    dx = np.maximum(np.abs(x - c) - (half - corner), 0)
    dy = np.maximum(np.abs(y - c) - (half - corner), 0)
    tile = np.clip(corner - np.hypot(dx, dy) + 0.5, 0, 1)
    shade = (y / big)[..., None]
    paint((17, 19, 24), tile)
    rgb[:] = rgb * (1.25 - 0.4 * shade)  # gentle top-to-bottom gradient
    dist = np.hypot(x - c, y - c) / big
    paint((109, 76, 255), tile * np.exp(-(dist / 0.32) ** 2) * 0.6)  # violet glow
    radius = big * 0.23
    for ox, oy, colour in ((-0.095, 0.045, (56, 189, 248)), (0.075, -0.08, (139, 92, 246)), (0.06, 0.095, (236, 72, 153))):
        d = np.hypot(x - (c + ox * big), y - (c + oy * big))
        paint(colour, tile * np.clip((radius - d) / (radius * 0.45), 0, 1) ** 1.3 * 0.92)
    paint((255, 255, 255), tile * np.clip((big * 0.05 - dist * big) / (big * 0.03), 0, 1) * 0.9)

    shrink = lambda a: a.reshape(size, 4, size, 4, *a.shape[2:]).mean(axis=(1, 3))
    rgb, alpha = shrink(rgb), shrink(alpha)
    straight = np.where(alpha[..., None] > 0, rgb / np.maximum(alpha[..., None], 1e-6), 0)
    return (np.dstack([straight, alpha]).clip(0, 1) * 255 + 0.5).astype(np.uint8)


def png(pixels: np.ndarray) -> bytes:
    h, w = pixels.shape[:2]
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    rows = b"".join(b"\x00" + pixels[i].tobytes() for i in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(rows, 9)) + chunk(b"IEND", b""))


def make_icon() -> Path:
    images = [png(render(n)) for n in SIZES]
    header = struct.pack("<HHH", 0, 1, len(images))
    offset, entries = 6 + 16 * len(images), b""
    for n, data in zip(SIZES, images):
        entries += struct.pack("<BBBBHHII", n % 256, n % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    ICON.write_bytes(header + entries + b"".join(images))
    return ICON


def make_shortcut() -> Path:
    import win32com.client
    shell = win32com.client.Dispatch("WScript.Shell")
    path = Path(shell.SpecialFolders("Desktop")) / "Jarvis.lnk"
    link = shell.CreateShortcut(str(path))
    link.TargetPath = str(HERE / "run.bat")
    link.Arguments = "--open"
    link.WorkingDirectory = str(HERE)
    link.IconLocation = f"{ICON},0"
    link.WindowStyle = 7  # start the log window minimised
    link.Description = "Jarvis voice assistant"
    link.Save()
    return path


if __name__ == "__main__":
    print(f"Icon: {make_icon()}")
    print(f"Shortcut: {make_shortcut()}")
