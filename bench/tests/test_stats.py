import pytest

from bench import stats


def test_percentile_interpolates_linearly():
    assert stats.percentile([1, 2, 3, 4, 5], 50) == 3
    assert stats.percentile([1, 2, 3, 4], 50) == 2.5
    assert stats.percentile(list(range(1, 101)), 95) == pytest.approx(95.05)


def test_percentile_edges_and_single_sample():
    assert stats.percentile([7], 95) == 7
    assert stats.percentile([5, 1, 3], 0) == 1
    assert stats.percentile([5, 1, 3], 100) == 5


def test_percentile_rejects_empty_and_bad_q():
    with pytest.raises(ValueError):
        stats.percentile([], 50)
    with pytest.raises(ValueError):
        stats.percentile([1], 101)


def test_summarize_reports_every_field_in_order():
    summary = stats.summarize([4.0, 1.0, 2.0, 3.0, 10.0])
    assert summary == {"n": 5, "min": 1.0, "median": 3.0, "p95": pytest.approx(8.8), "mean": 4.0, "max": 10.0}
    assert summary["min"] <= summary["median"] <= summary["p95"] <= summary["max"]


def test_summarize_does_not_modify_input():
    samples = [3, 1, 2]
    stats.summarize(samples)
    assert samples == [3, 1, 2]


def test_timed_repetitions_discards_warmup():
    calls = []

    def work():
        calls.append(1)

    samples = stats.timed_repetitions(work, repetitions=4, warmup=2)
    assert len(calls) == 6
    assert len(samples) == 4
    assert all(sample >= 0 for sample in samples)


def test_throughput_samples_use_items_per_second():
    assert stats.throughput(items=1000, seconds=0.5) == 2000
    with pytest.raises(ValueError):
        stats.throughput(items=1, seconds=0)


def test_timed_repetitions_runs_prepare_before_every_run_outside_the_timing():
    order = []

    def prepare():
        order.append("prepare")

    def work():
        order.append("work")

    stats.timed_repetitions(work, repetitions=2, warmup=1, prepare=prepare)
    assert order == ["prepare", "work"] * 3
