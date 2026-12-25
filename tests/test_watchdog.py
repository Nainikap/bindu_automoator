import pytest

from bindu.watchdog import ALREADY_RUNNING, MAX_CRASHES, WINDOW_S, supervise


def run_with(codes, gap=1.0):
    codes, runs, now = iter(codes), [], [0.0]

    def run():
        now[0] += gap
        runs.append(next(codes))
        return runs[-1]

    return supervise(run, lambda s: None, lambda: now[0]), len(runs)


def test_a_crash_is_restarted_until_you_quit():
    assert run_with([1, 4294967295, 0]) == (0, 3)


@pytest.mark.parametrize("code", [0, ALREADY_RUNNING])
def test_quit_or_a_second_copy_ends_it(code):
    assert run_with([code]) == (0, 1)


def test_gives_up_when_it_keeps_crashing():
    assert run_with([1] * 50) == (1, MAX_CRASHES)


def test_rare_crashes_never_add_up():
    assert run_with([1] * 20 + [0], gap=WINDOW_S) == (0, 21)
