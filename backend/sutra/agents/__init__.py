"""The agents that stage a chapter.

  crew.py      the agents themselves (make_agents) and the Curator
  prompts.py   their system prompts
  speakers.py  rules for who tells the chapter and who speaks each line
  text.py      small text helpers

Everything is also importable from here:  from sutra.agents import make_agents
"""
from .crew import *  # noqa: F401,F403
from .crew import _clean_scenes, _rule_scenes  # noqa: F401
from .prompts import *  # noqa: F401,F403
from .speakers import *  # noqa: F401,F403
from .text import *  # noqa: F401,F403
