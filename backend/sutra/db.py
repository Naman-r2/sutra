"""SQLite storage. One small file, plain sqlite3, JSON in text columns."""
import json
import sqlite3
import threading
import time
import uuid

from .config import DATA

_lock = threading.RLock()
_conn = None

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    id TEXT PRIMARY KEY, title TEXT, author TEXT, genre TEXT, theme TEXT,
    style TEXT, blurb TEXT, lore TEXT, created REAL,
    chapter_idx INTEGER DEFAULT 0, para_idx INTEGER DEFAULT 0, beat_idx INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS chapters (
    book_id TEXT, idx INTEGER, title TEXT, words INTEGER, paragraphs TEXT,
    status TEXT DEFAULT 'raw', build TEXT, log TEXT DEFAULT '[]', error TEXT,
    PRIMARY KEY (book_id, idx)
);
CREATE TABLE IF NOT EXISTS images (
    book_id TEXT, key TEXT, kind TEXT, prompt TEXT, seed INTEGER,
    width INTEGER, height INTEGER, status TEXT DEFAULT 'queued',
    file TEXT, attempts INTEGER DEFAULT 0, created REAL,
    PRIMARY KEY (book_id, key)
);
"""


def conn():
    global _conn
    with _lock:
        if _conn is None:
            _conn = sqlite3.connect(DATA / "sutra.db", check_same_thread=False)
            _conn.row_factory = sqlite3.Row
            _conn.executescript(SCHEMA)
            try:
                _conn.execute("ALTER TABLE books ADD COLUMN brief TEXT")
            except sqlite3.OperationalError:
                pass
            for column in ("error", "credit"):
                try:
                    _conn.execute(f"ALTER TABLE images ADD COLUMN {column} TEXT")
                except sqlite3.OperationalError:
                    pass  # column already there
            # A build that was running when the server stopped can be retried.
            _conn.execute("UPDATE chapters SET status='raw' WHERE status='building'")
            _conn.execute("UPDATE images SET status='queued' WHERE status='working'")
            # Pictures that failed last time get a fresh try each time Sutra starts.
            _conn.execute("UPDATE images SET status='queued', attempts=0 WHERE status='failed'")
            _conn.commit()
        return _conn


def run(sql, args=()):
    with _lock:
        cur = conn().execute(sql, args)
        conn().commit()
        return cur


def rows(sql, args=()):
    with _lock:
        return [dict(r) for r in conn().execute(sql, args).fetchall()]


def row(sql, args=()):
    got = rows(sql, args)
    return got[0] if got else None


def new_id():
    return uuid.uuid4().hex[:10]


EMPTY_LORE = {"characters": [], "places": [], "terms": []}


# ---- books -------------------------------------------------------------
def create_book(meta, chapters):
    book_id = new_id()
    run(
        "INSERT INTO books (id,title,author,genre,theme,style,blurb,lore,created,brief) VALUES (?,?,?,?,?,?,?,?,?,?)",
        (book_id, meta["title"], meta.get("author", ""), meta.get("genre", ""), meta.get("theme", "arcane"),
         meta.get("style", ""), meta.get("blurb", ""), json.dumps(EMPTY_LORE), time.time(),
         json.dumps(meta.get("brief") or {}, ensure_ascii=False)),
    )
    for i, ch in enumerate(chapters):
        words = sum(len(p.split()) for p in ch["paragraphs"])
        run(
            "INSERT INTO chapters (book_id,idx,title,words,paragraphs) VALUES (?,?,?,?,?)",
            (book_id, i, ch["title"], words, json.dumps(ch["paragraphs"], ensure_ascii=False)),
        )
    return book_id


def get_book(book_id):
    b = row("SELECT * FROM books WHERE id=?", (book_id,))
    if b:
        b["lore"] = json.loads(b["lore"] or "{}") or dict(EMPTY_LORE)
        b["brief"] = json.loads(b.get("brief") or "{}")
    return b


def list_books():
    out = rows("SELECT id,title,author,genre,theme,blurb,created,chapter_idx,para_idx FROM books ORDER BY created DESC")
    for b in out:
        c = row("SELECT COUNT(*) n, SUM(status='ready') r FROM chapters WHERE book_id=?", (b["id"],))
        b["chapters"] = c["n"]
        b["ready"] = c["r"] or 0
    return out


def delete_book(book_id):
    for table in ("books", "chapters", "images"):
        col = "id" if table == "books" else "book_id"
        run(f"DELETE FROM {table} WHERE {col}=?", (book_id,))


def save_lore(book_id, lore):
    run("UPDATE books SET lore=? WHERE id=?", (json.dumps(lore, ensure_ascii=False), book_id))


def save_progress(book_id, chapter_idx, para_idx, beat_idx):
    run("UPDATE books SET chapter_idx=?, para_idx=?, beat_idx=? WHERE id=?",
        (chapter_idx, para_idx, beat_idx, book_id))


# ---- chapters ----------------------------------------------------------
def list_chapters(book_id):
    return rows("SELECT idx,title,words,status,error FROM chapters WHERE book_id=? ORDER BY idx", (book_id,))


def get_chapter(book_id, idx):
    c = row("SELECT * FROM chapters WHERE book_id=? AND idx=?", (book_id, idx))
    if c:
        c["paragraphs"] = json.loads(c["paragraphs"])
        c["build"] = json.loads(c["build"]) if c["build"] else None
        c["log"] = json.loads(c["log"] or "[]")
    return c


def set_chapter(book_id, idx, **fields):
    for k in ("build", "log"):
        if k in fields and not isinstance(fields[k], str) and fields[k] is not None:
            fields[k] = json.dumps(fields[k], ensure_ascii=False)
    keys = ", ".join(f"{k}=?" for k in fields)
    run(f"UPDATE chapters SET {keys} WHERE book_id=? AND idx=?", (*fields.values(), book_id, idx))


# ---- images ------------------------------------------------------------
def add_image(book_id, key, kind, prompt, seed, width, height):
    run(
        "INSERT OR IGNORE INTO images (book_id,key,kind,prompt,seed,width,height,created) VALUES (?,?,?,?,?,?,?,?)",
        (book_id, key, kind, prompt, seed, width, height, time.time()),
    )


def list_images(book_id):
    return rows("SELECT key,kind,status,file,error,credit FROM images WHERE book_id=?", (book_id,))


def next_image(photos):
    """Web photos and AI pictures are two separate queues."""
    if photos:
        return row("SELECT * FROM images WHERE status='queued' AND kind='photo' ORDER BY created, key LIMIT 1")
    # Covers and portraits first, then scene pictures in reading order.
    return row("SELECT * FROM images WHERE status='queued' AND kind!='photo' ORDER BY (kind='shot'), created, key LIMIT 1")


def set_image(book_id, key, **fields):
    keys = ", ".join(f"{k}=?" for k in fields)
    run(f"UPDATE images SET {keys} WHERE book_id=? AND key=?", (*fields.values(), book_id, key))


def read_so_far(book_id, chapter_idx, para_idx):
    """Everything the reader has read: [(chapter idx, title, paragraphs, build)]."""
    out = []
    for c in rows("SELECT idx,title,paragraphs,build FROM chapters WHERE book_id=? AND idx<=? ORDER BY idx", (book_id, chapter_idx)):
        paras = json.loads(c["paragraphs"])
        if c["idx"] == chapter_idx:
            paras = paras[: para_idx + 1]
        out.append((c["idx"], c["title"], paras, json.loads(c["build"]) if c["build"] else None))
    return out


def repaint(book_id, key, kind, prompt, width=768, height=960):
    """Puts a picture back in the queue with new words."""
    add_image(book_id, key, kind, prompt, 0, width, height)
    run("UPDATE images SET status='queued', attempts=0, error=NULL, credit=NULL, prompt=?, kind=? WHERE book_id=? AND key=?", (prompt, kind, book_id, key))
