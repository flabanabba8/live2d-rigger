"""Shared Live2D rigging toolkit: build, rebuild-and-compare, acceptance, Core inspect and render.

Works on a project folder that holds characters/<name>/character.json (see characters.py).
The project is LIVE2D_PROJECT, else the current directory. Run from the project folder:
    PYTHONPATH=/path/to/live2d-rigger python -m l2d list
Nothing here downloads anything; see toolchain.py for how the JDK, Kotlin and Umamo are found.
"""
import os
from pathlib import Path

PROJECT = Path(os.environ.get('LIVE2D_PROJECT') or os.getcwd()).resolve()
REPO = PROJECT  # older name, kept for scripts that import it
PLUGIN = Path(__file__).resolve().parents[1]
STATE = PROJECT / '.l2d'  # machine-specific settings and scratch; keep it out of git
