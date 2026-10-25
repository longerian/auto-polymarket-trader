"""Issue #425: split adjudicated lesson conclusions (lineage-pinned) from
the daily stats ledger (unpinned).

Root cause of the 2026-10-13 / 2026-10-15 CI breaks: the lineage citations
(scripts/backfill_lineage_citations.py BACKFILLS) pin the FULL text of
lessons-learned.md sections #2/#8/#12, while the 21:00 daily-review run
rewrote those same sections with dated evidence lines and the 📈 stats
block; auto-backup then committed the drift.

Plan B (boss ruling 2026-10-16): pinned sections keep ONLY adjudicated,
low-frequency conclusions; all daily-updated stats (最近更新行, 📈 胜率
追踪, 分联赛要点, 每日结算明细, 三门目标差距) and the dated evidence
feed for #2/#8/#12 live in memory/patterns/lesson-stats.md which is never
pinned.

Regression core acceptance line: simulating "daily review advances stats
+ auto-backup commits" must NOT move any pinned section hash — i.e. the
existing pinned-section drift check (see TestFullSectionPinning in
test_i353_lineage_gap.py) stays green.
"""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
LESSONS = REPO / "memory" / "patterns" / "lessons-learned.md"
STATS = REPO / "memory" / "patterns" / "lesson-stats.md"
PINNED_NUMBERS = (2, 8, 12)


def _sections(text: str) -> dict[int, str]:
    """Extract `### N. ...` sections (heading + body) from the lessons file."""
    out: dict[int, list[str]] = {}
    current: int | None = None
    for line in text.split("\n"):
        m = re.match(r"^### (\d+(?:\.\d+)?)\. ", line)
        if m:
            current = int(float(m.group(1)))
            out[current] = [line]
        elif current is not None:
            if line.startswith("#"):
                current = None
            else:
                out[current].append(line)
    return {
        n: "\n".join(lines).rstrip("\n")
        for n, lines in out.items()
        if n in PINNED_NUMBERS
    }


def _pinned_hashes(lessons_text: str) -> dict[int, str]:
    return {
        n: "sha256:" + hashlib.sha256(sec.strip().encode("utf-8")).hexdigest()
        for n, sec in _sections(lessons_text).items()
    }


def _backfill_hashes() -> dict[int, str]:
    from scripts.backfill_lineage_citations import BACKFILLS

    return {
        int(ref["lesson_id"].split("#")[1]): ref["source_hash"]
        for ref in BACKFILLS["evo-20261001-001"]["lesson_refs"]
    }


class TestSplitStructure:
    def test_pinned_sections_match_source_file(self):
        """Same drift check as i353, against the post-split (#425) file."""
        assert _pinned_hashes(LESSONS.read_text(encoding="utf-8")) == (
            _backfill_hashes()
        ), "pinned section #2/#8/#12 drifted vs BACKFILLS"

    def test_pinned_sections_are_adjudicated_only(self):
        """Pinned sections must not carry dated daily-evidence lines (the
        #425 root cause): those live only in lesson-stats.md's feed."""
        for n, sec in _sections(LESSONS.read_text(encoding="utf-8")).items():
            assert not re.search(r"\*\*2026-\d{2}-\d{2} 证据", sec), (
                f"section #{n} carries a dated daily-evidence line; "
                "move it to lesson-stats.md (#425)"
            )

    def test_stats_ledger_exists_with_moved_blocks(self):
        """The daily ledger holds the moved blocks: 最近更新行, 胜率追踪,
        分联赛要点, and per-lesson evidence feeds for #2/#8/#12."""
        text = STATS.read_text(encoding="utf-8")
        for marker in (
            "最近更新：",
            "📈 胜率追踪",
            "分联赛要点",
            "三门目标差距",
            "🧾 钉住小节每日证据 feed（#2/#8/#12）",
            "### #2 低概率区间风险 — 每日证据",
            "### #8 五五开比赛应跳过 — 每日证据",
            "### #12 周末大批量结算的平局集中风险 — 每日证据",
        ):
            assert marker in text, f"lesson-stats.md missing block: {marker}"

    def test_stats_ledger_not_pinned(self):
        """lesson-stats.md must never be pinned by the backfill table."""
        from scripts.backfill_lineage_citations import BACKFILLS

        for entry in BACKFILLS.values():
            for ref in entry["lesson_refs"]:
                assert "lesson-stats" not in ref["source"], (
                    "lesson-stats.md is the unpinned daily ledger (#425)"
                )


class TestRedTeamTamperDetection:
    """#425 follow-up P3: mutate a pinned section and prove the drift
    check logic actually goes RED (a green-only test can't guard anything)."""

    def test_tampered_pinned_section_turns_check_red(self):
        """Tamper section #2's body in an in-memory copy; the exact
        assertion of test_pinned_sections_match_source_file must FAIL."""
        text = LESSONS.read_text(encoding="utf-8")
        tampered = text.replace(
            "此后每日带日期证据一律记入 lesson-stats.md 的 #2 feed",
            "TAMPERED: 结论被篡改，钉住小节被污染",
            1,
        )
        assert tampered != text, "tamper substitution did not apply"
        assert _pinned_hashes(tampered) != _backfill_hashes(), (
            "mutating a pinned section must break the pinned-hash equality "
            "(drift check is insensitive — #425 regression)"
        )

    def test_verify_pins_flag_flags_tampered_file(self, tmp_path: Path):
        """The --verify-pins backup-time check (P2-2) must report FAIL
        lines (with the runbook hint) on a tampered lessons file, yet
        still exit 0 (fail-soft for the 21:05 cron)."""
        import subprocess
        import sys

        from scripts import backfill_lineage_citations as bfl

        text = LESSONS.read_text(encoding="utf-8")
        tampered_path = tmp_path / "lessons-learned.md"
        tampered_path.write_text(
            text.replace("### 2. 低概率区间风险（观察）",
                         "### 2. 低概率区间风险（观察·被篡改）", 1),
            encoding="utf-8",
        )
        lineage = bfl.LineageStore(REPO / "data" / "lesson-registry")
        lines = bfl._verify_pins(
            lineage, "evo-20261001-001", tampered_path
        )
        assert lines[0] == "VERIFY-PINS: FAIL"
        assert any("workspace 翻转未执行，见 runbook" in ln for ln in lines)
        # sanity: untampered file passes
        ok_lines = bfl._verify_pins(
            lineage, "evo-20261001-001", LESSONS
        )
        assert ok_lines[0] == "VERIFY-PINS: PASS"


class TestDailyStatsAdvanceDoesNotDriftPins:
    """Core acceptance line (#425): simulate the full chain
    'daily review advances stats + auto-backup commits the memory tree'
    and assert the pinned section hashes — and therefore the lineage
    verify / CI pinned-section check — remain green."""

    def test_full_chain_simulation(self, tmp_path: Path):
        lessons_text = LESSONS.read_text(encoding="utf-8")
        stats_text = STATS.read_text(encoding="utf-8")
        before = _pinned_hashes(lessons_text)

        # ── simulate the 21:00 daily-review run writing the stats ledger ──
        stats_text = re.sub(
            r"> 最近更新：.*",
            "> 最近更新：2026-10-16 21:0x 北京时间（21:00 run：canonical "
            "332 市场/196 命中 59.0%；模拟 #425 回归：统计推进只写本文件）",
            stats_text,
            count=1,
        )
        stats_text += (
            "- **2026-10-16 证据（模拟）**：Foo-Bar pick away 0.46 ❌"
            "（中低带 miss 再 +1，只记 stats feed，不动钉住小节）\n"
        )
        (tmp_path / "lesson-stats.md").write_text(stats_text, encoding="utf-8")

        # auto-backup commits the whole memory tree — the repo-side stats
        # file changes but lessons-learned.md must be byte-identical in its
        # pinned sections. Simulate also a NON-pinned daily edit inside
        # lessons-learned.md (#15 shadow 状态核对 is updated daily, unpinned).
        # NOTE: do NOT hardcode a #15 body sentence — the daily run rewrites
        # that section, so a literal anchor drifts stale (as seen 2026-10-24).
        # Instead, dynamically rewrite the first bullet line under the #15
        # heading so the edit always applies regardless of current wording.
        first_bullet = re.search(
            r"(### 15\.[^\n]*shadow[^\n]*\n)((?:(?!\s*#)[^\n]*\n)*?[ \t]*- )",
            lessons_text,
        )
        assert first_bullet, "#15 section must exist with at least one bullet"
        sim_bullet = "- 10/16 批模拟推进：paired 56 对，方向一致继续积累"
        start = first_bullet.end(2)
        line_end = lessons_text.index("\n", start)
        lessons_sim = (
            lessons_text[:start] + sim_bullet + lessons_text[line_end:]
        )
        assert lessons_sim != lessons_text, "unpinned #15 edit must apply"
        (tmp_path / "lessons-learned.md").write_text(
            lessons_sim, encoding="utf-8"
        )

        # ── the CI drift check after the backup commit ──
        after = _pinned_hashes(lessons_sim)
        assert after == before == _backfill_hashes(), (
            "daily stats advance + auto-backup drifted a pinned section "
            "(#425 regression)"
        )

    def test_lineage_verify_stays_green_after_stats_commit(
        self, tmp_path: Path
    ):
        """End-to-end: seed a registry via the backfill script (post-#425
        refs), then advance the stats ledger the way the daily run does;
        `--verify` (the lineage integrity gate) must still PASS because the
        record chain is untouched by stats-file commits."""
        import subprocess
        import sys

        run = lambda *a: subprocess.run(
            [sys.executable, "scripts/backfill_lineage_citations.py",
             "--proposal-id", "evo-20261001-001", *a],
            capture_output=True, text=True, cwd=str(REPO),
        )
        root = tmp_path / "registry"
        seeded = run("--registry-root", str(root))
        assert seeded.returncode == 0, seeded.stderr

        # daily run advances stats (stats file rewritten; lessons-learned
        # untouched) — nothing in the lineage store changes
        stats = STATS.read_text(encoding="utf-8") + "- 模拟追加行\n"
        (tmp_path / "lesson-stats.md").write_text(stats, encoding="utf-8")

        verified = run("--registry-root", str(root), "--verify")
        assert verified.returncode == 0, verified.stdout + verified.stderr
        assert "VERIFY: PASS" in verified.stdout
