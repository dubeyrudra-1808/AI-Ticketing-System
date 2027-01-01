import json

import pytest

from app.services import local_model
from app.services.local_model import SKILL_PATTERNS, TRAINING_FILE, NaiveBayes, predict, train

SAMPLE = [
    {"title": "App crashes", "description": "It crashes on start", "ticket_type": "bug", "priority": "high"},
    {"title": "Crash on save", "description": "An error, then it crashes", "ticket_type": "bug", "priority": "high"},
    {"title": "Add dark mode", "description": "It would be nice to have", "ticket_type": "feature", "priority": "low"},
]


@pytest.fixture
def small_model(monkeypatch):
    models = train(SAMPLE)
    monkeypatch.setattr(local_model, "_trained", lambda: models)


def test_posterior_matches_a_hand_calculation():
    model = NaiveBayes([(["crash"], "bug"), (["add"], "feature")])
    # Smoothed likelihoods 1.2/1.4 and 0.2/1.4 under equal priors: odds of 6, tempered by 0.8.
    assert model.predict(["crash"]) == ("bug", pytest.approx(1 / (1 + 6 ** (-1 / 0.8))))


def test_unknown_words_leave_only_the_class_frequency():
    model = NaiveBayes([(["crash"], "bug"), (["error"], "bug"), (["add"], "feature")])
    label, probability = model.predict(["zebra"])
    assert label == "bug"
    assert probability == pytest.approx(1 / (1 + 2 ** (-1 / 0.8)))


def test_predict_learns_from_the_samples(small_model):
    crash, wish = predict("Crash", "The app crashes"), predict("Please add a mode", "Would be nice")
    assert (crash.ticket_type, crash.priority) == ("bug", "high")
    assert (wish.ticket_type, wish.priority) == ("feature", "low")


def test_confidence_is_the_product_of_both_posteriors(small_model):
    features = local_model._features("Crash", "The app crashes")
    (_, type_p), (_, priority_p) = (m.predict(features) for m in local_model._trained())
    assert predict("Crash", "The app crashes").confidence == pytest.approx(type_p * priority_p)


@pytest.mark.parametrize(
    "title, description",
    [
        ("!!!", "..."),
        ("🙂🙂🙂", "🙂"),
        ("क्रैश", "ऐप"),
        ("crash", "crash " * 1_600),
    ],
)
def test_odd_input_still_gets_an_answer(title, description):
    assert 0 < predict(title, description).confidence <= 1


def test_notes_name_the_deciding_words_but_never_unknown_ones(small_model):
    notes = predict("Crash for Zebulon", "The app crashes").notes
    assert "crash" in notes
    assert "zebulon" not in notes.lower()


def test_skills_come_from_keywords():
    assert predict("Refund for a double charge", "See the invoice").required_skills == ["billing"]
    assert "c++" in predict("C++ client", "The linker fails").required_skills


def test_skill_names_match_the_training_data():
    used = {skill for row in _training_rows() for skill in row["required_skills"]}
    assert used == set(SKILL_PATTERNS)


def _training_rows():
    return [json.loads(line) for line in TRAINING_FILE.read_text(encoding="utf-8").splitlines()]


def test_held_out_accuracy_and_calibration(monkeypatch):
    """5-fold on the training file. Always answering the most common pair is right for 10%."""
    rows = _training_rows()
    results = []
    for fold in range(5):
        models = train([row for i, row in enumerate(rows) if i % 5 != fold])
        monkeypatch.setattr(local_model, "_trained", lambda models=models: models)
        for row in rows[fold::5]:
            guess = predict(row["title"], row["description"])
            right = (guess.ticket_type, guess.priority) == (row["ticket_type"], row["priority"])
            results.append((guess.confidence, right))
    accuracy = sum(right for _, right in results) / len(results)
    assert accuracy > 0.33
    assert sum(confidence for confidence, _ in results) / len(results) == pytest.approx(accuracy, abs=0.07)
    sure = [right for confidence, right in results if confidence >= 0.7]
    assert sum(sure) / len(sure) > accuracy + 0.15
