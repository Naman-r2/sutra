# Sutra

Give it a book. Read it as a visual novel.

Sutra takes a PDF or text file, splits it into chapters, and a team of AI agents
turns each chapter into scenes with backgrounds, character portraits, lighting,
weather and music. The author's words are never rewritten.

## Run it

Double-click `start.bat`. The first run installs the packages into `backend\.venv`.
Then open http://127.0.0.1:8000 (use `127.0.0.1`, not `localhost`, or Spotify will not work).

`backend\.env`:

    GROQ_API_KEY=...          needed for the agents
    GROQ_MODEL=...            any Groq chat model
    CLOUDFLARE_ACCOUNT_ID=... free pictures from Cloudflare Workers AI (about 260 a day)
    CLOUDFLARE_API_TOKEN=...
    NVIDIA_API_KEY=...        second free painter (NVIDIA NIM), used when Cloudflare is out
    POLLINATIONS_TOKEN=...    last-resort picture source
    PEXELS_API_KEY=...        optional, better web photos (Openverse and Wikimedia need no key)
    GROQ_FAST_MODEL=...       optional, the smaller model used by the simple agents
    Client_ID=...             optional, your Spotify app's client id

If something fails, the reason is written to `backend\data\sutra.log`.

Without a Groq key Sutra still works, using simple rules instead of the model.

## The agents (LangGraph)

    scene splitter -> casting + world (side by side) -> lore keeper -> director
    -> illustrator -> script <-> continuity (can send the script back once) -> art -> music

    talk to a character:  memory -> actor -> guard

| Agent          | Job                                              | Uses the LLM |
|----------------|--------------------------------------------------|--------------|
| Curator        | Picks genre, theme and art style at upload       | yes, once    |
| Researcher     | Looks the book up on the web: era, look, music   | yes, once    |
| Scene splitter | Finds where scenes start and end                 | yes          |
| Casting        | Writes a sheet for each new character            | yes          |
| World          | Describes new places, explains new words         | yes          |
| Lore keeper    | Merges new facts into the book's lore            | no           |
| Director       | Time of day, light, air and mood per scene       | yes          |
| Illustrator    | Picks 10 to 14 picture moments, places sounds    | yes          |
| Storyboard     | Rewrites each picture from the full passage      | yes          |
| Script         | Who speaks each line, and how they feel          | yes          |
| Continuity     | Checks the script against the lore               | no           |
| Art            | Writes image prompts for new people and places   | no           |
| Music          | Chooses the track mood per scene                 | no           |
| Memory (chat)  | Finds pages the reader has read that bear on it  | no           |
| Actor (chat)   | Answers as the character, in their voice         | yes          |
| Guard (chat)   | Removes spoilers and out-of-story slips          | yes          |

## How it keeps token use low

- A chapter is built only when you open it, and only once.
- The scene splitter sees each paragraph cut to its first words.
- Casting and world see only the few lines that mention a new name.
- The director sees scene summaries, not the text.
- The script agent sees only paragraphs that contain speech.
- Agents return labels and paragraph numbers, never rewritten text.
- Each character gets one portrait, reused for the whole book.
- Every picture is made once and saved.
- The simple agents use a smaller model and are asked to think briefly.

## Pictures

Every moment gets two pictures. A real photo of the setting is found on the web first
(Openverse, Wikimedia Commons, or Pexels with a key) and shows at once, with its credit.
An AI painting of the exact moment replaces it when ready (Cloudflare, then Pollinations).

## Where things are

    backend/sutra/ingest.py    PDF and text to chapters
    backend/sutra/agents.py    the agents and their prompts
    backend/sutra/graph.py     the LangGraph pipeline
    backend/sutra/evidence.py  finds the book's own words about how a character looks
    backend/sutra/chat.py      talk to a character (second LangGraph)
    backend/sutra/images.py    picture queue (Cloudflare, then Pollinations)
    backend/sutra/api.py       FastAPI routes
    backend/music/             drop your own tracks here
    frontend/                  the reader (plain HTML, CSS and JS, no build step)

## Test without spending tokens

    cd backend
    .venv\Scripts\python tests\test_pipeline.py
