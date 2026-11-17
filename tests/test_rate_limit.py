"""The global linxicon.com rate limit, shared by every Player's client."""

import httpx
from helpers import LINX

from linxicon_agent.adapter.client import LinxiconClient
from linxicon_agent.runner.rate_limit import RateLimiter


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def test_callers_get_successive_slots_at_the_rate():
    clock, slept = FakeClock(), []
    limiter = RateLimiter(2.5, clock=clock, sleep=slept.append)  # nobody's sleep moves the clock
    for _ in range(3):
        limiter.wait()
    assert slept == [0.4, 0.8]


def test_a_slot_left_unused_is_not_saved_up():
    clock = FakeClock()
    limiter = RateLimiter(2.5, clock=clock, sleep=clock.sleep)
    limiter.wait()
    clock.now = 10.0
    limiter.wait()
    limiter.wait()
    assert clock.now == 10.4


def test_players_sharing_a_limiter_send_no_faster_than_its_rate_together():
    clock, sent = FakeClock(), []
    page = (LINX / "practice_page_fresh.html").read_text()

    def site(request):
        sent.append(clock.now)
        return httpx.Response(200, text=page)

    limiter = RateLimiter(2.5, clock=clock, sleep=clock.sleep)
    clients = [LinxiconClient(transport=httpx.MockTransport(site), sleep=clock.sleep, clock=clock,
                              throttle=limiter.wait) for _ in range(3)]
    for client in clients:
        client.load("practice")
    assert sent == [0.0, 0.4, 0.8]
