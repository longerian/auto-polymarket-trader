"""Issue #480 regression: case-identity registry hardening (PR #479 fixes).

Adversarial-review follow-ups pinned here:

- **P2-1 reset escape hatch**: ``--reset-identity <key|all>`` drops pinned
  records idempotently, journals ``identity-reset``, and requires ``--yes``
  for ``all``; explicit exit codes (0 ok / 1 refused / 2 fail-closed).
- **P2-2 write race**: registry writes use a unique mkstemp temp +
  os.replace atomic swap, hold an flock around the read-modify-write
  cycle, and skip the write entirely when bytes are unchanged.
- **P3-1 schema_version**: missing field → legacy v1 auto-migrate (WARN);
  ``1`` → ok; unknown value → fail-closed.
- **P3-2 cutoff microsecond normalization**: the semantic KEY drops
  microseconds (packet serialization untouched → digests byte-stable);
  legacy microsecond registry keys migrate without re-minting identities.
- **P3-3 _has_event attempt=None**: None matches only attempt-None events;
  ``ANY_ATTEMPT`` is the explicit wildcard.
- **P3-4 FROZEN-DIVERGENCE noise**: a sibling differing ONLY in the
  ``-t24-<hex>`` id suffix no longer WARNs; real content divergence still
  does.
"""
from __future__ import annotations

import json
import os
import sqlite3
import sys
from pathlib import Path

import pytest

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.prepare_dual_judge import (  # noqa: E402
    REGISTRY_NAME,
    REGISTRY_SCHEMA_VERSION,
    _normalize_cutoff_key,
    build_judge_task_plan,
    load_identity_registry,
    reset_identity,
    semantic_case_key,
    write_identity_registry,
)
from scripts.respawn_missing_judges import ANY_ATTEMPT, _has_event  # noqa: E402
try:  # pytest rootdir import (tests/ lacks __init__.py; absolute package
    # path is unreliable across collection modes — issue #526)
    from tests.test_i478_case_stability import (  # noqa: E402
        CUTOFF, DRIFTED_ID, OLD_ID,
        _assessment, _bench, _make_db, _plan_digests,
    )
except ImportError:  # pragma: no cover - direct script execution
    from test_i478_case_stability import (  # noqa: E402
        CUTOFF, DRIFTED_ID, OLD_ID,
        _assessment, _bench, _make_db, _plan_digests,
    )


def _pinned_registry(bench: Path) -> Path:
    return bench / REGISTRY_NAME


def _journal(bench: Path) -> Path:
    return bench / "respawn-journal.jsonl"


def _journal_events(path: Path) -> list[dict]:
    return [json.loads(ln) for ln in path.read_text().splitlines()]


# ---------------------------------------------------------------------------
# P2-1: --reset-identity escape hatch
# ---------------------------------------------------------------------------

class TestResetIdentity:
    def _pin_one(self, tmp_path: Path) -> tuple[Path, Path, str]:
        db = tmp_path / "trader.db"
        _make_db(db, [(OLD_ID, "4273050", _assessment())])
        bench = _bench(tmp_path)
        plan, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        assert plan["counts"]["ready"] == 1
        key = semantic_case_key(OLD_ID, "4273050", CUTOFF)
        assert key in json.loads(_pinned_registry(bench).read_text())
        return bench, db, key

    def test_reset_single_key_idempotent_with_journal(self, tmp_path):
        bench, db, key = self._pin_one(tmp_path)
        rc = reset_identity(_pinned_registry(bench), _journal(bench), key)
        assert rc == 0
        reg = json.loads(_pinned_registry(bench).read_text())
        assert key not in reg
        assert reg["schema_version"] == REGISTRY_SCHEMA_VERSION
        events = _journal_events(_journal(bench))
        resets = [e for e in events if e["event"] == "identity-reset"]
        assert len(resets) == 1
        assert resets[0]["semantic_key"] == key

        # Idempotent: re-run removes nothing, journals nothing new.
        rc = reset_identity(_pinned_registry(bench), _journal(bench), key)
        assert rc == 0  # nothing to remove is success, not an error
        assert len([e for e in _journal_events(_journal(bench))
                    if e["event"] == "identity-reset"]) == 1

        # After reset the case re-mints its (now normalized-agnostic)
        # identity on the next prepare — the escape hatch really escapes.
        plan2, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        assert plan2["counts"]["ready"] == 1

    def test_reset_absent_key_is_idempotent_success(self, tmp_path, capsys):
        bench, _db, _ = self._pin_one(tmp_path)
        rc = reset_identity(
            _pinned_registry(bench), _journal(bench), "base|m|2099-01-01T00:00:00+00:00"
        )
        assert rc == 0  # idempotent: absent key reported, never an error
        assert "not present" in capsys.readouterr().out
        assert not _journal(bench).exists()  # nothing removed → no journal

    def test_reset_all_requires_yes(self, tmp_path):
        bench, _db, _ = self._pin_one(tmp_path)
        rc = reset_identity(
            _pinned_registry(bench), _journal(bench), "all", confirmed=False
        )
        assert rc == 1
        reg = json.loads(_pinned_registry(bench).read_text())
        assert len([k for k in reg if k != "schema_version"]) == 1

        rc = reset_identity(
            _pinned_registry(bench), _journal(bench), "all", confirmed=True
        )
        assert rc == 0
        reg = json.loads(_pinned_registry(bench).read_text())
        assert [k for k in reg if k != "schema_version"] == []
        assert reg["schema_version"] == REGISTRY_SCHEMA_VERSION

    def test_reset_corrupt_registry_fails_closed(self, tmp_path):
        bench = _bench(tmp_path)
        reg = _pinned_registry(bench)
        reg.write_text("{not json", encoding="utf-8")
        with pytest.raises(ValueError):
            reset_identity(reg, _journal(bench), "any-key")

    def test_reset_judged_key_warns_about_repin(self, tmp_path, capsys):
        # Issue #480 review P2: resetting a JUDGED identity must say loudly
        # that on-disk transcripts will re-pin the family — otherwise the
        # escape hatch silently no-ops for exactly the re-judge use case.
        bench, _db, key = self._pin_one(tmp_path)
        reg = _pinned_registry(bench)
        data = json.loads(reg.read_text())
        data[key]["judged"] = True
        reg.write_text(json.dumps(data), encoding="utf-8")
        rc = reset_identity(reg, _journal(bench), key)
        assert rc == 0
        out = capsys.readouterr().out
        assert "JUDGED identity" in out
        assert "re-pin" in out

    def test_reset_ignored_under_dry_run(self, tmp_path, capsys):
        # Issue #480 review P3: --reset-identity + --dry-run must not touch
        # the registry or journal.
        import subprocess

        bench, _db, key = self._pin_one(tmp_path)
        reg = _pinned_registry(bench)
        before = reg.read_bytes()
        proc = subprocess.run(
            [
                sys.executable,
                str(PROJECT_ROOT / "scripts" / "prepare_dual_judge.py"),
                "--bench-root", str(bench),
                "--db", str(tmp_path / "trader.db"),
                "--bootstrap-state",
                "--reset-identity", key,
                "--dry-run",
            ],
            capture_output=True, text=True, cwd=str(PROJECT_ROOT),
        )
        assert proc.returncode == 0
        assert "ignored under --dry-run" in proc.stdout
        assert reg.read_bytes() == before
        assert not _journal(bench).exists()


# ---------------------------------------------------------------------------
# P2-2: write race — atomic swap, lock, byte-compare skip
# ---------------------------------------------------------------------------

class TestRegistryWriteRace:
    def test_unchanged_content_skips_write(self, tmp_path):
        path = tmp_path / REGISTRY_NAME
        write_identity_registry(path, {"schema_version": 1, "k": {"case_id": "x"}})
        before = (path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_ino)
        write_identity_registry(path, {"k": {"case_id": "x"}})
        after = (path.read_bytes(), path.stat().st_mtime_ns, path.stat().st_ino)
        assert before == after  # byte-identical → no rewrite at all

    def test_no_tmp_leftovers_after_write(self, tmp_path):
        path = tmp_path / REGISTRY_NAME
        write_identity_registry(path, {"k": {"v": 1}})
        write_identity_registry(path, {"k": {"v": 2}})
        assert not list(tmp_path.glob("*.tmp"))
        assert json.loads(path.read_text())["k"] == {"v": 2}

    def test_lock_serializes_concurrent_writers(self, tmp_path):
        import subprocess
        import textwrap

        path = tmp_path / REGISTRY_NAME
        write_identity_registry(path, {"n": 0})
        script = textwrap.dedent(
            f"""
            import json, sys, time
            sys.path.insert(0, {str(PROJECT_ROOT)!r})
            from scripts.prepare_dual_judge import registry_lock, \\
                _write_identity_registry_unlocked
            from pathlib import Path
            path = Path({str(path)!r})
            with registry_lock(path):
                reg = json.loads(path.read_text())
                n = reg["n"]
                time.sleep(0.4)          # widen the race window
                reg["n"] = n + int(sys.argv[1])
                _write_identity_registry_unlocked(path, reg)
            """
        )
        script_path = tmp_path / "writer.py"
        script_path.write_text(script)
        env = dict(os.environ)
        procs = [
            subprocess.Popen([sys.executable, str(script_path), str(delta)], env=env)
            for delta in (1, 1)
        ]
        for p in procs:
            assert p.wait() == 0
        # Both read-modify-write cycles serialized: no lost update.
        assert json.loads(path.read_text())["n"] == 2


# ---------------------------------------------------------------------------
# P3-1: schema_version three branches
# ---------------------------------------------------------------------------

class TestSchemaVersion:
    def test_missing_field_is_legacy_v1_migrated(self, tmp_path, capsys):
        path = tmp_path / REGISTRY_NAME
        path.write_text(
            json.dumps({"k|x": {"case_id": "a"}}), encoding="utf-8"
        )
        reg = load_identity_registry(path)
        assert reg["k|x"] == {"case_id": "a"}
        assert "schema_version" not in reg  # added at WRITE time
        assert "legacy v1" in capsys.readouterr().out
        write_identity_registry(path, reg)
        on_disk = json.loads(path.read_text())
        assert on_disk["schema_version"] == REGISTRY_SCHEMA_VERSION
        assert on_disk["k|x"] == {"case_id": "a"}

    def test_known_version_loads_clean(self, tmp_path, capsys):
        path = tmp_path / REGISTRY_NAME
        path.write_text(
            json.dumps({"schema_version": 1, "k|x": {"case_id": "a"}}),
            encoding="utf-8",
        )
        reg = load_identity_registry(path)
        assert reg["k|x"] == {"case_id": "a"}
        assert "legacy" not in capsys.readouterr().out

    def test_unknown_version_fails_closed(self, tmp_path):
        path = tmp_path / REGISTRY_NAME
        path.write_text(
            json.dumps({"schema_version": 99, "k|x": {}}), encoding="utf-8"
        )
        with pytest.raises(ValueError, match="unsupported schema_version"):
            load_identity_registry(path)


# ---------------------------------------------------------------------------
# P3-2: cutoff microsecond normalization (keys only, never packets)
# ---------------------------------------------------------------------------

class TestCutoffNormalization:
    def test_semantic_key_ignores_microseconds(self):
        with_us = semantic_case_key(OLD_ID, "4273050", CUTOFF)
        no_us = semantic_case_key(OLD_ID, "4273050", "2026-09-18T12:06:15+00:00")
        assert with_us == no_us
        assert _normalize_cutoff_key(CUTOFF) == "2026-09-18T12:06:15+00:00"

    def test_packet_cutoff_string_unchanged(self, tmp_path):
        # Packet serialization must NOT be normalized (digest stability):
        # the plan's cutoff_at keeps the raw parsed form.
        db = tmp_path / "trader.db"
        _make_db(db, [(OLD_ID, "4273050", _assessment())])
        bench = _bench(tmp_path)
        plan, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        assert plan["cases"][0]["cutoff_at"] == CUTOFF  # microseconds kept

    def test_legacy_microsecond_registry_key_migrates_without_rehash(
        self, tmp_path, capsys
    ):
        # Pin with the OLD (pre-normalization) code shape: registry keyed on
        # the microsecond cutoff.  After migration the SAME pinned case_id
        # and packet digest survive a re-prepare.
        db = tmp_path / "trader.db"
        _make_db(db, [(OLD_ID, "4273050", _assessment())])
        bench = _bench(tmp_path)
        plan1, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        digests1 = _plan_digests(plan1)

        # Rewrite the registry EXACTLY as legacy code would have: key spelled
        # with the microsecond cutoff, no schema_version.
        reg = json.loads(_pinned_registry(bench).read_text())
        legacy_reg = {}
        for key, val in reg.items():
            if key == "schema_version":
                continue
            base, market, cutoff = key.rpartition("|")
            legacy_reg[f"{base}|{market}|{CUTOFF}"] = val  # microseconds
        _pinned_registry(bench).write_text(
            json.dumps(legacy_reg, indent=2), encoding="utf-8"
        )

        plan2, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        # Same pinned case_id, byte-stable digests — key migration never
        # re-mints an identity (the #478 digest-drift lesson).
        assert plan2["cases"][0]["case_id"] == OLD_ID
        assert _plan_digests(plan2) == digests1
        out = capsys.readouterr().out
        assert "legacy v1" in out
        assert "registry-migrate" in out
        # And the rewritten registry now carries the normalized key + schema.
        on_disk = json.loads(_pinned_registry(bench).read_text())
        assert on_disk["schema_version"] == REGISTRY_SCHEMA_VERSION
        assert semantic_case_key(OLD_ID, "4273050", CUTOFF) in on_disk


# ---------------------------------------------------------------------------
# P3-3: _has_event attempt=None semantics
# ---------------------------------------------------------------------------

class TestHasEventAttemptSemantics:
    EVENTS = [
        {"key": "k", "event": "e"},                 # attempt absent (None)
        {"key": "k", "event": "e", "attempt": 1},
        {"key": "k", "event": "e", "attempt": 2},
    ]

    def test_none_matches_only_unspecified(self):
        assert _has_event(self.EVENTS, "k", "e", None)
        narrow = [{"key": "k", "event": "e", "attempt": 1}]
        assert not _has_event(narrow, "k", "e", None)

    def test_int_matches_exact_attempt(self):
        assert _has_event(self.EVENTS, "k", "e", 1)
        assert _has_event(self.EVENTS, "k", "e", 2)
        assert not _has_event(self.EVENTS, "k", "e", 3)

    def test_any_attempt_sentinel_wildcards(self):
        assert _has_event(self.EVENTS, "k", "e", ANY_ATTEMPT)
        assert not _has_event([{"key": "other", "event": "e"}], "k", "e", ANY_ATTEMPT)


# ---------------------------------------------------------------------------
# P3-4: FROZEN-DIVERGENCE noise
# ---------------------------------------------------------------------------

class TestFrozenDivergenceNoise:
    def _prepare_twice(self, tmp_path, claim_night2: str, capsys):
        # Production #478 shape: night 1 pins OLD_ID; night 2 re-research
        # mints a fresh ``-t24-<hex>`` sibling row (old row retired from
        # pending discovery) whose content may or may not have drifted.
        db = tmp_path / "trader.db"
        _make_db(db, [(OLD_ID, "4273050", _assessment())])
        bench = _bench(tmp_path)
        plan1, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        assert plan1["counts"]["ready"] == 1
        capsys.readouterr()  # drain
        conn = sqlite3.connect(db)
        conn.execute("DELETE FROM research_runs WHERE id = ?", (OLD_ID,))
        conn.execute(
            "INSERT INTO research_runs "
            "(id, market_id, phase, created_at, assessment_json) "
            "VALUES (?, ?, ?, ?, ?)",
            (
                DRIFTED_ID, "4273050", "t24", "2026-10-25T01:00:00Z",
                json.dumps(_assessment(claim=claim_night2), ensure_ascii=False),
            ),
        )
        conn.commit()
        conn.close()
        plan2, _ = build_judge_task_plan(db, bench, bootstrap_state=True)
        return plan1, plan2

    def test_suffix_only_drift_no_repeat_warn(self, tmp_path, capsys):
        plan1, plan2 = self._prepare_twice(
            tmp_path, "Home starter available", capsys
        )
        # Identical content, only the -t24-<hex> id suffix differs → no WARN.
        out = capsys.readouterr().out
        assert "FROZEN-DIVERGENCE" not in out
        # Identity + digest stability unchanged.
        assert plan2["cases"][0]["case_id"] == plan1["cases"][0]["case_id"]
        assert _plan_digests(plan2) == _plan_digests(plan1)

    def test_real_content_change_still_warns(self, tmp_path, capsys):
        _plan1, plan2 = self._prepare_twice(
            tmp_path, "Genuinely different research claim", capsys
        )
        assert plan2["counts"]["ready"] == 1
        out = capsys.readouterr().out
        assert out.count("WARN FROZEN-DIVERGENCE") == 1
        # Frozen packet still wins (stability), pinned id preserved.
        assert plan2["cases"][0]["case_id"] == OLD_ID
