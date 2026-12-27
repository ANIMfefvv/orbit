"""提示音：用纯 Python 合成一段轻柔的钟声（不依赖外部音频文件）。"""
from __future__ import annotations

import io
import math
import struct
import sys
import threading
import wave

from PySide6.QtWidgets import QApplication

_CACHE: dict[str, bytes] = {}


def _make_wav(notes: list[tuple[float, float]], sample_rate: int = 44100, volume: float = 0.45) -> bytes:
    """notes: [(freq_hz, start_sec), ...]；每个音持续 0.9s，指数衰减的钟声泛音。"""
    total = max(s + 1.1 for _, s in notes)
    n = int(total * sample_rate)
    buf = [0.0] * n
    for freq, start in notes:
        s0 = int(start * sample_rate)
        for i in range(int(1.0 * sample_rate)):
            if s0 + i >= n:
                break
            t = i / sample_rate
            env = math.exp(-t * 4.2) * min(1.0, t * 220.0)
            v = (
                1.0 * math.sin(2 * math.pi * freq * t)
                + 0.35 * math.sin(2 * math.pi * freq * 2.01 * t) * math.exp(-t * 6)
                + 0.18 * math.sin(2 * math.pi * freq * 3.02 * t) * math.exp(-t * 9)
            )
            buf[s0 + i] += v * env * volume
    frames = bytearray()
    for v in buf:
        s = max(-1.0, min(1.0, v))
        frames += struct.pack("<h", int(s * 32767))
    wav = io.BytesIO()
    with wave.open(wav, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(bytes(frames))
    return wav.getvalue()


def chime_bytes(kind: str = "chime") -> bytes:
    if kind in _CACHE:
        return _CACHE[kind]
    if kind == "alarm":
        data = _make_wav([(880.0, 0.0), (880.0, 0.55), (880.0, 1.1), (1174.7, 1.65)])
    elif kind == "done":
        data = _make_wav([(523.25, 0.0), (659.25, 0.16), (783.99, 0.32), (1046.5, 0.48)])
    else:
        data = _make_wav([(783.99, 0.0), (1046.5, 0.18)])
    _CACHE[kind] = data
    return data


def _play_win(data: bytes) -> None:
    try:
        import winsound

        winsound.PlaySound(data, winsound.SND_MEMORY | winsound.SND_ASYNC)
    except Exception:
        pass


def play(kind: str = "chime") -> None:
    """异步播放提示音（不阻塞界面）。"""
    data = chime_bytes(kind)
    if sys.platform == "win32":
        threading.Thread(target=_play_win, args=(data,), daemon=True).start()
    else:
        app = QApplication.instance()
        if app is not None:
            try:
                app.beep()
            except Exception:
                pass