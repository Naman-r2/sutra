import os
from pathlib import Path

from dotenv import load_dotenv

BACKEND = Path(__file__).resolve().parent.parent
ROOT = BACKEND.parent
load_dotenv(BACKEND / ".env")

DATA = Path(os.getenv("SUTRA_DATA") or BACKEND / "data")
MEDIA = DATA / "media"
UPLOADS = DATA / "uploads"
MUSIC = BACKEND / "music"
FRONTEND = ROOT / "frontend"
for d in (DATA, MEDIA, UPLOADS, MUSIC):
    d.mkdir(parents=True, exist_ok=True)

GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()
# The simple agents use a smaller, cheaper model. Set it to the same as GROQ_MODEL to turn this off.
GROQ_FAST_MODEL = os.getenv("GROQ_FAST_MODEL", "openai/gpt-oss-20b").strip()
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "").strip()
NVIDIA_API_KEY = (os.getenv("NVIDIA_API_KEY") or os.getenv("NIM_API_KEY") or os.getenv("NGC_API_KEY") or "").strip()
NVIDIA_MODEL = os.getenv("NVIDIA_MODEL", "black-forest-labs/flux.1-schnell").strip()
SPOTIFY_CLIENT_ID = (os.getenv("SPOTIFY_CLIENT_ID") or os.getenv("Client_ID") or os.getenv("CLIENT_ID") or "").strip()
POLLINATIONS_TOKEN = os.getenv("POLLINATIONS_TOKEN", "").strip()
IMAGE_MODEL = os.getenv("IMAGE_MODEL", "flux").strip()
CLOUDFLARE_ACCOUNT_ID = os.getenv("CLOUDFLARE_ACCOUNT_ID", "").strip()
CLOUDFLARE_API_TOKEN = os.getenv("CLOUDFLARE_API_TOKEN", "").strip()
CLOUDFLARE_MODEL = os.getenv("CLOUDFLARE_MODEL", "@cf/black-forest-labs/flux-1-schnell").strip()
IMAGE_STEPS = int(os.getenv("IMAGE_STEPS", "4"))   # 4 steps is about 260 free pictures a day
LOG = DATA / "sutra.log"
# Without a key Pollinations allows one image every 45 seconds.
IMAGE_INTERVAL = float(os.getenv("IMAGE_INTERVAL", "4" if POLLINATIONS_TOKEN else "47"))
FAKE_IMAGES = os.getenv("SUTRA_FAKE_IMAGES") == "1"
HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))

# Fixed vocabularies. Agents must pick from these, so the reader always
# knows how to draw what they ask for.
MOODS = ["calm", "wonder", "mystery", "tense", "battle", "sad", "joy", "dread", "romance", "epic"]
TIMES = ["dawn", "day", "dusk", "night"]
AIRS = ["clear", "dust", "rain", "snow", "fog", "embers", "fireflies", "stars"]
GLOWS = ["neutral", "warm", "cold", "eerie", "blood", "arcane"]
EMOTIONS = ["neutral", "happy", "sad", "angry", "afraid", "surprised", "sly", "tender"]
THEMES = ["arcane", "gothic", "noir", "pastoral", "celestial", "folklore"]
# Short sound effects the reader can make by itself. Used rarely.
SOUNDS = ["rain", "thunder", "wind", "fire", "waves", "heartbeat", "bell", "knock", "footsteps", "clock", "bang", "whoosh"]


def log(*parts):
    """Appends a line to backend/data/sutra.log and prints it."""
    import time
    line = time.strftime("%H:%M:%S ") + " ".join(str(p) for p in parts)
    print(line)
    try:
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(line[:1500] + "\n")
    except OSError:
        pass
