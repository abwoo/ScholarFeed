"""Router tests: every sample routes to its own parser; unknown -> generic."""
from EmailWorker.router import route
from conftest import load_sample

EXPECTED = {
    "scholar_alert_10.eml": "scholar",
    "pubmed_alert_2.eml": "pubmed",
    "scopus_alert_2.eml": "scopus",
    "wos_alert_2.eml": "wos",
    "cnki_alert_2.eml": "cnki",
    "springer_nature_toc_2.eml": "springer_nature_toc",
    "elsevier_toc_2.eml": "elsevier_toc",
    "wiley_toc_2.eml": "wiley_toc",
    "ieee_alert_2.eml": "ieee_alert",
    "generic_unknown_1.eml": "generic",
    "generic_with_dois.eml": "generic",
}


def test_all_samples_route_correctly():
    for filename, expected in EXPECTED.items():
        email = load_sample(filename)
        got = route(email)
        assert got == expected, f"{filename}: routed to {got}, expected {expected}"
