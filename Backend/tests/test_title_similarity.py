import datetime as dt

from deduplication.dedup import author_overlap, is_duplicate, norm_title, title_similarity

D = dt.datetime(2026, 11, 25, tzinfo=dt.timezone.utc)


def _paper(title, authors=("Jane Doe",), year=2026):
    return {"title": title, "authors": list(authors), "doi": None, "pmid": None,
            "arxiv_id": None, "published_date": D.replace(year=year)}


def test_similar_titles_same_year_are_duplicate():
    a = _paper("EEG decoding with deep neural networks for motor imagery")
    b = _paper("Deep neural networks for EEG decoding in motor imagery")
    dup, reason = is_duplicate(a, b)
    assert dup, reason


def test_distinct_papers_same_topic_same_year_not_duplicates():
    # Real case, 2026-11-30 AI for Science validation: two Nature Machine
    # Intelligence protein papers, same issue/year, title similarity 88,
    # different authors and different DOIs — must NOT be merged.
    a = {"title": "Generating proteins with complex functions",
         "authors": ["Sarah Alamdari", "Kevin K. Yang"], "doi": "10.1038/s42256-026-01330-9",
         "pmid": None, "arxiv_id": None, "published_date": D}
    b = {"title": "Generating proteins with computationally predicted functions "
                  "and multiple states via multimodal diffusion",
         "authors": ["Bowen Jing", "Anna Sappington", "Bonnie Berger"],
         "doi": "10.1038/s42256-026-01329-2",
         "pmid": None, "arxiv_id": None, "published_date": D}
    assert title_similarity(a["title"], b["title"]) >= 85
    assert is_duplicate(a, b)[0] is False


def test_differing_dois_never_merge():
    a = _paper("EEG decoding with deep neural networks for motor imagery")
    b = _paper("Deep neural networks for EEG decoding in motor imagery")
    a = dict(a, doi="10.1000/aaa")
    b = dict(b, doi="10.1000/bbb")
    assert is_duplicate(a, b)[0] is False


def test_distinct_papers_are_not_duplicates():
    a = _paper("EEG decoding with deep neural networks for motor imagery")
    b = _paper("Sleep stage classification from wearable PPG sensors", authors=("John Smith",))
    assert is_duplicate(a, b)[0] is False


def test_same_title_different_year_needs_author_overlap():
    a = _paper("EEG decoding with deep neural networks", year=2024)
    b = _paper("EEG decoding with deep neural networks", authors=("John Smith",), year=2026)
    # Same title but different year and no author overlap -> not a duplicate
    assert is_duplicate(a, b)[0] is False


def test_title_similarity_is_high_for_rewording():
    assert title_similarity("EEG decoding with deep nets", "Deep nets for EEG decoding") >= 80


def test_author_overlap():
    assert author_overlap(["Jane Doe", "X"], ["Jane Doe", "Y"]) == 0.5
    assert author_overlap([], ["Jane Doe"]) == 0.0
    assert norm_title("The EEG Decoding Study") == norm_title("EEG decoding study")
