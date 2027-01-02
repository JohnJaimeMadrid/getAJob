import pytest

from workers import ingest_listings as worker


@pytest.mark.parametrize("title, level", [
    ("International Account Manager", 2),
    ("Internal Auditor", 2),
    ("Marketing Intern", 1),
    ("Internship Data Science", 1),
    ("Junior Web Developer", 1),
    ("Staff Engineer", 3),
    ("Senior Sales Engineer", 3),
    ("Web Developer", 2),
])
def test_seniority_uses_whole_words(title, level):
    assert worker._infer_seniority(title) == level


def test_isco_lookup_accepts_a_match_with_score_zero(monkeypatch):
    uri = "http://data.europa.eu/esco/occupation/abc"
    monkeypatch.setattr(worker, "REQUEST_DELAY", 0)
    monkeypatch.setattr(worker, "_esco_search_occupation",
                        lambda text: [{"uri": uri, "title": "web developer", "score": 0}])
    monkeypatch.setattr(worker, "_esco_resource_occupation",
                        lambda u: {"iscoGroup": {"uri": "http://data.europa.eu/esco/isco/C2513"}})
    assert worker._lookup_isco("Web Developer") == (9999, 251, 2)


def test_isco_lookup_without_match(monkeypatch):
    monkeypatch.setattr(worker, "REQUEST_DELAY", 0)
    monkeypatch.setattr(worker, "_esco_search_occupation", lambda text: [])
    assert worker._lookup_isco("???") == (None, None, None)
