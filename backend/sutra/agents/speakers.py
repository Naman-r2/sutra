"""Who tells the chapter and who speaks each line, read from the text's own tags
("...," I say / Sevro says). These rules are applied on top of the Script agent's answer."""
import re
from collections import Counter

from .text import clip, find, norm

# ------------------------------------------------------- who tells, who speaks
QUOTE = re.compile(r"[\"“][^\"”]+[\"”]?")      # the reader cuts a paragraph into spoken parts the same way
SAY = (r"(?:sa(?:y|ys|id)|asks?|asked|repl(?:y|ies|ied)|answer(?:s|ed)?|mutter(?:s|ed)?|whisper(?:s|ed)?|shout(?:s|ed)?|snap(?:s|ped)?|"
       r"growl(?:s|ed)?|call(?:s|ed)?|add(?:s|ed)?|continu(?:e|es|ed)|press(?:es|ed)?|plow(?:s|ed)? on|tr(?:y|ies|ied)|cr(?:y|ies|ied)|"
       r"murmur(?:s|ed)?|sigh(?:s|ed)?|hiss(?:es|ed)?|grunt(?:s|ed)?|demand(?:s|ed)?|agree(?:s|d)?|admit(?:s|ted)?|tells?|told|bark(?:s|ed)?|"
       r"roar(?:s|ed)?|yell(?:s|ed)?|mumble(?:s|d)?|snarl(?:s|ed)?|insist(?:s|ed)?|explain(?:s|ed)?|interrupt(?:s|ed)?|warn(?:s|ed)?|"
       r"joke(?:s|d)?|protest(?:s|ed)?|repeat(?:s|ed)?|echo(?:es|ed)?|beg(?:ins?|an|s|ged)|finish(?:es|ed)?|manage(?:s|d)?|croak(?:s|ed)?|"
       r"rasp(?:s|ed)?|breathe(?:s|d)?|plead(?:s|ed)?|wonder(?:s|ed)?|laugh(?:s|ed)?|chuckle(?:s|d)?|exclaim(?:s|ed)?|declare(?:s|d)?|"
       r"announce(?:s|d)?|observe(?:s|d)?|remark(?:s|ed)?|respond(?:s|ed)?|offer(?:s|ed)?|suggest(?:s|ed)?|scoff(?:s|ed)?|groan(?:s|ed)?|"
       r"sneer(?:s|ed)?|sob(?:s|bed)?|stammer(?:s|ed)?|gasp(?:s|ed)?|drawl(?:s|ed)?|conclude(?:s|d)?|think|thinks|thought)")
NAME = r"[A-Z][\w’'\-]*"
OTHER = "~"      # "he says": the text names nobody, but it is not the one telling the story


class Soft(str):
    """A likely speaker read from the text, used only when the Script agent offers nobody."""


HEADING = re.compile(r"(?i)^(part|chapter|book|episode|volume|act|prologue|epilogue|interlude|section)\b")
_SHE = r"woman|girl|female|lady|queen|princess|mother|sister|daughter|wife|she"
_HE = r"man|boy|male|gentleman|king|prince|father|brother|son|husband|lord|he"


def gender_of(character):
    """"m", "f" or "". The look always starts with what the person is ("a man",
    "a young woman"), so that is the first place to read it from."""
    for text in (str(character.get("appearance") or "")[:60], str(character.get("gender") or "")):
        m = re.search(rf"\b({_SHE}|f)\b|\b({_HE}|m)\b", text, re.I)
        if m:
            return "f" if m.group(1) else "m"
    return ""


def pronoun_gender(paras, name):
    """Reads he or she from the paragraphs that name someone. Used when nothing describes them."""
    words = [re.escape(w) for w in norm(name).split() if len(w) > 2]
    if not words:
        return ""
    named = re.compile(r"\b(?:" + "|".join(words) + r")\b", re.I)
    he = she = 0
    for p in paras:
        if named.search(p):
            told = QUOTE.sub(" ", p)
            he += len(re.findall(r"\b(?:he|him|his|himself)\b", told, re.I))
            she += len(re.findall(r"\b(?:she|her|hers|herself)\b", told, re.I))
    if he >= 3 and he >= 2 * she:
        return "m"
    if she >= 3 and she >= 2 * he:
        return "f"
    return ""


def first_person(paras):
    """True when the telling itself says "I": counted outside the quote marks."""
    told = " ".join(QUOTE.sub(" ", p) for p in paras[:80])
    return len(re.findall(r"\b(?:I|my|me|myself)\b", told)) * 1000 / (len(told.split()) or 1) >= 12


def narrator_from(title, paras, people):
    """The person telling a first-person chapter, when its heading names them:
    "Chapter 63: Lyria: Mashed Taters" is told by Lyria. "" when it does not."""
    if not first_person(paras):
        return ""
    head = " ".join(paras[:3])[:240]
    for part in re.split(r"[:|,–—]|\s-\s", title or ""):
        part = part.strip()
        if not part or len(part.split()) > 3 or HEADING.match(part) or not re.match(r"[A-Z]", part):
            continue
        known = find(people, part)
        if known:
            return known["name"]
        if part.upper() != part and re.search(rf"(?:^|\s){re.escape(part.upper())}\b", head):
            return part      # the page opens with the name in capitals, as a heading
    return ""


def kinds_line(lore):
    """One line for the Casting agent on the kinds of people in this book and how each looks."""
    kinds = [f"{t['term']}: {t['look']}" for t in lore.get("terms", []) if t.get("look")]
    return ("Kinds of people in this book (when someone is one of these, their look starts from it): " + "; ".join(kinds[:8]) + "\n") if kinds else ""


def tail(text, n):
    text = " ".join(str(text).split())
    return text if len(text) <= n else "…" + text[-n:].split(" ", 1)[-1]


def speech_view(text, words=16, cap=360):
    """A speech paragraph cut short for the Script agent. Long quotes lose their
    end, but the telling around them ("Sevro says") is kept whole, because that
    is what names the speaker."""
    out, last = [], 0
    for m in QUOTE.finditer(text):
        between = text[last:m.start()]
        out.append(clip(between, 150) if last else tail(between, 150))
        w = m.group(0).split()
        out.append(m.group(0) if len(w) <= words else " ".join(w[:words]) + "…”")
        last = m.end()
    out.append(clip(text[last:], 150) if last else clip(text, cap))
    return clip(" ".join(x for x in out if x.strip()), cap)


def name_words(people):
    """word -> character name, for every name word that points at one person only."""
    owners = {}
    for c in people:
        for n in [c["name"]] + list(c.get("aliases") or []):
            for w in norm(n).split():
                if len(w) > 2:
                    owners.setdefault(w, set()).add(c["name"])
    return {w: next(iter(v)) for w, v in owners.items() if len(v) == 1}


def _who(token, words, narrator):
    if token in ("I", "we", "We"):
        return narrator or None
    if token.lower() in ("he", "she", "they"):
        return OTHER
    n = norm(token).split()
    return words.get(n[-1]) if n else None


def open_quote(text):
    """True when the paragraph ends inside a speech that the next one carries on."""
    if "“" in text:
        return text.rfind("”") < text.rfind("“")
    return text.count('"') % 2 == 1


def named_speakers(text, words, narrator, carried=None):
    """Who the author says is speaking, for each quoted part of a paragraph.
    A name: the text states it ("...," Sevro says). "": someone outside the cast
    ("the woman demands"). OTHER: "he says". None: the text leaves it open.
    Only plain, certain patterns are read here. Everything else is the Script agent's call."""
    quotes = list(QUOTE.finditer(text))
    out, by_tag = [], []
    for k, m in enumerate(quotes):
        before = text[quotes[k - 1].end() if k else 0: m.start()]
        after = text[m.end(): quotes[k + 1].start() if k + 1 < len(quotes) else len(text)].lstrip(" ,")
        got = None
        a = re.match(rf"(I|we|he|she|they)\s+(?:\w+ly\s+)?{SAY}\b", after)
        b = re.match(rf"(?:the\s+)?({NAME})(?:\s+{NAME})?\s+(?:\w+ly\s+)?{SAY}\b", after) or re.match(rf"{SAY}\s+(?:the\s+)?({NAME})\b", after)
        if a:
            got = _who(a.group(1), words, narrator)
        elif b and b.group(1) not in ("I", "He", "She", "They", "We"):
            got = words.get(norm(b.group(1)), "")
        elif re.match(rf"(?:the|a|an|one of the)\s+[a-z]+(?:\s+[a-z]+)?\s+{SAY}\b|{SAY}\s+(?:the|a|an|one of the)\s+[a-z]", after):
            got = ""      # "the woman demands", "said a voice behind her": nobody in the cast
        if got is None:
            t = re.search(rf"\b(I|he|she|they|{NAME})\s+(?:\w+ly\s+)?{SAY}(?:\s+[\w’'\-]+){{0,4}}\s*[,:]\s*$", before.rstrip())
            if t:
                got = _who(t.group(1), words, narrator)
        by_tag.append(got is not None and bool(a or b))
        if got is None and k == 0 and carried is not None:
            got = carried      # the speech began in the paragraph before
        if got is None:
            # The telling just before the quote. Someone does something, then speech: that someone speaks.
            lead = [x.strip() for x in re.split(r"(?<=[.!?…])\s+", before.strip()) if x.strip()]
            if k and by_tag[k - 1]:
                lead = lead[1:]      # the first sentence is the tag of the quote before: "..." I ask.
            if k and not lead:
                got = out[-1] if out[-1] != OTHER else None      # nothing in between: the same person goes on
            skipped = False
            for sentence in reversed(lead[-3:]):
                if re.match(r"(?:He|She|His|Her)\s", sentence):
                    skipped = True      # "He twirls his fork." Look one sentence back for who "he" is.
                    continue
                d = re.match(rf"(I)\s+[a-z]|(?:The\s+)?({NAME})\s+[a-z]", sentence)
                if d and d.group(1) and not skipped and narrator:
                    # "I look at his plate." then a quote: the narrator answers. Certain when someone else spoke just before.
                    got = narrator if k and out[-1] not in (None, narrator) else Soft(narrator)
                elif d and d.group(2) and d.group(2) not in ("They", "We", "It", "The"):
                    got = words.get(norm(d.group(2)))
                break
            if got is None and skipped:
                got = OTHER      # only "he" or "she" was acting: not the narrator, the Script agent says who
        if got is None:
            # "..." Darrow shakes his head. Often the speaker, not always, so it only fills a gap.
            d = re.match(rf"(?:the\s+)?({NAME})\s+[a-z]", after)
            if d and words.get(norm(d.group(1))):
                got = Soft(words[norm(d.group(1))])
        out.append(got)
    return out


def spoken_to(text, words):
    """The cast member a quote is addressed to by name: "Listen. Lyria, I am sure..." gives Lyria."""
    found = set()
    for m in QUOTE.finditer(text):
        for v in re.finditer(rf"(?:^[\"“]|[,.!?…—]\s+)({NAME})(?=[,.!?…—]|\s*[\"”]|$)", m.group(0)):
            who = words.get(norm(v.group(1)))
            if who:
                found.add(who)
    return found.pop() if len(found) == 1 else ""


def settle_line(text, line, words, narrator, carried=None):
    """Joins what the text states with what the Script agent chose. The text
    wins where it is plain. Returns the finished line and who was speaking at
    the paragraph's end, for a speech that runs on into the next paragraph."""
    asked = line.get("q") if isinstance(line.get("q"), list) else None
    quotes = list(QUOTE.finditer(text))
    if not quotes:
        # No opening mark, but a closing one: the end of a speech begun in the paragraph before.
        n = carried if carried is not None and ("”" in text or text.count('"') == 1) else line.get("n", "")
        return {"n": n, "e": line.get("e", "neutral")}, n
    stated = named_speakers(text, words, narrator, carried)
    final = []
    for k, got in enumerate(stated):
        guess = asked[k] if asked and k < len(asked) else line.get("n", "")
        if got is None:
            got = final[-1] if k and stated[k - 1] == OTHER and not asked else guess
        elif got == OTHER:
            got = guess if guess and norm(guess) != norm(narrator or "") else ""
        elif isinstance(got, Soft):
            got = guess or str(got)
        final.append(got or "")
    weight = Counter()
    for m, who in zip(quotes, final):
        weight[who] += len(m.group(0))
    main = final[0] if weight[final[0]] * 2 >= max(weight.values()) else weight.most_common(1)[0][0]
    out = {"n": main, "e": line.get("e", "neutral")}
    if any(w != main for w in final):
        out["q"] = final
    return out, final[-1]
