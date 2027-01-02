"""UnderCover's business data in data/, which the backend starts from."""

import json
from pathlib import Path
from typing import Any

DATA = Path(__file__).resolve().parent.parent / "data"


def load(name: str) -> Any:
    """Read one of the JSON files in data/."""
    return json.loads((DATA / name).read_text(encoding="utf-8"))


def read(name: str) -> str:
    """Read one of the text files in data/."""
    return (DATA / name).read_text(encoding="utf-8")
