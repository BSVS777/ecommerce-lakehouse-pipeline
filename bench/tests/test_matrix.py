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
            "performance_workloads": ["bulk_insert_orders"],
            "options": [
                {"id": "a", "name": "A", "measured": True, "engine": "postgresql",
                 "scores": {"fit": [5, "fits"], "performance": [5, "fast: {m:bulk_insert_orders.postgresql.median} ms"]}},
                {"id": "b", "name": "B", "measured": False,
                 "scores": {"fit": [scores_b[0], "ok"], "performance": [scores_b[1], "Not measured: documented"]}},
            ],
        }],
    }


def results():
    return document(record(workload="bulk_insert_orders", engine="postgresql", median=1234.7, p95=1300.0, max=1400.0))


def test_weighted_total_uses_weights_as_percentages():
    role = small_matrix()["roles"][0]
    assert matrix.totals(role) == {"a": pytest.approx(0.6 * 5 + 0.4 * 5), "b": pytest.approx(0.6 * 3 + 0.4 * 4)}


def test_winner_is_the_highest_total_and_ties_are_refused():
    assert matrix.winner(small_matrix()["roles"][0]) == "a"
    tie = small_matrix(scores_b=(5, 5))["roles"][0]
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
    bad["roles"][0]["options"][0]["scores"]["performance"] = [5, "fast"]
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
    bad["roles"][0]["options"][0]["scores"]["performance"] = [5, "x {m:nope.postgresql.median}"]
    assert any("nope" in e for e in matrix.validate(bad, results()))


def test_render_marks_the_winner_and_unmeasured_options():
    text = matrix.render_all(small_matrix(), results())
    assert "OLTP" in text and "**5.00**" in text  # winner total in bold
    assert "B (not measured)" in text
    assert "1,235 ms" in text


def test_sync_replaces_only_the_generated_block():
    doc = "intro\n<!-- matrix:start -->\nold\n<!-- matrix:end -->\noutro\n"
    new = matrix.sync_doc(doc, "NEW")
    assert new == "intro\n<!-- matrix:start -->\nNEW\n<!-- matrix:end -->\noutro\n"
    assert matrix.sync_doc(new, "NEW") == new
    with pytest.raises(ValueError):
        matrix.sync_doc("no markers", "NEW")


def two_engine_results():
    return document(
        record(workload="w_ms", engine="postgresql", median=100.0, p95=100.0, max=100.0),
        record(workload="w_ms", engine="mongodb", median=140.0, p95=140.0, max=140.0),
        record(workload="w_rate", engine="postgresql", unit="events/s", better="higher", median=1000.0, p95=1000.0, max=1000.0),
        record(workload="w_rate", engine="mongodb", unit="events/s", better="higher", median=400.0, p95=400.0, max=400.0),
    )


def test_performance_scores_follow_the_ratio_to_the_best_engine():
    role = {"performance_workloads": ["w_ms", "w_rate"], "options": [
        {"id": "postgresql", "measured": True}, {"id": "mongodb", "measured": True}, {"id": "other", "measured": False}]}
    # w_ms: 100 -> 5, 140 (1.4x) -> 4; w_rate: 1000 -> 5, 400 (2.5x) -> 3; means 5.0 and 3.5 (rounded half up to 4)
    assert matrix.performance_scores(role, two_engine_results()) == {"postgresql": 5, "mongodb": 4}


@pytest.mark.parametrize("ratio,score", [(1.0, 5), (1.5, 4), (1.51, 3), (3.0, 3), (3.01, 2), (10.0, 2), (10.1, 1)])
def test_ratio_bands(ratio, score):
    assert matrix.ratio_score(ratio) == score


def test_measured_performance_score_must_match_the_rule():
    bad = small_matrix()
    bad["roles"][0]["options"][0]["measured"] = True
    bad["roles"][0]["options"][0]["scores"]["performance"] = [3, "fast: {m:bulk_insert_orders.postgresql.median} ms"]
    assert any("performance" in e and "rule" in e for e in matrix.validate(bad, results()))


def test_sensitivity_reports_the_winner_when_each_weight_is_doubled():
    role = {"id": "r", "weights": {"fit": 70, "performance": 30}, "options": [
        {"id": "a", "scores": {"fit": [5, "x"], "performance": [2, "x"]}},
        {"id": "b", "scores": {"fit": [3, "x"], "performance": [5, "x"]}}]}
    assert matrix.winner(role) == "a"
    assert matrix.sensitivity(role) == {"fit": "a", "performance": "b"}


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


def test_highlights_are_rendered_with_resolved_figures_and_must_resolve():
    with_highlights = small_matrix()
    with_highlights["highlights"] = ["PostgreSQL inserted the orders in {m:bulk_insert_orders.postgresql.median} ms."]
    assert matrix.validate(with_highlights, results()) == []
    text = matrix.render_all(with_highlights, results())
    assert text.index("Key measurements") < text.index("OLTP")
    assert "- PostgreSQL inserted the orders in 1,235 ms." in text
    with_highlights["highlights"].append("{m:nope.postgresql.median}")
    assert any("nope" in e for e in matrix.validate(with_highlights, results()))


def test_summary_table_lists_winner_and_runner_up_per_role():
    text = matrix.render_all(small_matrix(), results())
    assert "Selected engine per role" in text
    row = next(line for line in text.splitlines() if line.startswith("| OLTP |"))
    assert "A" in row and "5.00" in row and "B (not measured)" in row and "3.40" in row
