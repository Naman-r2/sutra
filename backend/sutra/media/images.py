"""Picture queue. Every picture is fetched once and saved to disk.

Two kinds of picture, two workers:
  web photos   real photos of the setting from open photo libraries
               (Pexels if a key is set, then Openverse, then Wikimedia Commons)
  AI pictures  painted for the exact moment (Cloudflare Workers AI, then Pollinations)
All of these are free."""
import base64
import colorsys
import json
import random
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from .. import db
from ..config import (CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN, CLOUDFLARE_MODEL, FAKE_IMAGES, IMAGE_INTERVAL,
                     IMAGE_MODEL, IMAGE_STEPS, MEDIA, NVIDIA_API_KEY, NVIDIA_MODEL, PEXELS_API_KEY, POLLINATIONS_TOKEN, log)

_started = False
_wake = threading.Event()
_wake_photos = threading.Event()
MAX_ATTEMPTS = 4


def enqueue(book_id, jobs):
    for j in jobs:
        db.add_image(book_id, j["key"], j["kind"], j["prompt"], j["seed"], j["width"], j["height"])
    _wake.set()
    _wake_photos.set()


def resting():
    """Names of painters that are out of free allowance right now."""
    return [n for n, until in _painter_rest.items() if time.time() < until]


def wake():
    _wake.set()
    _wake_photos.set()


def retry_failed(book_id):
    _painter_rest.clear()
    _resting.clear()
    db.run("UPDATE images SET status='queued', attempts=0 WHERE book_id=? AND status='failed'", (book_id,))
    _wake.set()
    _wake_photos.set()


def start():
    global _started
    if not _started:
        _started = True
        threading.Thread(target=_loop, args=(True,), daemon=True, name="sutra-photos").start()
        threading.Thread(target=_loop, args=(False,), daemon=True, name="sutra-pictures").start()


def _cloudflare(job):
    """Cloudflare Workers AI, FLUX schnell. Fast, and free up to a daily allowance."""
    url = f"https://api.cloudflare.com/client/v4/accounts/{CLOUDFLARE_ACCOUNT_ID}/ai/run/{CLOUDFLARE_MODEL}"
    body = json.dumps({"prompt": job["prompt"][:2000], "steps": IMAGE_STEPS}).encode()   # this model accepts nothing else
    req = urllib.request.Request(url, data=body, method="POST", headers={
        "Authorization": f"Bearer {CLOUDFLARE_API_TOKEN}", "Content-Type": "application/json", "User-Agent": "Sutra/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=90) as r:
            kind = r.headers.get("Content-Type", "")
            data = r.read()
    except urllib.error.HTTPError as e:
        detail = e.read()[:300].decode("utf-8", "ignore")
        raise ValueError(f"Cloudflare {e.code}: {detail}") from None
    if kind.startswith("image/"):
        return data, ".png" if "png" in kind else ".jpg"
    reply = json.loads(data)
    image = (reply.get("result") or {}).get("image")
    if not image:
        raise ValueError(f"Cloudflare sent no image: {str(reply.get('errors') or reply)[:200]}")
    raw = base64.b64decode(image)
    return raw, ".png" if raw[:4] == b"\x89PNG" else ".jpg"


HARSH = re.compile(r"\b(knife|knives|blade|dagger|sword|gun|pistol|rifle|weapon\w*|blood\w*|bleeding|corpse|dead|death|kill\w*|murder\w*|wound\w*|scar\w*|naked|nude|skins?|flesh|gore|torture\w*|drunk|cigarette\w*|smoking)\b", re.I)


def _soften(prompt):
    return re.sub(r"\s{2,}", " ", re.sub(r",\s*,", ",", HARSH.sub("", prompt)))


def _nvidia(job):
    """NVIDIA NIM, the same open FLUX model on NVIDIA's free developer tier."""
    url = f"https://ai.api.nvidia.com/v1/genai/{NVIDIA_MODEL}"
    wide = job["width"] > job["height"]
    tall = job["height"] > job["width"]
    size = {"width": 1344, "height": 768} if wide else {"width": 768, "height": 1344} if tall else {"width": 1024, "height": 1024}
    tries = [{"prompt": job["prompt"][:1500], "steps": 4, "seed": job["seed"] % 100000, **size},
             {"prompt": job["prompt"][:1500], "steps": 4, "seed": 0, "width": 1024, "height": 1024},
             {"prompt": job["prompt"][:1500]}]
    last = ""
    for body in tries:      # if the service refuses a setting, ask again with fewer
        send = {k: v for k, v in body.items() if not k.startswith("_")}
        req = urllib.request.Request(url, data=json.dumps(send).encode(), method="POST", headers={
            "Authorization": f"Bearer {NVIDIA_API_KEY}", "Accept": "application/json", "Content-Type": "application/json", "User-Agent": "Sutra/1.0"})
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                reply = json.loads(r.read())
        except urllib.error.HTTPError as e:
            last = f"NVIDIA {e.code}: {e.read()[:300].decode('utf-8', 'ignore')}"
            if e.code in (400, 422):
                continue
            raise ValueError(last) from None
        art = (reply.get("artifacts") or [{}])[0]
        image = art.get("base64") or reply.get("image")
        if art.get("finishReason") == "CONTENT_FILTERED" and not body.get("_soft"):
            # NVIDIA's filter refuses some harmless words. Ask once more without them.
            soft = dict(body, prompt=_soften(body["prompt"]))
            tries.insert(tries.index(body) + 1, {**soft, "_soft": True})
            last = "NVIDIA filtered the picture"
            continue
        if not image or art.get("finishReason") == "CONTENT_FILTERED":
            raise ValueError(f"NVIDIA sent no image ({art.get('finishReason') or str(reply)[:120]})")
        raw = base64.b64decode(image)
        return raw, ".png" if raw[:4] == b"\x89PNG" else ".jpg"
    raise ValueError(last)


def _pollinations(job):
    """With a key the newer address is used. Without one, the old address
    still answers, at one picture every 45 seconds."""
    prompt = urllib.parse.quote(job["prompt"][:900], safe="")
    query = f"width={job['width']}&height={job['height']}&seed={job['seed']}&model={IMAGE_MODEL}&nologo=true"
    if POLLINATIONS_TOKEN and not _key_spent:
        req = urllib.request.Request(f"https://gen.pollinations.ai/image/{prompt}?{query}",
                                     headers={"User-Agent": "Sutra/1.0", "Authorization": f"Bearer {POLLINATIONS_TOKEN}"})
    else:
        req = urllib.request.Request(f"https://image.pollinations.ai/prompt/{prompt}?{query}", headers={"User-Agent": "Sutra/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            kind = r.headers.get("Content-Type", "")
            data = r.read()
    except urllib.error.HTTPError as e:
        detail = e.read()[:200].decode("utf-8", "ignore")
        if e.code == 402 and "budget" in detail.lower() and not _key_spent:
            _key_spent.append(True)      # the key has no credit: use the slow free address from now on
            log("[images] the Pollinations key has no credit, switching to the free address (one picture every 45 seconds)")
        raise ValueError(f"Pollinations {e.code}: {detail}") from None
    if not kind.startswith("image/") or len(data) < 3000:
        raise ValueError(f"Pollinations sent no image ({kind}, {len(data)} bytes)")
    return data, ".png" if "png" in kind else ".webp" if "webp" in kind else ".jpg"


_key_spent = []


# ------------------------------------------------------------ web photos
UA = {"User-Agent": "Sutra/1.0 (personal reading app)"}
_used = set()            # photo addresses already on screen somewhere, so scenes do not repeat a picture
_resting = {}            # source name -> time it may be asked again


def _get_json(url, headers=None):
    req = urllib.request.Request(url, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=25) as r:
        return json.loads(r.read())


def _plain(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(text or ""))).strip()[:60]


def _pexels(q):
    d = _get_json("https://api.pexels.com/v1/search?orientation=landscape&per_page=8&query=" + urllib.parse.quote(q),
                  {"Authorization": PEXELS_API_KEY})
    return [{"url": p["src"].get("large2x") or p["src"]["large"], "credit": f"Photo by {_plain(p.get('photographer'))} on Pexels"}
            for p in d.get("photos", [])]


def _openverse(q):
    d = _get_json("https://api.openverse.org/v1/images/?page_size=10&aspect_ratio=wide&q=" + urllib.parse.quote(q))
    out = []
    for r in d.get("results", []):
        if r.get("filetype") in ("svg", "gif") or not r.get("url"):
            continue
        lic = f"CC {str(r.get('license', '')).upper()} {r.get('license_version') or ''}".strip()
        out.append({"url": r["url"], "credit": f"Photo by {_plain(r.get('creator')) or 'unknown'}, {lic}, via Openverse"})
    return out


def _wikimedia(q):
    d = _get_json("https://commons.wikimedia.org/w/api.php?action=query&format=json&generator=search&gsrnamespace=6&gsrlimit=10"
                  "&prop=imageinfo&iiprop=url|size|mime|extmetadata&iiurlwidth=1600&iiextmetadatafilter=Artist|LicenseShortName"
                  "&gsrsearch=" + urllib.parse.quote(q + " filetype:bitmap"))
    pages = sorted(((d.get("query") or {}).get("pages") or {}).values(), key=lambda p: p.get("index", 0))
    out = []
    for p in pages:
        i = (p.get("imageinfo") or [{}])[0]
        if i.get("mime") not in ("image/jpeg", "image/png") or i.get("width", 0) < 1000 or i.get("width", 0) < i.get("height", 1) * 1.15:
            continue
        meta = i.get("extmetadata") or {}
        who = _plain((meta.get("Artist") or {}).get("value")) or "unknown"
        if "book images" in who.lower() or re.search(r"\b(map|diagram|logo|page \d+|chart|plan of)\b", p.get("title", ""), re.I):
            continue    # scans of old book pages and maps are not scenery
        out.append({"url": i.get("thumburl") or i["url"],
                    "credit": f"Photo by {who}, {_plain((meta.get('LicenseShortName') or {}).get('value'))}, via Wikimedia Commons"})
    return out


def _photo(job):
    """Finds a real photo for a scene. Sources are asked in order; a source
    that says "slow down" is left alone for a while."""
    if job["prompt"].startswith("http"):       # a known picture, such as the book's real cover
        req = urllib.request.Request(job["prompt"], headers=UA)
        with urllib.request.urlopen(req, timeout=40) as r:
            kind = r.headers.get("Content-Type", "")
            data = r.read(9_000_000)
        if not kind.startswith("image/") or len(data) < 5000:
            raise ValueError("the cover could not be downloaded")
        ext = ".png" if "png" in kind else ".webp" if "webp" in kind else ".jpg"
        return data, ext, "Cover from Open Library" if "openlibrary" in job["prompt"] else "Picture from the book's fan wiki"
    sources = ([("Pexels", _pexels)] if PEXELS_API_KEY else []) + [("Openverse", _openverse), ("Wikimedia", _wikimedia)]
    words = job["prompt"].split()
    # Start with the whole phrase, then loosen it word by word, so there is
    # nearly always some photo of the right kind of place.
    solo = sorted((w for w in words if len(w) > 4), key=len, reverse=True)[:2]
    queries = list(dict.fromkeys([job["prompt"], " ".join(words[:3]), " ".join(words[:2])] + solo))
    errors = []
    for q in queries:
        for name, search in sources:
            if time.time() < _resting.get(name, 0):
                continue
            try:
                found = search(q)
            except urllib.error.HTTPError as e:
                errors.append(f"{name} {e.code}")
                if e.code in (401, 403, 429):
                    _resting[name] = time.time() + 900
                    log(f"[photos] {name} answered {e.code}, resting for 15 minutes")
                continue
            except Exception as e:
                errors.append(f"{name}: {e}")
                continue
            for item in [f for f in found if f["url"] not in _used][:3]:
                try:
                    req = urllib.request.Request(item["url"], headers=UA)
                    with urllib.request.urlopen(req, timeout=40) as r:
                        kind = r.headers.get("Content-Type", "")
                        data = r.read(9_000_000)
                    if kind.startswith("image/") and 20_000 < len(data) < 9_000_000:
                        _used.add(item["url"])
                        return data, ".png" if "png" in kind else ".webp" if "webp" in kind else ".jpg", item["credit"]
                except Exception as e:
                    errors.append(f"{name} download: {e}")
    raise ValueError("no photo found for '" + job["prompt"] + "' (" + "; ".join(errors[-3:])[:200] + ")")


_painter_rest = {}
_resting_said = {}
_last_pollinations = 0.0


class Resting(Exception):
    """Every painter is out of allowance for now. Not the picture's fault."""


def _fetch(job):
    """Painters are asked in order: Cloudflare, then NVIDIA, then Pollinations.
    One that says it is out of allowance, or has a bad key, is rested for 30 minutes."""
    global _last_pollinations
    errors = []
    painters = []
    if CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN:
        painters.append(("Cloudflare", _cloudflare))
    if NVIDIA_API_KEY:
        painters.append(("NVIDIA", _nvidia))
    for name, paint in painters:
        if time.time() < _painter_rest.get(name, 0):
            continue
        try:
            return paint(job)
        except Exception as e:
            errors.append(str(e))
            text = str(e).lower()
            if any(w in text for w in ("429", "quota", "allocation", "credits", "401", "403", "authentication")):
                _painter_rest[name] = time.time() + 1800
                log(f"[images] {name} is resting for 30 minutes:", str(e)[:200])
    if painters:
        # Pollinations is only used when no other painter is set up: its free
        # pictures are slower, lower quality and carry a watermark.
        if all(time.time() < _painter_rest.get(n, 0) for n, _ in painters):
            raise Resting("today's free allowance is used up on " + " and ".join(n for n, _ in painters))
        raise ValueError(" | ".join(errors)[:400])
    wait = (47 if _key_spent or not POLLINATIONS_TOKEN else IMAGE_INTERVAL) - (time.time() - _last_pollinations)
    if wait > 0:
        time.sleep(wait)
    try:
        _last_pollinations = time.time()
        return _pollinations(job)
    except Exception as e:
        errors.append(str(e))
    raise ValueError(" | ".join(errors)[:400])


def _fake(job):
    """A soft gradient picture, used in tests so no network is needed."""
    rnd = random.Random(job["seed"])
    hue = rnd.random()

    def col(h, s, v):
        r, g, b = colorsys.hsv_to_rgb(h % 1, s, v)
        return f"rgb({int(r * 255)},{int(g * 255)},{int(b * 255)})"

    w, h = job["width"], job["height"]
    if job["kind"] in ("shot", "photo"):
        hills = "".join(
            f'<path d="M0 {h * (0.55 + i * 0.12):.0f} Q {w * 0.3:.0f} {h * (0.4 + i * 0.13 + rnd.random() * 0.1):.0f} '
            f'{w * 0.6:.0f} {h * (0.55 + i * 0.12):.0f} T {w} {h * (0.5 + i * 0.13):.0f} V {h} H 0 Z" '
            f'fill="{col(hue + 0.05 * i, 0.45, 0.42 - i * 0.1)}"/>' for i in range(3))
        body = (f'<rect width="{w}" height="{h}" fill="url(#g)"/>'
                f'<circle cx="{w * 0.72:.0f}" cy="{h * 0.3:.0f}" r="{h * 0.09:.0f}" fill="{col(hue + 0.1, 0.25, 1)}" opacity=".85"/>{hills}')
    else:
        body = (f'<rect width="{w}" height="{h}" fill="url(#g)"/>'
                f'<ellipse cx="{w / 2}" cy="{h * 0.42:.0f}" rx="{w * 0.2:.0f}" ry="{h * 0.2:.0f}" fill="{col(hue + 0.08, 0.35, 0.85)}"/>'
                f'<path d="M{w * 0.12:.0f} {h} Q {w / 2} {h * 0.48:.0f} {w * 0.88:.0f} {h} Z" fill="{col(hue + 0.5, 0.5, 0.45)}"/>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {w} {h}" preserveAspectRatio="xMidYMid slice">'
           f'<defs><linearGradient id="g" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{col(hue, 0.55, 0.5)}"/>'
           f'<stop offset="1" stop-color="{col(hue + 0.12, 0.6, 0.18)}"/></linearGradient></defs>{body}</svg>')
    return svg.encode(), ".svg"


def _loop(photos):
    """One worker finds web photos, the other makes AI pictures, so a slow
    picture service never holds up the photos."""
    wake = _wake_photos if photos else _wake
    while True:
        job = db.next_image(photos)
        if not job:
            wake.wait(timeout=5)
            wake.clear()
            continue
        db.set_image(job["book_id"], job["key"], status="working")
        try:
            credit = None
            if FAKE_IMAGES:
                data, ext = _fake(job)
                credit = "Photo by a test, CC0" if photos else None
            elif photos:
                data, ext, credit = _photo(job)
            else:
                data, ext = _fetch(job)
            folder = MEDIA / job["book_id"]
            folder.mkdir(parents=True, exist_ok=True)
            name = f"{job['key']}_{int(time.time()) % 1000000}{ext}" if job.get("file") else f"{job['key']}{ext}"
            (folder / name).write_bytes(data)
            db.set_image(job["book_id"], job["key"], status="ready", file=name, error=None, credit=credit)
        except Resting as e:
            # Leave the picture in the queue and look again in a few minutes.
            db.set_image(job["book_id"], job["key"], status="queued", error=str(e))
            if time.time() - _resting_said.get("at", 0) > 1500:
                _resting_said["at"] = time.time()
                log(f"[images] waiting: {e}. Pictures stay queued and are painted when it resets.")
            time.sleep(120)
            continue
        except Exception as e:
            attempts = job["attempts"] + 1
            limit = 2 if photos else MAX_ATTEMPTS
            log(f"[{'photos' if photos else 'images'}] {job['key']} failed ({attempts}/{limit}): {e}")
            db.set_image(job["book_id"], job["key"], attempts=attempts, error=str(e)[:300],
                         status="failed" if attempts >= limit else "queued")
            time.sleep(3)
        if not FAKE_IMAGES:
            time.sleep(1.2 if photos else 0.6)
