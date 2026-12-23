"""Tests for tools/linkcheck.py, and the check itself on this repository's Markdown."""

from __future__ import annotations

import subprocess
from pathlib import Path

import linkcheck

REPO = Path(__file__).resolve().parent.parent


def _repo(tmp_path: Path, files: dict[str, str]) -> Path:
    for rel, text in files.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    return tmp_path


def test_slug_follows_github_rules() -> None:
    assert linkcheck.slug("Key results") == "key-results"
    assert linkcheck.slug("D47 (2026-11-25) The build container was reclaimed: what was lost") == (
        "d47-2026-11-25-the-build-container-was-reclaimed-what-was-lost"
    )
    assert (
        linkcheck.slug("`make demo` and [the report](docs/REPORT.md)") == "make-demo-and-the-report"
    )
    assert linkcheck.slug("A, b; c / d") == "a-b-c--d"


def test_anchors_number_repeats_and_skip_code() -> None:
    text = '# Title\n## Notes\n```\n# not a heading\n```\n## Notes\n<a name="custom"></a>\n'
    assert linkcheck.anchors(text) == {"title", "notes", "notes-1", "custom"}


def test_links_skip_code_and_find_images() -> None:
    text = (
        "See [a](a.md) and ![fig](f.svg).\n"
        "`[not](x.md)` inline code\n"
        "```\n[not](y.md)\n```\n"
        "[outer [inner] text](b.md#sec)\n"
    )
    assert list(linkcheck.links(text)) == [(1, "a.md"), (1, "f.svg"), (6, "b.md#sec")]


def test_check_reports_each_kind_of_broken_link(tmp_path: Path) -> None:
    root = _repo(
        tmp_path,
        {
            "README.md": (
                "# Top\n## Usage\n"
                "[ok](docs/guide.md#install) [dir](docs/) [self](#usage) [web](https://x.y)\n"
                "[missing](docs/none.md) [anchor](docs/guide.md#nope) [here](#absent)\n"
                "[out](../elsewhere.md) [up](docs/../README.md#top)\n"
            ),
            "docs/guide.md": "# Guide\n## Install\n",
        },
    )
    problems, n_links, n_files = linkcheck.run(root)
    assert n_files == 2 and n_links == 9
    assert problems == [
        "README.md:4: link 'docs/none.md' names no tracked file or directory",
        "README.md:4: link 'docs/guide.md#nope': docs/guide.md has no heading #nope",
        "README.md:4: link '#absent': README.md has no heading #absent",
        "README.md:5: link '../elsewhere.md' leaves the repository",
    ]


def test_frozen_files_are_not_checked_by_default(tmp_path: Path) -> None:
    root = _repo(
        tmp_path,
        {
            "docs/BUILD_BRIEF.md": "[x](gone.md)\n",
            "prereg/0001-a.md": "[y](gone.md)\n",
            "a.md": "ok\n",
        },
    )
    assert linkcheck.run(root) == ([], 0, 1)
    problems, _, _ = linkcheck.run(root, ["docs/BUILD_BRIEF.md"])
    assert problems == ["docs/BUILD_BRIEF.md:1: link 'gone.md' names no tracked file or directory"]


def test_directories_include_every_ancestor() -> None:
    assert linkcheck.directories({"a/b/c.md", "d.md"}) == {"a/b", "a", "."}


def test_repository_markdown_links_resolve() -> None:
    problems, n_links, _ = linkcheck.run(REPO)
    assert problems == [] and n_links > 0
