"""
Where reinforcement learning training writes. The defaults are the folders in the repository; test runs set
PERSEPHONE_CHECKPOINT_DIR and PERSEPHONE_RUNS_DIR to a temporary folder, so running the suites never overwrites a
tracked checkpoint or adds a run folder. Read at call time, so a server started with them set uses them.
"""
import os

DEFAULT_CHECKPOINT_DIR = "backend/python/checkpoints/"
DEFAULT_RUNS_DIR = "backend/python/experiments/runs/"


def checkpoint_dir() -> str:
    return os.getenv("PERSEPHONE_CHECKPOINT_DIR") or DEFAULT_CHECKPOINT_DIR


def runs_dir() -> str:
    return os.getenv("PERSEPHONE_RUNS_DIR") or DEFAULT_RUNS_DIR
