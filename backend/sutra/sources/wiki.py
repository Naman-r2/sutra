"""Fan wiki lookup. For a well-known book or series, readers have already
written down how each character looks, with care, on its fan wiki. A later
book in a series often never describes its main characters again, so the
book's own text is not enough. This module finds the series' wiki on Fandom
and reads the "Appearance" part of a character's page.

Free, no key. If there is no wiki, or no page, it returns nothing and the
book's own words are used alone.
"""
import json
import re
import urllib.parse
import urllib.request

from ..agents import clip, norm
from ..config import log

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) Sutra/1.0 reading app"}
_pages = {}      # (wiki, name) -> text, so each page is fetched once


def _get(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=15) as r:
        return json.loads(r.read())


def find_wiki(names, must_know=()):
    """names: the series and the book title. Tries the usual Fandom addresses
    for them and returns the first wiki that exists and knows one of the
    `must_know` names (main characters), or "" if none does."""
    slugs = []
    for n in names:
        words = re.findall(r"[a-z0-9]+", str(n or "").lower())
        words = [w for w in words if w not in ("the", "a", "an", "of", "and", "series", "saga", "trilogy", "cycle", "chronicles", "novels", "books")]
        if not words:
            continue
        for slug in ("-".join(words), "".join(words), "-".join(words[:2]), "".join(words[:2])):
            if 3 <= len(slug) <= 40 and slug not in slugs:
                slugs.append(slug)
    for slug in slugs[:8]:
        base = f"https://{slug}.fandom.com/api.php?format=json"
        try:
            site = _get(base + "&action=query&meta=siteinfo")["query"]["general"]
        except Exception:
            continue
        # A wiki with that address exists. Make sure it is about this story.
        known = False
        for who in list(must_know)[:3]:
            try:
                hits = _get(base + "&action=query&list=search&srlimit=3&srsearch=" + urllib.parse.quote(who))["query"]["search"]
                want = {w for w in norm(who).split() if len(w) > 2}
                if any(want & set(norm(h["title"]).split()) for h in hits):
                    known = True
                    break
            except Exception:
                pass
        if known:
            log(f"[wiki] found the fan wiki: {site.get('sitename')} ({slug}.fandom.com)")
            return base
    return ""


def _clean(wikitext):
    t = wikitext
    t = re.sub(r"\{\{[^{}\n|]{1,20}\|([^{}\n|]{1,60})\}\}", r"\1", t)      # {{nowrap|golden}} keeps its word
    for _ in range(4):      # templates can sit inside templates
        t = re.sub(r"\{\{[^{}]*\}\}", "", t)
    t = re.sub(r"<ref[^>]*/>|<ref[\s\S]*?</ref>", "", t)
    t = re.sub(r"\[\[(?:File|Image|Category):[^\]]*\]\]", "", t, flags=re.I)
    t = re.sub(r"\[\[(?:[^\]|]*\|)?([^\]]*)\]\]", r"\1", t)
    t = re.sub(r"\[https?://\S+\s*([^\]]*)\]", r"\1", t)
    t = re.sub(r"<[^>]+>", "", t)
    t = re.sub(r"'{2,}", "", t)
    t = re.sub(r"^=+[^=\n]+=+\s*$", "", t, flags=re.M)
    return re.sub(r"\s+", " ", t).strip()


# Wikis dress their headings up with tags and bold marks: == <big>Appearance</big> ==
MARK = r"(?:\s|</?\w+>|'{2,3})*"
SECTION = re.compile(r"^(=+)" + MARK + r"(?:Physical\s+)?(?:Appearance|Description|Physical description|Physiology|Characteristics|Looks)(?:\s+and\s+[\w ]+)?" + MARK + r"=+\s*$", re.I | re.M)
KIND = re.compile(r"\{\{\s*(?:Character[_ ]|(?=[A-Z][a-z]+[_ ]Character))([A-Z][a-z]+)")      # {{Character_Obsidian ...: the page's template says what kind of person this is
BOX = re.compile(r"^\s*\|\s*(hair|hair colou?r|eyes?|eye colou?r|height|skin|skin colou?r|age|gender|sex|species|race|colou?r)\s*=\s*([^\n]+)$", re.I | re.M)


def section_text(wikitext):
    """The text under the page's Appearance (or Physiology) heading, or ""."""
    m = SECTION.search(wikitext)
    if not m:
        return ""
    level = len(m.group(1))
    rest = wikitext[m.end():]
    nxt = re.search(r"^={1,%d}[^=\n]" % level, rest, flags=re.M)
    text = _clean(rest[: nxt.start()] if nxt else rest[:4000])
    return text if len(text) > 40 else ""


def people(base, term):
    """What the fan wiki says about a kind of people (a caste, a tribe, a species):
    {"name", "about": who they are, "look": how they look}. {} when the wiki has no page for them."""
    want = norm(term)
    if not base or len(want) < 3:
        return {}
    key = (base, "people:" + want)
    if key in _pages:
        return _pages[key]
    out = {}
    try:
        hits = _get(base + "&action=query&list=search&srlimit=4&srsearch=" + urllib.parse.quote(term))["query"]["search"]
        same = lambda t: norm(t) in (want, want.rstrip("s"), want + "s")
        title = next((h["title"] for h in hits if same(h["title"])), "")
        if title:
            wt = _get(base + "&action=parse&prop=wikitext&redirects=1&page=" + urllib.parse.quote(title))["parse"]["wikitext"]["*"]
            head = re.search(r"^=+", wt, flags=re.M)
            out = {"name": title, "about": clip(_clean(wt[: head.start()] if head else wt[:2500]), 420), "look": clip(section_text(wt), 700), "members": []}
            # The page of a people seldom says what colour their hair is. The pages of its members do,
            # so a few of them are read too: what they share is how the people look.
            for cat in (f"Category:{title}s", f"Category:{title}"):
                try:
                    listed = _get(base + "&action=query&list=categorymembers&cmlimit=40&cmnamespace=0&cmtitle=" + urllib.parse.quote(cat))["query"]["categorymembers"]
                except Exception:
                    listed = []
                for m in listed:
                    if len(out["members"]) >= 12:
                        break
                    page = _get(base + "&action=parse&prop=wikitext&redirects=1&page=" + urllib.parse.quote(m["title"]))
                    seen = section_text(page["parse"]["wikitext"]["*"])
                    if len(seen) > 150:
                        out["members"].append(f"{m['title']}: {clip(seen, 380)}")
                if out["members"]:
                    break
    except Exception as e:
        log(f"[wiki] could not read the page for {term}: {e}")
    _pages[key] = out
    return out


def appearance_from(wikitext):
    """The Appearance section of a character page, as plain text. Falls back
    to the facts in the page's info box (hair, eyes, height)."""
    text = section_text(wikitext)
    if text:
        kind = KIND.search(wikitext[:400])
        return (f"Kind of person: {kind.group(1)}. " if kind else "") + clip(text, 1200)
    facts = []
    for key, value in BOX.findall(wikitext[:6000]):
        value = _clean(value)
        if value and len(value) < 80 and value.lower() not in ("unknown", "n/a", "none", "?"):
            facts.append(f"{key.lower()}: {value}")
    return clip("; ".join(dict.fromkeys(facts)), 400) if facts else ""


_books = {}      # (wiki, book title) -> the wikitext of the pages about that book


def _book_pages(base, book_title):
    key = (base, norm(book_title))
    if key in _books:
        return _books[key]
    texts = []
    try:
        want = {w for w in norm(book_title).split() if len(w) > 2}
        seen = set()
        for q in (book_title, f"{book_title} chapter summaries"):
            hits = _get(base + "&action=query&list=search&srlimit=5&srsearch=" + urllib.parse.quote(q))["query"]["search"]
            for h in hits:
                title = h["title"]
                if title in seen or not want or not want <= set(norm(title).split()) or "statistical" in title.lower():
                    continue
                seen.add(title)
                page = _get(base + "&action=parse&prop=wikitext&redirects=1&page=" + urllib.parse.quote(title))
                texts.append(page["parse"]["wikitext"]["*"])
                if len(texts) >= 3:
                    break
    except Exception as e:
        log(f"[wiki] could not read the pages about {book_title}: {e}")
    _books[key] = texts
    return texts


def chapter_notes(base, book_title, chapter_title):
    """What the fan wiki says about one chapter of the book.
    Returns {"pov": who tells the chapter, "summary": what readers wrote about it}, either or both missing.
    Fan wikis list chapters as "Lyria | Mashed Taters", and some carry a summary under each chapter's heading."""
    out = {}
    own = [p.strip() for p in re.split(r"[:|]", chapter_title or "") if p.strip()]
    name = own[-1] if own else ""                       # "Mashed Taters"
    number = re.search(r"\bchapter\s+(\d+)\b", chapter_title or "", re.I)
    if not base or len(norm(name)) < 3:
        return out
    key = re.escape(name).replace(r"\ ", r"\s+").replace("’", "['’]").replace("'", "['’]")
    for text in _book_pages(base, book_title):
        if "pov" not in out:
            m = re.search(rf"^\W*(?:<li>)?\s*([A-Z][\w’' .\-]{{1,40}}?)\s*[|:–—-]\s*'*\s*{key}\s*'*\s*(?:</li>)?\s*$", text, flags=re.M | re.I)
            if m and len(m.group(1).split()) <= 3 and not re.match(r"(?i)chapter|part", m.group(1)):
                out["pov"] = _clean(m.group(1))
        if "summary" not in out:
            heads = [rf"[^=\n]*{key}[^=\n]*"] + ([rf"\s*Chapter\s+{number.group(1)}\b[^=\n]*"] if number else [])
            for h in heads:
                m = re.search(rf"^(=+)({h})=+\s*$", text, flags=re.M | re.I)
                if m:
                    rest = text[m.end():]
                    nxt = re.search(r"^=+[^=\n]", rest, flags=re.M)
                    body = _clean(rest[: nxt.start()] if nxt else rest[:3000])
                    if len(body) > 60:
                        out["summary"] = clip(body, 600)
                        break
    return out


def picture(base, name):
    """The address of the fan wiki's own picture of a character, or "". Readers have already
    drawn and collected the cast of a well-known book, and those pictures are truer than a guess."""
    if not base or not norm(name):
        return ""
    key = (base, "picture:" + norm(name))
    if key in _pages:
        return _pages[key]
    url = ""
    try:
        hits = _get(base + "&action=query&list=search&srlimit=4&srsearch=" + urllib.parse.quote(name))["query"]["search"]
        want = set(norm(name).split())
        plain = [h["title"] for h in hits if "/" not in h["title"] and ":" not in h["title"]]
        # The person's own page: more than the bare name ("Sevro au Barca" for Sevro), or a page that lists the name as an alias.
        titles = [t for t in plain if want & set(norm(t).split()) and (len(norm(t).split()) > 1 or len(want) > 1)]
        named = re.compile(r"(?<![^\W\d_])" + re.escape(name.strip()) + r"(?![^\W\d_])")
        for title in (titles[:2] or plain[:2]):
            page = _get(base + "&action=query&prop=pageimages|revisions&piprop=original&rvprop=content&rvslots=main&rvsection=0&titles=" + urllib.parse.quote(title))
            page = next(iter(page["query"]["pages"].values()))
            head = (((page.get("revisions") or [{}])[0].get("slots") or {}).get("main") or {}).get("*", "")
            if not re.search(r"\{\{\s*\w*Character", head) or (title not in titles and not named.search(head[:3000])):
                continue      # not a character's page, or not this character's
            art = page.get("original") or {}
            if art.get("source") and min(art.get("width", 0), art.get("height", 0)) >= 330 and not re.search(r"icon|logo|symbol|sigil", art["source"], re.I):
                url = art["source"]
                break
    except Exception as e:
        log(f"[wiki] no picture for {name}: {e}")
    _pages[key] = url
    return url


def look(base, name):
    """What the fan wiki says about how `name` looks, or ""."""
    if not base or not norm(name):
        return ""
    key = (base, norm(name))
    if key in _pages:
        return _pages[key]
    text = ""
    try:
        hits = _get(base + "&action=query&list=search&srlimit=4&srsearch=" + urllib.parse.quote(name))["query"]["search"]
        want = set(norm(name).split())
        plain = [h["title"] for h in hits if "/" not in h["title"] and ":" not in h["title"]]
        titles = [t for t in plain if want & set(norm(t).split())]
        for title in titles[:3]:      # the first hit is not always the character's own page
            page = _get(base + "&action=parse&prop=wikitext&redirects=1&page=" + urllib.parse.quote(title))
            found = appearance_from(page["parse"]["wikitext"]["*"])
            if len(found) > len(text):
                text = found
            if len(text) > 120:
                break
        if not text:
            # Some people are filed under another name. The page's own list of names settles it:
            # "Fá" is found on the page that lists "Volsung Great Fá" among its aliases.
            named = re.compile(r"(?<![^\W\d_])" + re.escape(name.strip()) + r"(?![^\W\d_])")
            for title in [t for t in plain if t not in titles][:2]:
                wt = _get(base + "&action=parse&prop=wikitext&redirects=1&page=" + urllib.parse.quote(title))["parse"]["wikitext"]["*"]
                if named.search(wt[:3000]):
                    text = appearance_from(wt)
                    if text:
                        break
    except Exception as e:
        log(f"[wiki] could not read the page for {name}: {e}")
    _pages[key] = text
    return text
