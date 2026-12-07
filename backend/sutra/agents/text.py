"""Small text helpers shared by every agent: names, clipping, rough guesses."""
import re
import zlib
from collections import Counter

SPEECH = re.compile(r"[\"“”«»]|(?:^|[\s(])[‘'](?=[A-Za-z])[^’']{2,}[’']|^\s*[—–]\s*\w")
STOP = set("the a an and but or if then when while he she it they we you i his her their our my your this that "
           "these those there here what who why how where not no yes oh well now so for in on at to of by with as "
           "mr mrs miss ms dr sir lady lord chapter part book one two three".split())
TITLES = {"mr", "mrs", "miss", "ms", "dr", "sir", "lady", "lord", "the", "old", "young", "master", "captain", "king", "queen"}


NOT_A_PERSON = re.compile(r"^(the )?(narrator|unknown|voice|crowd|everyone|people|villagers|soldiers|guards|elders|men|women|children|others?)$", re.I)


def portrait_prompt(book, character):
    """The words sent to the painter for a character's portrait. The face is
    the subject: no scenery, so two portraits never look like two scenes."""
    brief = book.get("brief") or {}
    era = f" Clothing and hair of {brief['era']}." if brief.get("era") else ""
    look = character.get("appearance") or character["name"]
    return (f"Close-up character portrait, face and shoulders, of {look}.{era} Looking toward the viewer, "
            f"plain dark studio backdrop, soft light from one side, sharp focus on the face. {book['style']}. "
            f"No scenery, no text, no frame.")


def clip(s, n):
    s = " ".join(str(s).split())
    return s if len(s) <= n else s[:n].rsplit(" ", 1)[0] + "…"


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", str(s).lower()).strip("-")[:40] or "x"


def norm(name):
    words = [w for w in re.findall(r"[^\W\d_]+", str(name).lower()) if w not in TITLES]
    return " ".join(words)


def find(entities, name):
    """Find a character or place by name or alias. Also matches a unique
    one-word reference such as "Holmes" for "Sherlock Holmes"."""
    n = norm(name)
    if not n:
        return None
    for e in entities:
        if n in [norm(e["name"])] + [norm(a) for a in e.get("aliases", [])]:
            return e
    if " " not in n:
        hits = [e for e in entities if n in norm(e["name"]).split()]
        if len(hits) == 1:
            return hits[0]
    return None


def seed_for(text):
    return zlib.crc32(text.encode("utf-8")) % 1_000_000


def pick(value, allowed, default):
    v = str(value or "").strip().lower()
    return v if v in allowed else default


def mentions(paras, name, limit=3, width=420):
    """The first few paragraphs that mention a name."""
    words = [w for w in norm(name).split() if len(w) > 2] or [norm(name)]
    pat = re.compile(r"\b(" + "|".join(map(re.escape, words)) + r")\b", re.I)
    got = []
    for i, p in enumerate(paras):
        m = pat.search(p)
        if m:
            a = max(0, m.start() - width // 2)
            got.append((i, ("…" if a else "") + clip(p[a:], width)))
            if len(got) >= limit:
                break
    return got


def guess_names(paras, a, b):
    """Rough name finder for offline mode: capitalised words that repeat mid-sentence."""
    counts = Counter()
    for p in paras[a:b]:
        for m in re.finditer(r"(?<=[a-z,;] )([A-Z][a-z]{2,})", p):
            if m.group(1).lower() not in STOP:
                counts[m.group(1)] += 1
    return [n for n, c in counts.most_common(6) if c >= 2]


LEXICON = {
    "battle": "sword blade fight fought battle blood strike struck charge army war scream attack arrow".split(),
    "dread": "dread horror corpse grave ghost shadow terror creeping rotting scream nightmare".split(),
    "tense": "sudden danger hurry ran fled chase afraid fear trembl whisper hide hid watch".split(),
    "sad": "wept tears grief mourn sorrow alone farewell died death funeral lost".split(),
    "joy": "laugh smile feast dance sang song merry cheer delight happy".split(),
    "mystery": "strange secret riddle curious odd puzzle hidden unknown clue vanish".split(),
    "wonder": "glow shimmer magic marvel wonder star light enchant spell ancient vast".split(),
    "romance": "kiss love beloved heart blush tender embrace".split(),
    "epic": "throne kingdom destiny prophecy legend mountain dragon crown".split(),
}


def guess_mood(text):
    t = text.lower()
    scores = {m: sum(t.count(w) for w in ws) for m, ws in LEXICON.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] >= 2 else "calm"
