"""Capture only the seven built-in pages of the hosted runner's local test image."""

import json
import os
import re
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from urllib.request import urlopen

ROOT = "/playground/financial-repair"
PAGES = {
    ("settled", "second"): "index",
    ("cancelled", "second"): "cancelled",
    ("inspect", "second"): "repair",
    ("inspect", "missing"): "hold",
    ("inspect", "first"): "confirmed",
    ("preview", "second"): "preview",
    ("restore", "second"): "restore",
}


def read(path):
    with urlopen("http://127.0.0.1:7860" + path, timeout=10) as response:  # noqa: S310
        return response.read().decode("utf-8")


def local_href(match):
    url = urlsplit(unescape(match[1]))
    if url.scheme == "https" and url.hostname == "github.com":
        return match[0]
    if url.scheme or url.netloc:
        raise ValueError("Unexpected external asset")
    query = parse_qs(url.query)
    evidence = query.get("evidence", ["second"])[0]
    if url.path == ROOT + ".css":
        return 'href="style.css"'
    if url.path == "/api/payment-schedule":
        return f'href="{evidence}.json"'
    if url.path not in ("", ROOT, "/playground/guardrail"):
        raise ValueError("Unexpected page")
    if url.fragment == "variants":
        return match[0]
    key = (query.get("step", ["settled"])[0], evidence)
    # Hidden controls for unsupported actions must never yield an actionable link.
    if key not in PAGES:
        return 'aria-disabled="true"'
    return f'href="{PAGES[key]}.html' + ("#decision" if url.fragment else "") + '"'


def capture():
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted":
        raise RuntimeError("Capture only in the hosted image test.")
    out = Path(os.environ["RUNNER_TEMP"]) / "financial-replay"
    out.mkdir()
    (out / "style.css").write_text(read(ROOT + ".css"), encoding="utf-8")
    for evidence in ("first", "second", "missing"):
        raw = read(f"/api/payment-schedule?evidence={evidence}")
        record = json.loads(raw)
        (out / f"{evidence}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    for (step, evidence), name in PAGES.items():
        page = read(f"{ROOT}?step={step}&evidence={evidence}")
        page = re.sub(r'href="([^"]+)"', local_href, page)
        page = page.replace("Live DataForge evaluation", "Recorded DataForge decision")
        page = page.replace("Run DataForge", "View recorded decision")
        page = page.replace(
            "Playground &nbsp; / &nbsp; Synthetic invoice",
            "Offline replay · Recorded synthetic invoice",
        )
        page = page.replace(
            "This simulation uses a fixed example.",
            "This replay shows recorded results from the test image.",
        )
        if "Offline replay" not in page or "Live DataForge" in page or "<script" in page:
            raise ValueError("Replay must clearly identify precomputed content")
        (out / f"{name}.html").write_text(page, encoding="utf-8")


if __name__ == "__main__":
    capture()
