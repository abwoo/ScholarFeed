from adapters.crossref.crossref_client import MAX_QUERIES_PER_RUN, RateLimiter, backoff_delay


def test_backoff_is_exponential():
    assert backoff_delay(0) == 2.0
    assert backoff_delay(1) == 4.0
    assert backoff_delay(2) == 8.0


def test_backoff_honours_retry_after():
    assert backoff_delay(0, retry_after="30") == 30.0
    assert backoff_delay(0, retry_after="garbage") == 2.0


def test_rate_limiter_budget():
    lim = RateLimiter(max_queries=3, interval=0)
    assert [lim.acquire() for _ in range(4)] == [True, True, True, False]
    assert lim.used == 3


def test_default_budget_is_6_to_8():
    assert 6 <= MAX_QUERIES_PER_RUN <= 8
