from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest

from linxicon_agent.runner.record_daily import DailyPair, RecordError, parse_daily_page, record

FIXTURE = Path(__file__).parent / "fixtures" / "daily_page_1008.html"
SERVED_AT = datetime(2026, 11, 16, 22, 18, 4, tzinfo=UTC)


def pair(game_id=1008, tl="permanent", br="suggest") -> DailyPair:
    return DailyPair("2026-11-16", game_id, tl, br, 0.0289, "2026-11-16T22:18:04+00:00")


def test_parses_recorded_daily_page():
    assert parse_daily_page(FIXTURE.read_text(), SERVED_AT) == pair()


def test_date_is_utc_date_of_response():
    # 19:30 in UTC-5 is 00:30 the next day in UTC, after the rollover.
    served = datetime(2026, 11, 16, 19, 30, tzinfo=timezone(timedelta(hours=-5)))
    assert parse_daily_page(FIXTURE.read_text(), served).date == "2026-11-17"


def test_unrecognised_page_fails_loudly():
    with pytest.raises(RecordError, match="page format"):
        parse_daily_page("<html>maintenance</html>", SERVED_AT)


def test_practice_page_is_refused():
    html = FIXTURE.read_text().replace('gameType:"game"', 'gameType:"practice"')
    with pytest.raises(RecordError, match="practice"):
        parse_daily_page(html, SERVED_AT)


def test_record_appends_then_is_idempotent(tmp_path):
    f = tmp_path / "data" / "daily_pairs.jsonl"
    assert record(pair(), f) is True
    assert record(pair(), f) is False
    assert record(pair(game_id=1009, tl="river", br="bank"), f) is True
    assert len(f.read_text().splitlines()) == 2


def test_record_refuses_conflicting_pair_for_same_game(tmp_path):
    f = tmp_path / "daily_pairs.jsonl"
    record(pair(), f)
    with pytest.raises(RecordError, match="already recorded"):
        record(pair(tl="other"), f)
    assert len(f.read_text().splitlines()) == 1
