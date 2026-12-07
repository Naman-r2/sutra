"""Turn a PDF or text file into chapters made of paragraphs. No LLM needed."""
import re
from collections import Counter
from pathlib import Path

HEAD = re.compile(
    r"^(chapter|chap\.|book|part|canto|prologue|epilogue|interlude|introduction|preface|अध्याय)\b"
    r"[\s.:\-–—]*((?:[ivxlcdm]+|\d+|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|"
    r"thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty[\w\-]*|thirty[\w\-]*|"
    r"first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|the\s+\w+)\b)?[\s.:\-–—]*(.{0,70})$",
    re.I,
)
NUMBER_ONLY = re.compile(r"^(?:[IVXLC]{1,7}|\d{1,3})\.?$")
SITE_STAMP = re.compile(r"^\s*(?:www\.)?[\w-]+\.(?:com|net|org)\s*$", re.I)      # a download site's name left on the page
SCENE_BREAK = re.compile(r"^\s*(?:[*#~•◇◆·\-–—_]\s*){3,}$|^\s*[*#]\s*$")
END_PUNCT = ".!?\"”’'…:)»"
PART_WORDS = 2500
MIN_CHAPTER_WORDS = 80


def clean(s):
    s = s.replace("­", "").replace("ﬁ", "fi").replace("ﬂ", "fl").replace("\x00", "")
    return re.sub(r"[ \t]+", " ", s)


def lines_to_paragraphs(lines):
    """Join wrapped lines back into paragraphs."""
    lengths = sorted(len(l.strip()) for l in lines if len(l.strip()) > 25)
    full = lengths[int(len(lengths) * 0.75)] if lengths else 60
    paras, cur = [], ""

    def flush():
        nonlocal cur
        if cur.strip():
            paras.append(cur.strip())
        cur = ""

    soft = False
    for raw in lines:
        was_soft, soft = soft, raw.rstrip().endswith("\u00ad")
        raw = clean(raw)
        s = raw.strip()
        if not s:
            flush()
            continue
        if SCENE_BREAK.match(s):
            flush()
            paras.append("* * *")
            continue
        if is_heading(s) or NUMBER_ONLY.match(s):
            flush()
            paras.append(s)
            continue
        indented = len(raw) - len(raw.lstrip()) >= 2
        if cur and indented and cur[-1] in END_PUNCT:
            flush()
        if cur and was_soft:
            cur += s
        elif cur.endswith("-") and s[0].islower():
            cur = cur[:-1] + s
        else:
            cur = f"{cur} {s}" if cur else s
        if len(s) < full * 0.72 and s[-1] in END_PUNCT:
            flush()
    flush()
    return paras


UNIT = 520


def join_drop_caps(paras):
    """A decorated first letter often comes out of a PDF as a paragraph of
    its own ("T" then "he door opened"). Put it back on its word."""
    out, i = [], 0
    while i < len(paras):
        p = paras[i].strip()
        if len(p) <= 2 and p != "I" and re.fullmatch(r"[A-Z“\"]{1,2}", p) and i + 1 < len(paras) and paras[i + 1][:1].islower():
            out.append(p + paras[i + 1])
            i += 2
        else:
            out.append(paras[i])
            i += 1
    return out


def split_long(paras):
    """Cuts very long paragraphs into smaller units at sentence ends, so a
    page of unbroken text still gets its own beats, speakers and pictures.
    No words are changed."""
    out = []
    for p in paras:
        if len(p) <= UNIT * 1.6:
            out.append(p)
            continue
        cur = ""
        for sent in re.findall(r"[^.!?…]+[.!?…]+[\"”’')\]]*\s*|[^.!?…]+$", p):
            if cur and len(cur) + len(sent) > UNIT:
                out.append(cur.strip())
                cur = ""
            cur += sent
        if cur.strip():
            if out and len(cur) < 90 and len(p) > UNIT * 1.6 and out[-1] in p:
                out[-1] = f"{out[-1]} {cur.strip()}"
            else:
                out.append(cur.strip())
    return out


def is_heading(s):
    s = s.strip()
    if len(s) > 90 or not HEAD.match(s):
        return False
    m = HEAD.match(s)
    word = m.group(1).lower()
    # "Part of me wanted..." is a sentence, not a heading.
    if word in ("book", "part", "introduction", "preface", "canto") and not m.group(2) and m.group(3):
        return False
    return not s.endswith((",", ";")) and len(s.split()) <= 12


def split_by_headings(paras):
    """Returns chapters or None when the text has no usable headings."""
    marks = [i for i, p in enumerate(paras) if is_heading(p)]
    if len(marks) < 2:
        nums = [i for i, p in enumerate(paras) if NUMBER_ONLY.match(p.strip())]
        marks = nums if len(nums) >= 3 else []
    if len(marks) < 2:
        return None
    chapters = []
    if marks[0] > 0:
        chapters.append({"title": "Opening", "paragraphs": paras[: marks[0]]})
    for n, start in enumerate(marks):
        end = marks[n + 1] if n + 1 < len(marks) else len(paras)
        title, body = paras[start].strip(), paras[start + 1 : end]
        # A short line right after "Chapter 3" is usually the chapter's name.
        if body and len(body[0]) < 60 and body[0][-1] not in ".!?\"”," and len(body) > 1:
            title, body = f"{title.rstrip('.:')}: {body[0]}", body[1:]
        chapters.append({"title": title, "paragraphs": body})
    return chapters


def split_into_parts(paras):
    chapters, cur, words = [], [], 0
    for p in paras:
        cur.append(p)
        words += len(p.split())
        if words >= PART_WORDS:
            chapters.append({"title": f"Part {len(chapters) + 1}", "paragraphs": cur})
            cur, words = [], 0
    if cur:
        if chapters and words < PART_WORDS * 0.3:
            chapters[-1]["paragraphs"] += cur
        else:
            chapters.append({"title": f"Part {len(chapters) + 1}", "paragraphs": cur})
    return chapters


NOT_STORY = re.compile(
    r"^(title page|half title|cover|copyright|contents|table of contents|dedication|epigraph|acknowledge?ments?|"
    r"about the (author|translator|publisher|book)|translator.?s (note|preface|introduction)|also by|praise for|"
    r"by the same author|index|bibliography|notes|colophon|imprint)\b", re.I)
BIG_CHAPTER = 6000


def split_big(ch):
    """A "chapter" longer than about 25 minutes is cut at its own inner
    headings if it has them, otherwise into even parts."""
    paras = ch["paragraphs"]
    words = sum(len(p.split()) for p in paras)
    if words <= BIG_CHAPTER:
        return [ch]
    marks = [i for i, p in enumerate(paras) if is_heading(p) or NUMBER_ONLY.match(p.strip())]
    pieces = []
    if len(marks) >= 2:
        if marks[0] > 0:
            pieces.append((ch["title"], paras[: marks[0]]))
        for n, a in enumerate(marks):
            b = marks[n + 1] if n + 1 < len(marks) else len(paras)
            pieces.append((f"{ch['title']}, {paras[a].strip().rstrip('.')}", paras[a + 1: b]))
    else:
        target = words / max(2, round(words / 3200))
        cur, count = [], 0
        for p in paras:
            cur.append(p)
            count += len(p.split())
            if count >= target:
                pieces.append((f"{ch['title']} ({len(pieces) + 1})", cur))
                cur, count = [], 0
        if cur:
            if pieces and count < target * 0.3:
                pieces[-1][1].extend(cur)
            else:
                pieces.append((f"{ch['title']} ({len(pieces) + 1})", cur))
    return [{"title": t, "paragraphs": b} for t, b in pieces]


def tidy(chapters):
    """Drop front matter and scraps, cut oversized chapters, strip stray headings."""
    out = []
    for big in chapters:
        if NOT_STORY.match(big["title"].strip()):
            continue
        for ch in split_big(big):
            body = [p for p in ch["paragraphs"] if not NUMBER_ONLY.match(p.strip()) and not SITE_STAMP.match(p)]
            while body and (body[0] == "* * *" or is_heading(body[0])):
                body = body[1:]
            if sum(len(p.split()) for p in body) < MIN_CHAPTER_WORDS:
                continue
            out.append({"title": ch["title"][:120], "paragraphs": split_long(join_drop_caps(body))})
    return out


def chapters_from_paragraphs(paras):
    chapters = split_by_headings(paras)
    chapters = tidy(chapters) if chapters else []
    if len(chapters) < 2:
        body = [p for p in paras if not is_heading(p)] if not chapters else paras
        chapters = tidy(split_into_parts(body))
    return chapters


# ---- PDF ---------------------------------------------------------------
def strip_running_heads(pages):
    """Remove page numbers and lines repeated at the top or bottom of pages."""
    def norm(l):
        return re.sub(r"\d+", "#", re.sub(r"\s+", "", l.lower()))

    counts = Counter()
    for lines in pages:
        real = [l for l in lines if l.strip()]
        for l in set(map(norm, real[:2] + real[-2:])):
            counts[l] += 1
    limit = max(3, len(pages) * 0.3)
    repeated = {l for l, n in counts.items() if n >= limit}

    # Scanned books often have a shouted title on top of each page, read
    # slightly differently every time ("0 THE ST RANGER o"). Match on letters only.
    def shout(l):
        letters = re.sub(r"[^A-Za-z]", "", l)
        if not (4 <= len(letters) <= 40) or sum(c.isupper() for c in letters) < 0.8 * len(letters):
            return ""
        return letters.lower().strip("o")

    tops = Counter()
    for lines in pages:
        real = [l for l in lines if l.strip()]
        if real and shout(real[0]):
            tops[shout(real[0])] += 1
    shouted = {k for k, n in tops.items() if n >= 3}

    cleaned = []
    for lines in pages:
        real = [l for l in lines if l.strip()]
        edge = set(map(norm, real[:2] + real[-2:]))
        keep = []
        first = real[0] if real else None
        for l in lines:
            n = norm(l)
            if l is first and shout(l) in shouted:
                continue
            if n in edge and (n in repeated or re.fullmatch(r"[\-–—]*#[\-–—]*|page#(of#)?|[ivxlc]{1,7}", n)):
                continue
            keep.append(l)
        cleaned.append(keep)
    return cleaned


def outline_entries(reader):
    """Bookmarks as (title, page_index). Chapters nested under a part are
    used in place of the part itself."""
    try:
        outline = reader.outline
    except Exception:
        return []

    def entry(it):
        try:
            return str(it.title).strip(), reader.get_destination_page_number(it)
        except Exception:
            return None

    got = []
    for i, it in enumerate(outline):
        if isinstance(it, list):
            continue
        e = entry(it)
        if not e or not e[0] or e[1] is None or e[1] < 0:
            continue
        kids = outline[i + 1] if i + 1 < len(outline) and isinstance(outline[i + 1], list) else []
        kids = [k for k in (entry(x) for x in kids if not isinstance(x, list)) if k and k[0] and k[1] is not None and k[1] >= 0]
        got.append(e)
        if len(kids) >= 2:
            for title, page in kids:
                name = f"chapter {title}" if NUMBER_ONLY.match(title) else title
                got.append((f"{e[0]}, {name}", page))
    got.sort(key=lambda x: x[1])
    seen, uniq = set(), []
    for t, p in reversed(got):      # when a part and its first chapter share a page, keep the chapter
        if p not in seen:
            seen.add(p)
            uniq.append((t, p))
    return uniq[::-1]


def read_pdf(path):
    from pypdf import PdfReader

    reader = PdfReader(str(path))
    pages = []
    try:
        # PyMuPDF reads word spacing better than pypdf. It is optional.
        import fitz

        with fitz.open(str(path)) as doc:
            pages = [pg.get_text("text").splitlines() for pg in doc]
    except Exception:
        pages = []
    if len(pages) != len(reader.pages):
        pages = []
        for page in reader.pages:
            try:
                text = page.extract_text() or ""
            except Exception:
                text = ""
            pages.append(text.splitlines())
    if sum(len(" ".join(p)) for p in pages) < 200:
        raise ValueError("This PDF has no readable text. It may be a scan of page images.")
    pages = strip_running_heads(pages)
    meta_title = ""
    try:
        meta_title = (reader.metadata.title or "").strip() if reader.metadata else ""
    except Exception:
        pass

    entries = outline_entries(reader)
    if 3 <= len(entries) <= 300:
        chapters = []
        for n, (title, start) in enumerate(entries):
            end = entries[n + 1][1] if n + 1 < len(entries) else len(pages)
            lines = [l for pg in pages[start:end] for l in pg + [""] if True]
            paras = [p for p in lines_to_paragraphs(lines) if p.strip().lower() != title.lower()]
            chapters.append({"title": title, "paragraphs": paras})
        chapters = tidy(chapters)
        if len(chapters) >= 2:
            return meta_title, chapters

    lines = []
    for pg in pages:
        lines += pg
    return meta_title, chapters_from_paragraphs(lines_to_paragraphs(lines))


def read_text(path):
    raw = Path(path).read_text(encoding="utf-8", errors="ignore")
    return "", chapters_from_paragraphs(lines_to_paragraphs(raw.splitlines()))


def read_book(path, name=None):
    """Returns (title_guess, chapters)."""
    path = Path(path)
    title, chapters = read_pdf(path) if path.suffix.lower() == ".pdf" else read_text(path)
    if not chapters:
        raise ValueError("No readable chapters were found in this file.")
    if not title or len(title) > 90 or title.lower().startswith(("microsoft word", "untitled")):
        title = re.sub(r"[_\-]+", " ", name or path.stem).strip().title()
    return title, chapters
