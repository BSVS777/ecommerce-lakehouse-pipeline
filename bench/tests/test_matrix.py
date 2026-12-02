"""The matrix is data (docs/benchmarks/matrix.yml). These tests check the computation on a small matrix
and the committed matrix against the committed measurements and the committed document."""
import pytest

from bench import matrix, report
from bench.tests.test_schema import document, record

CRITERIA = [{"id": "fit", "name": "Fit"}, {"id": "performance", "name": "Performance"}]


def small_matrix(weights=None, scores_b=(3, 4)):
    return {
        "version": 1,
        "criteria": CRITERIA,
        "roles": [{
            "id": "oltp", "title": "OLTP", "chosen": "a",
            "weights": weights or {"fit": 60, "performance": 40},
            "options": [
                {"id": "a", "name": "A", "measured": True,
                 "scores": {"fit": [5, "fits"], "performance": [4, "fast: {m:bulk_insert_orders.postgresql.median} ms"]}},
                {"id": "b", "name": "B", "measured": False,
                 "scores": {"fit": [scores_b[0], "ok"], "performance": [scores_b[1], "Not measured: documented"]}},
            ],
        }],
    }


def results():
    return document(record(workload="bulk_insert_orders", engine="postgresql", median=1234.7, p95=1300.0, max=1400.0))


def test_weighted_total_uses_weights_as_percentages():
    role = small_matrix()["roles"][0]
    assert matrix.totals(role) == {"a": pytest.approx(0.6 * 5 + 0.4 * 4), "b": pytest.approx(0.6 * 3 + 0.4 * 4)}


def test_winner_is_the_highest_total_and_ties_are_refused():
    assert matrix.winner(small_matrix()["roles"][0]) == "a"
    tie = small_matrix(scores_b=(5, 4))["roles"][0]
    with pytest.raises(ValueError, match="tie"):
        matrix.winner(tie)


def test_valid_matrix_has_no_errors():
    assert matrix.validate(small_matrix(), results()) == []


def test_weights_must_sum_to_100():
    errors = matrix.validate(small_matrix(weights={"fit": 60, "performance": 30}), results())
    assert any("100" in e for e in errors)


def test_scores_must_be_1_to_5_with_a_justification():
    bad = small_matrix()
    bad["roles"][0]["options"][1]["scores"]["fit"] = [6, "x"]
    assert any("1-5" in e for e in matrix.validate(bad, results()))
    bad["roles"][0]["options"][1]["scores"]["fit"] = [3, ""]
    assert any("justification" in e for e in matrix.validate(bad, results()))


def test_every_option_scores_every_criterion():
    bad = small_matrix()
    del bad["roles"][0]["options"][1]["scores"]["performance"]
    assert any("performance" in e for e in matrix.validate(bad, results()))


def test_declared_choice_must_be_the_computed_winner():
    bad = small_matrix()
    bad["roles"][0]["chosen"] = "b"
    assert any("chosen" in e for e in matrix.validate(bad, results()))


def test_measured_options_cite_numbers_and_unmeasured_are_labelled():
    bad = small_matrix()
    bad["roles"][0]["options"][0]["scores"]["performance"] = [4, "fast"]
    assert any("cite" in e for e in matrix.validate(bad, results()))
    bad = small_matrix()
    bad["roles"][0]["options"][1]["scores"]["performance"] = [4, "pretty fast"]
    assert any("Not measured" in e for e in matrix.validate(bad, results()))


def test_unmeasured_options_must_not_cite_measurements():
    bad = small_matrix()
    bad["roles"][0]["options"][1]["scores"]["performance"] = [4, "Not measured but {m:bulk_insert_orders.postgresql.median}"]
    assert any("must not" in e for e in matrix.validate(bad, results()))


def test_placeholders_resolve_from_the_results_and_unknown_ones_fail():
    assert matrix.resolve("took {m:bulk_insert_orders.postgresql.median} ms", results()) == "took 1,235 ms"
    with pytest.raises(KeyError):
        matrix.resolve("{m:nope.postgresql.median}", results())
    bad = small_matrix()
    bad["roles"][0]["options"][0]["scores"]["performance"] = [4, "x {m:nope.postgresql.median}"]
    assert any("nope" in e for e in matrix.validate(bad, results()))


def test_render_marks_the_winner_and_unmeasured_options():
    text = matrix.render_all(small_matrix(), results())
    assert "OLTP" in text and "**4.60**" in text  # winner total in bold
    assert "B (not measured)" in text
    assert "1,235 ms" in text


def test_sync_replaces_only_the_generated_block():
    doc = "intro\n<!-- matrix:start -->\nold\n<!-- matrix:end -->\noutro\n"
    new = matrix.sync_doc(doc, "NEW")
    assert new == "intro\n<!-- matrix:start -->\nNEW\n<!-- matrix:end -->\noutro\n"
    assert matrix.sync_doc(new, "NEW") == new
    with pytest.raises(ValueError):
        matrix.sync_doc("no markers", "NEW")


# --- the committed matrix, results and document ---

def test_committed_matrix_is_valid_against_the_committed_results(committed_results):
    errors = matrix.validate(matrix.load(), committed_results)
    assert errors == []


def test_committed_matrix_covers_the_five_roles_and_the_required_alternatives():
    roles = {r["id"]: r for r in matrix.load()["roles"]}
    assert set(roles) == {"oltp", "warehouse", "catalog", "events", "lake"}
    ids = {role_id: {o["id"] for o in role["options"]} for role_id, role in roles.items()}
    assert {"postgresql", "mongodb", "mysql"} <= ids["oltp"]
    assert {"postgresql", "clickhouse", "duckdb"} <= ids["warehouse"]
    assert {"mongodb", "postgresql"} <= ids["catalog"]
    assert {"kafka", "rabbitmq", "redis_streams"} <= ids["events"]
    assert {"minio", "localfs", "hdfs"} <= ids["lake"]
    assert (roles["oltp"]["chosen"], roles["catalog"]["chosen"]) == ("postgresql", "mongodb")
    assert (roles["events"]["chosen"], roles["lake"]["chosen"]) == ("kafka", "minio")


def test_committed_document_contains_the_current_rendering(committed_results):
    path = matrix.DOC_PATH
    text = path.read_text(encoding="utf-8")
    assert matrix.sync_doc(text, matrix.render_all(matrix.load(), committed_results)) == text


def test_committed_results_are_valid_and_complete(committed_results):
    from bench import catalog, schema
    assert schema.validate_document(committed_results) == []
    present = {(r["workload"], r["engine"]) for r in committed_results["results"]}
    assert present == set(catalog.all_expected())


def test_committed_results_markdown_and_csv_match_the_json(committed_results):
    results_dir = matrix.DOC_PATH.parent / "benchmarks"
    assert (results_dir / "results.csv").read_text(encoding="utf-8") == report.to_csv(committed_results)
    assert (results_dir / "results.md").read_text(encoding="utf-8") == report.to_markdown(committed_results)
