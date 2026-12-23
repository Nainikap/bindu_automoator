"""Matching spoken app names to real ones."""

from __future__ import annotations

import re
from difflib import SequenceMatcher

MIN_SCORE = 0.72  # below this a spelling match is more likely wrong than right


def words(name: str) -> list[str]:
    return re.findall(r"[^\W_]+", name.lower())


def spoken_forms(name: str) -> set[str]:
    """Ways to say an app name, without spaces: "Visual Studio Code" -> also "vscode"."""
    forms = [words(name)]
    bare = words(re.sub(r"\(.*?\)|\b[rv]?\d[\w.]*", " ", name))  # "Blender 4.4" -> "blender"
    forms.append(bare)
    if len(bare) > 1 and bare[0] in ("microsoft", "google", "windows"):
        forms.append(bare[1:])
    if len(bare) > 2:
        forms.append([bare[0][0] + bare[1][0], *bare[2:]])
    return {"".join(f) for f in forms if f}


def score(query: str, name: str) -> float:
    """2 = the name itself, 1..2 = every word is in the name, below 1 = similar spelling."""
    said = words(query)
    joined = "".join(said)
    if len(joined) < 2:
        return 0.0
    forms = spoken_forms(name)
    if joined in forms:
        return 2.0
    if set(said) <= set(words(name)):
        return 1.0 + len(joined) / (len("".join(words(name))) + 1)
    if len(joined) >= 4 and forms:
        return min(0.99, max(SequenceMatcher(None, joined, f).ratio() for f in forms))
    return 0.0


def match(query: str, names: list[str]) -> str | None:
    """The best matching name, shortest first when equal; None if nothing is close."""
    best = max(names, key=lambda n: (score(query, n), -len(n)), default=None)
    return best if best is not None and score(query, best) >= MIN_SCORE else None
