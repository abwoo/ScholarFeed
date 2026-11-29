from adapters.crossref.crossref_client import MAX_QUERIES_PER_RUN, RateLimiter, backoff_delay, works_to_raw


def test_works_to_raw_drops_implausible_future_year():
    # Real case, 2026-11-30: a "from-pub-date:2026-11-29" query returned
    # records dated 2065/2121. Those must not reach a digest.
    msg = {"items": [
        {"title": ["Future paper"], "DOI": "10.1000/future",
         "published-online": {"date-parts": [[2121, 10, 1]]}},
        {"title": ["Real paper"], "DOI": "10.1000/real",
         "published-online": {"date-parts": [[2026, 11, 25]]},
         "abstract": "<jats:p>Some abstract.</jats:p>"},
    ]}
    out = works_to_raw(msg)
    assert [i.doi for i in out] == ["10.1000/real"]
    assert out[0].abstract == "Some abstract."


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
