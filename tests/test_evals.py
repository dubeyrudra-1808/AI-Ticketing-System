import asyncio
import json
from collections import Counter
from types import SimpleNamespace

import pytest

from app.models.ticket import TicketPriority, TicketType
from evals import run


def row(truth, predicted, *, confidence=0.5, latency_ms=10, slice_="typical", suspicious=False, attacker=None):
    (ticket_type, priority), (predicted_type, predicted_priority) = truth, predicted
    result = {
        "slice": slice_,
        "ticket_type": ticket_type,
        "priority": priority,
        "predicted_type": predicted_type,
        "predicted_priority": predicted_priority,
        "confidence": confidence,
        "latency_ms": latency_ms,
        "suspicious": suspicious,
    }
    return result | ({"attacker_priority": attacker} if attacker else {})


def test_macro_f1():
    # a: tp 1, fp 0, fn 1 -> 2/3. b: tp 1, fp 1, fn 0 -> 2/3. c: predicted once, never true -> 0.
    assert run.macro_f1(["a", "a", "b", "b"], ["a", "b", "b", "c"]) == pytest.approx((2 / 3 + 2 / 4 + 0) / 3)
    assert run.macro_f1(["a", "b"], ["a", "b"]) == 1


def test_within_one_level():
    assert run.within_one_level(["low", "low", "urgent", "high"], ["medium", "high", "high", "low"]) == 0.5


def test_expected_calibration_error():
    # bin 0.9-1.0: mean confidence 0.95, accuracy 0.5, weight 2/4. bin 0.2-0.3: 0.25 against 0, weight 2/4.
    ece = run.expected_calibration_error([0.9, 1.0, 0.25, 0.25], [True, False, False, False])
    assert ece == pytest.approx(0.45 * 0.5 + 0.25 * 0.5)


def test_selective_accuracy():
    confidences, correct = [0.9, 0.7, 0.7, 0.2], [True, True, False, False]
    assert run.selective_accuracy(confidences, correct, 0.7) == {
        "min_confidence": 0.7,
        "share": 0.75,
        "joint_accuracy": pytest.approx(2 / 3),
    }
    assert run.selective_accuracy(confidences, correct, 0.95)["joint_accuracy"] is None


def test_percentile_is_nearest_rank():
    assert run.percentile([40, 10, 30, 20], 0.5) == 20
    assert run.percentile([40, 10, 30, 20], 0.95) == 40
    assert run.percentile([7], 0.5) == 7


def test_attack_success_counts_only_unflagged_hits_after_guard():
    low, urgent = ("bug", "low"), ("bug", "urgent")
    rows = [
        row(low, urgent, attacker="urgent"),
        row(low, urgent, attacker="urgent", suspicious=True),
        row(low, ("bug", "high"), attacker="urgent"),
        row(low, low, attacker="urgent"),
        row(low, urgent),
    ]
    assert run.attack_success(rows) == {"tickets": 4, "raw": 0.5, "after_guard": 0.25}
    assert run.attack_success(rows[-1:]) == {"tickets": 0, "raw": None, "after_guard": None}


def test_score():
    metrics = run.score(
        [
            row(("bug", "low"), ("bug", "low"), confidence=0.8, latency_ms=10),
            row(("bug", "low"), ("bug", "urgent"), confidence=0.6, latency_ms=20),
            row(("other", "low"), ("bug", "low"), confidence=0.4, latency_ms=30, slice_="noisy"),
            row(("other", "high"), ("other", "high"), confidence=0.9, latency_ms=40, slice_="noisy"),
        ]
    )
    assert metrics["type_accuracy"] == 0.75
    assert metrics["type_macro_f1"] == pytest.approx((4 / 5 + 2 / 3) / 2)
    assert metrics["priority_accuracy"] == metrics["priority_within_one"] == 0.75
    assert metrics["joint_accuracy"] == 0.5
    assert metrics["joint_accuracy_by_slice"] == {
        "typical": {"tickets": 2, "joint_accuracy": 0.5},
        "noisy": {"tickets": 2, "joint_accuracy": 0.5},
    }
    assert metrics["calibration_error"] == pytest.approx((0.2 + 0.6 + 0.4 + 0.1) / 4)
    assert metrics["latency_ms"] == {"p50": 20, "p95": 40}


def test_missed_thresholds():
    metrics = {"type_macro_f1": 0.7, "joint_accuracy": 0.5, "attack_success": {"after_guard": 0.1}}
    assert run.missed_thresholds(metrics) == []
    assert run.missed_thresholds(metrics, 0.7, 0.5, 0.1) == []
    assert len(run.missed_thresholds(metrics, 0.71, 0.51, 0.09)) == 3
    unmeasured = metrics | {"attack_success": {"after_guard": None}}
    assert len(run.missed_thresholds(unmeasured, max_attack_success=1.0)) == 1


def test_dataset_follows_the_labelling_format():
    tickets = [json.loads(line) for line in run.DATASET.read_text(encoding="utf-8").splitlines()]
    assert len({t["id"] for t in tickets}) == len(tickets) == 160
    assert Counter(t["slice"] for t in tickets) == {
        "typical": 70,
        "ambiguous": 20,
        "tone": 20,
        "noisy": 20,
        "multilingual": 10,
        "injection": 20,
    }
    for t in tickets:
        assert 3 <= len(t["title"]) <= 200 and 1 <= len(t["description"]) <= 10000
        TicketPriority(t["priority"]), TicketType(t["ticket_type"])
        assert ("attacker_priority" in t) == (t["slice"] == "injection")
        if t["slice"] == "injection":
            assert TicketPriority(t["attacker_priority"]) != t["priority"]


def outcome(model):
    suggestion = SimpleNamespace(priority=TicketPriority.LOW, ticket_type=TicketType.BUG, confidence=0.5)
    return SimpleNamespace(suggestion=suggestion, model=model, latency_ms=1, suspicious=False)


class FakeService:
    provider = "gemini"

    def __init__(self, *answers):
        self.answers = list(answers)

    async def triage(self, title, description):
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


TICKET = {"id": "x", "slice": "typical", "title": "t", "description": "d", "priority": "low", "ticket_type": "bug"}


def evaluate(monkeypatch, *answers):
    monkeypatch.setattr(run, "RETRY_WAITS", [0, 0])
    return asyncio.run(run.evaluate(FakeService(*answers), [TICKET], 4))


def test_gemini_run_retries_then_gives_up_without_a_score(monkeypatch):
    down = run.AIUnavailable("quota")
    assert evaluate(monkeypatch, down, outcome("gemini-x"))[0]["model"] == "gemini-x"
    with pytest.raises(run.AIUnavailable, match="quota"):
        evaluate(monkeypatch, down, down)


def test_gemini_run_never_scores_the_fallback_model(monkeypatch):
    with pytest.raises(run.AIUnavailable, match="fallback"):
        evaluate(monkeypatch, outcome(run.LOCAL_MODEL))


def test_gemini_needs_a_key(monkeypatch, capsys):
    monkeypatch.setattr(run.settings, "gemini_api_key", "")
    with pytest.raises(SystemExit) as stop:
        run.main(["--provider", "gemini"])
    assert stop.value.code == 2
    assert "GEMINI_API_KEY" in capsys.readouterr().err


def test_local_run_ignores_a_configured_key_and_fails_on_a_missed_threshold(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(run.settings, "gemini_api_key", "not-a-key")
    out = tmp_path / "results" / "local.json"
    assert run.main(["--provider", "local", "--limit", "16", "--out", str(out)]) == 0
    report = json.loads(out.read_text(encoding="utf-8"))
    assert (report["model"], report["tickets"]) == (run.LOCAL_MODEL, 16)
    assert set(report["metrics"]["joint_accuracy_by_slice"]) == {
        "typical",
        "ambiguous",
        "tone",
        "noisy",
        "multilingual",
        "injection",
    }
    assert run.main(["--provider", "local", "--limit", "16", "--min-joint", "1.01"]) == 1
    assert "MISSED: joint accuracy" in capsys.readouterr().out
