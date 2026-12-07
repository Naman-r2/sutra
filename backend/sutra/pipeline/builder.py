"""Runs the agent graph for a chapter in the background and saves the result."""
import json
import re
import threading
import time
import traceback

from .. import db
from ..agents import seed_for
from ..config import log
from ..media import images
from ..sources import evidence, research, wiki
from .graph import ABOUT, ORDER, run_chapter
from ..llm import get_llm

_book_locks = {}
_guard = threading.Lock()


def _lock_for(book_id):
    with _guard:
        return _book_locks.setdefault(book_id, threading.Lock())


def start_build(book_id, idx):
    """Starts a build unless the chapter is already built or building."""
    with _guard:
        ch = db.row("SELECT status FROM chapters WHERE book_id=? AND idx=?", (book_id, idx))
        if not ch or ch["status"] in ("building", "ready"):
            return False
        entries = [{"agent": a, "about": ABOUT[a], "state": "waiting", "note": ""} for a in ORDER]
        entries.insert(0, {"agent": "researcher", "state": "waiting", "note": "",
                           "about": "Looks the book up on the web: its world, its music, its fan wiki, and how its peoples look"})
        db.set_chapter(book_id, idx, status="building", error=None, log=entries)
    threading.Thread(target=_build, args=(book_id, idx, entries), daemon=True, name=f"sutra-build-{idx}").start()
    return True


def _build(book_id, idx, log_entries):
    # One chapter of a book at a time, in order, so the lore stays consistent.
    with _lock_for(book_id):
        started = time.time()
        try:
            book = db.get_book(book_id)
            chapter = db.get_chapter(book_id, idx)
            if not book or not chapter:
                return
            llm = get_llm()
            log_lock = threading.Lock()
            entries = log_entries

            def on_event(agent, state, note):
                with log_lock:
                    for entry in entries:
                        if entry["agent"] == agent:
                            entry["state"] = state
                            entry["note"] = note or entry["note"]
                            entry["runs"] = entry.get("runs", 0) + (state == "running")
                    db.set_chapter(book_id, idx, log=entries)

            if not book.get("brief") or "score" not in book["brief"]:
                # First time this book is staged: research it before anything is drawn.
                on_event("researcher", "running", "")
                opening = db.get_chapter(book_id, 0)["paragraphs"]
                brief = research.research(llm, book, " ".join(opening))
                db.run("UPDATE books SET brief=? WHERE id=?", (json.dumps(brief, ensure_ascii=False), book_id))
                book["brief"] = brief
                has_cover = db.row("SELECT 1 FROM images WHERE book_id=? AND key IN ('cover','cover_web')", (book_id,))
                if has_cover:
                    pass
                elif brief.get("cover"):
                    images.enqueue(book_id, [{"key": "cover_web", "kind": "photo", "width": 0, "height": 0, "seed": 0, "prompt": brief["cover"]}])
                else:
                    images.enqueue(book_id, [{
                        "key": "cover", "kind": "cover", "width": 768, "height": 1024, "seed": seed_for(book["title"]),
                        "prompt": f"Book cover painting for a {book['genre']} story: {book['blurb'] or book['title']}. {brief.get('look', '')} "
                                  f"One strong central image, rich colour. {book['style']}. No text, no letters, no border."}])
                found = f"Found it on the web ({brief['source']}). " if brief.get("source") else "Not found on the web, so working from the opening pages. "
                found += f"Set in {brief['era']}. Music: {brief['music']}. " if brief.get("era") else ""
            else:
                on_event("researcher", "running", "")
                found = ""
            # Every chapter: make sure the book's fan wiki and music picks are known, then learn how any
            # people this chapter names look (a caste, a tribe, a species), before a picture of them is written.
            found += web_study(book_id, llm, " ".join(chapter["paragraphs"]))
            book = db.get_book(book_id)
            on_event("researcher", "done", found.strip() or "Nothing new to look up for this chapter")

            warnings = []

            def warn(agent, why):
                warnings.append({"agent": agent, "why": why[:200]})
                log(f"[build] chapter {idx + 1}: {agent} fell back to rules: {why[:300]}")

            meta = {k: book[k] for k in ("title", "genre", "style", "theme", "brief")}
            whole = whole_book(book_id)
            final = run_chapter(llm, meta, idx, chapter["paragraphs"], book["lore"], on_event, warn,
                                lambda name: sources(book["brief"], whole, name),
                                title=chapter["title"], hint=chapter_hint(book, chapter["title"]))
            for w in warnings:
                for entry in log_entries:
                    if entry["agent"] == w["agent"]:
                        entry["note"] = (entry["note"] + ". " if entry["note"] else "") + "The model call failed, so simple rules were used"

            db.save_lore(book_id, final["lore"])
            # Portraits are painted, in one style, from looks checked against the fan wiki. The wiki's own
            # pictures are fan art in every style and size, so they are only used when the reader asks for one.
            images.enqueue(book_id, final.get("image_jobs") or [])
            scenes = [{k: v for k, v in s.items() if k != "cast_names"} for s in final["scenes"]]
            build = {
                "scenes": scenes,
                "shots": final.get("shots") or [],
                "sounds": {str(i): v for i, v in (final.get("sounds") or {}).items()},
                "warnings": warnings,
                "lines": {str(i): v for i, v in (final.get("lines") or {}).items()},
                "narrator": teller_id(final["lore"], final.get("narrator")),
                "issues": final.get("issues") or [],
                "usage": dict(getattr(llm, "usage", {})),
                "tokens": sum(u["tokens"] for u in getattr(llm, "usage", {}).values()),
                "offline": not llm.available,
                "seconds": round(time.time() - started, 1),
            }
            db.set_chapter(book_id, idx, status="ready", build=build, log=log_entries)
        except Exception as e:
            traceback.print_exc()
            log(f"[build] chapter {idx + 1} stopped: {e}")
            db.set_chapter(book_id, idx, status="error", error=str(e)[:400], log=log_entries)


def backfill_photos():
    """Chapters staged before web photos existed get photo searches now,
    made from the description of the place each moment happens in."""
    for c in db.rows("SELECT book_id, idx, build FROM chapters WHERE status='ready' AND build IS NOT NULL"):
        build = json.loads(c["build"])
        shots = build.get("shots") or []
        if not shots or all("photo" in s for s in shots):
            continue
        book = db.get_book(c["book_id"])
        if not book:
            continue
        places = {p["id"]: p for p in book["lore"]["places"]}
        jobs = []
        for n, sh in enumerate(shots):
            sc = next((s for s in build["scenes"] if s["start"] <= sh["start"] <= s["end"]), None)
            place = places.get(sc.get("place_id")) if sc else None
            words = [w for w in (place.get("description") or place["name"]).replace(",", " ").split() if w.lower() not in ("a", "an", "the", "of", "with")][:5] if place else []
            sh["photo"] = None
            if words:
                sh["photo"] = f"photo_{c['idx']}_{n}"
                jobs.append({"key": sh["photo"], "kind": "photo", "width": 1600, "height": 900, "prompt": " ".join(words), "seed": 0})
        db.set_chapter(c["book_id"], c["idx"], build=build)
        images.enqueue(c["book_id"], jobs)
        log(f"[build] chapter {c['idx'] + 1}: added {len(jobs)} photo searches to an older build")


def teller_id(lore, name):
    """The cast id of the person telling a first-person chapter, or None."""
    from ..agents import find
    who = find(lore["characters"], name) if name else None
    return who["id"] if who else None


def chapter_hint(book, title):
    """What the book's fan wiki says about one chapter: who tells it and, where
    readers wrote one, a short summary. Empty when there is no wiki or no entry."""
    try:
        return wiki.chapter_notes((book.get("brief") or {}).get("wiki", ""), book["title"], title)
    except Exception as e:
        log(f"[wiki] no chapter notes: {e}")
        return {}


def rescript(book_id, idx):
    """Works out again who says each line of a chapter that is already staged.
    Only the Script agent and its checker run, so pictures, scenes and music stay as they are."""
    from ..agents import make_agents
    book, chapter = db.get_book(book_id), db.get_chapter(book_id, idx)
    if not book or not chapter or chapter["status"] != "ready" or not chapter["build"]:
        return None
    with _lock_for(book_id):
        build, lore = chapter["build"], book["lore"]
        llm = get_llm()
        agents = make_agents(llm, lambda agent, why: log(f"[rescript] chapter {idx + 1}: {agent} fell back to rules: {why[:200]}"))
        from ..agents import narrator_from
        hint = chapter_hint(book, chapter["title"])
        known = next((c["name"] for c in lore["characters"] if c["id"] == build.get("narrator")), "")
        state = {"book": {k: book[k] for k in ("title", "genre", "style", "theme", "brief")}, "chapter_idx": idx, "title": chapter["title"],
                 "paragraphs": chapter["paragraphs"], "lore": lore, "scenes": build["scenes"], "hint": hint, "attempts": 0,
                 "narrator": known or narrator_from(chapter["title"], chapter["paragraphs"], lore["characters"]) or hint.get("pov", "")}
        state.update(agents["script"](state))
        state.update(agents["continuity"](state))
        if state["verdict"] == "redo":
            state.update(agents["script"](state))
            state.update(agents["continuity"](state))
        old = build["lines"]
        new = {str(i): v for i, v in state["lines"].items()}
        changed = sum(1 for i, v in new.items() if (old.get(i) or {}).get("n") != v["n"] or (old.get(i) or {}).get("q") != v.get("q"))
        build.setdefault("lines_before", old)      # the first script is kept, in case it is wanted back
        build.update(lines=new, scenes=state["scenes"], issues=state.get("issues") or [], narrator=teller_id(lore, state.get("narrator")))
        build["tokens"] = (build.get("tokens") or 0) + sum(u["tokens"] for u in getattr(llm, "usage", {}).values())
        db.set_chapter(book_id, idx, build=build)
        log(f"[rescript] {book['title']} chapter {idx + 1}: {changed} of {len(new)} spoken paragraphs changed speaker")
        return {"changed": changed, "lines": len(new)}


def sources(brief, whole, name, aliases=()):
    """Everything known about how someone looks: the fan wiki first, when
    the book has one, then the book's own sentences."""
    said = wiki.look((brief or {}).get("wiki", ""), name)
    return ([f"The fan wiki says: {said}"] if said else []) + evidence.looks(whole, name, aliases)


def whole_book(book_id):
    """Every chapter's paragraphs, for searching what the book says."""
    return [json.loads(r["paragraphs"]) for r in db.rows("SELECT paragraphs FROM chapters WHERE book_id=? ORDER BY idx", (book_id,))]


RECAST_SYS = """You are the Casting agent for a visual novel made from a book.
For each character you get their current description and the lines from the book that describe how they look.
Rewrite "appearance" so it follows the book. It must start with what the person is ("a man", "a woman", "a boy", "a girl" or the kind of
creature), then age, build, skin, hair, eyes, face and usual clothing. Keep the exact colours and features from the book's lines.
A line that starts "The fan wiki says" is the fullest source. If it tells how the person changed over time, use how they look at the time of this book.
An age on a fan wiki is often from the first book of a series, so do not state an age unless this book's own lines give it.
Use only lasting features: height, build, skin, hair, eye colour, the shape of the face, permanent scars or marks, what they usually wear.
Ignore anything that is true for one moment: dirt, sweat, blood, fresh wounds, closed eyes, an expression, what they happen to hold.
Ignore a line if the feature in it belongs to someone else. Leave out anything that is not known: never write a body part without describing it, and never write "unspecified".
Where the lines give nothing lasting about something, keep that part of the current description only if it is plain, and drop anything
striking that the book does not state. A short plain description is better than an invented one.
Return {"characters": [{"name": exact name given, "appearance": str}]}."""

KINDS_SYS = """You are the World agent for a visual novel made from a book.
You get names that may be kinds of people in the book: a caste, a tribe, a people, a species. For each you get what the book's fan wiki says and lines from the book.
"look" is one line a painter can use for a typical member: build and height, skin, hair, eyes, marks such as tattoos or scars, and what they usually wear.
Build it only from the text you are given. Where known members are described, the look of the kind is what those members share
(the same hair colour, eye colour, great height, tattoos, weathered skin). A feature counts as shared when two or more members have it,
or when a line says it is usual for the kind ("Obsidian black" eyes, "common in Obsidians"). Put every shared feature in the look.
Leave out anything the text does not state: never fill a gap from memory, and never guess a skin or hair colour.
"meaning" is one short spoiler-free line on who they are.
Leave "look" as "" when the name is not a kind of people, or when nothing is known about how they look.
Return {"kinds": [{"name": exact name given, "meaning": str, "look": str}]}."""


COLOURS = r"white|black|gold|golden|silver|grey|gray|red|brown|blond|blonde|blue|green|amber|violet|copper|bronze"


def shared_features(members):
    """What the described members of a people have in common: a hair colour, an eye colour,
    tattoos. Counted, not guessed: a feature is kept when at least two members have it."""
    from collections import Counter
    seen = Counter()
    for text in members:
        low, got = text.lower(), set()
        for m in re.finditer(rf"\b({COLOURS})(?:,? [\w-]+){{0,2}} hair\b|\bhair\b[^.;]{{0,45}}?\b({COLOURS})\b", low):
            got.add(f"{m.group(1) or m.group(2)} hair")
        for m in re.finditer(rf"\b({COLOURS}) (?:\w+ )?eyes\b|\beyes\b[^.;]{{0,45}}?\b({COLOURS})\b", low):
            got.add(f"{m.group(1) or m.group(2)} eyes")
        if "tattoo" in low:
            got.add("tattoos on the face and body")
        for kind in ("hair", "eyes"):      # one colour each per person: the first one stated
            mine = sorted((x for x in got if x.endswith(kind)), key=lambda x: low.find(x.split()[0]))
            got -= set(mine[1:])
        seen.update(got)
    out = []
    for feature, n in seen.most_common():
        if n >= 2 and not any(o.split()[-1] == feature.split()[-1] for o in out if feature.split()[-1] in ("hair", "eyes")):
            out.append(feature)
    return out


def ensure_wiki(book_id, llm):
    """Finds the book's fan wiki once, for a book that was staged before Sutra looked for one."""
    book = db.get_book(book_id)
    brief = book.get("brief") or {}
    if brief.get("wiki") or brief.get("wiki_checked") == 2:
        return brief.get("wiki", "")
    _, page_text = research.wikipedia(book["title"], book.get("author", ""))
    series = brief.get("series") or research.series_from(page_text)
    if not series:
        try:
            out = llm.json("recast", 'Return {"series": the name of the book series this book belongs to, or "" if it stands alone or you are not sure}.',
                           f"Book: {book['title']}" + (f" by {book['author']}" if book.get("author") else ""))
            series = str(out.get("series") or "")[:80]
        except Exception:
            series = ""
    know = [c["name"] for c in book["lore"]["characters"][:4]] or [c["name"] for c in brief.get("cast", [])[:3]]
    brief["series"] = series
    brief["wiki"] = wiki.find_wiki([series, book["title"]], know) if know else ""
    if know:
        brief["wiki_checked"] = 2
    log(f"[wiki] {book['title']}: series '{series or 'none'}', fan wiki {'found' if brief['wiki'] else 'not found'}")
    db.run("UPDATE books SET brief=? WHERE id=?", (json.dumps(brief, ensure_ascii=False), book_id))
    return brief["wiki"]


def web_study(book_id, llm, text=""):
    """The Researcher's work that goes on through the whole book. Returns a short note for the staging screen."""
    note = ""
    try:
        book = db.get_book(book_id)
        brief = book.get("brief") or {}
        if len(brief.get("score") or {}) < 6:
            brief["score"] = {**research.pick_score(llm, book, brief), **(brief.get("score") or {})}
            db.run("UPDATE books SET brief=? WHERE id=?", (json.dumps(brief, ensure_ascii=False), book_id))
            if brief["score"]:
                note += f"Chose {len(brief['score'])} instrumental pieces for its moods. "
        if ensure_wiki(book_id, llm):
            learned = study_kinds(book_id, text)
            if learned:
                note += "Learned from the fan wiki how these look: " + ", ".join(learned) + ". "
            elif not note:
                note = "The fan wiki had nothing new for this chapter. "
    except Exception as e:      # the web is a help, never a reason to stop a build
        log(f"[research] web study skipped: {e}")
    return note


def study_kinds(book_id, text=""):
    """Learns how the kinds of people in a book look (in Red Rising: an Obsidian, a Gold, a Red),
    from the fan wiki and the book's own lines, and keeps it with the book's words. Pictures that
    show such people then say what they look like. Returns the names it learned.
    `text` is a chapter about to be staged: peoples it names are looked up before its pictures are written."""
    from collections import Counter
    from ..agents import clip, find, norm
    book = db.get_book(book_id)
    brief, lore = book.get("brief") or {}, book["lore"]
    if not brief.get("wiki"):
        return []
    asked = set(brief.get("kinds_asked") or [])      # names already looked up once: never asked twice
    # Candidates: the book's listed words, and capitalised plurals the pictures keep naming.
    seen = Counter()
    for c in db.rows("SELECT build FROM chapters WHERE book_id=? AND status='ready' AND build IS NOT NULL", (book_id,)):
        build = json.loads(c["build"])
        text = " ".join([s.get("about", "") for s in build.get("shots") or []] + [s.get("summary", "") for s in build.get("scenes") or []])
        seen.update(re.findall(r"\b([A-Z][a-z]{3,}s)\b", text))
    here = Counter(re.findall(r"(?<=[a-z,;] )([A-Z][a-z]{3,}s)\b", text))      # capitalised plurals inside sentences
    names = [w for w, n in here.most_common(12) if n >= 3] + [t["term"] for t in lore["terms"]] + [w for w, n in seen.most_common(30) if n >= 2]
    found, done = [], set()
    for name in names:
        key = norm(name).rstrip("s")
        if not key or key in done or key in asked or find(lore["characters"], name) or find(lore["places"], name):
            continue
        done.add(key)
        asked.add(key)
        page = wiki.people(brief["wiki"], name)
        if page and (page.get("look") or page.get("members")):
            found.append((name, page))
        if len(found) >= 10:
            break
    if asked != set(brief.get("kinds_asked") or []):
        brief["kinds_asked"] = sorted(asked)
        db.run("UPDATE books SET brief=? WHERE id=?", (json.dumps(brief, ensure_ascii=False), book_id))
    if not found:
        return []
    whole = whole_book(book_id)
    blocks = []
    for name, page in found:
        lines = evidence.looks(whole, name, [name.rstrip("s"), name.rstrip("s") + "s"], limit=5)
        blocks.append(f"## {name}\nThe fan wiki says: {page.get('about', '')}\nHow they look, from the wiki: {page.get('look') or '(nothing)'}\n"
                      + ("How known members look:\n" + "\n".join(f"- {t}" for t in page["members"][:6]) + "\n" if page.get("members") else "")
                      + "Lines from the book:\n" + ("\n".join(f"- {t}" for t in lines) or "- (none found)"))
    try:
        out = get_llm().json("kinds", KINDS_SYS, f"Book: {book['title']}" + (f" ({brief['series']} series)" if brief.get("series") else "") + "\n\n" + "\n\n".join(blocks))
    except Exception as e:
        log(f"[kinds] could not study the peoples of {book['title']}: {e}")
        return []
    learned = []
    for row in out.get("kinds") or []:
        if not isinstance(row, dict) or not str(row.get("look") or "").strip():
            continue
        name = next((n for n, _ in found if norm(n) == norm(row.get("name"))), None)
        if not name:
            continue
        entry = next((t for t in lore["terms"] if norm(t["term"]).rstrip("s") == norm(name).rstrip("s")), None)
        if not entry:
            entry = {"term": name, "meaning": "", "first": [0, 0]}
            lore["terms"].append(entry)
        shared = shared_features(dict(found)[name].get("members") or [])
        entry["look"] = clip(", ".join([str(row["look"]).strip().rstrip(".")] + [f for f in shared if f.split()[0] not in str(row["look"]).lower()]), 260)
        if str(row.get("meaning") or "").strip():
            entry["meaning"] = clip(row["meaning"], 180)
        learned.append(name)
    db.save_lore(book_id, lore)
    log(f"[kinds] {book['title']}: learned how these look: {', '.join(learned) or 'nobody'}")
    return learned


def web_portraits(book_id):
    """Swaps painted portraits for the fan wiki's own pictures of the characters, where it has them."""
    book = db.get_book(book_id)
    base = (book.get("brief") or {}).get("wiki")
    if not base:
        return []
    got = []
    for c in book["lore"]["characters"]:
        url = wiki.picture(base, c["name"])
        row = db.row("SELECT prompt FROM images WHERE book_id=? AND key=?", (book_id, f"char_{c['id']}"))
        if url and (not row or row["prompt"] != url):
            db.repaint(book_id, f"char_{c['id']}", "photo", url, 0, 0)
            got.append(c["name"])
    images.wake()
    log(f"[wiki] {book['title']}: portraits taken from the fan wiki for {', '.join(got) or 'nobody'}")
    return got


def repaint_shots(book_id, changed=(), limit=60):
    """Writes the picture prompts of staged chapters again from what is known now, and paints again
    the ones that show a kind of people whose look was learned, or a character whose look changed."""
    from ..agents import make_agents
    book = db.get_book(book_id)
    lore = book["lore"]
    art = make_agents(get_llm())["art"]
    meta = {k: book[k] for k in ("title", "genre", "style", "theme", "brief")}
    kinds = [t for t in lore["terms"] if t.get("look")]
    old = {r["key"]: r["prompt"] for r in db.rows("SELECT key, prompt FROM images WHERE book_id=? AND kind='shot'", (book_id,))}
    count = 0
    for c in db.rows("SELECT idx, build FROM chapters WHERE book_id=? AND status='ready' AND build IS NOT NULL ORDER BY idx DESC", (book_id,)):
        build = json.loads(c["build"])
        shots = [{"start": s["start"], "picture": s.get("about", ""), "characters": s.get("characters") or [], "photo": ""} for s in build.get("shots") or []]
        if not shots or not build.get("scenes"):
            continue
        out = art({"book": meta, "lore": lore, "chapter_idx": c["idx"], "scenes": build["scenes"], "shots": shots, "fresh_characters": []})
        for job, shot in zip([j for j in out["image_jobs"] if j["kind"] == "shot"], shots):
            shows_kind = any(f"{t['term']}: {t['look']}" in job["prompt"] for t in kinds)
            if job["key"] in old and job["prompt"] != old[job["key"]] and (shows_kind or set(shot["characters"]) & set(changed)) and count < limit:
                db.repaint(book_id, job["key"], "shot", job["prompt"], 1344, 768)
                count += 1
    images.wake()
    log(f"[repaint] {book['title']}: {count} scene pictures are being painted again")
    return count


def restudy(book_id):
    """Brings a staged book up to what Sutra can do now: the looks of its peoples, the looks of
    characters the first pass could not find, the music picks, and the pictures that depend on them."""
    book = db.get_book(book_id)
    if not book:
        return None
    before = [t["term"] for t in book["lore"]["terms"] if t.get("look")]
    web_study(book_id, get_llm())
    portraits = []      # painted portraits stay; a wiki picture is the reader's choice, one person at a time
    book = db.get_book(book_id)
    kinds = [t["term"] for t in book["lore"]["terms"] if t.get("look") and t["term"] not in before]
    pictures = repaint_shots(book_id) if kinds else 0
    return {"kinds": kinds, "portraits": len(portraits), "music": len((book["brief"] or {}).get("score") or {}), "pictures": pictures}


def recast(book_id, only=None):
    """Checks every character sheet against the book's own words, rewrites the
    ones that do not match, and paints those portraits again."""
    from ..agents import clip, find, portrait_prompt
    book = db.get_book(book_id)
    if not book or not book["lore"]["characters"]:
        return 0
    llm = get_llm()
    whole = whole_book(book_id)
    lore = book["lore"]
    brief = book.get("brief") or {}
    if not brief.get("wiki") and brief.get("wiki_checked") != 2:
        # Find the series this book belongs to, then its fan wiki.
        _, page_text = research.wikipedia(book["title"], book.get("author", ""))
        series = research.series_from(page_text)
        if not series:
            try:
                out = llm.json("recast", 'Return {"series": the name of the book series this book belongs to, or "" if it stands alone or you are not sure}.',
                               f"Book: {book['title']}" + (f" by {book['author']}" if book.get("author") else ""))
                series = str(out.get("series") or "")[:80]
            except Exception:
                series = ""
        brief["series"] = series
        brief["wiki"] = wiki.find_wiki([series, book["title"]], [c["name"] for c in lore["characters"][:4]])
        brief["wiki_checked"] = 2
        log(f"[recast] {book['title']}: series '{series or 'none'}', fan wiki {'found' if brief['wiki'] else 'not found'}")
        db.run("UPDATE books SET brief=? WHERE id=?", (json.dumps(brief, ensure_ascii=False), book_id))
        book["brief"] = brief
    changed = 0
    from ..agents import kinds_line
    people = [c for c in lore["characters"] if only is None or c["id"] in only]
    for a in range(0, len(people), 8):
        batch = people[a: a + 8]
        blocks = []
        for c in batch:
            c["evidence"] = sources(brief, whole, c["name"], c.get("aliases", []))
            lines = "\n".join(f"- {t}" for t in c["evidence"]) or "- (the book gives no clear description)"
            blocks.append(f"## {c['name']}\nCurrent description: {c.get('appearance') or 'none'}\nThe book says:\n{lines}")
        try:
            out = llm.json("recast", RECAST_SYS, f"Book: {book['title']}\n{kinds_line(lore)}\n" + "\n\n".join(blocks))
        except Exception as e:
            log(f"[recast] could not check the cast: {e}")
            continue
        for row in out.get("characters") or []:
            c = find(batch, row.get("name")) if isinstance(row, dict) else None
            look = str((row or {}).get("appearance") or "").strip() if c else ""
            # Drop any part that says nothing: "eyes", "face without specified scars", "clothing unspecified".
            parts = [x.strip() for x in look.split(",")]
            look = ", ".join(x for x in parts if x and not re.fullmatch(r"(?:eyes|face|hair|skin|build)", x, re.I)
                             and not re.search(r"unspecified|not specified|unknown|not described|no description|without specified", x, re.I))
            if c and look and look != c.get("appearance"):
                c["appearance"] = clip(look, 320)
                db.repaint(book_id, f"char_{c['id']}", "portrait", portrait_prompt(book, c))
                changed += 1
    db.save_lore(book_id, lore)
    images.wake()
    log(f"[recast] {book['title']}: {changed} of {len(people)} character sheets rewritten from the book")
    return changed
