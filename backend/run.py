"""Start Sutra:  python run.py   then open http://127.0.0.1:8000"""
from pathlib import Path

import uvicorn

from sutra.config import GROQ_API_KEY, GROQ_FAST_MODEL, GROQ_MODEL, HOST, PORT

if __name__ == "__main__":
    print(f"\n  Sutra is starting.  Open  http://127.0.0.1:{PORT}")
    print(f"  Groq: {'ready, models ' + GROQ_MODEL + ' and ' + GROQ_FAST_MODEL if GROQ_API_KEY else 'no key found, running in offline mode'}\n")
    # reload=True restarts the server by itself whenever the code in sutra/ changes.
    uvicorn.run("sutra.api:app", host=HOST, port=PORT, log_level="warning",
                reload=True, reload_dirs=[str(Path(__file__).parent / "sutra")])
