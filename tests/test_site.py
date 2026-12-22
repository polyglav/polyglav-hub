from __future__ import annotations

import re
from pathlib import Path


def test_one_page_site_is_self_contained_and_has_required_sections() -> None:
    path = Path("site/index.html")
    html = path.read_text(encoding="utf-8")
    assert "<title>Polyglav Hub - your apps, your agent, your hub</title>" in html
    assert 'href="assets/logo.svg"' in html
    assert 'src="assets/polyglav-hub.svg"' in html
    assert (Path("site/assets") / "logo.svg").is_file()
    assert (Path("site/assets") / "polyglav-hub.svg").is_file()
    assert not re.search(r"<script[^>]+src=", html)
    assert not re.search(r"<link[^>]+rel=[\"']stylesheet", html)
    assert "@import" not in html
    for marker in (
        "why",
        "apps",
        "how",
        "install",
        "tour",
        "Why Hub",
        "Install",
        "Pages",
        "Databases",
        "Polyglav",
        "Chat assistant",
        "db upgrade",
        "packages sync",
        "polyglav-hub serve",
        "POLYGLAV_HUB_SECRET_KEY",
        "hub.polyglav.com/demo",
        "polyglav.github.io/polyglav-hub/",
    ):
        assert marker in html, marker


def test_site_install_tabs_and_external_demo_links() -> None:
    html = Path("site/index.html").read_text(encoding="utf-8")
    for marker in ('data-key="docker"', 'data-key="pipx"', 'data-key="pip"', 'data-key="source"'):
        assert marker in html, marker
    demo_links = re.findall(r'<a[^>]+href="https://hub\.polyglav\.com/demo"[^>]*>', html)
    assert len(demo_links) >= 4
    for link in demo_links:
        assert 'target="_blank"' in link
        assert 'rel="noopener"' in link
    assert "#icon-external" in html
    assert "../demo" not in html
    assert "demo/index.html" not in html
