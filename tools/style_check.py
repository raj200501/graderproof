#!/usr/bin/env python3
"""Style rules from non-negotiable 12 (docs/BUILD_BRIEF.md section 9): plain writing.

Two checks run over every tracked text file:

1. No em dashes.
2. No hype words: the phrases in :data:`HYPE_PHRASES`, matched case-insensitively on
   word boundaries, with spaces and hyphens interchangeable (also across a line break).
   A phrase written in quotes (straight, curly, or backticks, optionally followed by
   punctuation inside the quotes) is a mention, such as a quoted list of the banned words,
   and is allowed. docs/BUILD_BRIEF.md and CLAUDE.md, which state the rule, are exempt.

Verbatim third-party material (tests/fixtures/, third_party/) is exempt from both because
it is not Claude's writing. Exit status 1 lists every offending file and line.
"""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
EM_DASH = chr(0x2014)  # spelled as a code point so this file passes its own check
EXEMPT_PREFIXES = ("tests/fixtures/", "third_party/")
HYPE_EXEMPT_FILES = ("docs/BUILD_BRIEF.md", "CLAUDE.md")
# Quoted here, so the list itself is a mention. "state-of-the-art" and the other
# hyphenated forms are matched by their spaced spelling, and the reverse.
HYPE_PHRASES = (
    "revolutionary",
    "groundbreaking",
    "ground-breaking",
    "state of the art",
    "cutting-edge",
    "game-changing",
    "game-changer",
    "unprecedented",
    "world-class",
    "best-in-class",
)
QUOTES = {'"': '"', "'": "'", "`": "`", "\u201c": "\u201d", "\u2018": "\u2019"}
CLOSING_PUNCTUATION = ".,;:!?"


def tracked_files(repo: Path) -> list[str]:
    """Tracked paths relative to ``repo``."""
    out = subprocess.run(
        ["git", "-C", str(repo), "ls-files", "-z"], capture_output=True, check=True
    ).stdout.decode()
    return [p for p in out.split("\0") if p]


def text_files(repo: Path, paths: list[str]) -> Iterator[tuple[str, str]]:
    """``(path, text)`` for each readable, non-binary path outside the exempt prefixes."""
    for rel in paths:
        if rel.startswith(EXEMPT_PREFIXES):
            continue
        try:
            data = (repo / rel).read_bytes()
        except OSError:
            continue
        if b"\0" in data[:8192]:
            continue
        yield rel, data.decode("utf-8", errors="replace")


def find_em_dashes(repo: Path, paths: list[str]) -> list[str]:
    """Return ``path:line`` for every line containing an em dash, skipping exempt paths."""
    hits: list[str] = []
    for rel, text in text_files(repo, paths):
        for i, line in enumerate(text.splitlines(), start=1):
            if EM_DASH in line:
                hits.append(f"{rel}:{i}")
    return hits


def hype_regex(phrase: str) -> re.Pattern[str]:
    """Case-insensitive pattern for ``phrase``; any run of spaces or hyphens separates words."""
    words = [re.escape(w) for w in re.split(r"[\s-]+", phrase.strip())]
    return re.compile(r"\b" + r"[\s-]+".join(words) + r"\b", re.IGNORECASE)


HYPE_PATTERNS = tuple((p, hype_regex(p)) for p in HYPE_PHRASES)


def quoted(text: str, start: int, end: int) -> bool:
    """Whether ``text[start:end]`` sits directly inside a pair of quotes."""
    if start == 0 or text[start - 1] not in QUOTES:
        return False
    close = QUOTES[text[start - 1]]
    if end < len(text) and text[end] in CLOSING_PUNCTUATION:
        end += 1
    return end < len(text) and text[end] == close


def find_hype(repo: Path, paths: list[str]) -> list[str]:
    """Return ``path:line phrase`` for every unquoted hype phrase, skipping exempt files."""
    hits: list[str] = []
    for rel, text in text_files(repo, paths):
        if rel in HYPE_EXEMPT_FILES:
            continue
        found = sorted(
            (m.start(), phrase)
            for phrase, pattern in HYPE_PATTERNS
            for m in pattern.finditer(text)
            if not quoted(text, m.start(), m.end())
        )
        hits += [f"{rel}:{text.count(chr(10), 0, pos) + 1} {phrase}" for pos, phrase in found]
    return hits


def check(repo: Path) -> int:
    """Print every violation in ``repo`` and return the exit status."""
    paths = tracked_files(repo)
    dashes, hype = find_em_dashes(repo, paths), find_hype(repo, paths)
    for h in dashes:
        print(f"em dash: {h}")
    for h in hype:
        print(f"hype word: {h}")
    if dashes or hype:
        print(f"style-check: FAIL ({len(dashes)} lines with em dashes, {len(hype)} hype words)")
        return 1
    print("style-check: clean")
    return 0


def main() -> int:
    return check(REPO)


if __name__ == "__main__":
    raise SystemExit(main())
