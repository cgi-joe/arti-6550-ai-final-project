"""Jev's named questions and the AUC that compares them (docs/jev-game-question.md)."""

import pytest

from linxicon_agent.jev.client import QUESTIONS, JevClient
from linxicon_agent.jev.question_fit import auc
from tests.test_value_agents import RecordedJev


@pytest.mark.parametrize("question", sorted(QUESTIONS))
def test_jev_client_sends_the_named_question(question):
    jev = RecordedJev({})
    with JevClient(api_key="k", question=question, transport=jev.client().http._transport) as client:
        client.link_p("twenty", ["note", "score"])
    sent = jev.requests[0]["questions"]
    assert sent["c1"]["instructions"] == QUESTIONS[question]["instructions"].format(i=1)
    assert sent["c0"]["criteria"] == QUESTIONS[question]["criteria"]


def test_the_default_question_is_the_rosters():
    assert JevClient(api_key="k").question == "strong"
    with pytest.raises(ValueError, match="Unknown Jev question"):
        JevClient(api_key="k", question="loose")


def test_auc_counts_ties_as_half():
    assert auc([(0.9, True), (0.1, False)]) == 1.0
    assert auc([(0.5, True), (0.5, False)]) == 0.5
    assert auc([(0.2, True), (0.8, False), (0.8, True)]) == 0.25
