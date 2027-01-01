import pytest

from app.services.calibration import BANDS, calibrate, wilson_low


def run(samples, target=0.8, min_samples=15):
    return calibrate(samples, target=target, min_samples=min_samples)


def votes(confidence, right, wrong=0):
    return [(confidence, True)] * right + [(confidence, False)] * wrong


@pytest.mark.parametrize(
    "k, n, expected",
    [
        (0, 0, 0.0),
        (0, 10, 0.0),
        (10, 10, 0.7225),
        (50, 100, 0.4038),
        (81, 263, 0.2553),  # Newcombe 1998, table I
        (15, 148, 0.0624),  # Newcombe 1998, table I
    ],
)
def test_wilson_low_known_values(k, n, expected):
    assert wilson_low(k, n) == pytest.approx(expected, abs=1e-4)


def test_no_evidence_means_nothing_is_automatic():
    result = run([])
    assert result["reviewed"] == 0
    assert result["agreement"] is None
    assert result["threshold"] is None
    assert [(b["lo"], b["hi"]) for b in result["bands"]] == BANDS
    assert all(b["rate"] is None and not b["trusted"] for b in result["bands"])


def test_one_good_band_gives_its_lower_edge():
    result = run(votes(0.95, 30) + votes(0.55, 3, 3))
    assert result["threshold"] == 0.9
    assert result["reviewed"] == 36
    assert result["agreement"] == pytest.approx(33 / 36)
    top = result["bands"][-1]
    assert (top["n"], top["agreed"], top["rate"], top["trusted"]) == (30, 30, 1.0, True)


def test_walk_continues_down_to_the_last_good_band():
    result = run(votes(0.95, 30) + votes(0.85, 30) + votes(0.75, 15, 15))
    assert result["threshold"] == 0.8
    assert [b["trusted"] for b in result["bands"]] == [False, False, False, False, True, True]


def test_bad_top_band_blocks_good_lower_bands():
    result = run(votes(0.95, 15, 15) + votes(0.85, 40) + votes(0.75, 40))
    assert result["threshold"] is None
    assert not any(b["trusted"] for b in result["bands"])


def test_gap_stops_the_walk():
    result = run(votes(0.95, 30) + votes(0.75, 40))
    assert result["threshold"] == 0.9


def test_too_few_samples_is_not_evidence():
    assert run(votes(0.95, 14), target=0.5)["threshold"] is None
    assert run(votes(0.95, 15), target=0.5)["threshold"] == 0.9


def test_perfect_rate_is_not_enough_when_the_bound_is_low():
    # 15 of 15 agree, but the lower bound is 0.796: the default target needs a 16th.
    assert run(votes(0.95, 15))["threshold"] is None
    assert run(votes(0.95, 16))["threshold"] == 0.9


@pytest.mark.parametrize(
    "confidence, lo",
    [
        (0.0, 0.0),
        (0.4999, 0.0),
        (0.5, 0.5),
        (0.6, 0.6),
        (0.7, 0.7),
        (0.8, 0.8),
        (0.8999, 0.8),
        (0.9, 0.9),
        (1.0, 0.9),
    ],
)
def test_band_edges(confidence, lo):
    assert [b["lo"] for b in run([(confidence, True)])["bands"] if b["n"]] == [lo]


def test_accepts_a_generator():
    assert run(s for s in votes(0.95, 20))["threshold"] == 0.9
