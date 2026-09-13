"""Durable Agent acceptance repository over the isolated V3 store.

V3-03C2a owns exactly one authority boundary here: an accepted result
produced by the trusted V3-03B ``AgentGateway`` may be committed once
as a versioned, canonical, durable acceptance receipt in the isolated
V3 store. The receipt is pre-cutover evidence only. It cannot publish
a filesystem artifact, advance a Candidate or DomainJob, grant
research or trade eligibility, schedule or retry work, or execute
capital; there is no filesystem operation anywhere in this module and
no receipt is ever treated as a released research output. The future
publication protocol (V3-03C2b) consumes a receipt only by re-binding
the exact immutable bytes and hashes under its separately reviewed
contract.

``AgentAcceptanceRepository.accept(idempotency_key, outcome)`` is the
only public insertion route and requires all of:

1. the exact ``GatewayOutcome`` class;
2. ``reason == accepted`` with an exact ``ValidatedBundle`` and the
   gateway's module-private acceptance capability — structural
   validity of a bundle is not proof the trusted gateway ran, so a
   bare bundle, a backend self-report, a rejected outcome, a forged
   outcome, or a capability replayed against a different bundle is a
   typed rejection raised before any database write;
3. the bundle's existing invariants, revalidated at call time;
4. a bounded canonical nonblank idempotency key.

Acceptance then executes on the store's existing validated connection
under one ``BEGIN IMMEDIATE`` transaction: the capability is proven
and the exact canonical payload, semantic fingerprint, and derived
receipt id are built before the transaction; the write lock is
acquired; the unique idempotency-key row is read; an absent key
inserts exactly one receipt and commits; a present key whose fully
revalidated stored semantics equal the incoming semantics commits the
empty transaction and returns the originally stored receipt with its
original ``recorded_at``; a present key with different semantics rolls
back and raises the typed ``AgentAcceptanceConflict`` whose fixed text
echoes no key, ref, hash, or value. Any lock, SQLite write, commit,
decode, or unexpected repository failure returns no receipt — the
acceptance outcome is unknown, never reported as unrecorded, because
the failure may sit exactly at the commit boundary — rolls back
best-effort when the connection owns a live transaction without ever
replacing the primary failure or leaking rollback text, and raises a
typed secret-safe persistence failure or corruption. There is no
update/delete/upsert/replace API and no success status separate from
the committed row, so a failed call cannot leave a false success
receipt; durable truth after any failure is discovered only by exact
replay or read, which return the originally committed receipt without
duplication.

The unique idempotency key plus ``BEGIN IMMEDIATE`` gives concurrent
calls at most one inserted winner; a loser observes and returns that
exact row only for identical semantics. Construction remains guarded
by the validated-store capability exactly like the sibling
repositories: an arbitrary SQLite connection can never become a
second writer.

The repository also exposes exactly two non-mutating lookups —
``get(receipt_id)`` and ``get_by_idempotency_key(idempotency_key)``,
the public read handoff for restart, audit, and the future C2b
publication protocol. Each returns the fully decoded and revalidated
receipt, or ``None`` when no committed row carries the identifier;
neither ever accepts a bundle or creates, updates, replaces, or
deletes a row, so a consumer can rediscover durable acceptance
without resubmitting anything to the gateway. A malformed identifier
is refused with a typed fixed-text rejection before any SQL runs,
and a stored row that does not fully reconstruct raises the typed
secret-safe corruption exactly like the replay path.
"""

from __future__ import annotations

import sqlite3
from datetime import UTC, datetime

from trader.agents.gateway import (
    GatewayOutcome,
    GatewayReason,
    ValidatedBundle,
    _carries_gateway_acceptance,
)
from trader.persistence.agent_receipt import (
    AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
    AgentAcceptanceReceipt,
    agent_acceptance_semantic_fingerprint,
    decode_agent_acceptance_receipt,
    derive_agent_acceptance_receipt_id,
    encode_agent_acceptance_payload,
    require_agent_acceptance_receipt_id,
    require_receipt_idempotency_key,
)
from trader.persistence.errors import (
    AgentAcceptanceConflict,
    AgentAcceptanceCorruption,
    AgentAcceptanceRejection,
    AgentAcceptanceStoreError,
    V3StoreIdentityError,
)
from trader.persistence.schema import validate_existing_store
from trader.persistence.serialization import format_utc


class _AcceptanceRepositoryCapability:
    """Private construction token held only by :meth:`CandidateStore.open`."""

    __slots__ = ()


_ACCEPTANCE_REPOSITORY_CAPABILITY = _AcceptanceRepositoryCapability()


class AgentAcceptanceRepository:
    """Append-only acceptance persistence for V3-03C2a.

    Constructed only by :meth:`CandidateStore.open`, which first
    validates store identity, applies any registered migration, and
    enables foreign-key enforcement. The private capability token is a
    naming convention that can be imported, so construction itself
    fails closed as well: the connection is revalidated as a supported
    current-version V3 store. A V2, foreign, mixed, malformed,
    unmigrated, or foreign-key-disabled ``sqlite3.Connection`` can
    never be stored or mutated through this class, and the repository
    is not exported from the package public API.

    The public surface is exactly ``accept`` plus the two read-only
    lookups ``get`` and ``get_by_idempotency_key``; no method updates,
    replaces, or deletes a committed receipt.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        capability: _AcceptanceRepositoryCapability | None = None,
    ) -> None:
        if capability is not _ACCEPTANCE_REPOSITORY_CAPABILITY:
            raise TypeError(
                "AgentAcceptanceRepository is constructed only through "
                "CandidateStore.open, which validates store identity and "
                "schema before any repository use"
            )
        validate_existing_store(conn)
        row = conn.execute("PRAGMA foreign_keys").fetchone()
        if row is None or int(row[0]) != 1:
            raise V3StoreIdentityError(
                "AgentAcceptanceRepository requires PRAGMA foreign_keys to "
                "already be enabled on the connection; construct it "
                "through CandidateStore.open, which enables it",
                reason="foreign_keys_disabled",
            )
        self._conn = conn

    def accept(
        self, idempotency_key: str, outcome: GatewayOutcome
    ) -> AgentAcceptanceReceipt:
        """Commit one gateway acceptance as a canonical durable receipt.

        Every gateway-source and bundle check runs before the
        transaction, so a rejected call never opens one. The unique
        idempotency key decides replay: identical semantics return the
        originally stored receipt — its original ``recorded_at``
        included — without a second row; different semantics under the
        same key raise the typed fixed secret-safe conflict. A failed
        call never returns a receipt; only a committed row does.
        """
        if type(outcome) is not GatewayOutcome:
            raise TypeError("accept requires a GatewayOutcome")
        try:
            require_receipt_idempotency_key("idempotency_key", idempotency_key)
        except ValueError:
            raise AgentAcceptanceRejection(
                "accept requires a bounded canonical nonblank idempotency_key"
            ) from None
        if outcome.reason is not GatewayReason.ACCEPTED:
            raise AgentAcceptanceRejection(
                "accept records only an accepted gateway outcome; a "
                "rejected outcome carries no acceptance evidence"
            )
        bundle = outcome.bundle
        if type(bundle) is not ValidatedBundle:
            raise AgentAcceptanceRejection(
                "accept requires the accepted outcome's exact ValidatedBundle"
            )
        if not _carries_gateway_acceptance(outcome):
            raise AgentAcceptanceRejection(
                "accept requires the gateway's private acceptance proof; "
                "a constructed or forged outcome is not gateway evidence"
            )
        self._revalidate_bundle(bundle)

        task = bundle.result.task
        result = bundle.result
        checked_at = bundle.checked_at
        payload_text = encode_agent_acceptance_payload(task, result, checked_at)
        fingerprint = agent_acceptance_semantic_fingerprint(task, result, checked_at)
        receipt_id = derive_agent_acceptance_receipt_id(idempotency_key, fingerprint)

        conn = self._conn
        try:
            conn.execute("BEGIN IMMEDIATE")
            stored_row = conn.execute(
                "SELECT * FROM agent_acceptance_receipts WHERE idempotency_key = ?",
                (idempotency_key,),
            ).fetchone()
            if stored_row is None:
                receipt = AgentAcceptanceReceipt(
                    receipt_schema_version=AGENT_ACCEPTANCE_RECEIPT_SCHEMA_VERSION,
                    receipt_id=receipt_id,
                    idempotency_key=idempotency_key,
                    semantic_fingerprint=fingerprint,
                    task=task,
                    result=result,
                    output_schema=task.output_schema,
                    outputs=tuple(output.artifact for output in result.outputs),
                    checked_at=checked_at,
                    recorded_at=datetime.now(UTC),
                )
                self._insert_receipt(receipt, payload_text)
                conn.execute("COMMIT")
                return receipt
            stored = decode_agent_acceptance_receipt(stored_row)
            # The fully revalidated stored semantics — the exact canonical
            # payload text the decode just re-derived, not only its digest
            # — must equal the incoming semantics.
            if (
                stored.semantic_fingerprint != fingerprint
                or encode_agent_acceptance_payload(
                    stored.task, stored.result, stored.checked_at
                )
                != payload_text
            ):
                raise AgentAcceptanceConflict(
                    "the acceptance idempotency key is already recorded "
                    "with different semantic content"
                )
            conn.execute("COMMIT")
            return stored
        except (AgentAcceptanceConflict, AgentAcceptanceCorruption):
            self._rollback()
            raise
        except Exception:
            self._rollback()
            raise AgentAcceptanceStoreError(
                "the agent acceptance commit outcome is unknown; no receipt "
                "is returned; durable state must be resolved by replay or read"
            ) from None
        except BaseException:
            self._rollback()
            raise

    def get(self, receipt_id: str) -> AgentAcceptanceReceipt | None:
        """Return the committed receipt with this exact receipt id.

        The public read handoff for restart, audit, and C2b: a caller
        holding only the durable receipt id — no gateway, no bundle,
        no resubmission — gets the fully decoded and revalidated
        receipt, or ``None`` when no committed row carries it. A
        malformed identifier is refused with a typed fixed-text
        rejection before any SQL runs; a row that does not fully
        reconstruct raises the typed secret-safe corruption. The
        lookup never writes.
        """
        try:
            require_agent_acceptance_receipt_id("receipt_id", receipt_id)
        except ValueError:
            raise AgentAcceptanceRejection(
                "get requires an exact derived agent acceptance receipt id"
            ) from None
        return self._select_receipt("receipt_id", receipt_id)

    def get_by_idempotency_key(
        self, idempotency_key: str
    ) -> AgentAcceptanceReceipt | None:
        """Return the committed receipt recorded under this exact key.

        The replay edge as a pure read: the fully decoded and
        revalidated receipt, or ``None`` when no committed row carries
        the key. A malformed key is refused with a typed fixed-text
        rejection before any SQL runs; a corrupt row raises the typed
        secret-safe corruption. The lookup never writes.
        """
        try:
            require_receipt_idempotency_key("idempotency_key", idempotency_key)
        except ValueError:
            raise AgentAcceptanceRejection(
                "get_by_idempotency_key requires a bounded canonical "
                "nonblank idempotency_key"
            ) from None
        return self._select_receipt("idempotency_key", idempotency_key)

    # -- internals ----------------------------------------------------------

    def _select_receipt(
        self, column: str, value: str
    ) -> AgentAcceptanceReceipt | None:
        """One exact non-mutating row lookup; decode or ``None`` only.

        The column is a fixed literal from the two public lookups, and
        the row is never created, updated, or replaced here: a hit is
        fully redecoded through the one strict codec — raising the
        typed corruption for any stored shape the encoder would not
        have produced — and a miss is exactly ``None``.
        """
        try:
            row = self._conn.execute(
                f"SELECT * FROM agent_acceptance_receipts "
                f"WHERE {column} = ?",
                (value,),
            ).fetchone()
        except Exception:
            raise AgentAcceptanceStoreError(
                "the agent acceptance receipt could not be read; no row "
                "was created or changed"
            ) from None
        if row is None:
            return None
        return decode_agent_acceptance_receipt(row)

    def _revalidate_bundle(self, bundle: ValidatedBundle) -> None:
        """Re-run the bundle's own invariants at call time, fail closed."""
        try:
            rebuilt = ValidatedBundle(
                result=bundle.result,
                schema=bundle.schema,
                outputs=bundle.outputs,
                checked_at=bundle.checked_at,
            )
        except ValueError:
            raise AgentAcceptanceRejection(
                "the accepted outcome's bundle no longer satisfies the "
                "validated-bundle invariants"
            ) from None
        if rebuilt != bundle:
            raise AgentAcceptanceRejection(
                "the accepted outcome's bundle no longer satisfies the "
                "validated-bundle invariants"
            )

    def _insert_receipt(
        self, receipt: AgentAcceptanceReceipt, payload_text: str
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO agent_acceptance_receipts (
              receipt_id, idempotency_key, semantic_fingerprint, task_id,
              invocation_id, schema_name, schema_version, schema_sha256,
              checked_at, recorded_at, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                receipt.receipt_id,
                receipt.idempotency_key,
                receipt.semantic_fingerprint,
                receipt.task.identity.task_id,
                receipt.task.expected_provenance.invocation_id,
                receipt.task.output_schema.name,
                receipt.task.output_schema.version,
                receipt.task.output_schema.sha256,
                format_utc(receipt.checked_at),
                format_utc(receipt.recorded_at),
                payload_text,
            ),
        )

    def _rollback(self) -> None:
        """Best-effort rollback of the open transaction; never primary.

        A rollback that itself fails — a locked or broken connection,
        or any injected fault — is fully handled here: it can neither
        replace the primary failure (the typed
        :class:`AgentAcceptanceStoreError` for an ordinary failure, or
        the propagated ``BaseException`` itself) nor chain its own text
        into any caller-visible rendering. An abandoned open
        transaction is the accepted cost; the commit-uncertainty
        failure the caller receives already says to resolve durable
        state by replay or read.
        """
        try:
            if self._conn.in_transaction:
                self._conn.execute("ROLLBACK")
        except Exception:
            # Rollback is best-effort by contract: its own failure
            # never escapes untyped, never replaces the primary
            # failure, and never leaks its text.
            pass
