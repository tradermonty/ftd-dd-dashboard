"""Every public dashboard page links to the two skill pages it judges with, in its own
language, and to the skills repository."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

SITE = Path(__file__).resolve().parents[1] / "pages" / "site"
SKILLS = "https://tradermonty.github.io/claude-trading-skills/{lang}/skills/{skill}/"
REPO = "https://github.com/tradermonty/claude-trading-skills"


@pytest.mark.parametrize("lang", ["en", "ja"])
@pytest.mark.parametrize("page", ["index.html", "history.html"])
def test_page_links_to_both_skill_pages_and_the_repository(lang, page):
    html = (SITE / lang / page).read_text(encoding="utf-8")
    hrefs = set(re.findall(r'href="([^"]+)"', html))
    for skill in ("ftd-detector", "ibd-distribution-day-monitor"):
        assert SKILLS.format(lang=lang, skill=skill) in hrefs, (lang, page, skill)
    assert REPO in hrefs
    other = "ja" if lang == "en" else "en"
    assert not any(f"claude-trading-skills/{other}/" in h for h in hrefs), (lang, page)
