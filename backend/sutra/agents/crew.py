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
from collections import Counter

from ..config import AIRS, EMOTIONS, GLOWS, MOODS, SOUNDS, THEMES, TIMES
from ..llm import LLMError
from .prompts import (CAST_SYS, CURATOR_SYS, DIRECTOR_SYS, ILLUSTRATOR_SYS, SCRIPT_SYS, SPLIT_SYS, STORYBOARD_SYS,
                      WORLD_SYS)
from .speakers import (QUOTE, first_person, gender_of, kinds_line, name_words, narrator_from, open_quote,
                       pronoun_gender, settle_line, speech_view, spoken_to, tail)
from .text import (NOT_A_PERSON, SPEECH, clip, find, guess_mood, guess_names, mentions, norm, pick, portrait_prompt,
                   seed_for, slug)

WINDOW = 110          # paragraphs per scene-splitter call
MAX_NEW_CAST = 10
MAX_NEW_PLACES = 8
SCRIPT_BATCH = 30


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
