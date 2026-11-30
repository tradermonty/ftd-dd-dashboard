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
@pytest.mark.parametrize("page", ["index.html", "history.html", "guide.html"])
def test_page_links_to_both_skill_pages_and_the_repository(lang, page):
    html = (SITE / lang / page).read_text(encoding="utf-8")
    hrefs = set(re.findall(r'href="([^"]+)"', html))
    for skill in ("ftd-detector", "ibd-distribution-day-monitor"):
        assert SKILLS.format(lang=lang, skill=skill) in hrefs, (lang, page, skill)
    assert REPO in hrefs
    other = "ja" if lang == "en" else "en"
    assert not any(f"claude-trading-skills/{other}/" in h for h in hrefs), (lang, page)


@pytest.mark.parametrize("lang", ["en", "ja"])
def test_every_page_links_the_guide_and_the_guide_links_back(lang):
    for page in ("index.html", "history.html"):
        assert 'href="guide.html"' in (SITE / lang / page).read_text(encoding="utf-8")
    guide = (SITE / lang / "guide.html").read_text(encoding="utf-8")
    assert 'href="index.html"' in guide and 'href="history.html"' in guide
    other = "ja" if lang == "en" else "en"
    assert f'href="../{other}/guide.html"' in guide


def test_guide_failure_counts_are_stated_the_same_in_both_languages():
    # FTDs with a complete 60-session window as of 2026-11-27 (ftd_events.csv and daily_status.csv
    # of that run): undercut the rally low, and back in a correction for any reason
    for lang in ("en", "ja"):
        g = (SITE / lang / "guide.html").read_text(encoding="utf-8")
        for n in ("28", "62", "50", "93", "45", "69", "2026"):
            assert n in g, (lang, n)
