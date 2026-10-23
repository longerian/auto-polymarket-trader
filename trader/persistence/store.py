"""Connection and fail-closed open guards for the isolated V3 store.

This is pre-cutover rehearsal infrastructure, not production routing.
The store:

- requires an explicit caller-supplied path — there is no default
  production path and no ``AUTO_POLYMARKET_DB_PATH`` fallback;
- refuses the canonical live V2 ``data/trader.db`` path, including
  symlink aliases, before the file is opened or written, in every mode
  (not only under pytest);
- rejects V2-shaped, foreign-application, mixed-marker, malformed, and
  newer-schema files through :mod:`trader.persistence.schema`;
- applies the registered isolated-store migrations on open: an exact
  v1 store upgrades to the current schema before any repository use.

The package stays disconnected from the V2 CLI, automation, Storage,
risk, approval, and execution composition roots.
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Self

from trader.dbpaths import live_db_path
from trader.persistence import schema
from trader.persistence.agent_acceptance import (
    _ACCEPTANCE_REPOSITORY_CAPABILITY,
    AgentAcceptanceRepository,
)
from trader.persistence.errors import V3StoreIdentityError, V3StorePathError
from trader.persistence.job_repository import (
    _JOB_REPOSITORY_CAPABILITY,
    JobRepository,
)
from trader.persistence.publication_repository import (
    _PUBLICATION_REPOSITORY_CAPABILITY,
    AgentPublicationRepository,
)
from trader.persistence.repository import (
    _REPOSITORY_CAPABILITY,
    CandidateRepository,
)
from trader.persistence.sidecar_child_binding_read import (
    _CHILD_BINDING_READ_REPOSITORY_CAPABILITY,
    SidecarChildBindingReadRepository,
)
from trader.persistence.sidecar_child_chain_read import (
    _CHILD_CHAIN_READ_REPOSITORY_CAPABILITY,
    SidecarChildChainReadRepository,
)
from trader.persistence.sidecar_child_claim_store import (
    _CHILD_CLAIM_REPOSITORY_CAPABILITY,
    SidecarChildClaimRepository,
)
from trader.persistence.sidecar_child_expire_store import (
    _CHILD_EXPIRE_REPOSITORY_CAPABILITY,
    SidecarChildExpireRepository,
)
from trader.persistence.sidecar_child_reclaim_store import (
    _CHILD_RECLAIM_REPOSITORY_CAPABILITY,
    SidecarChildReclaimRepository,
)
from trader.persistence.sidecar_child_registration_store import (
    _CHILD_REGISTRATION_REPOSITORY_CAPABILITY,
    SidecarChildRegistrationRepository,
)
from trader.persistence.sidecar_child_renew_store import (
    _CHILD_RENEW_REPOSITORY_CAPABILITY,
    SidecarChildRenewRepository,
)
from trader.persistence.sidecar_child_start_store import (
    _CHILD_START_REPOSITORY_CAPABILITY,
    SidecarChildStartRepository,
)
from trader.persistence.sidecar_parent_sequence4_read import (
    _PARENT_SEQUENCE4_READ_REPOSITORY_CAPABILITY,
    SidecarParentSequence4ReadRepository,
)
from trader.persistence.sidecar_prepare_spawn_audit_read import (
    _PREPARE_SPAWN_AUDIT_READ_REPOSITORY_CAPABILITY,
    SidecarPrepareSpawnAuditReadRepository,
)
from trader.persistence.sidecar_repository import (
    _SIDECAR_REPOSITORY_CAPABILITY,
    DailyReviewSidecarRepository,
)
from trader.persistence.sidecar_unified_scene_read import (
    _UNIFIED_SCENE_READ_REPOSITORY_CAPABILITY,
    SidecarUnifiedSceneReadRepository,
)


class CandidateStore:
    """Owns one SQLite connection to an isolated V3 store.

    One connection, one store authority: the candidate repository, the
    narrower scheduled-job repository, the V3-03C2a agent acceptance
    repository, the V3-04V1 daily-review sidecar repository, the
    V3-04V3d3c1 read-only structural child-job binding repository, the
    V3-04V3d3c2 read-only durable parent sequence-4 scene repository,
    the V3-04V3d3c3 read-only durable child-chain scene repository, the
    V3-04V3d3c4a read-only durable unified structural scene repository,
    the V3-04V3e1a read-only durable prepare/spawn audit scene
    repository, and the V3-03C2b publication repository (constructed
    per explicit root through ``publication_repository(root)``) share
    the same validated connection; there is no second SQLite truth.
    """

    def __init__(
        self,
        conn: sqlite3.Connection,
        path: Path,
        repository: CandidateRepository,
        job_repository: JobRepository,
        acceptance_repository: AgentAcceptanceRepository,
        sidecar_repository: DailyReviewSidecarRepository,
        child_binding_read_repository: SidecarChildBindingReadRepository,
        parent_sequence4_read_repository: SidecarParentSequence4ReadRepository,
        child_chain_read_repository: SidecarChildChainReadRepository,
        unified_scene_read_repository: SidecarUnifiedSceneReadRepository,
        prepare_spawn_audit_read_repository: SidecarPrepareSpawnAuditReadRepository,
        _child_registration_repository: SidecarChildRegistrationRepository,
        _child_claim_repository: SidecarChildClaimRepository,
        _child_start_repository: SidecarChildStartRepository,
        _child_renew_repository: SidecarChildRenewRepository,
        _child_reclaim_repository: SidecarChildReclaimRepository,
        _child_expire_repository: SidecarChildExpireRepository,
    ) -> None:
        self.conn = conn
        self.path = path
        self._repository = repository
        self._job_repository = job_repository
        self._acceptance_repository = acceptance_repository
        self._sidecar_repository = sidecar_repository
        self._child_binding_read_repository = child_binding_read_repository
        self._parent_sequence4_read_repository = parent_sequence4_read_repository
        self._child_chain_read_repository = child_chain_read_repository
        self._unified_scene_read_repository = unified_scene_read_repository
        self._prepare_spawn_audit_read_repository = (
            prepare_spawn_audit_read_repository
        )
        self._child_registration_repository = _child_registration_repository
        self._child_claim_repository = _child_claim_repository
        self._child_start_repository = _child_start_repository
        self._child_renew_repository = _child_renew_repository
        self._child_reclaim_repository = _child_reclaim_repository
        self._child_expire_repository = _child_expire_repository

    @classmethod
    def open(cls, path: str | Path) -> CandidateStore:
        """Open (or initialize) the isolated V3 store.

        ``path`` is required and caller-supplied. Reusing the live V2
        database is impossible by construction: the canonical live path
        and its symlink aliases are refused before anything is opened.
        A fresh file initializes the cumulative current schema; an exact
        older store is migrated before any repository is constructed.
        """
        store_path = _require_explicit_path(path)
        _reject_live_v2_path(store_path)
        fresh = not store_path.exists() or store_path.stat().st_size == 0
        store_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(store_path), isolation_level=None)
        conn.row_factory = sqlite3.Row
        try:
            if fresh:
                schema.initialize_store(conn)
            else:
                _upgrade_readable_store(conn, store_path)
            # Set only after identity validation so a non-SQLite file can
            # never surface as a raw sqlite3 error from this pragma.
            conn.execute("PRAGMA foreign_keys = ON")
            # Constructed inside the guard so a repository rejection can
            # never leak the open connection.
            repository = CandidateRepository(conn, _REPOSITORY_CAPABILITY)
            job_repository = JobRepository(conn, _JOB_REPOSITORY_CAPABILITY)
            acceptance_repository = AgentAcceptanceRepository(
                conn, _ACCEPTANCE_REPOSITORY_CAPABILITY
            )
            sidecar_repository = DailyReviewSidecarRepository(
                conn, _SIDECAR_REPOSITORY_CAPABILITY
            )
            child_binding_read_repository = SidecarChildBindingReadRepository(
                conn, _CHILD_BINDING_READ_REPOSITORY_CAPABILITY
            )
            parent_sequence4_read_repository = SidecarParentSequence4ReadRepository(
                conn, _PARENT_SEQUENCE4_READ_REPOSITORY_CAPABILITY
            )
            child_chain_read_repository = SidecarChildChainReadRepository(
                conn, _CHILD_CHAIN_READ_REPOSITORY_CAPABILITY
            )
            unified_scene_read_repository = SidecarUnifiedSceneReadRepository(
                conn, _UNIFIED_SCENE_READ_REPOSITORY_CAPABILITY
            )
            prepare_spawn_audit_read_repository = (
                SidecarPrepareSpawnAuditReadRepository(
                    conn, _PREPARE_SPAWN_AUDIT_READ_REPOSITORY_CAPABILITY
                )
            )
            child_registration_repository = SidecarChildRegistrationRepository(
                conn, _CHILD_REGISTRATION_REPOSITORY_CAPABILITY
            )
            child_claim_repository = SidecarChildClaimRepository(
                conn, _CHILD_CLAIM_REPOSITORY_CAPABILITY
            )
            child_start_repository = SidecarChildStartRepository(
                conn, _CHILD_START_REPOSITORY_CAPABILITY
            )
            child_renew_repository = SidecarChildRenewRepository(
                conn, _CHILD_RENEW_REPOSITORY_CAPABILITY
            )
            child_reclaim_repository = SidecarChildReclaimRepository(
                conn, _CHILD_RECLAIM_REPOSITORY_CAPABILITY
            )
            child_expire_repository = SidecarChildExpireRepository(
                conn, _CHILD_EXPIRE_REPOSITORY_CAPABILITY
            )
        except BaseException:
            conn.close()
            raise
        return cls(
            conn,
            store_path,
            repository,
            job_repository,
            acceptance_repository,
            sidecar_repository,
            child_binding_read_repository,
            parent_sequence4_read_repository,
            child_chain_read_repository,
            unified_scene_read_repository,
            prepare_spawn_audit_read_repository,
            child_registration_repository,
            child_claim_repository,
            child_start_repository,
            child_renew_repository,
            child_reclaim_repository,
            child_expire_repository,
        )

    def repository(self) -> CandidateRepository:
        return self._repository

    def job_repository(self) -> JobRepository:
        """The narrow V3-02C1 scheduled-job create/read repository."""
        return self._job_repository

    def acceptance_repository(self) -> AgentAcceptanceRepository:
        """The narrow V3-03C2a agent acceptance repository."""
        return self._acceptance_repository

    def sidecar_repository(self) -> DailyReviewSidecarRepository:
        """The narrow V3-04V1 daily-review sidecar repository.

        Constructed from this store's same validated isolated V3
        connection; it owns only durable sidecar occurrence/checkpoint
        facts and never a second SQLite truth.
        """
        return self._sidecar_repository

    def child_job_binding_read_repository(
        self,
    ) -> SidecarChildBindingReadRepository:
        """The narrow V3-04V3d3c1 read-only structural binding repository.

        Constructed from this store's same validated isolated V3
        connection; it owns only the bounded untrusted structural row
        snapshot read over the v14 child-job binding relation. It is
        read-only evidence, never a writer, a registration verdict, or
        an exact replay resolver, and never a second SQLite truth.
        """
        return self._child_binding_read_repository

    def parent_sequence4_read_repository(
        self,
    ) -> SidecarParentSequence4ReadRepository:
        """The narrow V3-04V3d3c2 read-only durable parent scene
        repository.

        Constructed from this store's same validated isolated V3
        connection; it owns only the bounded strictly decoded read-only
        scene over one occurrence's registration, parent projection,
        transition-event ledger, and checkpoint ledger. It is read-only
        evidence, never a writer, a capability, or a sequence-4
        authority, and never a second SQLite truth.
        """
        return self._parent_sequence4_read_repository

    def child_job_chain_read_repository(
        self,
    ) -> SidecarChildChainReadRepository:
        """The narrow V3-04V3d3c3 read-only durable child-chain scene
        repository.

        Constructed from this store's same validated isolated V3
        connection; it owns only the bounded strictly decoded read-only
        scene over one occurrence's complete child-binding batch, every
        referenced current child ``jobs`` projection, and every
        referenced child's complete bounded transition-event ledger,
        all inside one SQLite read transaction. It is read-only
        evidence, never a writer, a capability, a registration or
        replay verdict, or a claim/lease fence, and never a second
        SQLite truth.
        """
        return self._child_chain_read_repository

    def unified_scene_read_repository(
        self,
    ) -> SidecarUnifiedSceneReadRepository:
        """The narrow V3-04V3d3c4a read-only durable unified structural
        scene repository.

        Constructed from this store's same validated isolated V3
        connection; it owns only the bounded strictly decoded read-only
        scene over one occurrence's registration, parent projection,
        parent transition-event ledger, checkpoint ledger, complete
        child-binding batch, and every referenced child's current
        projection and complete bounded transition-event ledger, all
        inside one SQLite read transaction. It is read-only evidence,
        never a writer, a capability, a registration or replay
        verdict, or a claim/lease fence, and never a second SQLite
        truth.
        """
        return self._unified_scene_read_repository

    def prepare_spawn_audit_read_repository(
        self,
    ) -> SidecarPrepareSpawnAuditReadRepository:
        """The narrow V3-04V3e1a read-only durable prepare/spawn audit
        scene repository.

        Constructed from this store's same validated isolated V3
        connection; it owns only the bounded strictly decoded read-only
        scene over one occurrence's registration, parent projection,
        parent transition-event ledger, checkpoint prefix, prepare
        manifest row, and complete spawn-attempt request batch, all
        inside one SQLite read transaction. It is read-only evidence,
        never a writer, a capability, a completion gate, a registration
        or replay verdict, or a claim/lease fence, and never a second
        SQLite truth.
        """
        return self._prepare_spawn_audit_read_repository

    # The V3-04V3d4c2 atomic all-unit child-registration writer is
    # deliberately NOT exposed through any public accessor: the frozen
    # d3c-family surface guards hold ``CandidateStore``'s public names
    # free of every child-registration seam token. The repository is
    # constructed once per store in ``open`` and reachable only through
    # the private ``_child_registration_repository`` field consumed by
    # the one application registration seam of that slice; it connects
    # to no scheduler, runtime, Agent, Product Control, CLI, or V2
    # surface, and is never a second SQLite truth.

    # The V3-04V3d4c3 exact registered-child claim writer is likewise
    # deliberately NOT exposed through any public accessor: the same
    # frozen surface guards hold ``CandidateStore``'s public names free
    # of every child-claim seam token. The repository is constructed
    # once per store in ``open`` and reachable only through the private
    # ``_child_claim_repository`` field consumed by the one application
    # claim seam of that slice; it performs no scan, selection,
    # scheduling, or lease derivation, connects to no scheduler,
    # runtime, Agent, Product Control, CLI, or V2 surface, and is never
    # a second SQLite truth.

    # The V3-04V3d4c4 exact registered-child START writer is likewise
    # deliberately NOT exposed through any public accessor: the same
    # frozen surface guards hold ``CandidateStore``'s public names free
    # of every child-start seam token. The repository is constructed
    # once per store in ``open`` and reachable only through the private
    # ``_child_start_repository`` field consumed by the one application
    # start seam of that slice; it performs no scan, selection,
    # scheduling, or lease renewal/reclaim, asserts no external runtime
    # fact, connects to no scheduler, runtime, Agent, Product Control,
    # CLI, or V2 surface, and is never a second SQLite truth.

    # The V3-04V3d4c7a exact registered-child lease RENEW writer is
    # likewise deliberately NOT exposed through any public accessor:
    # the same frozen surface guards hold ``CandidateStore``'s public
    # names free of every child-renew seam token. The repository is
    # constructed once per store in ``open`` and reachable only through
    # the private ``_child_renew_repository`` field consumed by the one
    # application renew seam of that slice; it changes exactly the
    # named job's lease expiry and performs no claim, reclaim, retry,
    # backoff, scan, selection, scheduling, attempt mutation, or
    # capability refresh, connects to no scheduler, runtime, Agent,
    # Product Control, CLI, or V2 surface, and is never a second
    # SQLite truth.

    # The V3-04V3d4c7b exact registered-child pre-START RECLAIM
    # writer is likewise deliberately NOT exposed through any public
    # accessor: the same frozen surface guards hold
    # ``CandidateStore``'s public names free of every child-reclaim
    # seam token. The repository is constructed once per store in
    # ``open`` and reachable only through the private
    # ``_child_reclaim_repository`` field consumed by the one
    # application reclaim seam of that slice; it recovers exactly one
    # named currently claimed child proven never started — never a
    # running child, never a child whose history holds a START — and
    # performs no claim, renew, retry, backoff, scan, selection,
    # scheduling, dispatch, or capability refresh, connects to no
    # scheduler, runtime, Agent, Product Control, CLI, or V2 surface,
    # and is never a second SQLite truth.

    # The V3-04V3d4c7c exact registered-child never-STARTed EXPIRE
    # writer is likewise deliberately NOT exposed through any public
    # accessor: the same frozen surface guards hold
    # ``CandidateStore``'s public names free of every child-expire
    # seam token. The repository is constructed once per store in
    # ``open`` and reachable only through the private
    # ``_child_expire_repository`` field consumed by the one
    # application expire seam of that slice; it expires exactly one
    # named currently scheduled-or-claimed child proven never started
    # — at or after its hard deadline only, never a running child,
    # never a child whose history holds a START, never any other row
    # — and performs no claim, renew, reclaim, retry, backoff, scan,
    # selection, due selection, scheduling, dispatch, or capability
    # refresh, connects to no scheduler, runtime, Agent, Product
    # Control, CLI, or V2 surface, and is never a second SQLite
    # truth.

    def publication_repository(self, root: str | Path) -> AgentPublicationRepository:
        """The narrow V3-03C2b immutable publication repository.

        Constructed from this store's same validated isolated V3
        connection plus one explicit publication root; the root is
        itself validated (absolute, strictly resolved, existing
        ordinary directory carrying the three pre-existing controlled
        subtrees) inside the repository constructor, so an arbitrary
        root or connection can never become a publisher.
        """

        return AgentPublicationRepository(
            self.conn, root, _PUBLICATION_REPOSITORY_CAPABILITY
        )

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def _require_explicit_path(path: str | Path) -> Path:
    if isinstance(path, str):
        if not path.strip():
            raise V3StorePathError(
                "an explicit non-empty store path is required; the "
                "isolated V3 store has no default path"
            )
        return Path(path)
    if not isinstance(path, Path) or not str(path).strip():
        raise V3StorePathError(
            "an explicit non-empty store path is required; the "
            "isolated V3 store has no default path"
        )
    return path


def _reject_live_v2_path(path: Path) -> None:
    """Refuse the canonical live V2 DB path in every mode.

    Resolution follows symlink aliases first, so an alias can never
    smuggle the live V2 store into V3 persistence. Unlike the V2
    issue #119 guard, this check is unconditional: the V3 store has no
    production authority and no reason to ever touch the live file.
    """
    try:
        canonical = path.resolve()
    except OSError:
        canonical = Path(os.path.abspath(str(path)))
    live = live_db_path()
    if _same_path(canonical, live):
        raise V3StorePathError(
            "refusing to open the live V2 runtime database "
            f"{live} as the isolated V3 candidate store; pass an "
            "explicit non-live path (this store never reads or writes "
            "the V2 database in any mode)"
        )


def _upgrade_readable_store(
    conn: sqlite3.Connection, store_path: Path
) -> None:
    """Migrate an exact older store, then validate the current shape."""
    try:
        schema.upgrade_store(conn)
    except sqlite3.DatabaseError as exc:
        raise V3StoreIdentityError(
            f"file at {store_path} is not a readable SQLite database: "
            f"{exc}",
            reason="not_sqlite",
        ) from exc


def _same_path(left: Path, right: Path) -> bool:
    return os.path.normcase(str(left)) == os.path.normcase(str(right))
