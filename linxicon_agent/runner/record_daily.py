"""Record today's Daily Game pair (`gameId`, tl, br) to the pair archive.

Linxicon has no archive of past Daily Games, so each day's pair must be
recorded after the 00:00 UTC rollover or it is lost. The pair is read from the
server-rendered `GET /play/daily` page; nothing is placed. Re-running on the
same day is a no-op.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from pathlib import Path

import httpx

DAILY_URL = "https://linxicon.com/play/daily"
DEFAULT_RECORD_FILE = Path("data/daily_pairs.jsonl")

# The page hydrates its state as a JS literal, e.g.
#   {gameId:1008,gameType:"game",...,starters:$R[14]={tl:"permanent",br:"suggest",similarity:0.0289}
_GAME_RE = re.compile(r'gameId:(\d+),gameType:"([a-z]+)"')
_STARTERS_RE = re.compile(
    r'starters:\$R\[\d+\]=\{tl:"([a-z]+)",br:"([a-z]+)",similarity:([0-9.eE+-]+)\}'
)


class RecordError(Exception):
    """The pair could not be read, or conflicts with what is already recorded."""


@dataclass(frozen=True)
class DailyPair:
    date: str  # UTC date the pair was served, YYYY-MM-DD
    game_id: int
    tl: str  # start word
    br: str  # target word
    similarity: float  # Pair Score of tl and br
    recorded_at: str  # UTC timestamp of the server response


def parse_daily_page(html: str, served_at: datetime) -> DailyPair:
    """Extract the Daily pair from a `/play/daily` page. Fails loudly on any surprise."""
    games = set(_GAME_RE.findall(html))
    starters = set(_STARTERS_RE.findall(html))
    if len(games) != 1 or len(starters) != 1:
        raise RecordError(
            f"expected one game and one starters payload, found {len(games)} and "
            f"{len(starters)}; the page format may have changed"
        )
    (game_id, game_type), = games
    if game_type != "game":
        raise RecordError(f'expected gameType "game" (Daily), got "{game_type}"')
    (tl, br, similarity), = starters
    served_at = served_at.astimezone(UTC)
    return DailyPair(
        date=served_at.date().isoformat(),
        game_id=int(game_id),
        tl=tl,
        br=br,
        similarity=float(similarity),
        recorded_at=served_at.isoformat(timespec="seconds"),
    )


def record(pair: DailyPair, record_file: Path) -> bool:
    """Append `pair` unless its game is already recorded. Returns True if appended.

    Raises RecordError if the game is recorded with a different pair.
    """
    if record_file.exists():
        for line in record_file.read_text().splitlines():
            if not line.strip():
                continue
            existing = json.loads(line)
            if existing["game_id"] != pair.game_id:
                continue
            if (existing["tl"], existing["br"]) != (pair.tl, pair.br):
                raise RecordError(
                    f"game {pair.game_id} already recorded as "
                    f"{existing['tl']}/{existing['br']}, now served as {pair.tl}/{pair.br}"
                )
            return False
    record_file.parent.mkdir(parents=True, exist_ok=True)
    with record_file.open("a") as f:
        f.write(json.dumps(asdict(pair)) + "\n")
    return True


def fetch_daily_pair(client: httpx.Client) -> DailyPair:
    response = client.get(DAILY_URL)
    response.raise_for_status()
    date_header = response.headers.get("date")
    served_at = parsedate_to_datetime(date_header) if date_header else datetime.now(UTC)
    return parse_daily_page(response.text, served_at)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--record-file",
        type=Path,
        default=DEFAULT_RECORD_FILE,
        help=f"JSONL pair archive (default: {DEFAULT_RECORD_FILE})",
    )
    args = parser.parse_args(argv)

    try:
        with httpx.Client(timeout=30, follow_redirects=True) as client:
            pair = fetch_daily_pair(client)
        appended = record(pair, args.record_file)
    except (RecordError, httpx.HTTPError) as e:
        print(f"record-daily: {e}", file=sys.stderr)
        return 1

    verb = "recorded" if appended else "already recorded"
    print(f"{verb}: #{pair.game_id} {pair.date} {pair.tl} -> {pair.br} ({args.record_file})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
