"""Keep the clean build and normal developer tree independent."""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD = ROOT / "port/build"
GAME_TREES = (BUILD / "desktop/game", BUILD / "isolated/desktop/game")
if os.environ.get("WF_ISOLATED_BUILD") == "1":
    BUILD /= "isolated"
BASE = BUILD / "desktop"
GAME = BASE / "game"
