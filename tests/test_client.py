import json
from pathlib import Path

import httpx
import pytest

from linxicon_agent.adapter.client import (
    Connection,
    GameState,
    LinxiconClient,
    LinxiconError,
    ServerFunctionError,
    jar_path,
)
from linxicon_agent.adapter.discovery import DiscoveryError, discover, registrations
from linxicon_agent.adapter.oracle import Oracle

LINX = Path(__file__).parent / "fixtures" / "linxicon"
SUBMIT_ID = "b" * 64
FUNCTIONS = {
    "submit-linxicon-practice-word": SUBMIT_ID,
    "update-semantics": "e" * 64,
    "retry-linxicon-practice": "a" * 64,
}


def fixture(name: str) -> str:
    return (LINX / name).read_text()


class FakeTime:
    def __init__(self) -> None:
        self.now = 100.0
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, s: float) -> None:
        self.sleeps.append(round(s, 3))
        self.now += s


def make_client(handler, tmp_path=None, **kw):
    t = FakeTime()
    c = LinxiconClient(
        jar=tmp_path / "jar.json" if tmp_path else None,
        functions=FUNCTIONS,
        transport=httpx.MockTransport(handler),
        sleep=t.sleep,
        clock=t.clock,
        **kw,
    )
    return c, t


# --- discovery ------------------------------------------------------------

# Registrations as they appear in two real bundles (minified names differ).
GAMELOADER = ('const Tt=Y("' + "1" * 64 + '"),Wt=Se(Tt,"submit-linxicon-practice-word"),'
              'Gr=Y("' + "2" * 64 + '"),Kr=Se(Gr,"linxicon-game");')
MINISTATS = ('const ze=E("' + "3" * 64 + '"),en=F(ze,"retry-linxicon-practice");'
             'const Ke=E("' + "4" * 64 + '");F(Ke,"reset-linxicon-stats");')


def test_registrations_found_in_both_bundle_styles():
    assert registrations(GAMELOADER) == {"submit-linxicon-practice-word": "1" * 64, "linxicon-game": "2" * 64}
    assert registrations(MINISTATS) == {"retry-linxicon-practice": "3" * 64, "reset-linxicon-stats": "4" * 64}


def test_discover_reads_every_bundle_on_the_page():
    page = '<script src="/_build/assets/gameLoader-X.js"></script><link href="/_build/assets/MiniStats-Y.js">'
    bundles = {"/_build/assets/gameLoader-X.js": GAMELOADER, "/_build/assets/MiniStats-Y.js": MINISTATS}
    found = discover(page, bundles.__getitem__, required={"linxicon-game", "retry-linxicon-practice"})
    assert found["retry-linxicon-practice"] == "3" * 64


def test_discover_fails_loudly_on_missing_function():
    page = '<script src="/_build/assets/gameLoader-X.js"></script>'
    with pytest.raises(DiscoveryError, match="update-semantics"):
        discover(page, lambda _: GAMELOADER, required={"linxicon-game", "update-semantics"})


# --- requests -------------------------------------------------------------

def test_server_call_sends_origin_and_server_id_and_decodes():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        return httpx.Response(200, text=fixture("submit_updated.txt"))

    c, _ = make_client(handler)
    r = c.submit_practice(play_id="p", round_id="r", word="water", base_revision=0)
    req = seen[0]
    assert req.headers["origin"] == "https://linxicon.com"
    assert req.headers["x-server-id"] == SUBMIT_ID
    assert req.url.params["id"] == SUBMIT_ID
    assert (r.kind, r.revision, r.status, r.word) == ("updated", 1, "in_progress", "water")
    assert r.scores == (("lost", 0.021861746747545915), ("limit", 0.0649324094526059))


def test_retry_after_server_error_reuses_idempotency_key():
    bodies = []

    def handler(req: httpx.Request) -> httpx.Response:
        bodies.append(req.content)
        if len(bodies) == 1:
            return httpx.Response(502)
        if len(bodies) == 2:
            raise httpx.ReadTimeout("slow", request=req)
        return httpx.Response(200, text=fixture("submit_replayed.txt"))

    c, t = make_client(handler, backoff=2.0)
    r = c.submit_practice(play_id="p", round_id="r", word="water", base_revision=0)
    assert r.kind == "replayed"
    assert len(bodies) == 3 and bodies[0] == bodies[1] == bodies[2]
    assert t.sleeps[:1] == [2.0]  # backoff before the second attempt


def test_gives_up_after_max_attempts():
    c, _ = make_client(lambda req: httpx.Response(503), max_attempts=3)
    with pytest.raises(LinxiconError, match="503 after 3 attempts"):
        c.call("update-semantics", ["ocean"], "water")


def test_client_errors_are_not_retried():
    calls = []

    def handler(req):
        calls.append(req)
        return httpx.Response(403, text="Invalid request")

    c, _ = make_client(handler)
    with pytest.raises(LinxiconError, match="403"):
        c.call("update-semantics", ["ocean"], "water")
    assert len(calls) == 1


def test_calls_are_spaced_by_min_gap():
    c, t = make_client(lambda req: httpx.Response(200, text=fixture("semantics_ok.txt")), min_gap=1.0)
    c.call("update-semantics", ["ocean"], "water")
    t.now += 0.25
    c.call("update-semantics", ["ocean"], "water")
    assert t.sleeps == [0.75]


def test_thrown_server_error_raises():
    c, _ = make_client(lambda req: httpx.Response(
        200, text=fixture("semantics_error.txt"), headers={"x-error": '"qzxqzv" not found in dictionary.'}))
    with pytest.raises(ServerFunctionError, match="not found in dictionary"):
        c.call("update-semantics", ["qzxqzv"], "water")


# --- cookie jar -----------------------------------------------------------

def test_cookie_jar_persists_across_clients(tmp_path):
    def first(req):
        return httpx.Response(200, text=fixture("practice_page_fresh.html"),
                              headers={"set-cookie": "player=abc; Path=/; Domain=linxicon.com"})

    c, _ = make_client(first, tmp_path)
    c.load("practice")
    c.close()

    sent = []

    def second(req):
        sent.append(req.headers.get("cookie"))
        return httpx.Response(200, text=fixture("practice_page_fresh.html"))

    c2, _ = make_client(second, tmp_path)
    c2.load("practice")
    assert sent == ["player=abc"]


def test_jar_path_is_per_player_game_type_and_game():
    assert jar_path(Path("runs/jars"), "c-off", "game", 1009) == Path("runs/jars/c-off/game-1009.json")


# --- game surface ---------------------------------------------------------

def test_load_parses_finished_game_board():
    c, _ = make_client(lambda req: httpx.Response(200, text=fixture("practice_page_won.html")))
    g = c.load("practice")
    assert isinstance(g, GameState)
    assert g.session.status == "won"
    assert g.words[:2] == (g.tl, g.br) and len(g.words) > 2
    assert g.connections and all(isinstance(x, Connection) and x.score >= 0.3995 for x in g.connections)



def test_load_parses_lost_game_board_at_the_cap():
    c, _ = make_client(lambda req: httpx.Response(200, text=fixture("practice_page_lost.html")))
    g = c.load("practice")
    assert g.session.status == "lost"
    assert len(g.words) == 50 and len(set(g.words)) == 50


def test_retry_practice_posts_form_and_reloads():
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append(req)
        if req.method == "POST":
            return httpx.Response(302, headers={"location": "/play/practice"})
        return httpx.Response(200, text=fixture("practice_page_fresh.html"))

    c, _ = make_client(handler)
    g = c.retry_practice("round-1")
    form = seen[0]
    assert form.url.params["id"] == "a" * 64
    assert form.content.decode() == "source=practice&roundId=round-1"
    assert g.session.revision == 0


def test_retry_practice_without_redirect_fails_loudly():
    c, _ = make_client(lambda req: httpx.Response(200, text="ok"))
    with pytest.raises(LinxiconError, match="redirect"):
        c.retry_practice("round-1")


# --- oracle ---------------------------------------------------------------

def test_oracle_drops_unplayable_words_and_batches_at_49():
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        args = json.loads(req.content)["t"]["a"]
        board = [n["s"] for n in args[0]["a"]]
        word = args[1]["s"]
        calls.append(board)
        if "qzxqzv" in board:
            return httpx.Response(200, text=fixture("semantics_error.txt"))
        edges = ",".join(
            f'$R[{i + 1}]={{id:"x",from:"node-{min(b, word)}",to:"node-{max(b, word)}",color:"#555555",score:0.5}}'
            for i, b in enumerate(board))
        return httpx.Response(200, text=f'((self.$R=self.$R||{{}})["server-fn:0"]=[],($R=>$R[0]=[{edges}])($R["server-fn:0"]))')

    c, _ = make_client(handler)
    oracle = Oracle(c)
    others = [f"w{chr(97 + i // 26)}{chr(97 + i % 26)}" for i in range(60)] + ["qzxqzv"]
    scores = oracle.scores("water", others)
    assert set(scores) == set(others) - {"qzxqzv"}
    assert oracle.unplayable == {"qzxqzv"}
    assert all(len(b) <= 49 for b in calls)


def test_oracle_cache_skips_known_pairs_and_persists(tmp_path):
    calls = []

    def handler(req: httpx.Request) -> httpx.Response:
        args = json.loads(req.content)["t"]["a"]
        board, word = [n["s"] for n in args[0]["a"]], args[1]["s"]
        calls.append(board)
        if "qzxqzv" in board:
            return httpx.Response(200, text=fixture("semantics_error.txt"))
        edges = ",".join(
            f'$R[{i + 1}]={{id:"x",from:"node-{b}",to:"node-{word}",color:"#555555",score:0.5}}'
            for i, b in enumerate(board))
        return httpx.Response(200, text=f'((self.$R=self.$R||{{}})["server-fn:0"]=[],($R=>$R[0]=[{edges}])($R["server-fn:0"]))')

    c, _ = make_client(handler)
    cache = tmp_path / "oracle.json"
    assert Oracle(c, cache).scores("water", ["fire", "qzxqzv"]) == {"fire": 0.5}
    calls.clear()
    oracle = Oracle(c, cache)  # a fresh run reads the cache back
    assert oracle.scores("fire", ["water", "qzxqzv", "earth"]) == {"water": 0.5, "earth": 0.5}
    assert calls == [["earth"]]
    assert oracle.unplayable == {"qzxqzv"}


@pytest.mark.parametrize("message", ['"qzxqzv" not found in dictionary.', '"qzxqzv" is not allowed.'])
def test_oracle_treats_both_rejection_messages_as_unplayable(message):
    from linxicon_agent.adapter.oracle import _UNPLAYABLE
    assert _UNPLAYABLE.match(message).group(1) == "qzxqzv"
