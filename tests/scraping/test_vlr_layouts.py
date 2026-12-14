"""Reduced VLR markup from the December 2026 schedule and match audit."""

import re
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from valorant_matches.scraping.details import Player, parse_details
from valorant_matches.scraping.discovery import EventDiscovery
from valorant_matches.scraping.matches import parse_event_listing


def test_tentative_badge_and_shortened_match_url() -> None:
    """A future opponent with no time must never occupy a recent result slot."""
    page = BeautifulSoup(
        """
        <div class="col mod-1">
          <div class="wf-label">Thu, January 14, 2027</div>
          <div class="wf-card">
            <a class="match-item" href="/801905/mix-my-miks-vs-gentle-mates-vct-2027-emea">
              <div class="match-item-time"><i>TBD</i></div>
              <div class="match-item-vs-team-name">Mix My Miks</div>
              <div class="match-item-vs-team-score mod-upcoming">–</div>
              <div class="match-item-vs-team-name">Gentle Mates</div>
              <div class="match-item-vs-team-score mod-upcoming">–</div>
              <div class="ml mod-completed"><div class="ml-status">TBD</div></div>
              <div class="match-item-event">
                <div class="match-item-event-series">Upper Round 1</div>TBD
              </div>
            </a>
            <a href="/2/another-tournament">Unrelated link</a>
          </div>
        </div>
        <div class="col mod-2"><div class="wf-card">
          <a class="match-item" href="/3/unrelated">Sidebar</a>
        </div></div>
        """,
        "lxml",
    )
    (row,) = parse_event_listing(page, re.compile("vct-2027-emea-kickoff"))
    assert row.status == "upcoming" and row.score is None
    assert row.schedule == "Thu, January 14, 2027 | TBD"
    assert row.stage == "Upper Round 1"


def test_event_titles_keep_accents_and_acronyms(tmp_path: Path) -> None:
    index = BeautifulSoup(
        """<a href="/event/3177/vct-2027-emea-kickoff-t-rkiye-qualifier">
          <div class="event-item-title">VCT 2027: EMEA Kickoff - Türkiye Qualifier</div>
          <span>completed</span><div class="mod-dates">Nov 10—Dec 6</div>
        </a>""",
        "lxml",
    )
    source = EventDiscovery(2027, tmp_path)
    with patch.object(source, "_fetch", return_value=index):
        (event,) = source.discover_events()
    assert event.name == "VCT 2027: EMEA Kickoff - Türkiye Qualifier"
    assert event.region == "emea"


def test_series_totals_and_replays_come_from_their_own_panels() -> None:
    """A map panel precedes All. Attack and defense stats share a cell."""
    page = BeautifulSoup(
        """
        <div class="wf-title-med">Team Liquid</div><div class="wf-title-med">Paper Rex</div>
        <div class="match-header-vs-score">1 : 2</div>
        <div class="match-streams-container"><a href="https://www.twitch.tv/valorant">Channel</a></div>
        <div class="sm-pane-vods"><div class="match-streams-container">
          <a href="https://youtu.be/abc?t=174">Replay</a>
        </div></div>
        <div class="vm-stats-game" data-game-id="283184">
          <div class="ovw-table"><div class="ovw-row">
            <div class="ovw-player-name">trexx</div>
            <div data-col="acs"><span class="mod-both">241</span></div>
          </div></div>
        </div>
        <div class="vm-stats-game" data-game-id="all">
          <div class="ovw-table"><div class="ovw-row mod-head">Player</div>
            <div class="ovw-row">
              <div class="ovw-player-name">trexx</div><div class="ovw-player-tag">TL</div>
              <div data-col="acs"><span class="side mod-both">189</span><span class="side mod-t">100</span></div>
              <div class="ovw-cell mod-kda">
                <span data-col="kills"><span class="side mod-both">38</span></span>
                <span data-col="deaths"><span class="side mod-both">45</span></span>
                <span data-col="assists"><span class="side mod-both">22</span></span>
              </div>
            </div>
          </div>
        </div>""",
        "lxml",
    )
    url = "https://vlr.gg/753455/"
    details = parse_details(page, url)
    assert details and details.players == (
        Player("trexx", "TL", "189", "38", "45", "22"),
    )
    assert details.streams == ("https://youtu.be/abc?t=174",)
    overview = page.select_one('[data-game-id="all"]')
    assert overview
    overview.decompose()
    single = parse_details(page, url)
    assert single and not single.players
