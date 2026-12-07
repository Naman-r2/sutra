"""Runs the real app with the scripted fake model and fake pictures, so the
screens can be checked without a key or a network.  python tests/dev_server.py"""
import os
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
sys.path.insert(0, str(HERE))
for lib in ("fastapi", "langgraph.graph"):
    try:
        __import__(lib)
    except ImportError:
        sys.path.insert(0, str(HERE / "shims"))
os.environ.setdefault("SUTRA_DATA", tempfile.mkdtemp(prefix="sutra-dev-"))
os.environ["SUTRA_FAKE_IMAGES"] = "1"

import uvicorn  # noqa: E402
from test_pipeline import FakeLLM  # noqa: E402
from sutra import api, builder, research  # noqa: E402

research.wikipedia = lambda t, a: ("The Lantern of Vaelmoor (novel)", "A fantasy novel set in a drowned marsh city.")
research.open_library = lambda t, a: (None, None)


class SlowFake(FakeLLM):
    def json(self, agent, system, user):
        if agent != "curator":
            time.sleep(float(os.getenv("FAKE_DELAY", "0.6")))
        return super().json(agent, system, user)


api.get_llm = builder.get_llm = lambda: SlowFake()
api.GROQ_API_KEY = "fake"
if __name__ == "__main__":
    uvicorn.run(api.app, host="127.0.0.1", port=int(os.getenv("PORT", "8765")), log_level="warning")
