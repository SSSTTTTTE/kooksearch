from app.kook_client import KookRateLimiter


class FakeClock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now

    def sleep(self, seconds: float):
        self.now += seconds


def test_rate_limiter_allows_first_request_and_sleeps_between_following_requests():
    clock = FakeClock()
    sleeps = []

    def sleeper(seconds: float):
        sleeps.append(seconds)
        clock.sleep(seconds)

    limiter = KookRateLimiter(interval_seconds=2.0, clock=clock, sleeper=sleeper)

    limiter.wait()
    clock.now += 0.5
    limiter.wait()
    clock.now += 2.25
    limiter.wait()

    assert sleeps == [1.5]
