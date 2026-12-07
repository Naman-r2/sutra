"""Finds what the book itself says about how someone looks.

No model is used here. The whole book is searched for sentences that name a
character and also use words about appearance (hair, eyes, build, clothes).
The Casting agent must build its character sheet from these lines, so the
portrait comes from the author's words and not from a guess.
"""
import re

from ..agents import TITLES, clip, norm

CUES = re.compile(
    r"\b(hair\w*|eyes?|eyed|eyebrows?|beard\w*|moustache|mustache|stubble|face[ds]?|cheek\w*|jaw\w*|nose|lips?|skin\w*|complexion|"
    r"tall|taller|short|slender|slim|thin|lean|lanky|wiry|stocky|burly|broad|shoulders?|muscular|muscles|heavyset|petite|"
    r"scar\w*|tattoo\w*|freckl\w+|wrinkl\w+|dimple\w*|"
    r"wore|wears|wearing|dressed|clad|cloak\w*|coat|robes?|armou?r\w*|uniform|dress|gown|tunic|jacket|boots|hat|hood\w*|cape|veil|spectacles|glasses|"
    r"young|younger|old|older|elderly|aged|middle-aged|boyish|girlish|"
    r"pale|tanned|swarthy|dark|fair|blond\w*|golden|silver\w*|grey\w*|gray\w*|white-haired|red-?haired|raven|auburn|ginger|bald\w*|"
    r"braid\w*|curl\w+|ponytail|handsome|beautiful|pretty|ugly|plump|fat|gaunt|limp\w*|hunch\w*|sigils?|"
    r"gold|blue|green|brown|black|red|white|hazel|amber|violet|bronze|feet|foot)\b", re.I)
SENT = re.compile(r"[^.!?…]+[.!?…]+[\"”’')\]]*|[^.!?…]+$")


BODY = r"(?:hair|eyes?|skin|face|beard|nose|jaw|lips?|cheek\w*|shoulders?|arms?|hands?|scars?|tattoos?|sigils?|features)"
IS = r"(?:is|was|has|had|wears|wore|stands|stood|looks|looked|towers|towered|remains|appears|appeared)"
# The feature belongs to the narrator, not to the character named in the sentence.
MINE = re.compile(r"\b(?:my|our|your)\s+(?:\w+\s+){0,2}" + BODY + r"\b", re.I)
# Things true for one moment only. A portrait needs what is always true.
PASSING = re.compile(r"\b(blood\w*|bleed\w*|sweat\w*|dirt\w*|filth\w*|crust\w*|bruis\w*|wound\w*|tears?|crying|closed|shut|grin\w*|smil\w*|frown\w*|scowl\w*|"
                     r"wink\w*|flush\w*|blush\w*|saliva|vomit\w*|mud\w*|soaked|drenched|naked|asleep|sleeping|unconscious)\b", re.I)
LASTING = re.compile(r"\b(tall\w*|short|feet|foot|height|built|build|broad\w*|slender|slim|lean|gaunt|stocky|burly|muscular|skin|hair\w*|eyes?|"
                     r"beard\w*|bald\w*|scar\w*|tattoo\w*|sigils?|gold\w*|bronze|pale|dark|blond\w*|silver\w*|grey\w*|gray\w*|blue|green|brown|black|red|white|"
                     r"hazel|amber|violet|handsome|beautiful|old|young|elderly)\b", re.I)


# Words that actually describe: a colour, a size, a shape. "Her eyes narrow" has none.
DESCRIBES = re.compile(r"\b(tall\w*|short|feet|foot|broad\w*|slender|slim|lean|lanky|wiry|gaunt|stocky|burly|muscular|heavyset|petite|thin|thick\w*|"
                       r"long|cropped|shaved|curly|curled|braided|bald\w*|bearded|scarred|tattooed|freckled|wrinkled|handsome|beautiful|pretty|ugly|"
                       r"gold\w*|bronze|pale|dark|fair|tanned|blond\w*|silver\w*|grey\w*|gray\w*|blue|green|brown|black|red|white|hazel|amber|violet|auburn|raven|"
                       r"old|older|young|younger|elderly|aged|boyish|girlish|colou?r)\b", re.I)


def name_words(name, aliases=()):
    words = set()
    for n in [name, *aliases]:
        for w in re.findall(r"[^\W\d_]+", str(n)):
            if len(w) > 2 and w.lower() not in TITLES and w.lower() not in ("and", "the", "von", "van"):
                words.add(re.escape(w))
    return "|".join(sorted(words, key=len, reverse=True))


def looks(chapters, name, aliases=(), limit=8):
    """chapters: a list of paragraph lists, the whole book.
    Returns up to `limit` sentences that describe how this person looks, in
    book order. A sentence only counts when the person is the one being
    described: "Atlas's skin is grey" or "Cassius is over seven feet tall",
    or a "His eyes are..." sentence right after one about them."""
    names = name_words(name, aliases)
    if not names:
        return []
    named_re = re.compile(rf"\b(?:{names})\b")
    owns = re.compile(rf"\b(?:{names})(?:’s|'s)\s+(?:[\w-]+\s+){{0,3}}{BODY}\b", re.I)
    subject = re.compile(rf"(?<!from )(?<!of )(?<!by )(?<!to )(?<!with )(?<!for )(?<!at )\b(?:{names})\b[^.;:!?\"“”]{{0,30}}\b{IS}\b", re.I)
    found = []
    for ci, paras in enumerate(chapters):
        for pi, p in enumerate(paras):
            if not named_re.search(p):
                continue
            sentences = [s.strip() for s in SENT.findall(p) if s.strip()]
            for si, s in enumerate(sentences):
                cues = {m.group(0).lower() for m in CUES.finditer(s)}
                if not cues or len(s) > 420:
                    continue
                named = bool(named_re.search(s))
                about = lambda t: bool(subject.search(t) or owns.search(t))
                beside = (si > 0 and about(sentences[si - 1])) or (si + 1 < len(sentences) and about(sentences[si + 1]))
                after = beside and re.match(r"[\"“]?(He|She|His|Her)\b", s)
                if owns.search(s):
                    score = 4
                elif named and subject.search(s):
                    score = 3
                elif after and len(cues) >= 2:
                    score = 2
                elif named and len(cues) >= 3:
                    score = 1
                else:
                    continue
                if MINE.search(s) and not owns.search(s):
                    continue
                if owns.search(s) and not (named and subject.search(s)) and not DESCRIBES.search(s):
                    continue      # "her eyes narrow" names a body part but describes nothing
                score += min(3, len({m.group(0).lower() for m in LASTING.finditer(s)})) - 3 * len(PASSING.findall(s))
                if score >= 3:
                    found.append((score, ci, pi, s))
    best = sorted(found, reverse=True)[: limit * 2]
    seen, out = set(), []
    for _, ci, pi, s in sorted(best, key=lambda x: (-x[0], x[1], x[2])):
        key = norm(s)[:60]
        if key not in seen:
            seen.add(key)
            out.append(clip(s, 280))
    return out[:limit]
