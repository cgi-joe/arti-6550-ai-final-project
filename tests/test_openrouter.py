"""The external HTTP and accounting boundary; no live credentials or spend."""

import json

import httpx
import pytest

from linxicon_agent.agent.openrouter import OpenRouterClient, OpenRouterError


def response_body():
    return {"id": "gen-fixture", "model": "anthropic/claude-haiku-5.5",
            "choices": [{"finish_reason": "stop", "message": {"content": '{"candidates": []}'}}],
            "usage": {"prompt_tokens": 37, "completion_tokens": 11, "cost": 0.0000092}}


def test_usage_hooks_surround_each_http_call_and_report_actual_billing():
    events = []

    def handle(request):
        events.append("request")
        assert request.url == "https://openrouter.ai/api/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer fixture-key"
        return httpx.Response(200, json=response_body())

    def record(usage):
        events.append(usage)

    with OpenRouterClient(api_key="fixture-key", transport=httpx.MockTransport(handle),
                          before_call=lambda: events.append("guard"), on_usage=record) as client:
        result = client.complete([{"role": "user", "content": "words"}], {"type": "object"})
    assert events[:2] == ["guard", "request"]
    assert events[2] == result.usage
    assert result.usage["prompt_tokens"] == 37
    assert result.usage["completion_tokens"] == 11
    assert result.usage["cost_usd"] == 0.0000092
    assert result.usage["request_id"] == "gen-fixture"



def test_reasoning_is_off_unless_the_client_names_an_effort():
    sent = []

    def handle(request):
        sent.append(json.loads(request.content)["reasoning"])
        body = response_body()
        body["usage"]["completion_tokens_details"] = {"reasoning_tokens": 7}
        return httpx.Response(200, json=body)

    with OpenRouterClient(api_key="test", transport=httpx.MockTransport(handle)) as client:
        off = client.complete([], {})
    with OpenRouterClient(api_key="test", reasoning_effort="low", transport=httpx.MockTransport(handle)) as client:
        low = client.complete([], {})
    assert sent == [{"enabled": False}, {"effort": "low"}]
    assert "reasoning_tokens" not in off.usage  # the Roster's ledger lines and Traces stay as they were
    assert low.usage["reasoning_tokens"] == 7


@pytest.mark.parametrize("usage", [
    {"prompt_tokens": 37, "completion_tokens": 11},
    {"prompt_tokens": 37, "completion_tokens": 11, "cost": None},
    {"prompt_tokens": 37, "completion_tokens": 11, "cost": -1},
    {"prompt_tokens": 37, "completion_tokens": 11, "cost": float("nan")},
])
def test_missing_or_invalid_billing_is_an_error_not_free_usage(usage):
    body = response_body()
    body["usage"] = usage
    # json.dumps permits NaN to exercise a malformed upstream response.
    transport = httpx.MockTransport(lambda request: httpx.Response(200, text=json.dumps(body)))
    with OpenRouterClient(api_key="test", transport=transport) as client:
        with pytest.raises(OpenRouterError, match="usage"):
            client.complete([], {})


def test_paid_response_without_a_choice_keeps_usage_for_the_ledger_and_incident():
    recorded = []
    body = response_body()
    body["choices"] = []
    with OpenRouterClient(api_key="test", on_usage=recorded.append,
                          transport=httpx.MockTransport(lambda req: httpx.Response(200, json=body))) as client:
        with pytest.raises(OpenRouterError, match="choice") as error:
            client.complete([], {})
    assert len(recorded) == 1 and recorded[0]["cost_usd"] == 0.0000092
    assert error.value.usage == recorded[0]


def test_provider_error_does_not_retry_or_become_free_usage():
    requests = []

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json={"error": {"code": 502, "message": "upstream failed"}})

    with OpenRouterClient(api_key="test", transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(OpenRouterError, match="502"):
            client.complete([], {})
    assert len(requests) == 1


def test_transport_failure_is_reported_without_automatic_paid_retries():
    requests = []

    def handle(request):
        requests.append(request)
        raise httpx.ReadTimeout("lost response", request=request)

    with OpenRouterClient(api_key="test", transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(OpenRouterError, match="request failed"):
            client.complete([], {})
    assert len(requests) == 1


def test_spend_guard_can_stop_a_call_before_any_http_request():
    requests = []

    def guard():
        raise RuntimeError("spend cap")

    def handle(request):
        requests.append(request)
        return httpx.Response(200, json=response_body())

    with OpenRouterClient(api_key="test", before_call=guard, transport=httpx.MockTransport(handle)) as client:
        with pytest.raises(RuntimeError, match="spend cap"):
            client.complete([], {})
    assert requests == []


def test_ledger_failure_retains_usage_and_stops_the_call():
    def broken_ledger(usage):
        raise OSError("ledger unavailable")

    with OpenRouterClient(api_key="test", on_usage=broken_ledger,
                          transport=httpx.MockTransport(lambda req: httpx.Response(200, json=response_body()))) as client:
        with pytest.raises(OpenRouterError, match="callback failed") as error:
            client.complete([], {})
    assert error.value.usage["cost_usd"] == 0.0000092
    assert isinstance(error.value.__cause__, OSError)
