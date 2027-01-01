import json
import re
from collections import Counter, defaultdict
from functools import lru_cache
from math import exp, log, sqrt
from pathlib import Path

from pydantic import BaseModel, field_validator

from app.models.ticket import TicketPriority, TicketType

MODEL_NAME = "local-nb-v1"
TRAINING_FILE = Path(__file__).parent.parent / "data" / "triage_train.jsonl"
SMOOTHING = 0.2
# Chosen by 5x10-fold cross-validation on the training file: lowest Brier score of the confidence.
TEMPERATURE = 0.8

# The skill names are the ones in the training file. A pattern matches from the start of a word.
SKILL_PATTERNS = {
    skill: re.compile(rf"\b(?:{words})", re.IGNORECASE)
    for skill, words in {
        "account": r"account|admin|invit|member|profile|unsubscrib|deactivat|sign in|log ?in|password|email address",
        "api": r"api\b|endpoint|webhook|token|sdk|graphql|rate limit|pagination",
        "billing": r"bill|invoice|payment|pay\b|paid|charge|refund|renewal|tax\b|vat\b|credit card|subscription",
        "c++": r"c\+\+|dll\b|msvc|linker|native",
        "data-export": r"export|csv\b|xlsx?\b|excel|pdf\b|xml\b",
        "database": r"database|postgres|mysql|sql\b|replica|backup|restore|deadlock|records\b|index\b",
        "devops": r"self-hosted|docker|container|kubernetes|helm|deploy|node\b|server\b|migration|cluster",
        "integrations": r"integrat|connector|webhook|calendar|sync|zapier|slack",
        "javascript": r"javascript|typescript|npm\b|uncaught|widget",
        "mobile": r"android|iphone|ipad|ios\b|tablet|phone app|mobile|push notif",
        "networking": r"dns\b|proxy|firewall|vpn|ssl|tls|certificate|ip\b|domain|websocket|nginx",
        "performance": r"slow|timeout|timed? out|latency|memory|loading",
        "python": r"python|pip\b|traceback",
        "react": r"react\b|jsx\b",
        "security": r"security|encrypt|vulnerab|breach|hacked|leak|password|two-factor|2fa|phishing|permission|role\b",
        "sso": r"sso\b|saml|scim|oidc|oauth|ldap|identity provider|single sign",
        "ui": r"button|icon|sidebar|layout|font|dark mode|screen|click|display|colou?r|comments?\b|dropdown|scroll",
    }.items()
}


# Comment, not docstring: the class is Gemini's response schema, and a docstring would be sent with it.
class Suggestion(BaseModel):
    priority: TicketPriority
    ticket_type: TicketType
    required_skills: list[str]
    notes: str
    confidence: float

    @field_validator("required_skills")
    @classmethod
    def clean_skills(cls, skills: list[str]) -> list[str]:
        return list(dict.fromkeys(s.strip().lower() for s in skills if s.strip()))[:8]

    @field_validator("confidence")
    @classmethod
    def distrust_invalid_confidence(cls, value: float) -> float:
        # A model that answers 95 or NaN misread the scale. Zero sends the ticket to a person.
        return value if 0 <= value <= 1 else 0.0


class NaiveBayes:
    """Multinomial naive Bayes with additive smoothing."""

    def __init__(self, samples: list[tuple[list[str], str]]):
        self.labels = Counter(label for _, label in samples)
        self.counts = defaultdict(Counter)
        for features, label in samples:
            self.counts[label].update(features)
        self.vocabulary = set().union(*self.counts.values())
        self.totals = {
            label: counts.total() + SMOOTHING * len(self.vocabulary) for label, counts in self.counts.items()
        }

    def _weight(self, label: str, feature: str) -> float:
        return log((self.counts[label][feature] + SMOOTHING) / self.totals[label])

    def predict(self, features: list[str]) -> tuple[str, float]:
        known = [f for f in features if f in self.vocabulary]
        scores = {
            label: log(n / self.labels.total()) + sum(self._weight(label, f) for f in known)
            for label, n in self.labels.items()
        }
        best = max(scores, key=scores.get)
        # Each word counts as independent proof, which pushes raw posteriors to 1, and more so in long tickets.
        temperature = TEMPERATURE * sqrt(len(features) or 1)
        return best, 1 / sum(exp((score - scores[best]) / temperature) for score in scores.values())

    def strongest_words(self, features: list[str], label: str) -> list[str]:
        """Up to three words that favour this label most over its closest rival."""
        margins = {
            f: self._weight(label, f) - max(self._weight(other, f) for other in self.labels if other != label)
            for f in features
            if f in self.vocabulary and f.isalpha()
        }
        return [f for f in sorted(margins, key=margins.get, reverse=True) if margins[f] > 0][:3]


def _features(title: str, description: str) -> list[str]:
    words = re.findall(r"\w+(?:'\w+)?|\?", f"{title} {description}".lower())
    return words + [f"{a} {b}" for a, b in zip(words, words[1:], strict=False)]


def train(rows: list[dict]) -> tuple[NaiveBayes, NaiveBayes]:
    """One classifier for the ticket type, one for the priority."""
    features = [_features(row["title"], row["description"]) for row in rows]
    return tuple(
        NaiveBayes([(f, row[field]) for f, row in zip(features, rows, strict=True)])
        for field in ("ticket_type", "priority")
    )


@lru_cache
def _trained() -> tuple[NaiveBayes, NaiveBayes]:
    with TRAINING_FILE.open(encoding="utf-8") as lines:
        return train([json.loads(line) for line in lines])


def predict(title: str, description: str) -> Suggestion:
    types, priorities = _trained()
    features = _features(title, description)
    ticket_type, type_probability = types.predict(features)
    priority, priority_probability = priorities.predict(features)
    type_words = ", ".join(types.strongest_words(features, ticket_type)) or "none"
    priority_words = ", ".join(priorities.strongest_words(features, priority)) or "none"
    return Suggestion(
        priority=priority,
        ticket_type=ticket_type,
        required_skills=[s for s, pattern in SKILL_PATTERNS.items() if pattern.search(f"{title}\n{description}")],
        notes=f"Built-in word model. Words behind {ticket_type}: {type_words}; behind {priority}: {priority_words}.",
        confidence=type_probability * priority_probability,
    )
