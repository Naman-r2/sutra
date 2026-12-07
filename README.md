<div align="center">

# Sutra

### Give it a book. Read it as a visual novel.

A team of AI agents reads a PDF or text file, finds the scenes, paints the pictures,<br>
casts the characters and lets you talk to them. The author's words stay exactly as written.

![Python](https://img.shields.io/badge/Python-3.14-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white)
![LangGraph](https://img.shields.io/badge/LangGraph-multi--agent-1C3C3C)
![Groq](https://img.shields.io/badge/LLM-Groq-F55036)
![FLUX](https://img.shields.io/badge/Pictures-FLUX.1%20schnell-8A2BE2)
![No build step](https://img.shields.io/badge/Frontend-plain%20HTML%20%2F%20CSS%20%2F%20JS-E8B04A)
![License](https://img.shields.io/badge/License-MIT-green)

<br>

<img src="docs/screenshots/reader.png" alt="A scene from the reader: a painted background, two character portraits and a line of dialogue" width="100%">

</div>

<br>

## What it does

You upload a novel. Sutra splits it into chapters, and when you open a chapter a pipeline of agents stages it:

- **Scenes and pictures.** 10 to 12 pictures per chapter, each painted for the exact moment in the text.
- **A cast.** Every character gets a portrait, built from how the book itself describes them and from the book's fan wiki when there is one.
- **Mood.** Time of day, lighting, weather and instrumental music are chosen for each scene.
- **Voices.** Read aloud with natural voices. Each character keeps the same voice, and the narrator reads the rest.
- **Talk to a character.** Ask them anything. They only know the story up to the page you are on, so there are no spoilers.
- **Nothing is rewritten.** The agents only return labels and paragraph numbers. Every word you read is the author's.

It runs on free tiers only: Groq for the language model, Cloudflare Workers AI for the pictures, and free neural voices.

<table>
<tr>
<td width="50%"><img src="docs/screenshots/library.png" alt="The library"><br><div align="center"><sub>The library</sub></div></td>
<td width="50%"><img src="docs/screenshots/book.png" alt="A book's page with its gallery"><br><div align="center"><sub>A book's page: cast, gallery, chapters</sub></div></td>
</tr>
<tr>
<td colspan="2"><img src="docs/screenshots/map.png" alt="The story map"><br><div align="center"><sub>The story so far: moods, scenes and who shares the stage</sub></div></td>
</tr>
</table>

<sub>The screenshots show the built-in sample story, <i>The Lantern of Vaelmoor</i>, staged by Sutra.</sub>

## The agents

The chapter pipeline is a [LangGraph](https://github.com/langchain-ai/langgraph) `StateGraph`. Each agent reads the shared state and returns only what it changed.

```mermaid
flowchart LR
    R([Researcher]) --> S[Scene splitter]
    S --> C[Casting]
    S --> W[World]
    C --> L[Lore keeper]
    W --> L
    L --> D[Director]
    D --> I[Illustrator]
    I --> B[Storyboard]
    B --> P[Script]
    P --> K{Continuity}
    K -. redo, once .-> P
    K --> A[Art]
    A --> M[Music]
```

Talking to a character is a second, smaller graph: `memory -> actor -> guard`.

| Agent | Job | Uses the model |
|---|---|:---:|
| Curator | Picks the genre, theme and art style when a book is uploaded | yes, once |
| Researcher | Looks the book up on the web: era, world, look, music, fan wiki | yes |
| Scene splitter | Finds where scenes start and end | yes |
| Casting | Writes a sheet for each new character, from the book's own words | yes |
| World | Describes new places and explains unusual words | yes |
| Lore keeper | Merges new facts into the book's lore so nothing drifts | no |
| Director | Time of day, light, air and mood for each scene | yes |
| Illustrator | Picks the moments worth a picture and the few worth a sound | yes |
| Storyboard | Rewrites each picture from the full passage and the place | yes |
| Script | Who speaks each line, and how they feel | yes |
| Continuity | Checks the script against the lore, can send it back once | no |
| Art | Queues the portrait and scene pictures | no |
| Music | Chooses a track mood per scene and holds it across short scenes | no |
| Memory (chat) | Finds the pages you have read that bear on your question | no |
| Actor (chat) | Answers as the character, in their voice | yes |
| Guard (chat) | Removes spoilers and out-of-story slips | yes |

### Keeping token use low

A chapter costs about 20,000 tokens, which fits a free Groq tier.

- A chapter is built only when you first open it, and only once.
- No agent gets the whole chapter if a smaller view will do: the splitter sees clipped paragraphs, casting sees only the lines that mention a new name, the director sees summaries, the script agent sees only speech.
- The simple agents run on a smaller model. Five of them are plain rules and use no tokens at all.
- Every picture and every spoken line is made once and kept on disk.

## Run it

You need Windows and Python 3 (built and tested on 3.14).

1. Copy `backend\.env.example` to `backend\.env` and paste in your keys.
2. Double-click `start.bat`.

The first run creates a virtual environment and installs the packages. The app then opens at **http://127.0.0.1:8000**. Use `127.0.0.1`, not `localhost`, or Spotify sign-in will not work.

On another system, do the same by hand:

```bash
cd backend
python -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run.py
```

### Keys

All of them have a free tier. Only the first one is needed to see the agents work.

| Key | What it is for |
|---|---|
| `GROQ_API_KEY` | The agents. Without it Sutra still runs, using simple rules in place of the model |
| `CLOUDFLARE_ACCOUNT_ID`, `CLOUDFLARE_API_TOKEN` | Pictures, painted by FLUX.1 schnell on Cloudflare Workers AI |
| `NVIDIA_API_KEY` | A second painter (NVIDIA NIM), used when Cloudflare's daily allowance runs out |
| `PEXELS_API_KEY` | Better web photos while a painting is on its way. Openverse and Wikimedia need no key |
| `SPOTIFY_CLIENT_ID` | Instrumental scores from Spotify. Without it, your own tracks or a built-in ambient synth play |

Read aloud needs no key.

## How the code is laid out

```
sutra/
├── start.bat                  one-click start on Windows
├── backend/
│   ├── run.py                 starts the server
│   ├── requirements.txt
│   ├── .env.example           the keys, with notes
│   ├── music/                 drop your own tracks here, one folder per mood
│   ├── sutra/
│   │   ├── api.py             FastAPI routes, serves the frontend
│   │   ├── config.py          settings, paths and the fixed vocabularies
│   │   ├── db.py              SQLite: books, chapters, images
│   │   ├── llm.py             Groq client: JSON mode, rate-limit handling, offline fallback
│   │   ├── agents/
│   │   │   ├── crew.py        every chapter agent, and the Curator
│   │   │   ├── prompts.py     their system prompts
│   │   │   ├── speakers.py    rules for who tells a chapter and who speaks each line
│   │   │   └── text.py        small text helpers
│   │   ├── pipeline/
│   │   │   ├── graph.py       the LangGraph chapter pipeline
│   │   │   ├── builder.py     builds chapters in the background, recast, repaint
│   │   │   └── chat.py        talk to a character (the second graph)
│   │   ├── sources/
│   │   │   ├── research.py    Wikipedia + Open Library + the model: the book's brief
│   │   │   ├── wiki.py        the book's fan wiki: looks, chapter notes
│   │   │   └── evidence.py    the book's own sentences about how a character looks
│   │   ├── media/
│   │   │   ├── images.py      picture queue, the painters and the photo sources
│   │   │   └── speech.py      read aloud with free neural voices
│   │   └── books/
│   │       ├── ingest.py      PDF or text to clean chapters
│   │       └── sample.py      the built-in sample story
│   └── tests/
│       ├── test_pipeline.py   the whole pipeline with a scripted fake model
│       └── dev_server.py      the real app with a fake model and fake pictures
├── frontend/                  the reader: plain HTML, CSS and ES modules, no build step
│   ├── index.html
│   ├── css/                   app.css (base), cute.css (the five looks)
│   └── js/                    main, reader, voice, music, spotify, sfx, fx, map, cute, api
└── docs/screenshots/
```

## Test it without spending tokens

```bash
cd backend
.venv\Scripts\python tests\test_pipeline.py
```

A scripted fake model stands in for Groq and nothing touches the network. To click through the real screens the same way, run `tests\dev_server.py` and open http://127.0.0.1:8765.

## Good to know

- The free picture allowance is daily. When it runs out, pictures wait in the queue and are painted the next day.
- Natural voices need the internet the first time a line is heard. After that it plays from disk.
- Music is instrumental only, so it never talks over the book.
- Your library, pictures and uploads live in `backend\data`, which is not part of this repository. Only upload books you have the right to use.

## Built with

[FastAPI](https://fastapi.tiangolo.com) · [LangGraph](https://github.com/langchain-ai/langgraph) · [Groq](https://groq.com) · [FLUX.1 schnell](https://developers.cloudflare.com/workers-ai/) on Cloudflare Workers AI · [edge-tts](https://github.com/rany2/edge-tts) · SQLite · Wikipedia, Open Library, Fandom, Openverse and Wikimedia Commons for research and photos

## License

[MIT](LICENSE)
