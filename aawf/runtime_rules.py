"""Common validation and terminal states used by host-controlled actions."""
from .models import positive
from .tools import PolicyDenied

TERMINAL = {"completed", "blocked", "failed", "cancelled", "budget_exhausted", "paused"}
VERIFICATION_TYPES = {"independent_review", "reproduction", "source_check", "test_execution", "counterexample_search"}


class VerificationRequired(PolicyDenied):
    """Completion remains denied; structured feedback identifies the exact targets."""
    def __init__(self, targets):
        super().__init__("Every final artifact needs a passing independent verification with no failed/unresolved reports. "
                         "Follow verification_required for the exact artifact IDs; old reviews do not cover new revisions. "
                         "Verifier-authored evidence usually supports a reviewed deliverable; select that deliverable rather than requesting review of its review notes unless those notes are intentionally your final output.")
        self.targets = targets


def text(value, name, limit=50_000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} must be nonempty text, at most {limit} characters")
    return value


def strings(value, name):
    if not isinstance(value, list) or len(value) > 100 or any(not isinstance(x, str) or len(x) > 50_000 for x in value):
        raise ValueError(f"{name} must be a list of at most 100 strings")
    return value


def validate_confidence(value):
    if value is None:
        return None
    positive(value, "confidence", zero=True)
    if value > 1:
        raise ValueError("Confidence must be between 0 and 1")
    return value


def normalized(value):
    return " ".join(value.casefold().split()).rstrip(".!?")
