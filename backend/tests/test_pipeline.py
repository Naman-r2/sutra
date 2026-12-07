"""Checks the whole pipeline without spending tokens.
Run from the backend folder:   python tests/test_pipeline.py
A scripted fake model stands in for Groq. If LangGraph or FastAPI are not
installed, small stand-ins from tests/shims are used instead."""
import os
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
try:
    import langgraph.graph  # noqa
except ImportError:
    sys.path.insert(0, str(HERE / "shims"))
os.environ.setdefault("SUTRA_DATA", tempfile.mkdtemp(prefix="sutra-test-"))
os.environ["SUTRA_FAKE_IMAGES"] = "1"

from sutra import ingest, sample  # noqa: E402
from sutra.agents import curate  # noqa: E402
from sutra.graph import run_chapter  # noqa: E402
from sutra.llm import LLMError, OfflineLLM  # noqa: E402


class FakeLLM:
    """Answers each agent the way a real model would for the sample story."""
    available = True

    def __init__(self, bad_script_first=False):
        self.usage, self.calls, self.bad = {}, [], bad_script_first

    def json(self, agent, system, user):
        self.calls.append(agent)
        self.usage.setdefault(agent, {"calls": 0, "tokens": 0})
        self.usage[agent]["calls"] += 1
        self.usage[agent]["tokens"] += (len(system) + len(user)) // 4
        if agent == "curator":
            return {"title": "The Lantern of Vaelmoor", "author": "", "genre": "Dark fantasy", "theme": "arcane",
                    "style": "moody oil painting, deep greens and slate blues, lantern light", "blurb": "A lamplighter comes to a city whose lanterns have died."}
        if agent == "scene_splitter":
            if "Tobren" in user:
                return {"scenes": [
                    {"start": 0, "title": "The last hill", "summary": "Ilsa sees dark Vaelmoor and meets a ferryman.", "place": "The Salt Road", "characters": ["Ilsa Marren", "Tobren Hask"]},
                    {"start": 12, "title": "The black ferry", "summary": "Tobren poles Ilsa through silent canals.", "place": "Vaelmoor canals", "characters": ["Ilsa", "Tobren"]}]}
            return {"scenes": [{"start": 0, "title": "The white flame", "summary": "Ilsa confronts the Warden.", "place": "Warden's Tower", "characters": ["Ilsa", "Sereth Vane", "the Warden"]}]}
        if agent == "casting":
            out = []
            if "## Ilsa Marren" in user:
                out.append({"name": "Ilsa Marren", "aliases": ["Ilsa"], "role": "Lamplighter from Oren", "appearance": "a wiry young woman in a rain-dark travelling cloak, brass tube at her belt", "personality": "steady, sharp"})
                out.append({"name": "Narrator", "aliases": [], "role": "voice", "appearance": "unseen", "personality": ""})
            if "## Tobren" in user:
                out.append({"name": "Tobren Hask", "aliases": ["Tobren"], "role": "Ferryman", "appearance": "an old man with a fog-grey beard in a patched ferryman's coat", "personality": "dry, watchful"})
            if "## Sereth Vane" in user:
                out.append({"name": "Sereth Vane", "aliases": ["the Warden", "Warden"], "role": "Warden of Vaelmoor", "appearance": "a tall tired woman in a grey coat with silver buttons, slate eyes", "personality": "stern, worn down"})
            return {"characters": out}
        if agent == "world":
            if "## The Salt Road" in user:
                return {"places": [{"name": "The Salt Road", "description": "a muddy hill road above a marsh city of crooked towers"},
                                   {"name": "Vaelmoor canals", "description": "narrow still canals between leaning shuttered houses"}],
                        "terms": [{"term": "marsh-wights", "meaning": "Things that live in the marsh water and fear green lantern light."}]}
            return {"places": [{"name": "Warden's Tower", "description": "a round tower room of windows around a white flame in an iron cage"}], "terms": []}
        if agent == "director":
            n = user.count("\n[")
            return {"scenes": [{"i": i, "time": "dusk" if i else "dawn", "air": "fog", "glow": "eerie" if i else "cold", "mood": "mystery" if i == 0 else "dread", "intensity": 2} for i in range(n + 1)]}
        if agent == "researcher":
            return {"era": "a late-medieval fantasy age", "world": "a drowned marsh city of bridges and towers", "look": "wet slate, green lantern glass, oilcloth coats",
                    "music": "dark celtic fantasy ambient", "cast": [{"name": "Ilsa Marren", "appearance": "a woman, a wiry lamplighter in an oilcloth coat"}],
                    "score": {"calm": "Jeremy Soule - Secunda", "battle": "not a real format", "dread": "Akira Yamaoka - Promise"}}
        if agent == "actor":
            knows = "Sereth" in user.split("The reader says:")[0]
            return {"reply": ("I have met the Warden. Her flame burns on nothing." if knows else "I have only just reached the city. I know nothing of any Warden yet.")
                    + " And in the end I will drown the white flame myself." * int("spoil" in user),
                    "suggestions": ["Why did the Guild send only you?", "Do you trust the ferryman?", "What is in the brass tube?"]}
        if agent == "guard":
            reply = user.split("Reply to check:")[-1].strip()
            if "in the end" in reply:
                return {"ok": False, "problem": "spoiler", "fixed": reply.split(" And in the end")[0]}
            return {"ok": True}
        if agent == "storyboard":
            import re
            return {"shots": [{"i": int(i), "picture": f"From the full text, moment {i}: a lamplighter on a wet bridge under one white flame.", "characters": ["Ilsa Marren"]}
                              for i in re.findall(r"^## (\d+)", user, flags=re.M)]}
        if agent == "recast":
            return {"characters": [{"name": "Tobren Hask", "appearance": "a man, old, with a beard the colour of river fog, in a ferryman's coat patched at both elbows"}]}
        if agent == "illustrator":
            import re
            ids = [int(x) for x in re.findall(r"^\[(\d+)\]", user, flags=re.M)]
            return {"shots": [{"start": i, "picture": f"A figure in a rain-dark cloak stands above a drowned city, moment {i}.",
                               "photo": "flooded old city canal dusk", "characters": ["Ilsa Marren"]} for i in ids[::2]],
                    "sounds": [[ids[0], "rain"], [ids[1], "wind"], [ids[min(8, len(ids) - 1)], "bell"], [ids[-1], "dragon roar"]]}
        if agent == "script":
            import re
            ids = [int(x) for x in re.findall(r"^\[(\d+)\]", user, flags=re.M)]
            if self.bad:
                self.bad = False
                return {"lines": [[i, "Some Stranger", "neutral"] for i in ids]}
            who = lambda i: "Tobren Hask" if "Tobren" in user and i % 2 else ("Sereth Vane" if "Sereth" in user and i % 2 else "Ilsa Marren")
            return {"lines": [[i, who(i), "afraid" if i % 3 == 0 else "neutral"] for i in ids]}
        raise LLMError(agent)


def check(cond, msg):
    print(("  ok   " if cond else "  FAIL ") + msg)
    if not cond:
        raise SystemExit(1)


def make_pdf(path):
    from reportlab.lib.pagesizes import A5
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer
    st = getSampleStyleSheet()
    flow = []
    for line in sample.TEXT.strip().splitlines():
        if line.strip():
            flow.append(Paragraph(line.replace("&", "&amp;"), st["Heading2"] if line.startswith("Chapter") else st["BodyText"]))
            flow.append(Spacer(1, 8))

    def foot(c, d):
        c.drawString(200, 20, f"{d.page}")
        c.drawString(40, 570, "The Lantern of Vaelmoor")
    SimpleDocTemplate(str(path), pagesize=A5).build(flow, onFirstPage=foot, onLaterPages=foot)


def main():
    print("1. Reading the sample as text")
    title, chapters = sample.TITLE, ingest.chapters_from_paragraphs(ingest.lines_to_paragraphs(sample.TEXT.splitlines()))
    check(len(chapters) == 2, f"found 2 chapters ({[c['title'] for c in chapters]})")
    check(chapters[0]["title"].startswith("Chapter 1"), "chapter titles kept")
    check("* * *" in chapters[0]["paragraphs"], "scene break kept")

    print("2. Reading the same story from a PDF")
    try:
        pdf = Path(os.environ["SUTRA_DATA"]) / "sample.pdf"
        make_pdf(pdf)
        t2, ch2 = ingest.read_book(pdf, "the_lantern_of_vaelmoor")
        check(len(ch2) == 2, f"PDF gives 2 chapters ({[c['title'] for c in ch2]})")
        joined = " ".join(ch2[0]["paragraphs"])
        check("The Lantern of Vaelmoor" not in joined, "running headers removed")
        check(abs(len(ch2[0]["paragraphs"]) - len(chapters[0]["paragraphs"])) <= 3, f"paragraphs rebuilt ({len(ch2[0]['paragraphs'])} vs {len(chapters[0]['paragraphs'])})")
    except ImportError:
        print("  skip (reportlab not installed)")

    print("3. A book with no headings is cut into parts")
    plain = [f"This is sentence number {i} of a long plain book with no headings at all." for i in range(900)]
    parts = ingest.chapters_from_paragraphs(plain)
    check(len(parts) >= 3 and parts[0]["title"] == "Part 1", f"{len(parts)} parts")

    print("4. Curator")
    llm = FakeLLM()
    meta = curate(llm, title, chapters)
    check(meta["theme"] == "arcane" and meta["style"], "theme and art style set")

    from sutra import research
    research.wikipedia = lambda t, a: ("", "")
    research.open_library = lambda t, a: (None, None)
    meta["brief"] = research.research(llm, meta, " ".join(chapters[0]["paragraphs"]))
    check(meta["brief"]["music"] == "dark celtic fantasy ambient" and meta["brief"]["cast"], "researcher wrote a brief: era, look, music, cast")
    check(meta["brief"]["score"] == {"calm": "Jeremy Soule - Secunda", "dread": "Akira Yamaoka - Promise"}, "researcher picked real instrumental pieces per mood, badly formed ones dropped")

    print("5. Chapter 1 through the agent graph")
    events = []
    lore = {"characters": [], "places": [], "terms": []}
    s1 = run_chapter(llm, meta, 0, chapters[0]["paragraphs"], lore, lambda a, st, n: events.append((a, st, n)))
    order = [a for a, st, _ in events if st == "done"]
    check(order.index("lore_keeper") > max(order.index("casting"), order.index("world")), "lore keeper waits for casting and world")
    check(order[-2:] == ["art", "music"], "art then music run last")
    check(len(s1["scenes"]) == 2 and s1["scenes"][0]["end"] + 1 == s1["scenes"][1]["start"], "2 scenes, no gaps")
    check(s1["scenes"][-1]["end"] == len(chapters[0]["paragraphs"]) - 1, "scenes cover the whole chapter")
    names = [c["name"] for c in s1["lore"]["characters"]]
    check(names == ["Ilsa Marren", "Tobren Hask"], f"cast: {names}")
    check(all(s["place_id"] for s in s1["scenes"]), "every scene has a place")
    face = next(j for j in s1["image_jobs"] if j["kind"] == "portrait")["prompt"]
    check("Close-up character portrait" in face and "No scenery" in face and "wet slate" not in face, "portrait prompts show the face, not the scenery")
    kinds = [j["kind"] for j in s1["image_jobs"]]
    check(kinds.count("portrait") == 2 and kinds.count("shot") == len(s1["shots"]) >= 8, f"{kinds.count('portrait')} portraits and {kinds.count('shot')} scene pictures queued")
    check(s1["shots"][0]["start"] == 0 and all(a["start"] < b["start"] for a, b in zip(s1["shots"], s1["shots"][1:])), "pictures are in reading order, first at the start")
    painted = [j for j in s1["image_jobs"] if j["kind"] == "shot"]
    check("rain-dark travelling cloak" in painted[0]["prompt"], "picture prompts reuse the character's fixed description")
    check("late-medieval fantasy age" in painted[0]["prompt"], "picture prompts carry the era from the research")
    check("From the full text, moment 0" in painted[0]["prompt"] and "muddy hill road" in painted[0]["prompt"], "storyboard rewrote each picture from the full passage, with the place's own description")
    from sutra import evidence
    whole = [c["paragraphs"] for c in chapters]
    ser = evidence.looks(whole, "Sereth Vane")
    check(any("slate" in t for t in ser), f"the book's own words about a character are found, even from a later chapter: {ser[:1]}")
    check(evidence.looks(whole, "Nobody Here") == [], "no lines are made up for someone the book does not describe")
    check(list(s1["sounds"].values()) == ["rain", "bell"], f"sound effects kept sparse and from the allowed list: {s1['sounds']}")
    photos = [j for j in s1["image_jobs"] if j["kind"] == "photo"]
    check(len(photos) == len(painted) and photos[0]["prompt"] == "flooded old city canal dusk" and s1["shots"][0]["photo"] == photos[0]["key"], "every moment also gets a web photo search")
    check(all(l["s"] for l in s1["lines"].values()) and len(s1["lines"]) == len(s1["speech"]), f"{len(s1['lines'])} spoken paragraphs have a known speaker")
    check(s1["verdict"] == "pass", "continuity passed")

    print("6. Chapter 2 reuses the lore")
    before = dict(llm.usage.get("casting", {}))
    s2 = run_chapter(llm, meta, 1, chapters[1]["paragraphs"], s1["lore"])
    names = [c["name"] for c in s2["lore"]["characters"]]
    check(names == ["Ilsa Marren", "Tobren Hask", "Sereth Vane"], f"cast grew to: {names}")
    check("the Warden" in s2["lore"]["characters"][2]["aliases"], "alias merged, not a second character")
    keys = [j["key"] for j in s2["image_jobs"] if j["kind"] == "portrait"]
    check(keys == ["char_sereth-vane"], f"only the new character gets a portrait: {keys}")
    check(s2["lore"]["characters"][0]["appearance"] == s1["lore"]["characters"][0]["appearance"], "old descriptions untouched")

    print("7. Continuity sends a bad script back once")
    bad = FakeLLM(bad_script_first=True)
    ev = []
    s3 = run_chapter(bad, meta, 0, chapters[0]["paragraphs"], lore, lambda a, st, n: ev.append((a, st, n)))
    check(bad.calls.count("script") == 2, "script agent ran twice")
    check(any(a == "continuity" and "sent back" in n for a, st, n in ev), "continuity reported the redo")
    check(s3["verdict"] == "pass", "second attempt passed")

    print("8. Offline mode (no key) still builds a chapter")
    s4 = run_chapter(OfflineLLM(), meta, 0, chapters[0]["paragraphs"], lore)
    check(len(s4["scenes"]) >= 2 and all("mood" in s and "music" in s for s in s4["scenes"]), f"{len(s4['scenes'])} scenes by rules")
    check(len(s4["shots"]) >= 8, f"{len(s4['shots'])} pictures planned by rules")

    print("9. Who tells the chapter, and who says each line")
    from sutra import agents as A
    cast = [{"id": "mira", "name": "Mira Sol", "aliases": ["Mira"], "appearance": "a woman, short, dark curly hair"},
            {"id": "joss", "name": "Joss", "aliases": [], "appearance": "a man, tall and thin"},
            {"id": "kael", "name": "Kael", "aliases": [], "appearance": "a broad old man with a grey beard"},
            {"id": "wisp", "name": "Wisp", "aliases": [], "appearance": "a small creature of smoke"}]
    told = ["MIRA The Gate I reach the gate before dawn and my hands are cold. I can hear my own heart.",
            "“Pass card,” the guard demands.",
            "“Pass card?” I say. “Nobody told me about a card.”",
            "Joss leans on the wall and picks at his teeth. He does not look at me. “She is with me.”",
            "“Since when?” I ask. “Since now,” Joss says.",
            "“Then walk,” Kael mutters, and I walk because my legs have decided for me. I do not look back at the gate.",
            "“You could have warned me,” I say. He shrugs. “You would have said no,” he says.",
            "“I would have said a lot of things. I would have told you that the gate was watched and that my",
            "mother would skin us both.” Joss laughs at that."]
    check(A.first_person(told) and not A.first_person(chapters[0]["paragraphs"]), "a chapter told as \"I\" is recognised, the sample told as \"she\" is not")
    check(A.narrator_from("Part II: Ash, Chapter 7: Mira: The Gate", told, cast) == "Mira Sol", "the heading names who tells it")
    check(A.narrator_from("Chapter 7: The Gate", told, []) == "" and A.narrator_from("Chapter 7: Mira: The Gate", told, []) == "Mira", "no name in the heading, no guess; a name printed in capitals on the page counts")
    check([A.gender_of(c) for c in cast] == ["f", "m", "m", ""], "man or woman is read from the look, for the reading voice")
    check(A.pronoun_gender(["Kael rubbed his beard. He said nothing, and his eyes stayed on the road."], "Kael") == "m", "or from the book's own he and she")
    words = A.name_words(cast)
    wrong = {"n": "Kael", "e": "neutral"}      # what a careless model might say for every line
    got = [A.settle_line(p, dict(wrong), words, "Mira Sol")[0] for p in told]
    check(got[1]["n"] == "", "\"the guard demands\": someone outside the cast gets no name, not a wrong one")
    check(got[2]["n"] == "Mira Sol", "\"I say\" is the one telling the chapter")
    check(got[3]["n"] == "Joss", "someone acts, then speaks: the line is theirs (\"He\" is read back to Joss)")
    check(got[4]["n"] == "Mira Sol" and got[4]["q"] == ["Mira Sol", "Joss"], "two speakers in one paragraph are kept apart")
    check(got[5]["n"] == "Kael", "\"Kael mutters\" is Kael")
    check(got[6]["q"] == ["Mira Sol", "Kael"], "\"he says\" is left to the Script agent, but can never be the narrator")
    carried = A.settle_line(told[8], dict(wrong), words, "Mira Sol", carried="Mira Sol")[0]
    check(A.open_quote(told[7]) and carried["n"] == "Mira Sol", "a speech that runs into the next paragraph keeps its speaker")
    lore9 = {"characters": [dict(c, first=[0, 0]) for c in cast], "places": [], "terms": []}

    class Careless(FakeLLM):
        def json(self, agent, system, user):
            if agent == "script":
                self.seen = user
                import re
                return {"lines": [[int(i), "Kael", "neutral"] for i in re.findall(r"^\[(\d+)\]", user, flags=re.M)]}
            if agent == "scene_splitter":
                return {"scenes": [{"start": 0, "title": "The gate", "summary": "Mira gets through the gate.", "place": "The Gate", "characters": ["Joss", "Kael"]}], "narrator": ""}
            if agent == "casting":
                return {"characters": []}
            return super().json(agent, system, user)

    careless = Careless()
    s9 = run_chapter(careless, meta, 0, told, lore9, title="Chapter 7: Mira: The Gate")
    check(s9["narrator"] == "Mira Sol" and "told in the first person by Mira Sol" in careless.seen, "the Script agent is told who \"I\" is")
    check("mira" in s9["scenes"][0]["characters"], "the one telling the story is in the scene even when the splitter forgot them")
    check(s9["lines"][2]["s"] == "mira" and s9["lines"][4]["q"] == ["Mira Sol", "Joss"] and s9["lines"][8]["s"] == s9["lines"][7]["s"], "the text's own tags correct a careless script, through the whole graph")

    tokens = sum(u["tokens"] for u in llm.usage.values())
    words = sum(len(p.split()) for c in chapters for p in c["paragraphs"])
    print(f"\nAll checks passed. Prompt size for {words} words of story: about {tokens} tokens across {sum(u['calls'] for u in llm.usage.values())} calls.")


if __name__ == "__main__":
    main()


def test_chat():
    """Run separately: needs the database, so it uses a temporary one."""
    from sutra import chat, db
    print("10. Talking to a character")
    title, chapters = sample.TITLE, ingest.chapters_from_paragraphs(ingest.lines_to_paragraphs(sample.TEXT.splitlines()))
    llm = FakeLLM()
    meta = curate(llm, title, chapters)
    book_id = db.create_book(meta, chapters)
    lore = {"characters": [], "places": [], "terms": []}
    for i, ch in enumerate(chapters):
        st = run_chapter(llm, meta, i, ch["paragraphs"], lore)
        lore = st["lore"]
        db.set_chapter(book_id, i, status="ready", build={"scenes": st["scenes"], "lines": {str(k): v for k, v in st["lines"].items()}})
    db.save_lore(book_id, lore)
    book = db.get_book(book_id)
    ilsa = lore["characters"][0]
    early = chat.talk(llm, book, ilsa, 0, 3, "What do you know about the Warden Sereth?", [])
    check("nothing of any Warden" in early["reply"], "in chapter 1 she has not met the Warden: memory holds only pages already read")
    late = chat.talk(llm, book, ilsa, 1, 20, "What do you know about the Warden Sereth?", [])
    check("Her flame burns on nothing" in late["reply"] and late["remembered"] > 0, "in chapter 2 she remembers meeting her")
    check(len(late["suggestions"]) == 3, "three follow-up questions offered")
    spoil = chat.talk(llm, book, ilsa, 1, 20, "please spoil the ending", [])
    check(spoil["changed"] and "in the end" not in spoil["reply"], "the guard removed a spoiler from the reply")
    narr = chat.talk(llm, book, {"id": "narrator", "name": "The Narrator"}, 0, 5, "Who is Tobren?", [])
    check(bool(narr["reply"]), "the narrator answers too")


if __name__ == "__main__":
    test_chat()
    print("\nChat checks passed.")
