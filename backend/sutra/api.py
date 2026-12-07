"""HTTP API and static files. Run with:  python run.py"""
import re

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import db
from .books import ingest, sample
from .media import images, speech
from .pipeline import builder, chat
from .agents import curate, gender_of, narrator_from, portrait_prompt
from .config import (AIRS, CLOUDFLARE_ACCOUNT_ID, CLOUDFLARE_API_TOKEN, FRONTEND, GLOWS, GROQ_API_KEY, GROQ_MODEL, MEDIA,
                     MOODS, MUSIC, NVIDIA_API_KEY, SOUNDS, SPOTIFY_CLIENT_ID, TIMES, UPLOADS)
from .llm import LLMError, get_llm

app = FastAPI(title="Sutra")
MAX_UPLOAD = 80 * 1024 * 1024


db.conn()
builder.backfill_photos()
images.start()


def local_music():
    """Tracks you drop into backend/music/<mood>/ are picked up here."""
    found = {}
    for mood in MOODS:
        folder = MUSIC / mood
        if folder.is_dir():
            files = sorted(f.name for f in folder.iterdir() if f.suffix.lower() in (".mp3", ".ogg", ".wav", ".m4a"))
            if files:
                found[mood] = [f"/music/{mood}/{name}" for name in files]
    return found


@app.get("/api/config")
async def config():
    pictures = "Cloudflare" if CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN else "NVIDIA" if NVIDIA_API_KEY else "Pollinations"
    return {"groq": bool(GROQ_API_KEY), "model": GROQ_MODEL, "spotify_client_id": SPOTIFY_CLIENT_ID, "pictures": pictures, "sounds": SOUNDS,
            "pictures_backup": "NVIDIA" if NVIDIA_API_KEY and pictures == "Cloudflare" else "",
            "music": local_music(), "moods": MOODS, "times": TIMES, "airs": AIRS, "glows": GLOWS, "voices": speech.catalog()}


@app.get("/api/tts")
async def tts(request: Request):
    """One line read aloud in a natural voice, as an mp3. Made once, then served from disk."""
    q = request.query_params
    try:
        pitch = int(q.get("pitch") or 0)
    except ValueError:
        pitch = 0
    path = await run_in_threadpool(speech.say, q.get("text") or "", q.get("voice") or "", pitch)
    if not path:
        raise HTTPException(503, "The natural voices cannot be reached right now.")
    return FileResponse(path, media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=31536000, immutable"})


def with_gender(lore):
    """Every character says whether a man's or a woman's voice should read them."""
    for c in lore["characters"]:
        c["gender"] = gender_of(c)
    return lore


def image_map(book_id):
    out = _image_map(book_id)
    if out.get("cover_web", {}).get("url"):
        out["cover"] = out["cover_web"]      # the real cover, when the web had one
    return out


def _image_map(book_id):
    return {i["key"]: {"status": i["status"], "url": f"/media/{book_id}/{i['file']}" if i["file"] else None, "error": i.get("error"), "credit": i.get("credit")}
            for i in db.list_images(book_id)}


@app.get("/api/books")
async def books():
    out = db.list_books()
    for b in out:
        cover = db.row("SELECT file FROM images WHERE book_id=? AND key IN ('cover_web','cover') AND status='ready' ORDER BY key DESC", (b["id"],))
        b["cover"] = f"/media/{b['id']}/{cover['file']}" if cover else None
        art = db.row("SELECT file FROM images WHERE book_id=? AND kind IN ('shot','photo') AND key!='cover_web' AND status='ready' ORDER BY (kind='shot') DESC, created DESC, key DESC LIMIT 1", (b["id"],))
        b["art"] = f"/media/{b['id']}/{art['file']}" if art else None
    return {"books": out}


def make_book(title_guess, chapters):
    meta = curate(get_llm(), title_guess, chapters)
    book_id = db.create_book(meta, chapters)
    builder.start_build(book_id, 0)      # the Researcher runs first, then the chapter agents
    return book_id


@app.post("/api/books")
async def upload(request: Request):
    form = await request.form()
    f = form.get("file")
    if f is None or not getattr(f, "filename", ""):
        raise HTTPException(400, "Choose a PDF or a text file.")
    name = re.sub(r"[^\w.\- ]", "", f.filename)[-120:] or "book.pdf"
    if not name.lower().endswith((".pdf", ".txt")):
        raise HTTPException(400, "Sutra reads PDF and plain text files.")
    data = await f.read()
    if len(data) > MAX_UPLOAD:
        raise HTTPException(400, "That file is larger than 80 MB.")
    path = UPLOADS / f"{db.new_id()}_{name}"
    path.write_bytes(data)

    def work():
        title, chapters = ingest.read_book(path, name.rsplit(".", 1)[0])
        return make_book(title, chapters)

    try:
        book_id = await run_in_threadpool(work)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"id": book_id}


@app.post("/api/sample")
async def add_sample():
    book_id = await run_in_threadpool(lambda: make_book(sample.TITLE, ingest.chapters_from_paragraphs(
        ingest.lines_to_paragraphs(sample.TEXT.splitlines()))))
    return {"id": book_id}


def need_book(book_id):
    book = db.get_book(book_id)
    if not book:
        raise HTTPException(404, "That book is not in your library.")
    return book


@app.get("/api/books/{book_id}")
async def book_detail(request: Request):
    book_id = request.path_params["book_id"]
    book = need_book(book_id)
    book["chapters"] = db.list_chapters(book_id)
    with_gender(book["lore"])
    book["images"] = image_map(book_id)
    book["resting"] = images.resting()
    return book


@app.delete("/api/books/{book_id}")
async def book_delete(request: Request):
    book_id = request.path_params["book_id"]
    db.delete_book(book_id)
    if re.fullmatch(r"[0-9a-f]{6,16}", book_id):      # its pictures go too, so a removed book leaves nothing behind
        import shutil
        shutil.rmtree(MEDIA / book_id, ignore_errors=True)
    return {"ok": True}


@app.get("/api/books/{book_id}/images")
async def book_images(request: Request):
    return {"images": image_map(request.path_params["book_id"])}


@app.post("/api/books/{book_id}/images/retry")
async def book_images_retry(request: Request):
    images.retry_failed(request.path_params["book_id"])
    return {"ok": True}


@app.put("/api/books/{book_id}/progress")
async def progress(request: Request):
    body = await request.json()
    need_book(request.path_params["book_id"])
    db.save_progress(request.path_params["book_id"], int(body.get("chapter", 0)), int(body.get("para", 0)), int(body.get("beat", 0)))
    return {"ok": True}


@app.get("/api/books/{book_id}/chapters/{idx}")
async def chapter(request: Request):
    book_id, idx = request.path_params["book_id"], int(request.path_params["idx"])
    ch = db.get_chapter(book_id, idx)
    if not ch:
        raise HTTPException(404, "That chapter does not exist.")
    out = {k: ch[k] for k in ("idx", "title", "words", "status", "error", "log")}
    if ch["status"] == "ready":
        out["paragraphs"] = ch["paragraphs"]
        out["build"] = ch["build"]
        book = db.get_book(book_id)
        out["lore"] = with_gender(book["lore"])
        out["images"] = image_map(book_id)
        if out["build"] and "narrator" not in out["build"]:
            # Staged before Sutra noted who tells a first-person chapter: read it from the heading now.
            out["build"]["narrator"] = builder.teller_id(book["lore"], narrator_from(ch["title"], ch["paragraphs"], book["lore"]["characters"]))
    return out


@app.post("/api/books/{book_id}/chapters/{idx}/rescript")
async def chapter_rescript(request: Request):
    """Works out again who says each line. Pictures, scenes and music are not touched."""
    book_id, idx = request.path_params["book_id"], int(request.path_params["idx"])
    need_book(book_id)
    if not get_llm().available:
        raise HTTPException(400, "This needs a Groq key in backend/.env.")
    out = await run_in_threadpool(builder.rescript, book_id, idx)
    if out is None:
        raise HTTPException(400, "Stage this chapter first.")
    return {"ok": True, **out}


@app.post("/api/books/{book_id}/chapters/{idx}/build")
async def chapter_build(request: Request):
    book_id, idx = request.path_params["book_id"], int(request.path_params["idx"])
    need_book(book_id)
    body = {}
    try:
        body = await request.json()
    except Exception:
        pass
    if body.get("again"):
        db.run("UPDATE chapters SET status='raw' WHERE book_id=? AND idx=? AND status IN ('error','ready')", (book_id, idx))
    return {"started": builder.start_build(book_id, idx)}


@app.post("/api/books/{book_id}/chat")
async def chat_with(request: Request):
    book = need_book(request.path_params["book_id"])
    body = await request.json()
    message = str(body.get("message") or "").strip()
    if not message:
        raise HTTPException(400, "Say something first.")
    who_id = str(body.get("who") or "narrator")
    who = {"id": "narrator", "name": "The Narrator"} if who_id == "narrator" else next(
        (c for c in book["lore"]["characters"] if c["id"] == who_id), None)
    if not who:
        raise HTTPException(404, "That character is not in this book.")
    llm = get_llm()
    if not llm.available:
        raise HTTPException(400, "Talking to characters needs a Groq key in backend/.env.")
    history = [h for h in (body.get("history") or []) if isinstance(h, dict)][-8:]
    try:
        out = await run_in_threadpool(chat.talk, llm, book, who, int(body.get("chapter", 0)), int(body.get("para", 0)), message, history)
    except LLMError as e:
        raise HTTPException(502, f"The model did not answer: {e}")
    out["tokens"] = sum(u["tokens"] for u in getattr(llm, "usage", {}).values())
    return out


@app.post("/api/books/{book_id}/characters/{cid}")
async def character_edit(request: Request):
    """Change how a character looks and paint their portrait again. Later
    scene pictures use the new description too."""
    book = need_book(request.path_params["book_id"])
    cid = request.path_params["cid"]
    body = await request.json()
    lore = book["lore"]
    who = next((c for c in lore["characters"] if c["id"] == cid), None)
    if not who:
        raise HTTPException(404, "That character is not in this book.")
    if body.get("remove"):
        lore["characters"] = [c for c in lore["characters"] if c["id"] != cid]
        db.save_lore(book["id"], lore)
        return {"ok": True}
    if body.get("picture") == "wiki":
        # Use the fan wiki's own picture of this person instead of a painted portrait.
        from .sources import wiki
        url = await run_in_threadpool(wiki.picture, (book.get("brief") or {}).get("wiki", ""), who["name"])
        if not url:
            raise HTTPException(404, f"The fan wiki has no picture of {who['name']}.")
        db.repaint(book["id"], f"char_{cid}", "photo", url, 0, 0)
        images.wake()
        return {"ok": True}
    look = str(body.get("appearance") or "").strip()
    if look:
        who["appearance"] = look[:300]
        who["gender"] = gender_of({"appearance": look}) or who.get("gender", "")
        db.save_lore(book["id"], lore)
    db.repaint(book["id"], f"char_{cid}", "portrait", portrait_prompt(book, who))
    images.wake()
    return {"ok": True, "appearance": who.get("appearance", "")}


@app.post("/api/books/{book_id}/recast")
async def recast_book(request: Request):
    """Rewrites the character sheets from the book's own descriptions."""
    book = need_book(request.path_params["book_id"])
    if not get_llm().available:
        raise HTTPException(400, "This needs a Groq key in backend/.env.")
    changed = await run_in_threadpool(builder.recast, book["id"])
    return {"ok": True, "changed": changed, "cast": len(book["lore"]["characters"])}


@app.post("/api/books/{book_id}/restudy")
async def restudy_book(request: Request):
    """Learns what was missed the first time (how the book's peoples look, thin character looks,
    music picks) and paints again the pictures that depend on it."""
    book = need_book(request.path_params["book_id"])
    if not get_llm().available:
        raise HTTPException(400, "This needs a Groq key in backend/.env.")
    return {"ok": True, **(await run_in_threadpool(builder.restudy, book["id"]))}


@app.post("/api/books/{book_id}/portraits/repaint")
async def portraits_repaint(request: Request):
    book = need_book(request.path_params["book_id"])
    for c in book["lore"]["characters"]:
        db.repaint(book["id"], f"char_{c['id']}", "portrait", portrait_prompt(book, c))
    images.wake()
    return {"ok": True, "count": len(book["lore"]["characters"])}


@app.get("/spotify-callback")
async def spotify_callback():
    return FileResponse(FRONTEND / "index.html")


app.mount("/media", StaticFiles(directory=MEDIA), name="media")
app.mount("/music", StaticFiles(directory=MUSIC), name="music")
app.mount("/", StaticFiles(directory=FRONTEND, html=True), name="frontend")
