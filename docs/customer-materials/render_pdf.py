#!/usr/bin/env python3
"""Render one or more local customer-material HTML files to same-name PDFs."""

from __future__ import annotations

import argparse
from pathlib import Path

from playwright.sync_api import Browser, sync_playwright


def render_pdf(browser: Browser, source: Path) -> Path:
    source = source.resolve()
    if not source.is_file():
        raise FileNotFoundError(f"HTML source does not exist: {source}")
    if source.suffix.lower() != ".html":
        raise ValueError(f"source must be an HTML file: {source}")

    output = source.with_suffix(".pdf")
    page = browser.new_page()
    try:
        page.goto(source.as_uri(), wait_until="load")
        page.emulate_media(media="print")
        page.pdf(
            path=str(output),
            format="A4",
            print_background=True,
            prefer_css_page_size=True,
            display_header_footer=False,
        )
    finally:
        page.close()
    if not output.is_file() or output.stat().st_size == 0:
        raise RuntimeError(f"PDF rendering produced no output: {output}")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sources", nargs="+", type=Path, help="local HTML files")
    args = parser.parse_args()

    with sync_playwright() as playwright:
        # Use Playwright's managed browser resolution.  Do not encode a developer
        # machine's browser cache path into the reproducible renderer.
        browser = playwright.chromium.launch(headless=True)
        try:
            outputs = [render_pdf(browser, source) for source in args.sources]
        finally:
            browser.close()

    for output in outputs:
        print(f"rendered {output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
