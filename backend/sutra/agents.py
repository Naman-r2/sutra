"""The agents. Each one is a function that reads the shared state and returns
only the keys it changed, which is how LangGraph nodes work.

Token rule: agents never get the whole chapter if a smaller view will do.
  scene splitter  sees every paragraph, clipped to its first words
  casting, world  see only the few paragraphs that mention a new name
  director        sees scene summaries only
  illustrator     sees every paragraph, clipped even shorter
  script          sees only paragraphs that contain speech
  continuity, art, music  are plain rules and use no tokens
The author's text is never rewritten. Agents return labels that point at
paragraph numbers.
"""
import re
import zlib
from collections import Counter

from .config import AIRS, EMOTIONS, GLOWS, MOODS, SOUNDS, THEMES, TIMES
from .llm import LLMError

WINDOW = 110          # paragraphs per scene-splitter call
MAX_NEW_CAST = 10
MAX_NEW_PLACES = 8
SCRIPT_BATCH = 30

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


# ---------------------------------------------------------------- curator
CURATOR_SYS = f"""You are the Curator of a reading app that stages novels as visual novels.
From the opening of a book, decide how the whole book should look.
Return: {{"title": str, "author": str or "", "genre": short str, "theme": one of {THEMES},
"style": one line describing a painting style for every illustration in this book
(medium, palette, era, mood; no artist names), "blurb": one spoiler-free sentence}}.
Themes: arcane = high fantasy, gothic = horror or dark tales, noir = crime and mystery,
pastoral = classics and gentle stories, celestial = science fiction, folklore = myth, fable, Indian or eastern tales."""


def curate(llm, title_guess, chapters):
    opening = clip(" ".join(chapters[0]["paragraphs"]), 4200)
    meta = {"title": title_guess, "author": "", "genre": "Fiction", "theme": "pastoral",
            "style": "painterly storybook illustration, soft brushwork, muted rich colours, cinematic light",
            "blurb": ""}
    try:
        out = llm.json("curator", CURATOR_SYS, f"File name suggests the title: {title_guess}\n\nOpening:\n{opening}")
        for k in ("title", "author", "genre", "style", "blurb"):
            if isinstance(out.get(k), str) and out[k].strip():
                meta[k] = clip(out[k], 300 if k in ("style", "blurb") else 90)
        meta["theme"] = pick(out.get("theme"), THEMES, "pastoral")
    except LLMError:
        mood = guess_mood(opening)
        meta["theme"] = {"dread": "gothic", "mystery": "noir", "wonder": "arcane", "epic": "arcane", "battle": "arcane"}.get(mood, "pastoral")
    return meta


# ----------------------------------------------------------------- agents
def make_agents(llm, warn=lambda agent, why: None, find_looks=lambda name: []):
    def scene_splitter(state):
        paras = state["paragraphs"]
        book = state["book"]
        n = len(paras)
        cuts = list(range(0, n, WINDOW))
        if len(cuts) > 1 and n - cuts[-1] < 20:
            cuts.pop()
        # A chapter told as "I": find out who "I" is, so their own lines are theirs.
        hint = state.get("hint") or {}
        told_by_i = first_person(paras)
        teller = (narrator_from(state.get("title", ""), paras, state["lore"]["characters"]) or (hint.get("pov") or "")) if told_by_i else ""
        about = f"Chapter heading: {state['title']}\n" if state.get("title") else ""
        if teller:
            about += f"The chapter is told in the first person by {teller}. List {teller} among the characters of every scene they are in.\n"
        scenes = []
        for w, a in enumerate(cuts):
            b = cuts[w + 1] if w + 1 < len(cuts) else n
            listing = "\n".join(f"[{i}] {clip(paras[i], 170)}" for i in range(a, b))
            try:
                out = llm.json("scene_splitter", SPLIT_SYS,
                               f"Book: {book['title']} ({book['genre']})\n{about}Paragraphs {a} to {b - 1}, each cut short:\n{listing}")
                got = _clean_scenes(out.get("scenes"), a, b)
                said = str(out.get("narrator") or "").strip()
                if told_by_i and not teller and said and len(said.split()) <= 4 and not NOT_A_PERSON.search(said) and said.lower() not in ("i", "me"):
                    teller = clip(said, 60)
            except LLMError as e:
                warn("scene_splitter", str(e))
                got = None
            scenes += got or _rule_scenes(paras, a, b)
        if teller:
            for s in scenes:      # the one telling the story is there in every scene
                if not find([{"name": nm} for nm in s["cast_names"]], teller):
                    s["cast_names"] = [teller] + s["cast_names"][:7]
        return {"scenes": scenes, "narrator": teller}

    def casting(state):
        paras, lore = state["paragraphs"], state["lore"]
        counts = Counter()
        for s in state["scenes"]:
            for name in s["cast_names"]:
                counts[name] += 1
        new = [nm for nm, _ in counts.most_common() if not find(lore["characters"], nm)][:MAX_NEW_CAST]
        if not new:
            return {"new_characters": []}
        blocks, proof = [], {}
        for name in new:
            ex = mentions(paras, name)
            # What the whole book says about how this person looks. The sheet must follow these lines.
            proof[name] = find_looks(name)
            said = "\nThe book describes them like this:\n" + "\n".join(f"- {t}" for t in proof[name]) if proof[name] else "\nThe book gives no clear description of their looks."
            blocks.append(f"## {name}\nFirst seen:\n" + "\n".join(f"- {t}" for _, t in ex) + said)
        known = "; ".join(c["name"] + (f" (also {', '.join(c['aliases'])})" if c.get("aliases") else "")
                          for c in lore["characters"]) or "nobody yet"
        found = []
        try:
            brief = state["book"].get("brief") or {}
            hints = "; ".join(f"{c['name']}: {c['appearance']}" for c in brief.get("cast", []))
            world = f"\nThe story is set in {brief['era']}. {brief.get('look', '')}" if brief.get("era") else ""
            notes = (state.get("hint") or {}).get("summary") or ""
            out = llm.json("casting", CAST_SYS,
                           f"Book: {state['book']['title']} ({state['book']['genre']}){world}\n"
                           + (f"What research says about how the main characters look (use it for them): {hints}\n" if hints else "")
                           + (f"What readers wrote about this chapter (use it only to tell people apart): {notes}\n" if notes else "")
                           + kinds_line(lore)
                           + f"Already in the cast: {known}\n\n"
                           f"New names and where they first appear:\n" + "\n\n".join(blocks))
            for c in out.get("characters") or []:
                if isinstance(c, dict) and str(c.get("name", "")).strip() and not NOT_A_PERSON.search(str(c["name"])) and len(norm(c["name"])) > 1:
                    found.append({
                        "name": clip(c["name"], 60), "same_as": str(c.get("same_as") or "").strip(),
                        "aliases": [clip(a, 60) for a in (c.get("aliases") or []) if isinstance(a, str)][:5],
                        "role": clip(c.get("role") or "", 120), "appearance": clip(c.get("appearance") or "", 260),
                        "personality": clip(c.get("personality") or "", 160),
                        "gender": pick(c.get("gender"), ("male", "female"), ""),
                        "evidence": next((v for k, v in proof.items() if norm(k) == norm(c["name"])), [])[:5],
                    })
        except LLMError as e:
            warn("casting", str(e))
            found = [{"name": nm, "same_as": "", "aliases": [], "role": "", "personality": "",
                      "appearance": f"a character from {state['book']['title']}"} for nm in new]
        for c in found:
            # Man or woman, for the voice that reads their lines: the look says it, else the book's "he" and "she".
            c["gender"] = gender_of(c) or pronoun_gender(paras, c["name"])
        return {"new_characters": found}

    def world(state):
        paras, lore = state["paragraphs"], state["lore"]
        names = []
        for s in state["scenes"]:
            if s["place_name"] and s["place_name"] not in names:
                names.append(s["place_name"])
        new = [nm for nm in names if not find(lore["places"], nm)][:MAX_NEW_PLACES]
        if not new:
            return {"new_places": [], "new_terms": []}
        blocks = []
        for name in new:
            sc = next(s for s in state["scenes"] if s["place_name"] == name)
            ex = mentions(paras[sc["start"]: sc["end"] + 1], name, limit=2) or [(0, clip(paras[sc["start"]], 420))]
            blocks.append(f"## {name}\nScene: {sc['summary']}\n" + "\n".join(f"- {t}" for _, t in ex))
        known = "; ".join(p["name"] for p in lore["places"]) or "none yet"
        known_terms = "; ".join(t["term"] for t in lore["terms"]) or "none yet"
        places, terms = [], []
        try:
            out = llm.json("world", WORLD_SYS,
                           f"Book: {state['book']['title']} ({state['book']['genre']})\nPlaces already known: {known}\n"
                           f"Terms already known: {known_terms}\n\nNew places:\n" + "\n\n".join(blocks))
            for p in out.get("places") or []:
                if isinstance(p, dict) and str(p.get("name", "")).strip():
                    places.append({"name": clip(p["name"], 60), "same_as": str(p.get("same_as") or "").strip(),
                                   "description": clip(p.get("description") or "", 260)})
            for t in out.get("terms") or []:
                if isinstance(t, dict) and str(t.get("term", "")).strip() and str(t.get("meaning", "")).strip():
                    terms.append({"term": clip(t["term"], 40), "meaning": clip(t["meaning"], 180)})
        except LLMError as e:
            warn("world", str(e))
            places = [{"name": nm, "same_as": "", "description": nm} for nm in new]
        return {"new_places": places, "new_terms": terms[:8]}

    def lore_keeper(state):
        """Merges what casting and world found into the book's lore file.
        The lore only grows, so a character described in chapter 1 keeps
        that description for the whole book."""
        lore = {k: [dict(e) for e in v] for k, v in state["lore"].items()}
        paras, ch = state["paragraphs"], state["chapter_idx"]
        fresh_c, fresh_p = [], []

        def first_seen(name):
            hit = mentions(paras, name, limit=1)
            return [ch, hit[0][0] if hit else 0]

        def add(kind, item, fresh):
            entities = lore[kind]
            target = find(entities, item.get("same_as")) if item.get("same_as") else None
            target = target or find(entities, item["name"])
            if target:
                for a in [item["name"]] + item.get("aliases", []):
                    if norm(a) and norm(a) != norm(target["name"]) and a not in target.setdefault("aliases", []):
                        target["aliases"].append(a)
                return
            ids = {e["id"] for e in entities}
            eid = base = slug(item["name"])
            k = 2
            while eid in ids:
                eid, k = f"{base}-{k}", k + 1
            entry = {k2: v for k2, v in item.items() if k2 != "same_as"}
            entry.update(id=eid, first=first_seen(item["name"]))
            entry.setdefault("aliases", [])
            entities.append(entry)
            fresh.append(eid)

        for c in state.get("new_characters") or []:
            add("characters", c, fresh_c)
        for p in state.get("new_places") or []:
            add("places", p, fresh_p)
        have = {norm(t["term"]) for t in lore["terms"]}
        for t in state.get("new_terms") or []:
            if norm(t["term"]) not in have and not find(lore["characters"], t["term"]) and not find(lore["places"], t["term"]):
                lore["terms"].append({**t, "first": first_seen(t["term"])})
                have.add(norm(t["term"]))

        scenes = []
        for s in state["scenes"]:
            s = dict(s)
            ids = []
            for nm in s["cast_names"]:
                c = find(lore["characters"], nm)
                if c and c["id"] not in ids:
                    ids.append(c["id"])
            place = find(lore["places"], s["place_name"])
            s.update(characters=ids, place_id=place["id"] if place else None)
            scenes.append(s)
        return {"lore": lore, "scenes": scenes, "fresh_characters": fresh_c, "fresh_places": fresh_p}

    def director(state):
        scenes = [dict(s) for s in state["scenes"]]
        paras = state["paragraphs"]
        listing = "\n".join(f"[{i}] {s['title']} @ {s['place_name'] or 'unknown place'}: {s['summary']}"
                            for i, s in enumerate(scenes))
        cues = {}
        try:
            out = llm.json("director", DIRECTOR_SYS, f"Book: {state['book']['title']} ({state['book']['genre']})\nScenes:\n{listing}")
            for c in out.get("scenes") or []:
                if isinstance(c, dict) and str(c.get("i", "")).lstrip("-").isdigit():
                    cues[int(c["i"])] = c
        except LLMError as e:
            warn("director", str(e))
        for i, s in enumerate(scenes):
            c = cues.get(i, {})
            text = " ".join(paras[s["start"]: s["end"] + 1])
            mood = pick(c.get("mood"), MOODS, guess_mood(text))
            try:
                level = min(3, max(1, int(c.get("intensity", 2))))
            except (TypeError, ValueError):
                level = 2
            s.update(time=pick(c.get("time"), TIMES, "day"), air=pick(c.get("air"), AIRS, "clear"),
                     glow=pick(c.get("glow"), GLOWS, "neutral"), mood=mood, intensity=level)
        return {"scenes": scenes}

    def illustrator(state):
        """Chooses the moments of the chapter worth a picture and describes
        each one. The reader shows a picture until the next one starts."""
        paras, scenes, lore = state["paragraphs"], state["scenes"], state["lore"]
        want = max(3, min(12, len(paras) // 2)) if len(paras) < 40 else min(14, 10 + len(paras) // 25)
        parts, shots = [], []
        for s in scenes:
            parts.append(f"# Scene: {s['title']} @ {s['place_name'] or 'unknown place'}")
            parts += [f"[{i}] {clip(paras[i], 130)}" for i in range(s["start"], s["end"] + 1)]
        cast = ", ".join(c["name"] for c in lore["characters"]) or "unknown"
        brief = state["book"].get("brief") or {}
        world = f"\nSetting: {brief['era']}. {brief.get('world', '')}" if brief.get("era") else ""
        sounds = {}
        try:
            out = llm.json("illustrator", ILLUSTRATOR_SYS.replace("{N}", str(want)),
                           f"Book: {state['book']['title']} ({state['book']['genre']}){world}\nCast: {cast}\n\n" + "\n".join(parts))
            for row in out.get("sounds") or []:
                if isinstance(row, (list, tuple)) and len(row) >= 2 and str(row[0]).isdigit() and str(row[1]).lower() in SOUNDS and int(row[0]) < len(paras):
                    sounds[int(row[0])] = str(row[1]).lower()
            for sh in out.get("shots") or []:
                if isinstance(sh, dict) and str(sh.get("start", "")).isdigit() and 0 <= int(sh["start"]) < len(paras) and str(sh.get("picture") or "").strip():
                    shots.append({"start": int(sh["start"]), "picture": clip(sh["picture"], 320), "photo": clip(sh.get("photo") or "", 60),
                                  "people": [clip(c, 60) for c in (sh.get("characters") or []) if isinstance(c, str)][:3]})
        except LLMError as e:
            warn("illustrator", str(e))
        shots.sort(key=lambda x: x["start"])
        clean = []
        for sh in shots:
            if not clean or sh["start"] > clean[-1]["start"]:
                clean.append(sh)
        if len(clean) < max(2, want // 2):
            # Rules: spread pictures evenly and describe each from its scene.
            step = max(1, len(paras) // want)
            clean = []
            for i in range(0, len(paras), step):
                sc = next((s for s in scenes if s["start"] <= i <= s["end"]), scenes[0])
                clean.append({"start": i, "picture": f"{sc['place_name'] or sc['title']}. {clip(paras[i], 200)}", "photo": sc["place_name"], "people": []})
            clean = clean[:want]
        clean[0]["start"] = 0
        for sh in clean:
            ids = [c["id"] for c in (find(lore["characters"], n) for n in sh.pop("people")) if c]
            sh["characters"] = list(dict.fromkeys(ids))
        # Sound effects are a spice: a handful per chapter at most, never two close together.
        kept, last = {}, -99
        for i in sorted(sounds):
            if i - last >= 4 and len(kept) < 6:
                kept[i] = sounds[i]
                last = i
        return {"shots": clean[:16], "sounds": kept}

    def storyboard(state):
        """Rewrites each picture from the full text of its moment. The
        Illustrator only saw clipped paragraphs when choosing moments; here
        every chosen moment is read in full, so the picture shows what the
        author wrote: the people, the place and the objects in the passage."""
        paras, lore, scenes = state["paragraphs"], state["lore"], state["scenes"]
        shots = [dict(sh) for sh in state.get("shots") or []]
        if not shots:
            return {"shots": shots}
        places = {p["id"]: p for p in lore["places"]}
        blocks = []
        for n, sh in enumerate(shots):
            sc = next((s for s in scenes if s["start"] <= sh["start"] <= s["end"]), scenes[0])
            end = shots[n + 1]["start"] if n + 1 < len(shots) else len(paras)
            passage, i = "", sh["start"]
            while i < min(end, len(paras)) and len(passage) < 620:
                passage += " " + paras[i]
                i += 1
            place = places.get(sc.get("place_id"))
            here = [c["name"] for c in lore["characters"] if c["id"] in sc.get("characters", [])]
            blocks.append(f"## {n}\nPlace: {sc['place_name'] or 'not named'}" + (f" ({place['description']})" if place and place.get("description") else "")
                          + f"\nIn this scene: {', '.join(here) or 'unknown'}\nPassage: {clip(passage, 680)}")
        brief = state["book"].get("brief") or {}
        world = f"\nSetting: {brief['era']}. {brief.get('look', '')}" if brief.get("era") else ""
        try:
            out = llm.json("storyboard", STORYBOARD_SYS, f"Book: {state['book']['title']} ({state['book']['genre']}){world}\n\n" + "\n\n".join(blocks))
            for row in out.get("shots") or []:
                if isinstance(row, dict) and str(row.get("i", "")).isdigit() and int(row["i"]) < len(shots) and str(row.get("picture") or "").strip():
                    sh = shots[int(row["i"])]
                    sh["picture"] = clip(row["picture"], 420)
                    ids = [c["id"] for c in (find(lore["characters"], nm) for nm in (row.get("characters") or []) if isinstance(nm, str)) if c]
                    if ids or row.get("characters") == []:
                        sh["characters"] = list(dict.fromkeys(ids))[:3]
        except LLMError as e:
            warn("storyboard", str(e))
        return {"shots": shots}

    def script(state):
        paras, lore, scenes = state["paragraphs"], state["lore"], state["scenes"]
        speech = [i for i, p in enumerate(paras) if SPEECH.search(p)]
        lines = dict(state.get("lines") or {})
        todo = [i for i in speech if i in set(state.get("redo") or speech)]
        names = [c["name"] for c in lore["characters"]]
        scene_of = {}
        for si, s in enumerate(scenes):
            for i in range(s["start"], s["end"] + 1):
                scene_of[i] = si
        teller = find(lore["characters"], state.get("narrator")) if state.get("narrator") else None
        name_of = lambda x: (find(lore["characters"], x) or {}).get("name", "") if isinstance(x, str) and x.strip() else ""
        hint = state.get("hint") or {}
        about = f"Cast of the book: {', '.join(names) or 'unknown'}\n"
        if teller:
            about += (f"This chapter is told in the first person by {teller['name']}. In the telling, \"I\" is {teller['name']}: "
                      f"a quote tagged \"I say\" or \"I ask\" is spoken by {teller['name']}, and \"he says to me\" is someone else speaking to {teller['name']}.\n")
        if hint.get("summary"):
            about += f"What readers wrote about this chapter: {hint['summary']}\n"
        if state.get("feedback"):
            about += f"A checker rejected the last attempt: {state['feedback']}\n"
        asked = dict(state.get("asked") or {})      # what the model chose, before the text's own tags are applied
        words = name_words(lore["characters"])
        # On a second try only the doubtful lines are asked again, shown with the settled lines on either side.
        again = set(todo) if state.get("redo") else set()
        shown = [i for k, i in enumerate(speech) if not again or i in again or (k and speech[k - 1] in again)
                 or (k + 1 < len(speech) and speech[k + 1] in again)]
        for a in range(0, len(shown), SCRIPT_BATCH):
            batch = shown[a: a + SCRIPT_BATCH]
            want = set(batch) & set(todo)
            parts, last, prev = [], None, None
            for i in batch:
                si = scene_of.get(i, 0)
                if si != last:
                    here = [c["name"] for c in lore["characters"] if c["id"] in scenes[si]["characters"]]
                    parts.append(f"# New scene. Present: {', '.join(here) or 'unknown'}")
                    last = si
                if prev is not None and i - prev > 1:
                    # The telling between two speeches often says who turns up or who is being looked at.
                    parts.append(f"(between, not speech) {tail(' '.join(paras[max(prev + 1, i - 2): i]), 200)}")
                elif prev is None and i > 0 and not SPEECH.search(paras[i - 1]):
                    parts.append(f"(just before, not speech) {tail(paras[i - 1], 200)}")
                if i not in want and i in lines:
                    parts.append(f"({i}, already settled: {lines[i].get('n') or 'nobody in the cast'}) {speech_view(paras[i], 10, 200)}")
                else:
                    parts.append(f"[{i}] {speech_view(paras[i])}")
                prev = i
            before = [i for i in speech if i < batch[0]][-3:]
            carry = "".join(f"[{i}] was spoken by {lines[i]['n'] or 'nobody in the cast'}\n" for i in before if i in lines)
            try:
                out = llm.json("script", SCRIPT_SYS, about + (f"\nThe lines just before these:\n{carry}" if carry else "")
                               + "\nParagraphs with speech:\n" + "\n".join(parts))
                for row in out.get("lines") or []:
                    if isinstance(row, (list, tuple)) and len(row) >= 2 and str(row[0]).isdigit() and int(row[0]) in want:
                        who = row[1]
                        line = {"e": pick(row[2] if len(row) > 2 else "", EMOTIONS, "neutral")}
                        if isinstance(who, (list, tuple)):      # one name for each quoted part
                            line["q"] = [name_of(x) or clip(x or "", 40) if isinstance(x, str) else "" for x in who][:12]
                            who = next((x for x in line["q"] if x), "")
                        line["n"] = clip(who or "", 40) if isinstance(who, str) else ""
                        asked[int(row[0])] = line
            except LLMError as e:
                warn("script", str(e))
            # The text's own tags ("...," I say) are applied on top of the model's choice, one batch at a time,
            # so the next batch already sees settled names.
            for i in sorted(want):
                carried = None
                if i - 1 in lines and open_quote(paras[i - 1]):      # a speech that runs on from the paragraph before
                    carried = (lines[i - 1].get("q") or [lines[i - 1]["n"]])[-1]
                lines[i], _ = settle_line(paras[i], asked.get(i) or {"n": "", "e": "neutral"}, words, teller["name"] if teller else "", carried)
            # A bare quote with no tag: if the very next line answers someone by name
            # ("Listen. Lyria, ..."), that someone said it. The same when the line before calls on them.
            bare = lambda i: len(QUOTE.findall(paras[i])) == 1 and len(QUOTE.sub("", paras[i]).strip()) < 12
            for i in sorted(want):
                if not bare(i) or (i - 1 in lines and open_quote(paras[i - 1])):
                    continue
                for j in (i + 1, i - 1):
                    if j in speech and 0 <= j < len(paras) and (j in lines or j in asked):
                        who, other = spoken_to(paras[j], words), (lines.get(j) or asked.get(j) or {}).get("n", "")
                        if who and norm(who) != norm(other) and norm(who) != norm(lines[i]["n"]):
                            lines[i] = {"n": who, "e": lines[i].get("e", "neutral")}
                            break
        for i, ln in lines.items():
            c = find(lore["characters"], ln["n"]) if ln["n"] else None
            ln["s"] = c["id"] if c else None
            if c:
                ln["n"] = c["name"]
            if ln.get("q"):
                ln["q"] = [name_of(x) for x in ln["q"]]
                if all(x == ln["q"][0] for x in ln["q"]):
                    ln.pop("q")
        return {"lines": lines, "speech": speech, "asked": asked, "attempts": state.get("attempts", 0) + 1}

    def continuity(state):
        """Checks the script against the lore. No LLM: these are facts that
        can be checked with plain rules, so no tokens are spent here."""
        lines, speech, paras = state["lines"], state["speech"], state["paragraphs"]
        scenes = [dict(s) for s in state["scenes"]]
        missing = [i for i in speech if i not in lines]
        unknown = [i for i in speech if i in lines and lines[i]["n"] and not lines[i]["s"]
                   and lines[i]["n"].lower() not in ("narrator", "unknown", "?")]
        # People take turns. A run of bare quotes, one after another, all given to
        # the same person means the script lost track of who is answering whom.
        bare = lambda i: i in lines and lines[i]["n"] and not lines[i].get("q") and len(QUOTE.sub("", paras[i]).strip()) < 12
        stuck = [i for i in speech if bare(i) and bare(i - 1) and lines[i]["n"] == lines[i - 1]["n"] and not open_quote(paras[i - 1])]
        issues = []
        if missing:
            issues.append(f"{len(missing)} speech paragraphs were left without a speaker")
        if unknown:
            who = sorted({lines[i]["n"] for i in unknown})[:6]
            issues.append(f"speakers not in the cast: {', '.join(who)}")
        if stuck:
            issues.append(f"{len(stuck)} lines of back-and-forth talk were given to the same person as the line before")
        gaps = [i for i, s in enumerate(scenes) if i and s["start"] != scenes[i - 1]["end"] + 1]
        if gaps:
            issues.append("scene boundaries do not line up")
        # Someone who speaks in a scene is in that scene.
        for s in scenes:
            ids = list(s.get("characters") or [])
            for i in range(s["start"], s["end"] + 1):
                who = lines.get(i, {}).get("s")
                if who and who not in ids:
                    ids.append(who)
            s["characters"] = ids
        bad = len(missing) + len(unknown) + len(stuck)
        redo = (bad > max(2, 0.25 * len(speech)) or stuck) and state.get("attempts", 0) < 2
        again = sorted(set(missing + unknown + [j for i in stuck for j in (i - 1, i)]))
        return {"issues": issues, "verdict": "redo" if redo else "pass", "scenes": scenes,
                "redo": again if redo else [],
                "feedback": ("; ".join(issues) + ". Use only names from the cast list, or \"\" if truly unclear. In talk without tags the speakers take turns.") if redo else ""}

    def art(state):
        """Writes the final image prompts: a portrait for each new character
        and a picture for each moment the illustrator chose. Characters in a
        picture are always described with the same words from the lore, and
        every picture has a fixed seed, so asking again gives the same image."""
        book, lore, ch = state["book"], state["lore"], state["chapter_idx"]
        brief = book.get("brief") or {}
        world = f" Set in {brief['era']}: {brief.get('look', '')}".rstrip(": ") + "." if brief.get("era") else ""
        style = book["style"]
        light = {"dawn": "pale dawn light", "day": "daylight", "dusk": "low dusk light", "night": "night, deep shadows"}
        air = {"rain": "rain falling", "snow": "snow falling", "fog": "drifting fog", "embers": "sparks in the air",
               "fireflies": "fireflies", "stars": "starry sky", "dust": "dust in the light"}
        # Kinds of people the book has (a caste, a tribe, a species) and how one of them looks.
        kinds = [t for t in lore["terms"] if t.get("look")]

        def kind_notes(text):
            # Only when the picture shows such people: "the Obsidians", "an Obsidian warrior". Not "Obsidian runes".
            def shown(t):
                one = re.escape(t["term"].rstrip("s"))
                return re.search(rf"\b{one}s\b|\b{one}\s+(?:warriors?|soldiers?|guards?|giants?|raiders?|men|man|women|woman|braves?|children|child|bodyguards?|army|horde|host)\b"
                                 rf"|\b(?:an?|the|one|each|every|huge|giant|towering)\s+{one}\b(?!\s+[a-z])", text)
            notes = [f"{t['term']}: {t['look']}." for t in kinds if shown(t)]
            return (" " + " ".join(notes[:2])) if notes else ""

        jobs = []
        for cid in state.get("fresh_characters") or []:
            c = next(x for x in lore["characters"] if x["id"] == cid)
            jobs.append({"key": f"char_{cid}", "kind": "portrait", "width": 768, "height": 960,
                         "prompt": portrait_prompt(book, c), "seed": seed_for(book["title"] + cid)})
        shots = []
        for n, sh in enumerate(state.get("shots") or []):
            sc = next((s for s in state["scenes"] if s["start"] <= sh["start"] <= s["end"]), state["scenes"][0])
            spot = next((p for p in lore["places"] if p["id"] == sc.get("place_id")), None)
            where = f" The place: {spot['description']}." if spot and spot.get("description") and spot["description"].lower() not in sh["picture"].lower() else ""
            who = [c for c in lore["characters"] if c["id"] in sh["characters"]][:3]
            people = " ".join(f"{c['name']} is {c.get('appearance') or 'a figure'}." for c in who)
            mood = ", ".join(x for x in (light.get(sc.get("time")), air.get(sc.get("air")), f"{sc.get('mood', 'calm')} mood") if x)
            key = f"shot_{ch}_{n}"
            jobs.append({"key": key, "kind": "shot", "width": 1344, "height": 768,
                         "prompt": f"{sh['picture']} {people}{kind_notes(sh['picture'])}{where}{world} {mood}. Cinematic wide composition, the subject in the middle of the frame. "
                                   f"{style}. No text, no captions, no watermark.",
                         "seed": seed_for(book["title"] + key)})
            # A real photo of the setting, found on the web. It shows at once
            # and stays until the painted picture for this moment is ready.
            query = sh.get("photo") or sc.get("place_name") or ""
            if query:
                jobs.append({"key": f"photo_{ch}_{n}", "kind": "photo", "width": 1600, "height": 900, "prompt": query,
                             "seed": 0})
            shots.append({"start": sh["start"], "key": key, "photo": f"photo_{ch}_{n}" if query else None,
                          "characters": sh["characters"], "about": sh["picture"]})
        return {"image_jobs": jobs, "shots": shots}

    def music(state):
        """Picks a music mood per scene. Music that changes every minute is
        tiring, so a track is held across short scenes and across moods of
        the same family. Only a peak moment always gets its own music."""
        family = {"calm": 1, "joy": 1, "romance": 1, "wonder": 2, "epic": 2, "mystery": 3, "tense": 3, "dread": 3, "battle": 4, "sad": 5}
        scenes, prev = [], None
        for s in state["scenes"]:
            s = dict(s)
            tag = s["mood"]
            short = s["end"] - s["start"] < 6
            if prev and tag != prev and s["intensity"] < 3 and (short or family.get(tag) == family.get(prev)):
                tag = prev
            s["music"] = prev = tag
            scenes.append(s)
        return {"scenes": scenes}

    return {"scene_splitter": scene_splitter, "casting": casting, "world": world, "lore_keeper": lore_keeper,
            "director": director, "illustrator": illustrator, "storyboard": storyboard, "script": script, "continuity": continuity, "art": art, "music": music}


# ---------------------------------------------------------------- prompts
SPLIT_SYS = """You are the Scene Splitter for a visual novel made from a book.
You get numbered paragraphs, each cut short. Group them into scenes.
Start a new scene only when the place or the time changes. Most scenes run 8 to 30 paragraphs.
Every paragraph belongs to exactly one scene, in order, with no gaps.
Return {"scenes": [{"start": first paragraph number, "title": 2 to 5 words, "summary": one sentence,
"place": name of the place (short, reuse the same name when the story returns to it),
"characters": [names of people who speak or act in the scene]}],
"narrator": if the story is told as "I", the name of the person telling it when the heading or the text makes it clear, else ""}."""

CAST_SYS = """You are the Casting agent for a visual novel made from a book.
For each new name you get the lines where it first appears. Build a character sheet.
If a new name is clearly someone already in the cast, set "same_as" to that cast name.
If two new names are the same person, return one sheet and list the other under "aliases".
Skip names that are not people or creatures.
"appearance" is one line a portrait painter can use. It must start with what the person is: "a man", "a woman", "a boy", "a girl",
or the kind of creature. Then age, build, skin, hair, face, clothing, one telling detail.
The looks must come from the book. Where lines are given under "The book describes them like this", build the appearance from
those lines and keep their exact colours and features (hair, eyes, skin, build, scars, clothing). Do not change or add to them.
A line that starts "The fan wiki says" is the fullest source. If it tells how the person changed over time, use how they look at the time of this book.
Use only lasting features: height, build, skin, hair, eye colour, the shape of the face, permanent scars, what they usually wear.
Ignore what is true for one moment only (dirt, blood, wounds, closed eyes, an expression) and any feature that belongs to someone else.
Where the book gives no description, stay plain and neutral for the setting and era. Do not invent striking features.
Never make a sheet for an unnamed narrator, for a group of people, or for a voice with no body.
"gender" is "male" or "female" as the book's own "he" and "she" show, or "unknown".
Return {"characters": [{"name": str, "same_as": str or "", "aliases": [str], "role": one short line,
"gender": str, "appearance": str, "personality": a few words}]}."""

WORLD_SYS = """You are the World agent for a visual novel made from a book.
For each new place you get its scene and the lines that mention it.
"description" is one line a landscape painter can use: what it is, key shapes, materials, atmosphere.
If a new place is clearly one already known, set "same_as" to that name.
Also list invented or unusual words a reader may need explained (creatures, magic, titles, objects), at most six,
each with a short spoiler-free meaning. Skip ordinary words and character names.
Return {"places": [{"name": str, "same_as": str or "", "description": str}], "terms": [{"term": str, "meaning": str}]}."""

DIRECTOR_SYS = f"""You are the Director of a visual novel made from a book.
For each scene choose how the stage looks and feels.
time: one of {TIMES}. air: one of {AIRS} (what drifts in the air). glow: one of {GLOWS} (colour of the light).
mood: one of {MOODS}. intensity: 1 quiet, 2 normal, 3 a peak moment.
Return {{"scenes": [{{"i": scene number, "time": str, "air": str, "glow": str, "mood": str, "intensity": int}}]}}."""

ILLUSTRATOR_SYS = """You are the Illustrator of a visual novel made from a book.
You get the chapter as numbered paragraphs, each cut short, grouped by scene.
Choose {N} moments that deserve a picture, spread across the whole chapter from start to end, the first at the first paragraph.
Prefer moments where something can be seen: an arrival, a face, a gesture, a place revealed, a turn in the action.
"picture" is one or two sentences a painter can use: who is there, what they are doing, where, what is in view.
Describe only what the eye sees. No names of feelings, no dialogue, no text in the image.
"characters" lists cast members visible in the picture, by their exact cast name, at most three.
"photo" is three to six plain words to search a photo library for the setting of this moment: the kind of place, the real city or
country if the story names one, and the time of day. No character names, no invented place names. Example: "Chicago street night rain".
Also mark a few sound effects, at most five in the chapter, and only where the text clearly describes that sound happening at that moment.
Allowed sounds: SOUND_LIST. Most chapters need only two or three. It is fine to return none.
Return {"shots": [{"start": paragraph number where the picture begins, "picture": str, "photo": str, "characters": [str]}],
"sounds": [[paragraph number, "sound"], ...]}."""
ILLUSTRATOR_SYS = ILLUSTRATOR_SYS.replace("SOUND_LIST", ", ".join(SOUNDS))

STORYBOARD_SYS = """You are the Storyboard artist of a visual novel made from a book.
For each numbered moment you get the place, who is in the scene, and the full passage from the book.
Write the picture for that moment, in one or two sentences a painter can use.
Stay faithful to the passage. Show only what it describes: the people it names, what they are doing, the objects, the place and the light.
Use the book's own details and words for things. Do not add people, creatures, weapons or events that are not in the passage.
If the passage is mostly talk, show the speakers where they are, as the passage places them.
No names of feelings, no dialogue, no text in the image.
"characters" lists the cast members visible in the picture, by their exact name from "In this scene", at most three.
Return {"shots": [{"i": moment number, "picture": str, "characters": [str]}]} with one entry per moment."""

SCRIPT_SYS = f"""You are the Script agent for a visual novel made from a book.
You get the paragraphs that contain speech, each cut short, grouped by scene. For each numbered one say who is speaking.
Lines in round brackets are not for you to label. They show the telling between speeches or lines already settled, to help you follow the talk.
How to tell who speaks:
- The tag beside the quote decides: in "..." Sevro says, Sevro speaks.
- "He says", "she asks", "he snaps" point to the last man or woman the telling named before it, and keep pointing to that same person in the
  paragraphs that follow until the telling names someone else. If Sevro grabs the narrator and then "he snarls", every "he" after that is still Sevro.
- Wanting to talk to someone means that someone is not the one being talked to: "I need to talk to Darrow" is not said to Darrow.
- A name inside the quote marks is the person spoken to, never the speaker: "Sevro, I need to talk" is said to Sevro by someone else.
- When a paragraph opens with someone doing something and then a quote follows, that someone is the speaker.
- In talk without tags the speakers take turns: each new paragraph is the other person answering. Two bare quotes in a row are almost never the same person.
- Only people present in the scene speak, unless a tag names someone else.
- Never give a line to a person only because they were named in it or are the subject of the talk.
Use the exact name from the cast list. Use "" when the speaker is not in the cast or you cannot tell. A wrong name is worse than "".
If two people speak in one paragraph, give a list with one name for each quoted part, in order, in place of the single name.
emotion: one of {EMOTIONS}, for the main speaker of the paragraph.
Return {{"lines": [[paragraph number, "speaker name" or ["name for each quoted part"], "emotion"], ...]}} with one entry per numbered paragraph."""


# ------------------------------------------------------------------ rules
def _clean_scenes(raw, a, b):
    """Make the model's scene list safe: in range, in order, no gaps."""
    got = []
    for s in raw or []:
        if not isinstance(s, dict):
            continue
        try:
            start = int(s.get("start"))
        except (TypeError, ValueError):
            continue
        if a <= start < b:
            got.append((start, s))
    got.sort(key=lambda x: x[0])
    out = []
    for start, s in got:
        if out and start - out[-1]["start"] < 3:
            continue  # too short to be a scene of its own
        out.append({"start": start, "title": clip(s.get("title") or "Scene", 50), "summary": clip(s.get("summary") or "", 220),
                    "place_name": clip(s.get("place") or "", 60),
                    "cast_names": [clip(c, 60) for c in (s.get("characters") or []) if isinstance(c, str) and c.strip()][:8]})
    if not out:
        return None
    out[0]["start"] = a
    for i, s in enumerate(out):
        s["end"] = out[i + 1]["start"] - 1 if i + 1 < len(out) else b - 1
    return out


def _rule_scenes(paras, a, b):
    cuts = [a] + [i + 1 for i in range(a, b - 1) if paras[i].strip() == "* * *"]
    if len(cuts) == 1:
        cuts = list(range(a, b, 18))
        if len(cuts) > 1 and b - cuts[-1] < 6:
            cuts.pop()
    out = []
    for n, start in enumerate(cuts):
        end = cuts[n + 1] - 1 if n + 1 < len(cuts) else b - 1
        if end < start:
            continue
        out.append({"start": start, "end": end, "title": f"Scene {len(out) + 1}", "summary": clip(paras[start], 160),
                    "place_name": "", "cast_names": guess_names(paras, start, end + 1)})
    return out
