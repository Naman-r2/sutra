"""The LangGraph pipeline that turns one chapter into a visual novel chapter.

    START
      |
  scene_splitter
     /    \\
 casting  world          (run side by side)
     \\    /
   lore_keeper
      |
   director
      |
  illustrator
      |
  storyboard
      |
    script  <-----.
      |           | "redo" (at most once)
  continuity -----'
      | "pass"
     art
      |
    music
      |
     END
"""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from ..agents import make_agents

ORDER = ["scene_splitter", "casting", "world", "lore_keeper", "director", "illustrator", "storyboard", "script", "continuity", "art", "music"]

ABOUT = {
    "scene_splitter": "Finds where each scene starts and ends",
    "casting": "Writes a sheet for every new character",
    "world": "Describes new places and explains new words",
    "lore_keeper": "Adds them to the book's lore so nothing changes later",
    "director": "Sets time of day, light, air and mood for each scene",
    "illustrator": "Chooses the moments worth a picture, and the few worth a sound",
    "storyboard": "Reads each chosen moment in full and writes its picture from the text",
    "script": "Works out who is speaking and how they feel",
    "continuity": "Checks the script against the lore",
    "art": "Writes the final prompts for portraits and scene pictures",
    "music": "Chooses the music for each scene",
}


class ChapterState(TypedDict, total=False):
    book: dict
    chapter_idx: int
    title: str          # the chapter heading, which sometimes names who tells it
    hint: dict          # what the book's fan wiki says about this chapter, if anything
    narrator: str       # who "I" is, in a chapter told in the first person
    asked: dict
    paragraphs: list
    lore: dict
    scenes: list
    new_characters: list
    new_places: list
    new_terms: list
    fresh_characters: list
    fresh_places: list
    lines: dict
    speech: list
    attempts: int
    issues: list
    verdict: str
    redo: list
    feedback: str
    image_jobs: list
    shots: list
    sounds: dict


def build_graph(llm, on_event=None, warn=None, find_looks=None):
    agents = make_agents(llm, warn or (lambda agent, why: None), find_looks or (lambda name: []))

    def watched(name, fn):
        def node(state):
            if on_event:
                on_event(name, "running", "")
            out = fn(state)
            if on_event:
                on_event(name, "done", describe(name, out))
            return out
        return node

    g = StateGraph(ChapterState)
    for name in ORDER:
        g.add_node(name, watched(name, agents[name]))
    g.add_edge(START, "scene_splitter")
    g.add_edge("scene_splitter", "casting")
    g.add_edge("scene_splitter", "world")
    g.add_edge(["casting", "world"], "lore_keeper")
    g.add_edge("lore_keeper", "director")
    g.add_edge("director", "illustrator")
    g.add_edge("illustrator", "storyboard")
    g.add_edge("storyboard", "script")
    g.add_edge("script", "continuity")
    g.add_conditional_edges("continuity", lambda s: s.get("verdict", "pass"), {"redo": "script", "pass": "art"})
    g.add_edge("art", "music")
    g.add_edge("music", END)
    return g.compile()


def describe(name, out):
    """One short line for the progress screen."""
    n = lambda k: len(out.get(k) or [])
    if name == "scene_splitter":
        return f"{n('scenes')} scenes" + (f", told by {out['narrator']}" if out.get("narrator") else "")
    if name == "casting":
        return f"{n('new_characters')} new characters"
    if name == "world":
        return f"{n('new_places')} new places, {n('new_terms')} new words"
    if name == "lore_keeper":
        lore = out.get("lore") or {}
        return f"lore now holds {len(lore.get('characters', []))} characters and {len(lore.get('places', []))} places"
    if name == "director":
        moods = [s["mood"] for s in out.get("scenes") or []]
        return "moods: " + ", ".join(dict.fromkeys(moods)) if moods else ""
    if name == "illustrator":
        return f"{n('shots')} moments chosen for pictures, {len(out.get('sounds') or {})} sound effects placed"
    if name == "storyboard":
        return f"{n('shots')} pictures written from the full text"
    if name == "script":
        return f"{len(out.get('lines') or {})} spoken paragraphs labelled"
    if name == "continuity":
        if out.get("verdict") == "redo":
            return "sent back to the script agent: " + "; ".join(out.get("issues") or [])
        return "passed" + (" with notes: " + "; ".join(out["issues"]) if out.get("issues") else "")
    if name == "art":
        return f"{n('image_jobs')} pictures queued"
    if name == "music":
        tags = [s["music"] for s in out.get("scenes") or []]
        return "tracks: " + ", ".join(dict.fromkeys(tags)) if tags else ""
    return ""


def run_chapter(llm, book, chapter_idx, paragraphs, lore, on_event=None, warn=None, find_looks=None, title="", hint=None):
    """Runs the graph and returns the final state."""
    graph = build_graph(llm, on_event, warn, find_looks)
    state = {"book": book, "chapter_idx": chapter_idx, "paragraphs": paragraphs, "lore": lore, "attempts": 0,
             "title": title, "hint": hint or {}}
    final = dict(state)
    for update in graph.stream(state, stream_mode="updates"):
        for _node, part in (update or {}).items():
            if isinstance(part, dict):
                final.update(part)
    return final
