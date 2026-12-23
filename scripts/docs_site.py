"""Limit the static site and search index to explicitly selected Markdown."""

import re
from pathlib import Path

from mkdocs.structure.files import File, Files

ROOT = Path(__file__).resolve().parents[1]
SOURCE = "https://github.com/Rishikesh287/Data-Engineering-Copilot/blob/main/"
EXTRA = {"index.md": "readme.md", "migration_spec.md": "samples/migration_spec.md"}


def _pages(nav):
    for entry in nav:
        for value in entry.values():
            if isinstance(value, list):
                yield from _pages(value)
            else:
                yield value


def on_files(files, config):
    # Construct a fresh collection so even unlisted static assets stay private.
    selected = Files([])
    for name in _pages(config.nav):
        if not re.fullmatch(r"[\w-]+\.md", name):
            raise ValueError(f"Unexpected documentation path: {name}")
        path = ROOT / EXTRA.get(name, f"docs/{name}")
        if path.resolve(strict=True) != path:
            raise ValueError(f"Redirected documentation path: {path}")
        selected.append(File.generated(config, name, content=path.read_text(encoding="utf-8")))
    return selected


def on_page_markdown(markdown, page, **kwargs):
    if page.file.src_uri == "index.md":
        return markdown.replace("](docs/", "](")
    markdown = markdown.replace("](../README.md)", "](index.md)")
    return markdown.replace("](../", "](" + SOURCE)
