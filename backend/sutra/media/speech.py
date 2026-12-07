"""Read aloud with natural voices.

The browser's own voices sound flat, so when the free neural voices are
reachable the server makes the sound instead and the browser just plays it.
Each line is made once and kept in backend/data/voice, so a chapter that has
been listened to plays again at once, with no network.

Free and keyless (the edge-tts package). If the package is missing or the
network is down, nothing here raises: the reader falls back to the browser's
voices by itself.
"""
import asyncio
import hashlib
import re

from ..config import DATA, log

VOICE = DATA / "voice"
VOICE.mkdir(parents=True, exist_ok=True)

# The storytellers: calm, clear, easy to listen to for a long time. First is the default.
NARRATORS = {
    "m": [("en-US-AndrewNeural", "Andrew, warm"), ("en-GB-RyanNeural", "Ryan, British"),
          ("en-US-BrianNeural", "Brian, easygoing"), ("en-US-ChristopherNeural", "Christopher, deep")],
    "f": [("en-US-AvaNeural", "Ava, warm"), ("en-GB-SoniaNeural", "Sonia, British"),
          ("en-US-EmmaNeural", "Emma, bright"), ("en-US-AriaNeural", "Aria, clear")],
}
# The cast: characters are given these in the order they enter the book, men from "m", women from "f".
CAST = {
    "m": ["en-US-GuyNeural", "en-GB-ThomasNeural", "en-US-EricNeural", "en-IE-ConnorNeural", "en-US-RogerNeural",
          "en-AU-WilliamMultilingualNeural", "en-US-SteffanNeural", "en-CA-LiamNeural", "en-US-ChristopherNeural", "en-US-BrianNeural", "en-GB-RyanNeural"],
    "f": ["en-US-JennyNeural", "en-GB-LibbyNeural", "en-US-MichelleNeural", "en-IE-EmilyNeural", "en-AU-NatashaNeural",
          "en-CA-ClaraNeural", "en-US-AriaNeural", "en-US-EmmaNeural", "en-GB-SoniaNeural"],
}
HINDI = {"m": "hi-IN-MadhurNeural", "f": "hi-IN-SwaraNeural"}
ALLOWED = {v for g in NARRATORS.values() for v, _ in g} | {v for g in CAST.values() for v in g} | set(HINDI.values())
MAX_TEXT = 1500

try:
    import edge_tts
except Exception:      # not installed: the reader uses the browser's voices
    edge_tts = None


def available():
    return edge_tts is not None


def catalog():
    """What the reader needs to choose voices."""
    return {"natural": available(),
            "narrators": {g: [{"id": v, "name": label} for v, label in rows] for g, rows in NARRATORS.items()},
            "cast": CAST, "hindi": HINDI}


def clean(text):
    text = re.sub(r"[◆*_#<>]", " ", str(text or ""))
    return re.sub(r"\s+", " ", text).strip()[:MAX_TEXT]


def say(text, voice, pitch=0):
    """Returns the path of an mp3 of `text` in `voice`, or None if it could not be made."""
    text = clean(text)
    if not available() or voice not in ALLOWED or not re.search(r"\w", text):
        return None
    pitch = max(-20, min(20, int(pitch)))
    path = VOICE / (hashlib.sha1(f"{voice}|{pitch}|{text}".encode("utf-8")).hexdigest()[:24] + ".mp3")
    if path.exists() and path.stat().st_size > 200:
        return path
    part = path.with_suffix(f".{id(text)}.part")

    async def make():
        await asyncio.wait_for(edge_tts.Communicate(text, voice, pitch=f"{pitch:+d}Hz").save(str(part)), timeout=25)

    try:
        asyncio.run(make())
        if part.stat().st_size <= 200:
            raise OSError("no sound came back")
        part.replace(path)
        return path
    except Exception as e:
        log(f"[voice] could not make a line in {voice}: {str(e)[:200]}")
        try:
            part.unlink()
        except OSError:
            pass
        return None
