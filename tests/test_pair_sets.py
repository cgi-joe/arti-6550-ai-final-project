"""Pair sets: Practice pairs recorded once, each on its own cookie, for any Player to replay."""

import json

import pytest
from helpers import RecordedSite

from linxicon_agent.adapter.seroval import SerovalError
from linxicon_agent.runner import pair_sets


def recorded_site_clients(pages):
    """A client factory: the n-th new cookie loads the n-th page."""
    jars = []

    def client(jar):
        jars.append(jar)
        return RecordedSite([pages[len(jars) - 1]], {}).client()

    return client, jars


def test_record_keeps_each_pair_on_its_own_cookie(tmp_path):
    client, jars = recorded_site_clients(["twenty_writing/page_fresh.html", "practice_page_fresh.html"])
    pairs = pair_sets.record(tmp_path, "pilot-repeat", 2, client=client)

    assert [(p.n, p.tl, p.br) for p in pairs] == [(1, "twenty", "writing"), (2, "qualify", "gentleman")]
    root = tmp_path / "pairs" / "pilot-repeat"
    assert [p.jar for p in pairs] == [root / "01" / "jar.json", root / "02" / "jar.json"]
    assert [j.name for j in jars] == ["jar.json", "jar.json"] and jars[0].parent.name == "01"
    lines = [json.loads(x) for x in (root / "pairs.jsonl").read_text().splitlines()]
    assert [(x["n"], x["tl"], x["br"]) for x in lines] == [(1, "twenty", "writing"), (2, "qualify", "gentleman")]
    assert pair_sets.load(tmp_path, "pilot-repeat") == pairs


def test_a_recorded_set_is_never_recorded_again(tmp_path):
    client, _ = recorded_site_clients(["twenty_writing/page_fresh.html"])
    pair_sets.record(tmp_path, "pilot-repeat", 1, client=client)
    with pytest.raises(ValueError, match="already recorded"):
        pair_sets.record(tmp_path, "pilot-repeat", 1, client=client)


def test_a_failed_recording_leaves_no_set(tmp_path):
    client, _ = recorded_site_clients(["twenty_writing/page_fresh.html", "semantics_error.txt"])
    with pytest.raises(SerovalError, match="found 0"):  # the second page has no game
        pair_sets.record(tmp_path, "pilot-repeat", 2, client=client)
    with pytest.raises(ValueError, match="no pair set"):
        pair_sets.load(tmp_path, "pilot-repeat")
    client, _ = recorded_site_clients(["twenty_writing/page_fresh.html"])
    assert len(pair_sets.record(tmp_path, "pilot-repeat", 1, client=client)) == 1


@pytest.mark.parametrize("name", ["./practice-eval", "practice-eval/", "Pilot", "../kb", ""])
def test_a_set_has_one_spelling(tmp_path, name):
    client, _ = recorded_site_clients(["twenty_writing/page_fresh.html"])
    with pytest.raises(ValueError, match="lowercase letters, digits and dashes"):
        pair_sets.record(tmp_path, name, 1, client=client)
    with pytest.raises(ValueError, match="lowercase letters, digits and dashes"):
        pair_sets.load(tmp_path, name)


def test_a_pair_already_in_another_set_is_redrawn_on_a_fresh_cookie(tmp_path):
    client, _ = recorded_site_clients(["twenty_writing/page_fresh.html"])
    pair_sets.record(tmp_path, "practice-train", 1, client=client)

    client, jars = recorded_site_clients(["twenty_writing/page_fresh.html", "practice_page_fresh.html"])
    [pair] = pair_sets.record(tmp_path, "practice-eval", 1, client=client)

    assert (pair.tl, pair.br) == ("qualify", "gentleman")  # twenty/writing is Practice-train's
    assert len(jars) == 2  # the redraw is a new cookie: the first one holds the other set's pair


def test_a_pair_a_trial_has_played_is_redrawn(tmp_path):
    trace = tmp_path / "trials" / "pilot-c-off" / "20261118T183657Z" / "01" / "trace.jsonl"
    trace.parent.mkdir(parents=True)
    trace.write_text(json.dumps({"event": "game_start", "game": {"type": "practice"},
                                 "tl": "writing", "br": "twenty", "trial": True}) + "\n")
    client, _ = recorded_site_clients(["twenty_writing/page_fresh.html", "practice_page_fresh.html"])

    [pair] = pair_sets.record(tmp_path, "practice-train", 1, client=client)

    assert (pair.tl, pair.br) == ("qualify", "gentleman")  # the Pilot played twenty/writing (either way round)
