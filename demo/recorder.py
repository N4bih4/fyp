"""Screen recorder for the Agent X demo: saves the primary screen as JPEG frames until demo\\stop.flag appears."""
import ctypes
import sys
import time
from pathlib import Path

from PIL import ImageGrab

HERE = Path(__file__).resolve().parent
FRAMES = HERE / "frames"
STOP = HERE / "stop.flag"
FPS = 5
WIDTH = 1280
MAX_SECONDS = 20 * 60

try:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)   # capture real pixels on a scaled (125%/150%) display
except Exception:  # noqa: BLE001
    pass

FRAMES.mkdir(exist_ok=True)
index = 0
start = time.time()
with open(FRAMES / "frames.txt", "w", encoding="utf-8") as log:
    while not STOP.exists() and time.time() - start < MAX_SECONDS:
        t = time.time()
        try:
            shot = ImageGrab.grab()
            if shot.width > WIDTH:
                shot = shot.resize((WIDTH, round(shot.height * WIDTH / shot.width)))
            shot.convert("RGB").save(FRAMES / f"frame_{index:06d}.jpg", quality=72)
            log.write(f"{index},{t:.3f}\n")
            log.flush()
            index += 1
        except Exception as exc:  # noqa: BLE001 - a locked screen or UAC prompt: skip that frame
            print("frame skipped:", exc, file=sys.stderr)
        time.sleep(max(0.0, 1.0 / FPS - (time.time() - t)))
print(f"recorder: {index} frames")
