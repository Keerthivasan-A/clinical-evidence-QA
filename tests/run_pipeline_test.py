import pytest

from etl import run_pipeline
from etl.run_pipeline import RunOptions, Step, format_plan, run_steps, select_steps


def noop(options):
    pass


@pytest.fixture
def steps():
    return tuple(Step(n, name, "in", "out", "", noop) for n, name in [(1, "a"), (2, "b"), (3, "c"), (4, "d")])


def numbers(selected):
    return [step.number for step in selected]


def test_no_choice_selects_nothing(steps):
    assert select_steps(steps=steps) == []


def test_everything_selects_all_in_order(steps):
    assert numbers(select_steps(everything=True, steps=steps)) == [1, 2, 3, 4]


def test_only_runs_in_pipeline_order_without_repeats(steps):
    assert numbers(select_steps(only=[3, 1, 3], steps=steps)) == [1, 3]


def test_range_is_inclusive(steps):
    assert numbers(select_steps(first=2, last=3, steps=steps)) == [2, 3]


def test_open_ended_ranges(steps):
    assert numbers(select_steps(first=3, steps=steps)) == [3, 4]
    assert numbers(select_steps(last=2, steps=steps)) == [1, 2]


def test_unknown_step_raises(steps):
    with pytest.raises(ValueError, match="No such step"):
        select_steps(only=[9], steps=steps)


def test_reversed_range_raises(steps):
    with pytest.raises(ValueError, match="after"):
        select_steps(first=3, last=2, steps=steps)


def test_out_of_range_raises(steps):
    with pytest.raises(ValueError):
        select_steps(first=0, last=2, steps=steps)


def test_run_steps_runs_in_order_and_passes_options():
    seen = []
    chosen = [Step(n, "s", "", "", "", lambda o, n=n: seen.append((n, o.all_pmids))) for n in (1, 2)]
    run_steps(chosen, RunOptions(all_pmids=True))
    assert seen == [(1, True), (2, True)]


def test_run_steps_stops_at_first_failure():
    seen = []

    def boom(options):
        raise RuntimeError("boom")

    chosen = [
        Step(1, "ok", "", "", "", lambda o: seen.append(1)),
        Step(2, "bad", "", "", "", boom),
        Step(3, "never", "", "", "", lambda o: seen.append(3)),
    ]
    with pytest.raises(RuntimeError, match="boom"):
        run_steps(chosen, RunOptions())
    assert seen == [1]


def test_real_steps_are_numbered_in_order():
    assert [step.number for step in run_pipeline.STEPS] == [1, 2, 3, 4, 5, 6]


def test_plan_lists_every_step():
    plan = format_plan()
    for step in run_pipeline.STEPS:
        assert step.name in plan
