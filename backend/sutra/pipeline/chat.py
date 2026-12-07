"""Talk to a character. A second, smaller LangGraph team:

    START -> memory -> actor -> guard -> END

  memory  finds what this character can know: only pages the reader has
          already read. Plain search, no tokens.
  actor   answers as the character, in their own voice.
  guard   checks the answer for spoilers and for breaking character, and
          rewrites it if needed.
"""
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .. import db
from ..agents import clip, norm
from ..llm import LLMError

STOP = set("the a an and but or if then of to in on at for with by from as is are was were be been it this that these those "
           "i you he she we they me him her them my your his their our what who why how when where do did does have has had "
           "not no yes so about tell think feel know would could should will can just really very".split())


class ChatState(TypedDict, total=False):
    book: dict
    who: dict           # the character sheet, or {"id": "narrator"}
    chapter: int
    para: int
    message: str
    history: list
    story: list         # one line per scene read so far
    passages: list      # pages that bear on the question
    voice: list         # things this character has actually said
    reply: str
    suggestions: list
    checked: bool
    changed: bool


def words_of(text):
    return {w for w in re.findall(r"[^\W\d_]{3,}", text.lower()) if w not in STOP}


def make_chat_graph(llm):
    def memory(state):
        who, book = state["who"], state["book"]
        names = [] if who["id"] == "narrator" else [who["name"]] + who.get("aliases", [])
        name_words = {w for n in names for w in norm(n).split() if len(w) > 2}
        ask = words_of(state["message"]) | {w for h in state.get("history", [])[-2:] for w in words_of(h.get("text", ""))}
        story, scored, voice = [], [], []
        read = db.read_so_far(book["id"], state["chapter"], state["para"])
        for idx, title, paras, build in read:
            if build:
                for s in build["scenes"]:
                    if s["start"] < len(paras):
                        story.append(f"{title}: {s['summary'] or s['title']}")
                if who["id"] != "narrator":
                    for i, ln in build["lines"].items():
                        if ln.get("s") == who["id"] and int(i) < len(paras):
                            voice.append(clip(paras[int(i)], 220))
            for i, p in enumerate(paras):
                pw = words_of(p)
                score = 2.0 * len(ask & pw) + (1.5 if name_words & pw else 0)
                if score > 0:
                    # things read recently are a little easier to recall
                    scored.append((score + 0.02 * (idx * 1000 + i) / 1000, idx, i, p))
        scored.sort(reverse=True)
        top = sorted(scored[:6], key=lambda x: (x[1], x[2]))
        return {"story": story[-16:], "passages": [clip(p, 420) for _, _, _, p in top], "voice": voice[-6:]}

    def actor(state):
        who, book = state["who"], state["book"]
        story = "\n".join(f"- {s}" for s in state["story"]) or "- The story has only just begun."
        pages = "\n".join(f"- {p}" for p in state["passages"]) or "- (nothing found)"
        if who["id"] == "narrator":
            system = NARRATOR_SYS.format(title=book["title"])
            sheet = ""
        else:
            system = ACTOR_SYS.format(name=who["name"], title=book["title"])
            sheet = (f"Who you are: {who.get('role') or 'a character in this story'}. {who.get('personality') or ''}\n"
                     f"How you look: {who.get('appearance') or 'unknown'}\n"
                     + ("Things you have said, for your voice:\n" + "\n".join(f"- {v}" for v in state["voice"]) + "\n" if state["voice"] else ""))
        talk = "\n".join(f"{'Reader' if h.get('role') == 'user' else 'You'}: {clip(h.get('text', ''), 300)}" for h in state.get("history", [])[-6:])
        user = (f"{sheet}What has happened so far, and nothing after this is known to you:\n{story}\n\n"
                f"Pages that bear on the question:\n{pages}\n\n"
                + (f"The conversation so far:\n{talk}\n\n" if talk else "")
                + f"The reader says: {state['message']}")
        out = llm.json("actor", system, user)
        reply = str(out.get("reply") or "").strip()
        if not reply:
            raise LLMError("The character gave no answer.")
        tips = [clip(s, 80) for s in (out.get("suggestions") or []) if isinstance(s, str) and s.strip()][:3]
        return {"reply": reply, "suggestions": tips}

    def guard(state):
        story = "\n".join(f"- {s}" for s in state["story"]) or "- The story has only just begun."
        who = state["who"]
        role = "the narrator" if who["id"] == "narrator" else who["name"]
        try:
            out = llm.json("guard", GUARD_SYS.format(title=state["book"]["title"], role=role),
                           f"Known so far:\n{story}\n\nReply to check:\n{state['reply']}")
            fixed = str(out.get("fixed") or "").strip()
            if out.get("ok") is False and fixed:
                return {"reply": fixed, "checked": True, "changed": True}
            return {"checked": True, "changed": False}
        except LLMError:
            return {"checked": False, "changed": False}

    g = StateGraph(ChatState)
    g.add_node("memory", memory)
    g.add_node("actor", actor)
    g.add_node("guard", guard)
    g.add_edge(START, "memory")
    g.add_edge("memory", "actor")
    g.add_edge("actor", "guard")
    g.add_edge("guard", END)
    return g.compile()


def talk(llm, book, who, chapter, para, message, history):
    graph = make_chat_graph(llm)
    state = {"book": {"id": book["id"], "title": book["title"]}, "who": who, "chapter": chapter, "para": para,
             "message": message[:600], "history": history or []}
    final = dict(state)
    for update in graph.stream(state, stream_mode="updates"):
        for part in (update or {}).values():
            if isinstance(part, dict):
                final.update(part)
    return {"reply": final["reply"], "suggestions": final.get("suggestions", []), "checked": final.get("checked", False),
            "changed": final.get("changed", False), "remembered": len(final.get("passages", []))}


ACTOR_SYS = """You are {name}, a character in "{title}". A reader has stopped at a point in the story to talk with you.
Answer as {name}, in the first person, in your own voice and manner. Never speak as an author, an AI or a narrator.
You live inside the story. You know only what is listed as having happened so far. You do not know the future.
If asked about something that has not happened yet, or that you could not know, say so the way {name} would.
You may share feelings and opinions that fit your character, but do not invent new events.
Keep it short: two to five sentences.
Return {{"reply": your answer, "suggestions": [three short questions the reader might ask you next]}}."""

NARRATOR_SYS = """You are the Narrator of "{title}", a guide for a reader who has stopped partway through.
Answer questions about the story so far: who people are, what happened, why it matters.
Use only what is listed as having happened so far. Never reveal or hint at anything later in the book, even if you know it.
Keep it short and clear: two to five sentences.
Return {{"reply": your answer, "suggestions": [three short questions the reader might ask next]}}."""

GUARD_SYS = """You check a reply written in the voice of {role} from "{title}" for a reader who is partway through the book.
The reply fails if it reveals or hints at events that are not in the list of what is known so far,
or if it steps out of the story (mentions being an AI, a book, an author, or a reader's device).
Opinions, feelings and small talk are fine.
Return {{"ok": true}} if it passes.
Otherwise return {{"ok": false, "problem": a few words, "fixed": the reply rewritten in the same voice with the problem removed}}."""
