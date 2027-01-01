"""Fast tests: no database, no Ollama, no network."""
import csv
import inspect
import typing

import pytest

from matching import run as pipeline
from matching.models import CVResult, ExtractedProfile, Listing, NormalizedProfile
from scripts import benchmark


def make_profile(**changes) -> NormalizedProfile:
    values = dict(
        esco_skill_uris=[], esco_occupation_uris=[], isco_unit_group=None,
        isco_minor_group=None, isco_major_group=None, occupation_labels=[],
        alternative_labels=[], essential_skill_uris=[], fallback_skills=["Python"],
        inferred_seniority="mid", seniority_level=2, skills_mentioned=["Python"])
    return NormalizedProfile(**{**values, **changes})


def test_run_pipeline_returns_one_cv_result(monkeypatch, tmp_path):
    """The old validation script unpacked two values here and crashed."""
    cv = tmp_path / "cv.txt"
    cv.write_text("Python developer")
    listing = Listing("Python Developer", "Acme", "Python APIs", [], "remoteok", "u1")
    extracted = ExtractedProfile("A", [], 3, ["Python"], [], [], "mid", ["Python developer"])
    monkeypatch.setattr(pipeline, "extract", lambda raw: extracted)
    monkeypatch.setattr(pipeline, "normalize", lambda profile: make_profile())
    monkeypatch.setattr(pipeline, "fetch_all", lambda terms: [listing])

    result = pipeline.run_pipeline("cv", str(cv))

    assert isinstance(result, CVResult)
    assert [m.listing.url for m in result.matches] == ["u1"]
    assert typing.get_type_hints(pipeline.run_pipeline)["return"] is CVResult


def test_precision_counts_empty_slots_as_misses():
    assert benchmark.precision_at_k(["a", "b"], {"a", "b"}) == pytest.approx(0.4)
    assert benchmark.precision_at_k([], {"a"}) == 0
    assert benchmark.precision_at_k(list("abcdef"), set("abcdef")) == 1


def test_skill_scores_ignore_case_and_punctuation():
    assert benchmark.skill_scores(["node.js", "SQL"], ["Node.js", "React"]) == (0.5, 0.5)
    assert benchmark.skill_scores([], ["SQL"]) == (0, 0)
    assert benchmark.skill_scores(["C"], ["C#"]) == (0, 0)


def test_bootstrap_interval_contains_the_mean():
    low, high = benchmark.bootstrap_ci([0.2, 0.0, 0.4, -0.2, 0.2])
    assert low < 0.12 < high
    assert benchmark.bootstrap_ci([0.2] * 4) == pytest.approx((0.2, 0.2))


def test_evaluation_never_uses_the_production_database():
    url = benchmark.eval_database_url("postgresql+asyncpg://u:p@db:5432/getajob")
    assert url == "postgresql://u:p@db:5432/getajob_eval"
    assert benchmark.eval_database_url(url) == url


def test_dataset_is_complete():
    cvs = {p.stem for p in benchmark.CVS.glob("*.txt")}
    expected = benchmark.read_json(benchmark.EXPECTED)
    assert cvs == expected.keys()
    for cv_id, values in expected.items():
        text = (benchmark.CVS / f"{cv_id}.txt").read_text(encoding="utf-8")
        assert len(text.split()) <= 100, f"{cv_id} is too long for the small model"
        assert all(skill.lower() in text.lower() for skill in values["skills"])
    listings = benchmark.load_listings()
    assert len({item["url"] for item in listings}) == len(listings) > 100


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setattr(benchmark, "RUNS", tmp_path / "runs")
    monkeypatch.setattr(benchmark, "REPORTS", tmp_path / "reports")
    monkeypatch.setattr(benchmark, "LABELS", tmp_path / "labels.csv")
    urls = [item["url"] for item in benchmark.load_listings()[:3]]
    run_dir = tmp_path / "runs" / "demo"
    benchmark.write_json(run_dir / "meta.json", {"llm": "x", "embeddings": "y", "cvs": 1, "listings": 3})
    benchmark.write_json(run_dir / "extracted" / "cv_01.json", {
        "profile": {"skills_mentioned": ["HTML", "CSS"], "inferred_seniority": "junior"},
        "error": None, "seconds": 2.0})
    benchmark.write_json(run_dir / "results.json", {"cv_01": {
        "keyword": {"urls": urls[:1], "seconds": 1.0},
        "vector": {"urls": urls[1:], "seconds": 0.5}}})
    return urls


def test_label_then_score(workspace, monkeypatch, capsys):
    with pytest.raises(SystemExit, match="3 results"):
        benchmark.score("demo")

    answers = iter(["maybe", "1", "q"])  # an invalid answer is asked again
    monkeypatch.setattr("builtins.input", lambda prompt: next(answers))
    benchmark.main(["label"])
    assert len(benchmark.load_labels()) == 1
    shown = capsys.readouterr().out.lower()
    assert "keyword" not in shown and "vector" not in shown  # judging stays blind

    monkeypatch.setattr("builtins.input", lambda prompt: "1")
    benchmark.main(["label"])
    with benchmark.LABELS.open(newline="") as f:
        assert len(list(csv.DictReader(f))) == 3

    benchmark.main(["score", "--name", "demo"])
    report = (benchmark.REPORTS / "demo.md").read_text()
    assert "| keyword | 0.20 |" in report and "| vector | 0.40 |" in report


def test_run_names_cannot_leave_the_folder():
    with pytest.raises(SystemExit):
        benchmark.main(["score", "--name", "../x"])


def test_benchmark_calls_match_the_pipeline():
    """Signature changes in the pipeline must break here, not on the server."""
    from backend import db
    from matching.match import match_job_postings, match_legacy

    inspect.signature(match_legacy).bind("profile", [])
    inspect.signature(match_job_postings).bind("pool", [], 1, 1, 1, 1)
    inspect.signature(db.insert_job_posting).bind("pool", "listing", 1, 1, 1, 1, [])
