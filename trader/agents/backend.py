"""V3-03A agent backend Protocol — the replaceable cognitive boundary.

``AgentBackend`` is the one-method structural interface a later
gateway/adapter phase implements against: ``run(self, task) -> result``.
This module deliberately provides no concrete backend and no default
execution, and no submit/poll/cancel/retry method exists on the
Protocol — the later kernel owns submission semantics, deadlines, and
validation. A backend fulfills exactly one immutable
:class:`~trader.agents.contracts.AgentTask` with exactly one immutable
:class:`~trader.agents.contracts.AgentResult`; it cannot write
authoritative artifacts, mutate domain state, schedule work, or decide
retry or terminality.

The Protocol is a typing boundary, not a sandbox: any object with a
``run`` method satisfies it structurally (``runtime_checkable`` only
checks method presence), and an untrusted backend's returned result
still requires later owner validation against the submitted task —
including its provenance echo, effective model, and declared
validation state — before anything may consume it. The module imports
only the standard library and its own package's contracts.
"""

from typing import Protocol, runtime_checkable

from trader.agents.contracts import AgentResult, AgentTask

__all__ = ["AgentBackend"]


@runtime_checkable
class AgentBackend(Protocol):
    """Fulfill one immutable agent task with one immutable result."""

    def run(self, task: AgentTask) -> AgentResult:
        """Execute ``task`` and return one structurally valid result.

        The returned result must satisfy the ``AgentResult``
        invariants against the exact submitted task; a backend that
        cannot complete must return a non-completed status result
        rather than an invalid envelope.
        """

        ...
