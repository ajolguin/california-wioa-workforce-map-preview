"""Read the published center list (directory snapshot first, built-in list otherwise)."""
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def load_centers(root=ROOT):
    snapshot = json.loads((root / "directory-data.json").read_text(encoding="utf-8"))
    if isinstance(snapshot.get("centers"), list):
        return snapshot["centers"]
    source = (root / "workforce-directory.js").read_text(encoding="utf-8")
    match = re.search(r"const CENTERS = (\[.*?\]);\n", source, re.S)
    if not match:
        raise ValueError("Built-in center list not found in workforce-directory.js")
    return json.loads(match[1])
