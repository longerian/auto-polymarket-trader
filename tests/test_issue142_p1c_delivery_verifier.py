"""Issue #142 P1-C — tests for scripts/verify_daily_delivery.py.

Covers (spec-mandated):
  * all four classes classified distinctly (exit codes + stdout shape);
  * read-only guarantee: the only subprocess ever issued is
    `openclaw cron get <job-id>` (no side-effect subcommand in argv);
  * Asia/Shanghai deterministic timezone boundaries (20:59 vs 21:01,
    date rollover, window close).
No live gateway calls: payloads injected via --fixture-file or a
monkeypatched run_cron_get / subprocess.run.
"""

from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

REPO = Path(__file__).resolve().parents[1]
SCRIPT = REPO / "scripts" / "verify_daily_delivery.py"
TZ = ZoneInfo("Asia/Shanghai")


def _load_module():
    spec = importlib.util.spec_from_file_location("verify_daily_delivery", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses resolution requires registration
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture(scope="module")
def vdd():
    return _load_module()


def _ms(y, m, d, hh, mm, ss=0):
    return int(datetime(y, m, d, hh, mm, ss, tzinfo=TZ).timestamp() * 1000)


def _payload(
    last_run_at_ms,
    last_run_status="ok",
    last_delivery_status="delivered",
    job_id="dec9d961-20b6-496c-881d-d39ebe05606e",
    enabled=True,
):
    return {
        "id": job_id,
        "enabled": enabled,
        "state": {
            "lastRunAtMs": last_run_at_ms,
            "lastRunStatus": last_run_status,
            "lastStatus": last_run_status,
            "lastDeliveryStatus": last_delivery_status,
            "lastDelivered": last_delivery_status == "delivered",
            "consecutiveErrors": 0,
        },
    }


# 2026-09-11 is the reference day (Asia/Shanghai).
D = dict(y=2026, m=9, d=11)
CORE_2100 = _ms(D["y"], D["m"], D["d"], 21, 0)


class TestFourClassesDistinct:
    def test_delivered_silent_noop(self, vdd):
        now = _ms(2026, 9, 11, 21, 40)
        v = vdd.classify(_payload(CORE_2100), now_ms=now, window_minutes=45)
        assert v.classification == "DELIVERED"
        assert v.exit_code == 0

    def test_execution_error_annotated_exit0(self, vdd):
        now = _ms(2026, 9, 11, 21, 40)
        v = vdd.classify(
            _payload(CORE_2100, last_run_status="error", last_delivery_status="not-delivered"),
            now_ms=now,
            window_minutes=45,
        )
        assert v.classification == "EXECUTION_ERROR"
        assert v.exit_code == 0  # native failureAlert owns it

    def test_ok_not_delivered_is_the_anomaly(self, vdd):
        """The 2026-09-01 run-3 class: status=ok but not delivered."""
        now = _ms(2026, 9, 11, 21, 40)
        v = vdd.classify(
            _payload(CORE_2100, last_run_status="ok", last_delivery_status="not-delivered"),
            now_ms=now,
            window_minutes=45,
        )
        assert v.classification == "DELIVERY_ANOMALY"
        assert v.exit_code != 0

    def test_no_occurrence_before_window_noop(self, vdd):
        now = _ms(2026, 9, 11, 20, 30)
        v = vdd.classify(_payload(None), now_ms=now, window_minutes=45)
        assert v.classification == "NO_OCCURRENCE_YET"
        assert v.exit_code == 0
        assert v.reason == "before_window"

    def test_no_occurrence_within_open_window_noop(self, vdd):
        # window open (21:10 < 21:45), yesterday's last occurrence
        yesterday = _ms(2026, 9, 10, 21, 0)
        now = _ms(2026, 9, 11, 21, 10)
        v = vdd.classify(_payload(yesterday), now_ms=now, window_minutes=45)
        assert v.classification == "NO_OCCURRENCE_YET"
        assert v.exit_code == 0

    def test_no_occurrence_after_window_is_anomaly(self, vdd):
        yesterday = _ms(2026, 9, 10, 21, 0)
        now = _ms(2026, 9, 11, 21, 46)
        v = vdd.classify(_payload(yesterday), now_ms=now, window_minutes=45)
        assert v.classification == "DELIVERY_ANOMALY"
        assert v.reason == "no_occurrence_after_window"
        assert v.exit_code != 0

    def test_delivered_via_last_delivered_flag_only(self, vdd):
        """lastDeliveryStatus missing but lastDelivered=true counts as delivered."""
        p = _payload(CORE_2100)
        p["state"]["lastDeliveryStatus"] = None
        p["state"]["lastDelivered"] = True
        now = _ms(2026, 9, 11, 21, 40)
        v = vdd.classify(p, now_ms=now, window_minutes=45)
        assert v.classification == "DELIVERED"

    def test_classes_are_pairwise_distinct_labels(self, vdd):
        now = _ms(2026, 9, 11, 21, 40)
        labels = {
            vdd.classify(_payload(CORE_2100), now_ms=now, window_minutes=45).classification,
            vdd.classify(
                _payload(CORE_2100, last_run_status="error"), now_ms=now, window_minutes=45
            ).classification,
            vdd.classify(
                _payload(CORE_2100, last_delivery_status="not-delivered"),
                now_ms=now,
                window_minutes=45,
            ).classification,
            vdd.classify(_payload(None), now_ms=_ms(2026, 9, 11, 20, 0), window_minutes=45).classification,
        }
        assert labels == {"DELIVERED", "EXECUTION_ERROR", "DELIVERY_ANOMALY", "NO_OCCURRENCE_YET"}


class TestReadOnlyGuarantee:
    def test_cron_get_argv_has_no_side_effect_subcommand(self, vdd):
        argv = vdd.build_cron_get_argv("job-123")
        assert argv[:3] == ["openclaw", "cron", "get"]
        assert argv[3] == "job-123"
        # no update/create/delete/run/set/trigger anywhere in the argv
        forbidden = {"update", "create", "delete", "del", "rm", "run", "set", "trigger", "pause", "resume"}
        assert not forbidden.intersection(argv)

    def test_main_never_invokes_more_than_cron_get(self, vdd, monkeypatch, tmp_path):
        """CLI end-to-end via monkeypatched subprocess.run: capture argv."""
        captured = []

        def fake_run(argv, **kwargs):
            captured.append(list(argv))
            class P:
                returncode = 0
                stdout = json.dumps(_payload(CORE_2100, last_delivery_status="not-delivered"))
                stderr = ""
            return P()

        monkeypatch.setattr(vdd.subprocess, "run", fake_run)
        rc = vdd.main(["--now", str(_ms(2026, 9, 11, 21, 40))])
        assert rc != 0
        assert captured == [["openclaw", "cron", "get", vdd.DEFAULT_JOB_ID]]
        # exactly one subprocess, read-only shape
        assert len(captured) == 1

    def test_module_level_run_cron_get_rejects_nothing_but_is_only_seam(self, vdd, monkeypatch):
        """run_cron_get passes through argv unchanged — the seam itself can't
        smuggle side-effect commands when built via build_cron_get_argv."""
        argv = vdd.build_cron_get_argv("abc")
        seen = {}

        def fake_run(a, **kw):
            seen["argv"] = list(a)
            class P:
                returncode = 0
                stdout = "{}"
                stderr = ""
            return P()

        monkeypatch.setattr(vdd.subprocess, "run", fake_run)
        vdd.run_cron_get(argv)
        assert seen["argv"] == argv


class TestTimezoneBoundaries:
    def test_run_at_2059_is_not_todays_occurrence(self, vdd):
        """A 20:59 misfire belongs to 'before 21:00' — after the window closes
        with no >=21:00 occurrence it becomes an anomaly (job never ran today)."""
        run_2059 = _ms(2026, 9, 11, 20, 59)
        now = _ms(2026, 9, 11, 21, 50)
        v = vdd.classify(
            _payload(run_2059, last_delivery_status="delivered"),
            now_ms=now,
            window_minutes=45,
        )
        assert v.classification == "DELIVERY_ANOMALY"
        assert v.reason == "no_occurrence_after_window"

    def test_run_at_2101_is_todays_occurrence(self, vdd):
        run_2101 = _ms(2026, 9, 11, 21, 1)
        now = _ms(2026, 9, 11, 21, 50)
        v = vdd.classify(_payload(run_2101), now_ms=now, window_minutes=45)
        assert v.classification == "DELIVERED"

    def test_run_at_2101_not_delivered_anomaly(self, vdd):
        run_2101 = _ms(2026, 9, 11, 21, 1)
        now = _ms(2026, 9, 11, 21, 50)
        v = vdd.classify(
            _payload(run_2101, last_delivery_status="not-delivered"),
            now_ms=now,
            window_minutes=45,
        )
        assert v.classification == "DELIVERY_ANOMALY"

    def test_date_rollover_yesterday_delivered_run_is_not_today(self, vdd):
        """Yesterday 21:00 ok+delivered occurrence must not satisfy today."""
        yesterday = _ms(2026, 9, 10, 21, 0)
        now = _ms(2026, 9, 11, 22, 30)
        v = vdd.classify(_payload(yesterday), now_ms=now, window_minutes=45)
        assert v.classification == "DELIVERY_ANOMALY"

    def test_midnight_rollover_still_finds_yesterdays_anomaly(self, vdd):
        """At 00:30 next day, the classification window belongs to the NEW day:
        before its 21:00 → NOOP, even though yesterday's run was not delivered."""
        yesterday_not_delivered = _ms(2026, 9, 11, 21, 5)
        now = _ms(2026, 9, 12, 0, 30)
        v = vdd.classify(
            _payload(yesterday_not_delivered, last_delivery_status="not-delivered"),
            now_ms=now,
            window_minutes=45,
        )
        assert v.classification == "NO_OCCURRENCE_YET"
        assert v.exit_code == 0

    def test_window_boundary_exact_close(self, vdd):
        """At exactly 21:45 (window_end) with no occurrence → anomaly."""
        now = _ms(2026, 9, 11, 21, 45)
        v = vdd.classify(_payload(_ms(2026, 9, 10, 21, 0)), now_ms=now, window_minutes=45)
        assert v.classification == "DELIVERY_ANOMALY"

    def test_one_ms_before_window_close_still_noop(self, vdd):
        now = _ms(2026, 9, 11, 21, 44, 59)
        v = vdd.classify(_payload(_ms(2026, 9, 10, 21, 0)), now_ms=now, window_minutes=45)
        assert v.classification == "NO_OCCURRENCE_YET"
        assert v.exit_code == 0


class TestCliEndToEnd:
    def _fixture(self, tmp_path, payload):
        f = tmp_path / "cron_get.json"
        f.write_text(json.dumps(payload), encoding="utf-8")
        return f

    def _run(self, fixture, now_ms, extra=()):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--fixture-file", str(fixture),
             "--now", str(now_ms), *extra],
            capture_output=True, text=True, timeout=60,
        )

    def test_cli_anomaly_prints_alert_and_json_line_nonzero(self, tmp_path):
        f = self._fixture(
            tmp_path, _payload(CORE_2100, last_delivery_status="not-delivered")
        )
        proc = self._run(f, _ms(2026, 9, 11, 21, 40))
        assert proc.returncode == 3
        assert "DELIVERY ANOMALY" in proc.stdout
        # last stdout line is the compact machine-readable JSON
        machine_line = proc.stdout.strip().splitlines()[-1]
        obj = json.loads(machine_line)
        assert obj["class"] == "DELIVERY_ANOMALY"
        assert obj["issue"] == 142
        assert obj["jobId"] == "dec9d961-20b6-496c-881d-d39ebe05606e"
        assert obj["lastRunStatus"] == "ok"
        assert obj["lastDeliveryStatus"] == "not-delivered"

    def test_cli_delivered_silent_exit0(self, tmp_path):
        f = self._fixture(tmp_path, _payload(CORE_2100))
        proc = self._run(f, _ms(2026, 9, 11, 21, 40))
        assert proc.returncode == 0
        assert "DELIVERY ANOMALY" not in proc.stdout
        assert "class=DELIVERED" in proc.stdout

    def test_cli_execution_error_exit0_annotated(self, tmp_path):
        f = self._fixture(
            tmp_path,
            _payload(CORE_2100, last_run_status="error", last_delivery_status="not-delivered"),
        )
        proc = self._run(f, _ms(2026, 9, 11, 21, 40))
        assert proc.returncode == 0
        assert "EXECUTION_ERROR" in proc.stdout
        # no machine JSON line (that's anomaly-only)
        assert "issue\":142" not in proc.stdout.replace(" ", "")

    def test_cli_before_window_silent_exit0(self, tmp_path):
        f = self._fixture(tmp_path, _payload(None))
        proc = self._run(f, _ms(2026, 9, 11, 15, 0))
        assert proc.returncode == 0
        assert "class=NO_OCCURRENCE_YET" in proc.stdout

    def test_cli_custom_job_id_and_window(self, tmp_path):
        f = self._fixture(tmp_path, _payload(CORE_2100, job_id="other-job"))
        proc = self._run(f, _ms(2026, 9, 11, 22, 5), extra=("--job-id", "other-job", "--window-minutes", "120"))
        assert proc.returncode == 0
        assert "class=DELIVERED" in proc.stdout

    def test_cli_live_mode_missing_binary_fails_clean(self, tmp_path, monkeypatch):
        proc = subprocess.run(
            [sys.executable, str(SCRIPT), "--now", str(_ms(2026, 9, 11, 21, 40)),
             "--openclaw-bin", "/nonexistent/openclaw-definitely-missing"],
            capture_output=True, text=True, timeout=60,
        )
        assert proc.returncode not in (0, 3)  # hard failure, distinct from both outcomes
