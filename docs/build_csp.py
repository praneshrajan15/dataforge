"""Record hashes of the inline scripts emitted by the MkDocs theme."""

from __future__ import annotations

import base64
import hashlib
from html.parser import HTMLParser
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mkdocs.config.defaults import MkDocsConfig


class InlineScripts(HTMLParser):
    """Collect executable inline scripts from generated HTML."""

    def __init__(self) -> None:
        super().__init__()
        self.hashes: set[str] = set()
        self.script: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "script":
            attributes = dict(attrs)
            if "src" not in attributes and attributes.get("type") in (None, "module"):
                self.script = []

    def handle_data(self, data: str) -> None:
        if self.script is not None:
            self.script.append(data)

    def handle_endtag(self, tag: str) -> None:
        if tag == "script" and self.script is not None:
            content = "".join(self.script).encode("utf-8")
            digest = base64.b64encode(hashlib.sha256(content).digest()).decode("ascii")
            self.hashes.add(f"'sha256-{digest}'")
            self.script = None


def on_post_build(*, config: MkDocsConfig) -> None:
    """Generate the script allowlist from the exact site the container will serve."""
    site = Path(config.site_dir)
    hashes: set[str] = set()
    for page in site.rglob("*.html"):
        parser = InlineScripts()
        parser.feed(page.read_text(encoding="utf-8"))
        parser.close()
        hashes.update(parser.hashes)
    (site / ".csp-script-hashes").write_text(" ".join(sorted(hashes)), encoding="ascii")
