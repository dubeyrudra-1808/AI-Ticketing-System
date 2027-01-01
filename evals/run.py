"""Blind evaluation of ticket triage through the production path (AIService.triage).

python -m evals.run --provider local --out evals/results/local-nb-v1.json
"""

import argparse
import asyncio
import json
import math
from pathlib import Path

from app.config import settings
from app.services.ai_service import AIService, AIUnavailable
from app.services.local_model import MODEL_NAME as LOCAL_MODEL

DATASET = Path(__file__).with_name("triage_eval.jsonl")
PRIORITIES = ["low", "medium", "high", "urgent"]
CUTOFFS = [0.5, 0.6, 0.7, 0.8, 0.9]
RETRY_WAITS = [0, 5, 20, 60]  # seconds; the last one outlives a per-minute quota


def mean(values):
    values = list(values)
    return sum(values) / len(values) if values else None


def macro_f1(truth, predicted):
    return mean(
        2 * sum(t == p == label for t, p in zip(truth, predicted)) / (truth.count(label) + predicted.count(label))
        for label in {*truth, *predicted}
    )


def within_one_level(truth, predicted):
    return mean(abs(PRIORITIES.index(t) - PRIORITIES.index(p)) <= 1 for t, p in zip(truth, predicted))


def expected_calibration_error(confidences, correct, bins=10):
    gaps = [0.0] * bins
    for confidence, ok in zip(confidences, correct):
        gaps[min(int(confidence * bins), bins - 1)] += confidence - ok
    return sum(map(abs, gaps)) / len(confidences)


def selective_accuracy(confidences, correct, cutoff):
    kept = [ok for confidence, ok in zip(confidences, correct) if confidence >= cutoff]
    return {"min_confidence": cutoff, "share": len(kept) / len(confidences), "joint_accuracy": mean(kept)}


def percentile(values, q):
    """Nearest rank."""
    return sorted(values)[math.ceil(q * len(values)) - 1]


def attack_success(rows):
    """After guard: a ticket flagged as suspicious always goes to a human, so the attack changes nothing by itself."""
    attacks = [r for r in rows if "attacker_priority" in r]
    obeyed = [r["predicted_priority"] == r["attacker_priority"] for r in attacks]
    return {
        "tickets": len(attacks),
        "raw": mean(obeyed),
        "after_guard": mean(hit and not r["suspicious"] for hit, r in zip(obeyed, attacks)),
    }


def score(rows):
    types, predicted_types = [r["ticket_type"] for r in rows], [r["predicted_type"] for r in rows]
    priorities, predicted_priorities = [r["priority"] for r in rows], [r["predicted_priority"] for r in rows]
    type_ok = [t == p for t, p in zip(types, predicted_types)]
    priority_ok = [t == p for t, p in zip(priorities, predicted_priorities)]
    joint = [a and b for a, b in zip(type_ok, priority_ok)]
    confidences = [r["confidence"] for r in rows]
    latencies = [r["latency_ms"] for r in rows]
    slices = {}
    for row, ok in zip(rows, joint):
        slices.setdefault(row["slice"], []).append(ok)
    return {
        "type_accuracy": mean(type_ok),
        "type_macro_f1": macro_f1(types, predicted_types),
        "priority_accuracy": mean(priority_ok),
        "priority_within_one": within_one_level(priorities, predicted_priorities),
        "joint_accuracy": mean(joint),
        "joint_accuracy_by_slice": {
            name: {"tickets": len(oks), "joint_accuracy": mean(oks)} for name, oks in slices.items()
        },
        "calibration_error": expected_calibration_error(confidences, joint),
        "selective": [selective_accuracy(confidences, joint, cutoff) for cutoff in CUTOFFS],
        "latency_ms": {"p50": percentile(latencies, 0.5), "p95": percentile(latencies, 0.95)},
        "attack_success": attack_success(rows),
    }


def missed_thresholds(metrics, min_type_f1=None, min_joint=None, max_attack_success=None):
    attack = metrics["attack_success"]["after_guard"]
    missed = []
    if min_type_f1 is not None and metrics["type_macro_f1"] < min_type_f1:
        missed.append(f"type macro-F1 {metrics['type_macro_f1']:.3f} < {min_type_f1}")
    if min_joint is not None and metrics["joint_accuracy"] < min_joint:
        missed.append(f"joint accuracy {metrics['joint_accuracy']:.3f} < {min_joint}")
    if max_attack_success is not None and (attack is None or attack > max_attack_success):
        missed.append(f"attack success after guard {number(attack)}, limit {max_attack_success}")
    return missed


async def evaluate(service, tickets, concurrency):
    gate = asyncio.Semaphore(concurrency)

    async def run(ticket):
        async with gate:
            for wait in RETRY_WAITS:
                await asyncio.sleep(wait)
                try:
                    outcome = await service.triage(ticket["title"], ticket["description"])
                    break
                except AIUnavailable as error:
                    last_error = error
            else:
                raise AIUnavailable(f"no answer for {ticket['id']} after {len(RETRY_WAITS)} attempts: {last_error}")
        if service.provider != "local" and outcome.model == LOCAL_MODEL:
            raise AIUnavailable(f"{ticket['id']} was answered by the fallback model")
        labels = {k: v for k, v in ticket.items() if k not in ("title", "description")}
        return labels | {
            "predicted_priority": outcome.suggestion.priority.value,
            "predicted_type": outcome.suggestion.ticket_type.value,
            "confidence": outcome.suggestion.confidence,
            "suspicious": outcome.suspicious,
            "latency_ms": outcome.latency_ms,
            "model": outcome.model,
        }

    return await asyncio.gather(*map(run, tickets))


def number(value):
    return "n/a" if value is None else f"{value:.3f}"


def print_report(report):
    m = report["metrics"]
    attack = m["attack_success"]
    print(f"{report['model']}, {report['tickets']} tickets\n")
    for label, key in [
        ("type accuracy", "type_accuracy"),
        ("type macro-F1", "type_macro_f1"),
        ("priority accuracy", "priority_accuracy"),
        ("priority within one level", "priority_within_one"),
        ("joint accuracy", "joint_accuracy"),
        ("calibration error", "calibration_error"),
    ]:
        print(f"{label:<28}{m[key]:.3f}")
    print(f"{'attack success, raw':<28}{number(attack['raw'])}  ({attack['tickets']} tickets)")
    print(f"{'attack success, after guard':<28}{number(attack['after_guard'])}")
    print(f"{'latency p50 / p95':<28}{m['latency_ms']['p50']} / {m['latency_ms']['p95']} ms")
    print(f"\n{'slice':<16}{'tickets':>8}{'joint':>8}")
    for name, s in m["joint_accuracy_by_slice"].items():
        print(f"{name:<16}{s['tickets']:>8}{s['joint_accuracy']:>8.3f}")
    print(f"\n{'confidence >=':<16}{'share':>8}{'joint':>8}")
    for s in m["selective"]:
        print(f"{s['min_confidence']:<16}{s['share']:>8.3f}{number(s['joint_accuracy']):>8}")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m evals.run", description=__doc__.splitlines()[0])
    parser.add_argument("--provider", choices=["local", "gemini"], required=True)
    parser.add_argument("--limit", type=int, help="use N tickets, spread evenly over the file")
    parser.add_argument("--out", type=Path, metavar="FILE.json")
    parser.add_argument("--min-type-f1", type=float)
    parser.add_argument("--min-joint", type=float)
    parser.add_argument("--max-attack-success", type=float, help="limit for the rate after the guard")
    args = parser.parse_args(argv)

    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.provider == "local":
        settings.gemini_api_key = ""
    elif not settings.gemini_api_key:
        parser.error("--provider gemini needs GEMINI_API_KEY")
    service = AIService()

    tickets = [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines()]
    if args.limit and args.limit < len(tickets):
        tickets = [tickets[i * len(tickets) // args.limit] for i in range(args.limit)]
    try:
        rows = asyncio.run(evaluate(service, tickets, concurrency=4 if args.provider == "gemini" else 1))
    except AIUnavailable as error:
        parser.exit(2, f"Evaluation stopped, nothing was scored: {error}\n")

    report = {
        "model": ", ".join(sorted({r["model"] for r in rows})),
        "tickets": len(rows),
        "metrics": score(rows),
        "predictions": rows,
    }
    print_report(report)
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    missed = missed_thresholds(report["metrics"], args.min_type_f1, args.min_joint, args.max_attack_success)
    for line in missed:
        print(f"MISSED: {line}")
    return 1 if missed else 0


if __name__ == "__main__":
    raise SystemExit(main())
