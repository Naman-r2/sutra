"""The Researcher. Before any chapter is staged, it looks the book up on
the web and writes a short "book brief": when and where the story is set,
what that world looks like, what its music should sound like, and how the
main characters look. Every later agent works from this brief, so pictures,
portraits and music all fit the same world.

Sources, all free and keyless:
  Wikipedia     what the book is about and where it is set
  Open Library  the real cover and the year it was published
If the book is not known on the web, the brief is written from the opening
pages alone.
"""
import json
import re
import urllib.parse
import urllib.request

from . import wiki
from ..agents import clip, norm
from ..config import MOODS, log
from ..llm import LLMError

UA = {"User-Agent": "Sutra/1.0 (personal reading app)"}


def _get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read())


def _title_words(title):
    return {w for w in norm(title).split() if len(w) > 2 and w not in ("and", "novel", "book")}


def wikipedia(title, author):
    """Plain text of the book's Wikipedia page, or "" if there is no clear match."""
    want = _title_words(title)
    if not want:
        return "", ""
    try:
        q = urllib.parse.quote(f"{title} {author} novel".strip())
        hits = _get(f"https://en.wikipedia.org/w/api.php?action=query&list=search&format=json&srlimit=5&srsearch={q}")["query"]["search"]
        surname = norm(author).split()[-1] if norm(author) else ""
        best = None
        for h in hits:
            page = norm(re.sub(r"\(.*?\)", "", h["title"]))
            if want <= set(page.split()) and len(page.split()) <= len(want) + 2:
                bracket = h["title"].lower()
                score = ("novel" in bracket or "book" in bracket) * 2 + (bool(surname) and surname in (bracket + h.get("snippet", "").lower())) * 2
                score -= any(w in bracket for w in ("film", "tv series", "album", "song", "video game", "disambiguation")) * 3
                if best is None or score > best[0]:
                    best = (score, h["title"])
        if not best or best[0] < 0:
            return "", ""
        t = urllib.parse.quote(best[1])
        pages = _get(f"https://en.wikipedia.org/w/api.php?action=query&prop=extracts&explaintext=1&format=json&redirects=1&titles={t}")["query"]["pages"]
        text = next(iter(pages.values())).get("extract") or ""
        return best[1], text
    except Exception as e:
        log(f"[research] Wikipedia lookup failed: {e}")
        return "", ""


def open_library(title, author):
    """(cover address, first year published) or (None, None)."""
    try:
        q = f"https://openlibrary.org/search.json?limit=5&fields=title,author_name,cover_i,first_publish_year&title={urllib.parse.quote(title)}"
        if author:
            q += f"&author={urllib.parse.quote(author)}"
        want = _title_words(title)
        for d in _get(q).get("docs", []):
            if d.get("cover_i") and want and want <= set(norm(d.get("title", "")).split()):
                return f"https://covers.openlibrary.org/b/id/{d['cover_i']}-L.jpg", d.get("first_publish_year")
    except Exception as e:
        log(f"[research] Open Library lookup failed: {e}")
    return None, None


def series_from(text):
    """The series a book belongs to, read from its Wikipedia page:
    "the sixth book in the Red Rising series" gives "Red Rising"."""
    m = re.search(r"\b(?:in|of) (?:the |his |her |their )?((?:[A-Z][\w'’]+ ?){1,5}?)\s+(?:series|saga|trilogy|tetralogy|cycle|sequence|universe)\b", text[:3000])
    return m.group(1).strip() if m else ""


RESEARCH_SYS = """You are the Researcher for a reading app that stages novels as visual novels.
You get the opening of a book and, when the book is known, text about it from the web.
Write a brief that artists and musicians can work from. Describe the setting only. Never give away the plot.
Return {
"series": the name of the series this book belongs to, or "" if it stands alone or you are not sure,
"leads": [names of two or three main characters, as the opening or the web text gives them],
"era": when the story is set, a few words (for example "present day", "Victorian England, 1890s", "a medieval-style fantasy age"),
"world": one line on where it happens and what kind of world it is,
"look": one line a painter can use: buildings, clothing, technology, light and colours typical of this world,
"music": three to five words for the instrumental music that fits (for example "dark ambient synth score", "celtic fantasy orchestral", "noir jazz piano"),
"cast": [{"name": str, "appearance": one line starting with "a man" or "a woman" and so on, then age, hair, face, clothing}],
  only for characters whose looks are stated in the text you were given. Never guess a look. An empty list is fine,
"score": for each of these moods, one real, well-known instrumental piece that fits this book: MOOD_LIST.
  Use film, game or television scores, or classical and ambient pieces. Nothing with singing. Format each as "Artist - Title"
}."""
RESEARCH_SYS = RESEARCH_SYS.replace("MOOD_LIST", ", ".join(MOODS))


SCORE_SYS = """You choose the music for a reading app that stages a novel as a visual novel.
For each mood, name one real, well-known instrumental piece that fits THIS book: its setting, its era and its tone.
Think of what a film of this book would sound like, and pick from film, television and game scores, or classical and ambient works.
Purely instrumental: no singing, no choir, no chanting, no spoken words. Pieces that are easy to find on Spotify. Do not repeat a piece, and use at least four different composers.
Moods: MOOD_LIST.
Return {"score": {mood: "Artist - Title"}} with every mood filled."""
SCORE_SYS = SCORE_SYS.replace("MOOD_LIST", ", ".join(MOODS))


def pick_score(llm, meta, brief):
    """One instrumental piece per mood, chosen for this book by the stronger model."""
    try:
        out = llm.json("score", SCORE_SYS, f"Book: {meta['title']}" + (f" by {meta['author']}" if meta.get("author") else "")
                       + (f", {meta['genre']}" if meta.get("genre") else "") + (f"\nSeries: {brief['series']}" if brief.get("series") else "")
                       + f"\nSet in: {brief.get('era', '')}. {brief.get('world', '')}\nMusic style: {brief.get('music', '')}")
        score = out.get("score") if isinstance(out.get("score"), dict) else {}
        return {m: clip(score[m], 90) for m in MOODS if isinstance(score.get(m), str) and " - " in score[m]}
    except LLMError as e:
        log(f"[research] no music picks: {e}")
        return {}


def research(llm, meta, opening):
    """Returns the brief. Never raises: a book nobody has heard of still gets
    a brief from its own first pages."""
    title, author = meta["title"], meta.get("author", "")
    page, text = wikipedia(title, author)
    cover, year = open_library(title, author)
    brief = {"era": "", "world": "", "look": "", "music": "", "cast": [], "score": {}, "series": "", "wiki": "", "source": page, "cover": cover, "year": year}
    web = clip(text, 5000) if text else "Nothing was found about this book on the web. Work from the opening alone."
    try:
        out = llm.json("researcher", RESEARCH_SYS,
                       f"Book: {title}" + (f" by {author}" if author else "") + (f", first published {year}" if year else "")
                       + f"\n\nFrom the web:\n{web}\n\nOpening of the book:\n{clip(opening, 2500)}")
        for k, n in (("era", 80), ("world", 200), ("look", 240), ("music", 60)):
            if isinstance(out.get(k), str):
                brief[k] = clip(out[k], n)
        for c in out.get("cast") or []:
            if isinstance(c, dict) and str(c.get("name", "")).strip() and str(c.get("appearance", "")).strip():
                brief["cast"].append({"name": clip(c["name"], 60), "appearance": clip(c["appearance"], 240)})
        brief["cast"] = brief["cast"][:8]
        brief["series"] = series_from(text) or (clip(out["series"], 80) if isinstance(out.get("series"), str) else "")
        leads = [clip(x, 50) for x in (out.get("leads") or []) if isinstance(x, str) and x.strip()][:3]
        # A known book usually has a fan wiki with careful notes on how everyone looks.
        brief["wiki"] = wiki.find_wiki([brief["series"], title], leads) if page and leads else ""
        score = out.get("score") if isinstance(out.get("score"), dict) else {}
        brief["score"] = {m: clip(score[m], 90) for m in MOODS if isinstance(score.get(m), str) and " - " in score[m]}
        if len(brief["score"]) < 6:      # the quick model often leaves these out: ask the stronger one
            brief["score"] = {**pick_score(llm, meta, brief), **brief["score"]}
    except LLMError as e:
        log(f"[research] the researcher could not write a brief: {e}")
    log(f"[research] {title}: web page {'found: ' + page if page else 'not found'}, cover {'found' if cover else 'not found'}, era: {brief['era'] or 'unknown'}, fan wiki {'found' if brief.get('wiki') else 'not found'}")
    return brief
