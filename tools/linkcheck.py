"""Check relative links and heading anchors in the repository's Markdown files.

Usage: ``python tools/linkcheck.py [FILE ...]`` (default: every tracked ``*.md`` file, minus
the frozen ones in :data:`FROZEN`).

For each inline link or image ``[text](target)`` outside code, a relative ``target`` must
name a tracked file or a directory that holds one, and a ``#fragment`` must match a heading
of the target Markdown file (or of the same file for a bare ``#fragment``) under GitHub's
anchor rules: lowercase, punctuation other than ``-`` and ``_`` removed, each space turned
into ``-``, and ``-1``, ``-2``, ... appended to repeats. Absolute URLs (``http:``,
``https:``, ``mailto:``) are not fetched; ``make citecheck`` covers cited ones.

Output: one line per problem, ``linkcheck: <file>:<line>: <problem>``, then
``linkcheck: OK (<n> links in <m> files)`` or ``linkcheck: FAIL`` with exit status 1.
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
from collections.abc import Iterable, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# Immutable or frozen files: the brief and the preregistrations are never edited, so a
# problem in them could not be fixed (non-negotiables 2 and 10).
FROZEN = ("docs/BUILD_BRIEF.md", "prereg/")
EXTERNAL = ("http://", "https://", "mailto:")

FENCE_RE = re.compile(r"^\s{0,3}(`{3,}|~{3,})")
CODE_SPAN_RE = re.compile(r"(`+)(?:(?!\1).)+?\1")
HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.*?)\s*#*\s*$")
# [text](target) or ![alt](target); the text may hold one level of brackets.
LINK_RE = re.compile(r"!?\[(?:[^\[\]]|\[[^\[\]]*\])*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
HTML_ANCHOR_RE = re.compile(r"<a\s+(?:name|id)=\"([^\"]+)\"")


def slug(heading: str) -> str:
    """GitHub's anchor for a heading's text."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading)  # a link keeps its text
    text = re.sub(r"<[^>]+>", "", text)  # inline HTML is dropped
    text = re.sub(r"[^\w\- ]", "", text.lower())
    return text.replace(" ", "-")


def prose_lines(text: str) -> Iterable[tuple[int, str]]:
    """Lines outside fenced code blocks, numbered from 1, with code spans blanked."""
    fence: str | None = None
    for number, line in enumerate(text.splitlines(), 1):
        m = FENCE_RE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        yield number, CODE_SPAN_RE.sub(lambda c: " " * len(c.group(0)), line)


def anchors(text: str) -> set[str]:
    """Every anchor a Markdown file defines: its headings and explicit HTML anchors."""
    found: set[str] = set()
    seen: dict[str, int] = {}
    fence: str | None = None
    for line in text.splitlines():
        m = FENCE_RE.match(line)
        if fence is not None:
            if m and m.group(1)[0] == fence[0] and len(m.group(1)) >= len(fence):
                fence = None
            continue
        if m:
            fence = m.group(1)
            continue
        found.update(HTML_ANCHOR_RE.findall(line))
        h = HEADING_RE.match(line)
        if h:
            base = slug(h.group(2))
            n = seen.get(base, 0)
            seen[base] = n + 1
            found.add(base if n == 0 else f"{base}-{n}")
    return found


def links(text: str) -> Iterable[tuple[int, str]]:
    """``(line, target)`` for every inline link or image outside code."""
    for number, line in prose_lines(text):
        for m in LINK_RE.finditer(line):
            yield number, m.group(1)


def tracked(root: Path) -> set[str]:
    """Tracked files, relative to ``root``, as POSIX paths."""
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True
    ).stdout
    return {p for p in out.decode().split("\0") if p}


def directories(files: set[str]) -> set[str]:
    """Every directory that holds a tracked file, at any depth, as POSIX paths."""
    return {parent.as_posix() for f in files for parent in Path(f).parents}


def check_file(
    root: Path, rel: str, files: set[str], dirs: set[str], cache: dict[str, set[str]]
) -> list[str]:
    """Problems with the links of one Markdown file."""
    text = (root / rel).read_text(encoding="utf-8")
    problems: list[str] = []
    for number, target in links(text):
        if target.startswith(EXTERNAL):
            continue
        where = f"{rel}:{number}"
        path, _, fragment = target.partition("#")
        path = path.split("?", 1)[0]
        if path:
            resolved = (Path(rel).parent / path).as_posix()
            parts: list[str] = []
            for part in resolved.split("/"):
                if part in ("", "."):
                    continue
                if part == "..":
                    if not parts:
                        parts = ["<outside>"]
                        break
                    parts.pop()
                else:
                    parts.append(part)
            norm = "/".join(parts)
            if norm.startswith("<outside>"):
                problems.append(f"{where}: link {target!r} leaves the repository")
                continue
            if norm not in files and norm not in dirs:
                problems.append(f"{where}: link {target!r} names no tracked file or directory")
                continue
        else:
            norm = rel
        if fragment and norm.endswith(".md"):
            if norm not in cache:
                cache[norm] = anchors((root / norm).read_text(encoding="utf-8"))
            if fragment not in cache[norm]:
                problems.append(f"{where}: link {target!r}: {norm} has no heading #{fragment}")
    return problems


def default_files(files: set[str]) -> list[str]:
    """Tracked Markdown files that are not frozen."""
    return sorted(f for f in files if f.endswith(".md") and not f.startswith(FROZEN))


def run(root: Path, selected: Sequence[str] | None = None) -> tuple[list[str], int, int]:
    """Problems, the number of links checked, and the number of files read."""
    files = tracked(root)
    dirs = directories(files)
    chosen = list(selected) if selected else default_files(files)
    cache: dict[str, set[str]] = {}
    problems: list[str] = []
    n_links = 0
    for rel in chosen:
        n_links += sum(1 for _ in links((root / rel).read_text(encoding="utf-8")))
        problems += check_file(root, rel, files, dirs, cache)
    return problems, n_links, len(chosen)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("files", nargs="*", help="Markdown files, relative to the repository")
    args = parser.parse_args(argv)
    problems, n_links, n_files = run(ROOT, args.files)
    for p in problems:
        print(f"linkcheck: {p}")
    if problems:
        print("linkcheck: FAIL")
        return 1
    print(f"linkcheck: OK ({n_links} links in {n_files} files)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
