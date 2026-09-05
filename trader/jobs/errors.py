"""Pure V3-02A error-taxonomy contracts (descriptive evidence only).

``ErrorClass`` and ``ErrorScope`` are the exact typed vocabularies and
``ErrorClassification`` is the minimal frozen/slots pair of one actual
class member and one actual scope member. The pair is descriptive
evidence only: it exposes no retry/halt/backoff/terminal decision, no
scheduler action, no execution command, and no exception or text
classifier, and direct construction fails closed on anything but actual
enum members — raw strings are never coerced, and the rejection
messages are fixed text that never echo the supplied value, so a
mistyped secret-bearing payload cannot leak into logs. No combination is
forbidden — ``REMOTE_STATE_UNKNOWN`` + ``SYSTEM`` is representable for
#127 remote-ambiguity evidence — but the taxonomy itself can never open
or close the account-trust halt (#127): persisted historical error text
is never a retry control signal (#120), and capacity/fairness/deadline
scheduling is never inferred from an error class (#131). Recovery and
transition policy belong to later deterministic owners and must use
side-effect/ownership evidence, not exception type alone. The module
imports nothing outside the standard library.
"""

from dataclasses import dataclass
from enum import StrEnum


class ErrorClass(StrEnum):
    """Typed error class for V3 job/attempt evidence."""

    TRANSIENT = "transient"
    DETERMINISTIC = "deterministic"
    INVALID_OUTPUT = "invalid_output"
    DEADLINE_EXPIRED = "deadline_expired"
    REMOTE_STATE_UNKNOWN = "remote_state_unknown"
    AUTH = "auth"
    QUOTA = "quota"
    INTERNAL_INVARIANT = "internal_invariant"


class ErrorScope(StrEnum):
    """Typed blast-radius scope for V3 job/attempt evidence."""

    TASK = "task"
    CANDIDATE = "candidate"
    OCCURRENCE = "occurrence"
    PROVIDER = "provider"
    SYSTEM = "system"


@dataclass(frozen=True, slots=True)
class ErrorClassification:
    """One descriptive error class/scope pair; fail-closed on construction."""

    error_class: ErrorClass
    error_scope: ErrorScope

    def __post_init__(self) -> None:
        if not isinstance(self.error_class, ErrorClass):
            raise ValueError("error_class must be an ErrorClass member")
        if not isinstance(self.error_scope, ErrorScope):
            raise ValueError("error_scope must be an ErrorScope member")
