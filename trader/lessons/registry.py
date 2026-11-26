"""Lesson registry: append-only event log SSOT + projection (#215 §7).

Layout under the registry root (default ``data/lesson-registry``)::

    lesson-events.jsonl      # SSOT, strictly append-only, hash-chained
    lessons.json             # current projection (rebuildable)
    validations/L001/V001.json   # immutable validation artifacts
    lessons-view.md          # auto-rendered human view (#215 §7:
                             # lessons-learned.md 降级为渲染视图)

State model (#215 §6): ``support_status`` (raw|supported|refuted|
inconclusive) and ``freshness_status`` (fresh|stale) are ORTHOGONAL
projections over events. ``revalidated`` is an event, never a status.

``usable_as_evolution_evidence`` requires::

    support_status == supported
    AND freshness_status == fresh
    AND now < valid_until
    AND validation_ref/hash exact-match (checked at dereference time)
"""
from __future__ import annotations

import fcntl
import hashlib
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from trader.lessons.spec import (
    DomainInsightLesson,
    FreshnessStatus,
    Lesson,
    SupportStatus,
    hypothesis_fingerprint,
)

DEFAULT_REGISTRY_ROOT = Path("data/lesson-registry")

EVENT_TYPES = frozenset(
    {
        "lesson_created",
        "validation_completed",
        "lesson_supported",
        "lesson_refuted",
        "lesson_inconclusive",
        "lesson_marked_stale",
        "lesson_revalidated",
        "lesson_superseded",
    }
)

EVENTS_FILE = "lesson-events.jsonl"
PROJECTION_FILE = "lessons.json"
VALIDATIONS_DIRNAME = "validations"
VIEW_FILE = "lessons-view.md"
#: P2-3 (PR-D2 review): cross-process exclusive writer lock file
#: (``fcntl.flock`` — same pattern as ``trader/lifecycle_lock.py``
#: and the #119 trader.db reservation locks). Never part of the
#: event log; safe to delete when the registry is at rest.
REGISTRY_LOCK_FILE = ".registry.lock"

#: P1-A.4 (convergence review): exponential retry backoff for
#: INCONCLUSIVE validation attempts (source_not_available, …) —
#: 7d, 14d, 28d, … capped at 60d — so daily automated lifecycle
#: runs do not spam attempt events.
RETRY_BACKOFF_BASE_DAYS = 7
RETRY_BACKOFF_MAX_DAYS = 60


class RegistryError(RuntimeError):
    """Raised on event-log contract violations (fail-closed)."""


class EventChainTamperedError(RegistryError):
    """Raised when the append-only hash chain does not verify."""


def _canonical(obj: Any) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _event_hash(event: dict[str, Any]) -> str:
    payload = {k: event[k] for k in sorted(event) if k != "event_hash"}
    return "sha256:" + hashlib.sha256(
        _canonical(payload).encode("utf-8")
    ).hexdigest()


def _parse_ts(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def validation_artifact_hash(artifact: dict[str, Any]) -> str:
    payload = {k: v for k, v in artifact.items() if k != "validation_hash"}
    return "sha256:" + hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()


class LessonRegistry:
    """Append-only event log + derived projection for lessons."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.events_path = self.root / EVENTS_FILE
        self.projection_path = self.root / PROJECTION_FILE
        self.validations_dir = self.root / VALIDATIONS_DIRNAME
        # N-4 (review round 2): per-instance event cache, keyed on the
        # events.jsonl mtime_ns + size. The log is strictly append-only
        # and every append updates mtime/size, so a stat check is a safe
        # invalidation signal; a tampered log (same size, edited bytes)
        # is only relevant across processes, where a fresh instance
        # re-reads anyway. This avoids re-hashing the full chain on every
        # dereference_lesson_ref / projection call.
        self._events_cache: list[dict[str, Any]] | None = None
        self._events_cache_key: tuple[int, int] | None = None
        # P2-3 (PR-D2 review): per-instance writer-lock reentrancy
        # depth (mutators nest: create → append_event → …; the
        # distiller holds one lock across its read-tail → create →
        # supersede sequence). Cross-process exclusion is the flock.
        self._writer_lock_depth: int = 0

    # -- write serialization (P2-3, PR-D2 review) -------------------------

    @contextmanager
    def writer_lock(self) -> Iterator[None]:
        """Exclusive cross-process writer lock (``flock``).

        Without it, two overlapping runs (21:40 cron vs manual CLI)
        could both read the same chain tail and race their
        create/supersede appends — leaving an un-superseded duplicate
        holder or a broken sequence. Reentrant within one instance
        (depth counter) so public mutators can each take the lock
        while callers already hold it; the flock serializes
        processes. Readers do NOT take the lock (append-only log +
        hash chain makes torn tail reads detectable, and the mtime
        cache re-reads on any append).
        """
        if self._writer_lock_depth:
            self._writer_lock_depth += 1
            try:
                yield
            finally:
                self._writer_lock_depth -= 1
            return
        self.root.mkdir(parents=True, exist_ok=True)
        lock_fh = (self.root / REGISTRY_LOCK_FILE).open("a+")
        try:
            fcntl.flock(lock_fh, fcntl.LOCK_EX)
            self._writer_lock_depth = 1
            try:
                yield
            finally:
                self._writer_lock_depth = 0
                fcntl.flock(lock_fh, fcntl.LOCK_UN)
        finally:
            lock_fh.close()

    # -- events ------------------------------------------------------------

    def _load_events(self) -> list[dict[str, Any]]:
        if not self.events_path.exists():
            return []
        st = self.events_path.stat()
        cache_key = (st.st_mtime_ns, st.st_size)
        if self._events_cache is not None and self._events_cache_key == cache_key:
            return list(self._events_cache)
        events: list[dict[str, Any]] = []
        prev_hash = None
        for lineno, line in enumerate(
            self.events_path.read_text(encoding="utf-8").splitlines(), start=1
        ):
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except json.JSONDecodeError as exc:
                raise EventChainTamperedError(
                    f"line {lineno}: unparseable event"
                ) from exc
            if event.get("event_hash") != _event_hash(event):
                raise EventChainTamperedError(
                    f"line {lineno}: event hash mismatch (tampered?)"
                )
            if prev_hash is not None and event.get("prev_event_hash") != prev_hash:
                raise EventChainTamperedError(
                    f"line {lineno}: hash chain broken"
                )
            prev_hash = event["event_hash"]
            events.append(event)
        self._events_cache = events
        self._events_cache_key = cache_key
        return events

    def append_event(
        self, event_type: str, *, lesson_id: str, payload: dict[str, Any],
        at: str,
    ) -> dict[str, Any]:
        """Append one event; the log is only ever appended to.

        P2-3 (PR-D2 review): callers must hold :meth:`writer_lock`
        (every public mutator below acquires it; internal reentrant
        calls are depth-counted) so check-then-append sequences stay
        atomic across processes.
        """
        if event_type not in EVENT_TYPES:
            raise RegistryError(f"unknown event type {event_type!r}")
        events = self._load_events()
        prev_hash = events[-1]["event_hash"] if events else None
        event = {
            "event_id": len(events) + 1,
            "event_type": event_type,
            "lesson_id": lesson_id,
            "at": at,
            "payload": payload,
            "prev_event_hash": prev_hash,
        }
        event["event_hash"] = _event_hash(event)
        self.root.mkdir(parents=True, exist_ok=True)
        with self.events_path.open("a", encoding="utf-8") as fh:
            fh.write(_canonical(event) + "\n")
        return event

    # -- lessons -----------------------------------------------------------

    def create_lesson(self, lesson: Lesson) -> dict[str, Any]:
        with self.writer_lock():
            events = self._load_events()
            fingerprint = hypothesis_fingerprint(lesson)
            for event in events:
                if (
                    event["event_type"] == "lesson_created"
                    and event["payload"]["lesson"]["lesson_id"] == lesson.lesson_id
                ):
                    raise RegistryError(
                        f"lesson {lesson.lesson_id!r} already exists "
                        "(append-only: never re-create; supersede instead)"
                    )
                if (
                    event["event_type"] == "lesson_created"
                    and event["payload"].get("hypothesis_fingerprint") == fingerprint
                ):
                    # P2-5 (review): structural dedup — the same frozen
                    # hypothesis cannot re-enter under a fresh lesson_id
                    # (that would silently dilute the BH-FDR batch).
                    # Supersede explicitly instead.
                    raise RegistryError(
                        f"lesson {lesson.lesson_id!r} duplicates the frozen "
                        f"hypothesis of existing lesson "
                        f"{event['payload']['lesson']['lesson_id']!r} "
                        "(same hypothesis_fingerprint; supersede explicitly "
                        "instead of re-registering)"
                    )
            payload = {
                "lesson": json.loads(lesson.model_dump_json()),
                "hypothesis_fingerprint": fingerprint,
            }
            return self.append_event(
                "lesson_created",
                lesson_id=lesson.lesson_id,
                payload=payload,
                at=lesson.created_at,
            )

    def create_domain_insight_lesson(
        self, lesson: DomainInsightLesson
    ) -> dict[str, Any]:
        """#302 PR-D2: the ONLY machine ingest for domain_insight
        lessons (mirror of :meth:`create_lesson`, same append-only /
        hash-chain / structural-dedup guarantees).

        Same-fingerprint dedup is relaxed in exactly ONE case: the
        candidate carries ``supersedes`` pointing at a chain holder
        of that fingerprint — the #269 growth-continuation contract
        (a new generation is a NEW lesson, never an in-place
        rewrite). The distiller only issues such candidates on real
        evidence growth; this method enforces the structural
        preconditions fail-closed — including (P3-3, PR-D2 review)
        that the ``supersedes`` target is the CURRENT chain tail,
        not an already-superseded historical holder.
        """
        from trader.lessons.spec import domain_insight_fingerprint

        # P3-A (R2 review 5770445455): inline wordlist contract
        # validation — the registry is the ONLY machine ingest, so
        # contract enforcement must live HERE, not only in the
        # distiller (future direct writers cannot bypass the
        # fail-closed wordlists / market-blind checks).
        from trader.lessons.validators import (
            domain_insight_contract_violation,
        )

        with self.writer_lock():
            violation = domain_insight_contract_violation(lesson)
            if violation is not None:
                raise RegistryError(
                    f"domain_insight contract violation: {violation}"
                )
            events = self._load_events()
            fingerprint = domain_insight_fingerprint(lesson)
            same_fingerprint_holders: set[str] = set()
            for event in events:
                if event["event_type"] != "lesson_created":
                    continue
                if (
                    event["payload"].get("hypothesis_fingerprint") == fingerprint
                ):
                    same_fingerprint_holders.add(
                        event["payload"]["lesson"]["lesson_id"]
                    )
            superseded_ids = {
                e["lesson_id"]
                for e in events
                if e["event_type"] == "lesson_superseded"
            }
            for event in events:
                if event["event_type"] != "lesson_created":
                    continue
                existing_id = event["payload"]["lesson"]["lesson_id"]
                if existing_id == lesson.lesson_id:
                    raise RegistryError(
                        f"lesson {lesson.lesson_id!r} already exists "
                        "(append-only: never re-create; supersede instead)"
                    )
                if existing_id not in same_fingerprint_holders:
                    continue
                # explicit #269 chain continuation: the candidate
                # supersedes a member of this fingerprint's chain —
                # and (P3-3) that member must STILL be the live tail,
                # never an already-superseded historical generation.
                if lesson.supersedes in same_fingerprint_holders:
                    if lesson.supersedes in superseded_ids:
                        raise RegistryError(
                            f"lesson {lesson.lesson_id!r} supersedes "
                            f"{lesson.supersedes!r}, which is already "
                            "superseded — continuation must target the "
                            "CURRENT chain tail"
                        )
                    continue
                raise RegistryError(
                    f"lesson {lesson.lesson_id!r} duplicates the frozen "
                    f"hypothesis of existing lesson {existing_id!r} "
                    "(same fingerprint; supersede explicitly instead of "
                    "re-registering)"
                )
            payload = {
                "lesson": json.loads(lesson.model_dump_json()),
                "hypothesis_fingerprint": fingerprint,
            }
            return self.append_event(
                "lesson_created",
                lesson_id=lesson.lesson_id,
                payload=payload,
                at=lesson.created_at,
            )

    def next_validation_id(self, lesson_id: str) -> str:
        n = len(
            [
                e
                for e in self._load_events()
                if e["event_type"] == "validation_completed"
                and e["lesson_id"] == lesson_id
            ]
        )
        return f"V{n + 1:03d}"

    def record_validation(self, artifact: dict[str, Any]) -> dict[str, Any]:
        """Persist the validation artifact + emit validation events.

        Emits ``validation_completed`` followed by the support-state
        event (``lesson_supported`` / ``lesson_refuted`` /
        ``lesson_inconclusive``, or ``lesson_revalidated`` when a
        previously-supported-then-stale lesson re-validates SUPPORTED
        — revalidation is an EVENT, not a status, #215 §6).
        """
        with self.writer_lock():
            artifact = dict(artifact)
            artifact["validation_hash"] = validation_artifact_hash(artifact)
            lesson_id = artifact["lesson_id"]
            vdir = self.validations_dir / lesson_id
            vdir.mkdir(parents=True, exist_ok=True)
            vpath = vdir / f"{artifact['validation_id']}.json"
            if vpath.exists():
                raise RegistryError(
                    f"validation artifact {vpath} already exists "
                    "(immutable evidence, fail-closed)"
                )
            vpath.write_text(
                _canonical(artifact) + "\n", encoding="utf-8"
            )
            events = self._load_events()
            prior_support = self._support_from_events(events, lesson_id)
            prior_freshness = self._freshness_from_events(events, lesson_id)
            at = artifact["computed_at"]
            self.append_event(
                "validation_completed",
                lesson_id=lesson_id,
                payload={
                    "validation_id": artifact["validation_id"],
                    "validation_hash": artifact["validation_hash"],
                    "gate": artifact["gate"],
                    "batch_id": artifact.get("batch_id"),
                    "q_value": artifact["stats"].get("q_value"),
                    # #551 PR-3 R1-P1: persist the validation
                    # stats (cohort evidence counts / drift refs …)
                    # so the injection-side confidence
                    # annotation reads REAL producer data instead
                    # of hand-written events. Additive: older
                    # events without ``stats`` keep the exact
                    # pre-PR-3 shape (``payload.get("stats")`` on
                    # the read side). #215 note: this changes the
                    # payload of NEWLY appended events only — the
                    # hash chain recomputes per event at append
                    # time, so existing history verifies unchanged.
                    "stats": artifact.get("stats"),
                    # P1-A.4 (convergence review): record the machine
                    # reason so the projection can schedule
                    # retry/backoff (next_retry_at) for inconclusive /
                    # source_not_available attempts.
                    "reason": (
                        artifact.get("stats", {}).get("reason")
                        or (artifact.get("gate_reasons") or [None])[0]
                    ),
                },
                at=at,
            )
            gate = artifact["gate"]
            if gate == "SUPPORTED":
                if prior_support == "supported" and prior_freshness == "stale":
                    self.append_event(
                        "lesson_revalidated", lesson_id=lesson_id, payload={}, at=at
                    )
                else:
                    self.append_event(
                        "lesson_supported",
                        lesson_id=lesson_id,
                        payload={"validation_id": artifact["validation_id"]},
                        at=at,
                    )
            elif gate == "REFUTED":
                self.append_event(
                    "lesson_refuted",
                    lesson_id=lesson_id,
                    payload={"validation_id": artifact["validation_id"]},
                    at=at,
                )
            elif artifact.get("stats", {}).get("reason") == "source_not_available":
                # P2-2 (review): a missing data source is NOT evidence
                # against the lesson. Revalidation that cannot even read
                # its data must leave the prior support state untouched
                # (only the validation_completed event above is recorded).
                pass
            else:
                self.append_event(
                    "lesson_inconclusive",
                    lesson_id=lesson_id,
                    payload={"validation_id": artifact["validation_id"]},
                    at=at,
                )
            self.rebuild_projection()
            return artifact

    def mark_stale(
        self, lesson_id: str, *, reason: str, evidence: dict[str, Any],
        at: str,
    ) -> dict[str, Any]:
        with self.writer_lock():
            return self.append_event(
                "lesson_marked_stale",
                lesson_id=lesson_id,
                payload={"reason": reason, "evidence": evidence},
                at=at,
        )

    def supersede_lesson(
        self,
        lesson_id: str,
        *,
        superseded_by: str,
        reason: str,
        evidence: dict[str, Any],
        at: str,
    ) -> dict[str, Any]:
        """#269: mark ``lesson_id`` superseded by ``superseded_by``.

        The old record is NEVER deleted or rewritten — the append-only
        ``lesson_superseded`` event keeps the full audit chain and the
        projection simply annotates the old entry with
        ``superseded_by`` (and stops offering it to consumers: it is
        excluded from injection and can no longer serve as evolution
        evidence or a valid lesson-ref dereference).

        Fail-closed contract:

        - both lessons must exist (created events);
        - ``lesson_id != superseded_by``;
        - a lesson may be superseded at most ONCE (repeat calls raise
          ``RegistryError`` — idempotency is the CALLER's job: the
          caller must re-read the log and see the existing chain
          before deciding to supersede again).
        """
        with self.writer_lock():
            if lesson_id == superseded_by:
                raise RegistryError("a lesson cannot supersede itself")
            events = self._load_events()
            known = {
                e["lesson_id"]
                for e in events
                if e["event_type"] == "lesson_created"
            }
            for lid in (lesson_id, superseded_by):
                if lid not in known:
                    raise RegistryError(f"unknown lesson {lid!r} (create first)")
            for event in events:
                if (
                    event["event_type"] == "lesson_superseded"
                    and event["lesson_id"] == lesson_id
                ):
                    raise RegistryError(
                        f"lesson {lesson_id!r} is already superseded by "
                        f"{event['payload']['superseded_by']!r} — never "
                        "supersede twice; supersede the chain tail instead"
                    )
            event = self.append_event(
                "lesson_superseded",
                lesson_id=lesson_id,
                payload={
                    "superseded_by": superseded_by,
                    "reason": reason,
                    "evidence": evidence,
                },
                at=at,
            )
            self.rebuild_projection()
            return event

    # -- projection --------------------------------------------------------

    @staticmethod
    def _support_from_events(
        events: list[dict[str, Any]], lesson_id: str
    ) -> str:
        status = SupportStatus.RAW.value
        for event in events:
            if event["lesson_id"] != lesson_id:
                continue
            et = event["event_type"]
            if et == "lesson_created":
                status = SupportStatus.RAW.value
            elif et == "lesson_supported" or et == "lesson_revalidated":
                status = SupportStatus.SUPPORTED.value
            elif et == "lesson_refuted":
                status = SupportStatus.REFUTED.value
            elif et == "lesson_inconclusive":
                status = SupportStatus.INCONCLUSIVE.value
        return status

    @staticmethod
    def _freshness_from_events(
        events: list[dict[str, Any]], lesson_id: str
    ) -> str:
        # fresh by default once validated; stale until a revalidation
        # event clears it after lesson_marked_stale.
        fresh: bool | None = None
        for event in events:
            if event["lesson_id"] != lesson_id:
                continue
            et = event["event_type"]
            if et in ("lesson_supported", "lesson_revalidated"):
                fresh = True
            elif et == "lesson_refuted":
                fresh = None  # freshness is moot for refuted lessons
            elif et == "lesson_marked_stale":
                fresh = False
        return FreshnessStatus.STALE.value if fresh is False else (
            FreshnessStatus.FRESH.value if fresh else FreshnessStatus.STALE.value
        )

    def _build_projection(
        self, events: list[dict[str, Any]], *, now: str | None = None
    ) -> dict[str, Any]:
        """Pure in-memory rebuild of the projection (never writes)."""
        lessons: dict[str, dict[str, Any]] = {}
        last_validation: dict[str, dict[str, Any]] = {}
        last_supporting: dict[str, dict[str, Any]] = {}
        superseded_by: dict[str, str] = {}
        for event in events:
            lid = event["lesson_id"]
            if event["event_type"] == "lesson_created":
                lessons[lid] = dict(event["payload"]["lesson"])
                lessons[lid]["hypothesis_fingerprint"] = event["payload"][
                    "hypothesis_fingerprint"
                ]
                last_validation[lid] = None
                last_supporting[lid] = None
            elif event["event_type"] == "validation_completed":
                last_validation[lid] = {
                    "validation_id": event["payload"]["validation_id"],
                    "validation_hash": event["payload"]["validation_hash"],
                    "gate": event["payload"]["gate"],
                    "batch_id": event["payload"].get("batch_id"),
                    "q_value": event["payload"].get("q_value"),
                    "completed_at": event["at"],
                    # #551 PR-3: additive — the cohort evidence counts
                    # (n/hits) the SUPPORTED judgement itself recorded;
                    # consumed by the injection-side confidence
                    # annotation. Older events without ``stats`` keep
                    # the exact pre-PR-3 projection shape.
                    "stats": event["payload"].get("stats"),
                }
                # P1-3 (final review): the authoritative SUPPORTING ref
                # is the last validation that actually ran data and
                # concluded gate=SUPPORTED — a failed revalidation
                # (e.g. source_not_available / INCONCLUSIVE) records an
                # ATTEMPT but must never renew the TTL or replace the
                # supporting ref.
                if event["payload"].get("gate") == "SUPPORTED":
                    last_supporting[lid] = dict(last_validation[lid])
            elif event["event_type"] == "lesson_marked_stale":
                lessons[lid]["stale_reason"] = event["payload"]["reason"]
                lessons[lid]["stale_evidence"] = event["payload"]["evidence"]
                lessons[lid]["stale_at"] = event["at"]
            elif event["event_type"] == "lesson_revalidated":
                lessons[lid].pop("stale_reason", None)
                lessons[lid].pop("stale_evidence", None)
                lessons[lid].pop("stale_at", None)
            elif event["event_type"] == "lesson_superseded":
                # #269: audit chain — old lesson stays in the log and
                # the projection, annotated with its successor.
                superseded_by[lid] = event["payload"]["superseded_by"]

        now_dt = _parse_ts(now) if now else datetime.now(UTC)
        # P1-A.4 (convergence review): retry/backoff schedule for
        # INCONCLUSIVE attempts (source_not_available, insufficient
        # sample, …). The streak of consecutive trailing INCONCLUSIVE
        # attempts grows the backoff exponentially so automated daily
        # lifecycle runs cannot spam V002/V003/… attempts forever.
        streak: dict[str, int] = {}
        last_attempt_at: dict[str, str] = {}
        for event in events:
            if event["event_type"] != "validation_completed":
                continue
            lid = event["lesson_id"]
            if event["payload"].get("gate") == "INCONCLUSIVE":
                streak[lid] = streak.get(lid, 0) + 1
            else:
                streak[lid] = 0
            last_attempt_at[lid] = event["at"]
        entries: list[dict[str, Any]] = []
        for lid in sorted(lessons):
            lesson = lessons[lid]
            support = self._support_from_events(events, lid)
            freshness = self._freshness_from_events(events, lid)
            val = last_validation.get(lid)
            entry = dict(lesson)
            entry["support_status"] = support
            entry["freshness_status"] = freshness
            entry["last_validation"] = val
            supporting = last_supporting.get(lid)
            entry["last_validation_attempt"] = val
            entry["last_supporting_validation"] = supporting
            valid_until = None
            if supporting is not None:
                hyp = entry.get("hypothesis", {})
                days = hyp.get("revalidate_every_days")
                if days is None:
                    # #302 domain_insight nests the revalidation TTL
                    # inside ``hypothesis.validation`` (P2-4, review:
                    # without this fallback the 365d statistical
                    # default applied and domain chains NEVER expired
                    # — so the revalidation hook had nothing to do).
                    days = (hyp.get("validation") or {}).get(
                        "revalidate_every_days"
                    )
                days = days if days is not None else 365
                valid_until = (
                    _parse_ts(supporting["completed_at"]) + timedelta(days=days)
                ).isoformat()
            entry["valid_until"] = valid_until
            expired = bool(
                valid_until is not None and now_dt >= _parse_ts(valid_until)
            )
            entry["expired"] = expired
            attempt_streak = streak.get(lid, 0)
            entry["inconclusive_attempt_streak"] = attempt_streak
            # #269 version-chain annotations: superseded_by is the
            # SSOT event projection; supersedes is frozen on the
            # successor lesson at creation. A superseded lesson is
            # never usable as evolution evidence (its information
            # lives on in the successor).
            entry["superseded_by"] = superseded_by.get(lid)
            entry["supersedes"] = lesson.get("supersedes")
            next_retry_at = None
            if (
                val is not None
                and val.get("gate") == "INCONCLUSIVE"
                and attempt_streak > 0
                and lid in last_attempt_at
            ):
                backoff_days = min(
                    RETRY_BACKOFF_BASE_DAYS * (2 ** (attempt_streak - 1)),
                    RETRY_BACKOFF_MAX_DAYS,
                )
                next_retry_at = (
                    _parse_ts(last_attempt_at[lid])
                    + timedelta(days=backoff_days)
                ).isoformat()
            entry["next_retry_at"] = next_retry_at
            entry["usable_as_evolution_evidence"] = bool(
                support == SupportStatus.SUPPORTED.value
                and freshness == FreshnessStatus.FRESH.value
                and val is not None
                and supporting is not None
                and not expired
                and lid not in superseded_by
            )
            entries.append(entry)

        projection = {
            "rebuilt_at": (now or datetime.now(UTC).isoformat()),
            "lessons": entries,
        }
        return projection

    def rebuild_projection(self, *, now: str | None = None) -> dict[str, Any]:
        """Rebuild ``lessons.json`` from the event log (SSOT → view)."""
        with self.writer_lock():
            projection = self._build_projection(self._load_events(), now=now)
            self.root.mkdir(parents=True, exist_ok=True)
            self.projection_path.write_text(
                _canonical(projection) + "\n", encoding="utf-8"
            )
            return projection

    def projection(self, *, now: str | None = None) -> dict[str, Any]:
        """Current projection, ALWAYS rebuilt in memory from the SSOT.

        P2-3 (review): reads never trust the on-disk
        ``lessons.json`` projection — it may be stale. The view is
        recomputed from the hash-chain-verified event log on every
        read. P3-2: this read path is pure in-memory — the file is
        only ever written by an explicit ``rebuild_projection``.
        """
        projection = self._build_projection(self._load_events(), now=now)
        return projection

    def lesson_entries(self, *, now: str | None = None) -> list[dict[str, Any]]:
        return self.projection(now=now)["lessons"]

    def usable_lessons(self, *, now: str | None = None) -> list[dict[str, Any]]:
        return [
            e
            for e in self.lesson_entries(now=now)
            if e["usable_as_evolution_evidence"]
        ]

    # -- typed lesson-ref dereference (#215 §9) ----------------------------

    def load_verified_validation_artifact(
        self,
        lesson_id: str,
        validation_id: str,
        *,
        expected_hash: str,
        expected_gate: str = "SUPPORTED",
    ) -> tuple[dict[str, Any] | None, str | None]:
        """P1-4 (final review): fail-closed artifact verification.

        The read path must actually verify the immutable validation
        artifact, not just compare strings in the event projection:
        file exists, JSON parses, ``lesson_id``/``validation_id``
        match, the recomputed artifact hash equals BOTH the hash
        recorded inside the artifact AND the caller-supplied event
        hash, and the artifact gate matches ``expected_gate``. ANY
        failure returns ``(None, reason)`` — never a partial artifact.
        Shared by budget dereference and evolution evidence.
        """
        vpath = self.validations_dir / lesson_id / f"{validation_id}.json"
        if not vpath.exists():
            return None, "artifact_missing"
        try:
            artifact = json.loads(vpath.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError, UnicodeError):
            return None, "artifact_unreadable"
        if not isinstance(artifact, dict):
            return None, "artifact_unreadable"
        if artifact.get("lesson_id") != lesson_id:
            return None, "artifact_lesson_mismatch"
        if artifact.get("validation_id") != validation_id:
            return None, "artifact_validation_mismatch"
        recorded = artifact.get("validation_hash")
        if recorded != expected_hash:
            return None, "hash_mismatch"
        if validation_artifact_hash(artifact) != recorded:
            return None, "artifact_tampered"
        if artifact.get("gate") != expected_gate:
            return None, "artifact_gate_mismatch"
        return artifact, None

    def dereference_lesson_ref(
        self,
        lesson_id: str,
        *,
        validation_id: str,
        validation_hash: str,
        expected_status: str = "supported",
        now: str | None = None,
    ) -> tuple[bool, str]:
        """Deterministic typed-ref check for the budget validator.

        P2-3 (review): never trusts the cached ``lessons.json``
        projection — the view is rebuilt from the hash-chain-verified
        event log on every call (stale-view references fail closed).

        Returns ``(ok, reason)``; any failure is fail-closed with a
        machine-readable reason (``stale_lesson_reference`` /
        ``refuted_lesson_reference`` / ``unknown_lesson`` /
        ``unknown_validation`` / ``hash_mismatch`` /
        ``status_mismatch`` / ``artifact_missing`` / ``artifact_tampered``
        / …).

        P1-3 (final review): the typed ref must match the lesson's
        LAST SUPPORTING validation (the last immutable validation
        with gate=SUPPORTED) — a failed revalidation attempt
        (e.g. source_not_available / INCONCLUSIVE) is recorded as
        ``last_validation_attempt`` but can never become the
        authoritative supporting ref or renew the TTL. P1-4: the
        immutable artifact behind the ref is loaded and hash-verified
        on every dereference.
        """
        entries = {e["lesson_id"]: e for e in self.lesson_entries(now=now)}
        entry = entries.get(lesson_id)
        if entry is None:
            return False, "unknown_lesson"
        if entry.get("superseded_by"):
            # #269: a superseded lesson is historical audit trail —
            # its evidence moved into the successor generation.
            return False, "superseded_lesson_reference"
        val = entry.get("last_supporting_validation")
        if val is None or val.get("validation_id") != validation_id:
            return False, "unknown_validation"
        if val.get("validation_hash") != validation_hash:
            return False, "hash_mismatch"
        artifact, artifact_reason = self.load_verified_validation_artifact(
            lesson_id,
            validation_id,
            expected_hash=validation_hash,
            expected_gate="SUPPORTED",
        )
        if artifact is None:
            return False, artifact_reason or "artifact_unverified"
        if entry["support_status"] != expected_status:
            if entry["support_status"] == "refuted":
                return False, "refuted_lesson_reference"
            return False, "status_mismatch"
        if entry["freshness_status"] != FreshnessStatus.FRESH.value:
            return False, "stale_lesson_reference"
        if entry.get("expired"):
            return False, "stale_lesson_reference"
        return True, "ok"
