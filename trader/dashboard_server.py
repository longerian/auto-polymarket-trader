import json
import logging
import re
import sqlite3
from collections.abc import Callable
from datetime import UTC, datetime
from decimal import InvalidOperation
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlsplit

from pydantic import BaseModel

from trader.dashboard_evolution import (
    load_eval_reports,
    load_experiments,
    load_lessons,
)
from trader.dashboard_football import FootballDashboardStore
from trader.dashboard_judge import load_judge_page
from trader.dashboard_read import DashboardReadStore
from trader.dashboard_shadow import ShadowDashboardStore

_LOGGER = logging.getLogger(__name__)
_WORKFLOW_ROUTE = re.compile(r"^/api/workflows/([^/]+)$")
_ORDER_TIMELINE_ROUTE = re.compile(r"^/api/orders/([^/]*)/timeline$")
_RESEARCH_DETAIL_ROUTE = re.compile(r"^/api/research/([^/]+)$")
_HINDSIGHT_DETAIL_ROUTE = re.compile(r"^/api/hindsight/([^/]+)$")
_MATCH_LIFECYCLE_ROUTE = re.compile(r"^/api/match-lifecycle/([^/]+)$")
_SHADOW_FIXTURE_ROUTE = re.compile(r"^/api/shadow/fixture/([^/]+)$")
_FOOTBALL_OBS_ROUTE = re.compile(r"^/api/football/observation/([0-9]+)$")
_FOOTBALL_FIXTURE_ROUTE = re.compile(r"^/api/football/fixture/(.+)$")
_RESEARCH_PHASEES = frozenset({"T24", "T2"})
_AUTOMATION_KINDS = frozenset({"base", "t2"})
_AUTOMATION_STATUSES = frozenset(
    {"scheduled", "running", "completed", "failed", "missed"}
)
_DATE_FILTER = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_POSITIVE_ASCII_INTEGER = re.compile(r"[1-9][0-9]*")
_REPO_ROOT = Path(__file__).resolve().parent.parent
_STATIC_FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/favicon.svg": ("favicon.svg", "image/svg+xml"),
}


class DashboardHTTPServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        store: DashboardReadStore,
        football_store: FootballDashboardStore | None = None,
        shadow_store: ShadowDashboardStore | None = None,
    ) -> None:
        self.dashboard_store = store
        # Issue #597: optional read-only football warehouse accessor.
        # None (DB missing) degrades the football endpoints to 503
        # instead of taking the whole dashboard down.
        self.football_store = football_store
        # Issue #664: optional read-only shadow-experiment ledger
        # accessor (data/strategy-v2/ledgers.db). None (DB missing)
        # degrades the shadow endpoints to their empty payloads.
        self.shadow_store = shadow_store
        self.dashboard_clock: Callable[[], datetime] = lambda: datetime.now(UTC)
        try:
            super().__init__(server_address, DashboardHandler)
        except BaseException:
            store.close()
            raise

    def server_close(self) -> None:
        try:
            super().server_close()
        finally:
            self.dashboard_store.close()
            if self.football_store is not None:
                self.football_store.close()
            if self.shadow_store is not None:
                self.shadow_store.close()


def _repo_root() -> "Path":
    return Path(__file__).resolve().parents[1]


def _delegation_input_lookup(repo: "Path", task_id: str) -> dict:
    """i556: find the newest delegation-attempt file for a task and return
    its message_path (the envelope prompt = model INPUT). Read-only."""
    import json as _json

    run_id = task_id.rsplit("-t24-", 1)[0] if "-t24-" in task_id else task_id[:17]
    attempts_dir = repo / "runs" / run_id / "delegation-attempts"
    if not attempts_dir.is_dir():
        return {"found": False, "reason": f"attempts dir missing for run {run_id}"}
    best = None
    for path in sorted(attempts_dir.glob(task_id + ".*.json")):
        try:
            doc = _json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        mp = doc.get("message_path") or ""
        if mp and (best is None or str(path) > str(best[0])):
            best = (path, mp, doc.get("session_key"))
    if best is None:
        return {"found": False, "reason": "no attempt with message_path"}
    full = Path(best[1])
    try:
        rel = str(full.resolve().relative_to(repo.resolve()))
    except ValueError:
        return {"found": False, "reason": "message_path outside repo"}
    return {
        "found": True,
        "message_path": str(full),
        "message_path_rel": rel,
        "session_key": best[2],
    }


def _delegation_transcript_lookup(repo: "Path", task_id: str) -> dict:
    """i556: read the specialist agent session transcript for a delegation.

    Same-user read-only sqlite on the polymarket-specialist agent store;
    returns user/assistant messages (and reasoning when persisted).
    """
    BS = chr(92)  # SQL LIKE escape char
    import json as _json
    import sqlite3 as _sq

    info = _delegation_input_lookup(repo, task_id)
    session_key = info.get("session_key") or ""
    if not info.get("found") or not session_key:
        return {"found": False, "reason": info.get("reason", "no session")}
    db = Path.home() / ".openclaw" / "agents" / "polymarket-specialist" / "agent" / "openclaw-agent.sqlite"
    if not db.is_file():
        return {"found": False, "reason": "specialist agent store missing", "session_key": session_key}
    try:
        conn = _sq.connect(f"file:{db}?mode=ro", uri=True, timeout=2.0)
        conn.row_factory = _sq.Row
    except _sq.Error as exc:
        return {"found": False, "reason": f"open failed: {exc}", "session_key": session_key}
    try:
        # run-ids stored lowercase; LIKE is ASCII-case-insensitive
        esc_key = (
            session_key.replace('%', '!%').replace('_', '!_')
        )
        row = conn.execute(
            "SELECT session_key, current_session_id FROM session_nodes"
            " WHERE session_key LIKE ? ESCAPE '!'",
            (esc_key + '%',),
        ).fetchone()
        if row is None:
            return {"found": False, "reason": "session not in store", "session_key": session_key}
        sid = str(row["current_session_id"])
        events = conn.execute(
            "SELECT seq, message_role, event_json, event_zstd FROM transcript_events"
            " WHERE session_id = ? AND message_role IN ('user', 'assistant')"
            " ORDER BY seq",
            (sid,),
        ).fetchall()
    except _sq.Error as exc:
        conn.close()
        return {"found": False, "reason": f"read failed: {exc}", "session_key": session_key}
    finally:
        conn.close()
    messages = []
    for ev in events:
        raw = ev["event_json"] or ""
        if not raw and ev["event_zstd"]:
            try:
                import zstandard as _zstd

                raw = _zstd.decompress(ev["event_zstd"]).decode("utf-8", errors="replace")
            except Exception:
                continue
        try:
            doc = _json.loads(raw)
        except ValueError:
            continue
        msg = doc.get("message") or {}
        content = msg.get("content")
        if isinstance(content, list):
            content = " ".join(
                str(part.get("text", "")) for part in content if isinstance(part, dict)
            )
        messages.append({
            "role": msg.get("role") or ev["message_role"],
            "content": str(content) if content is not None else "",
            "reasoning": (
                str(msg.get("reasoning"))
                if msg.get("reasoning")
                else (str(msg.get("reasoning_content")) if msg.get("reasoning_content") else None)
            ),
            "timestamp": doc.get("timestamp") or "",
        })
    return {"found": True, "session_key": session_key, "messages": messages}


def _hindsight_parse_match(raw: dict) -> dict:
    """i596b: normalize match info across the 3 historical attribution formats."""
    m = raw.get("match")
    decision = raw.get("decision") or {}
    if not isinstance(m, dict):
        m = {}
    if isinstance(raw.get("match"), str):
        m = {"fixture": str(raw["match"])}
    parsed = {
        "fixture": m.get("fixture"),
        "final_score": m.get("final_score") or raw.get("final_score"),
        "winning_outcome": (
            m.get("winning_outcome")
            or raw.get("winning_outcome")
            or decision.get("actual_winning_outcome")
        ),
        "decision_ranking": (
            m.get("decision_ranking")
            or decision.get("ranking")
        ),
        "kickoff_at": m.get("kickoff_at"),
    }
    # i596b: old files may carry no structured score/outcome at all
    # (attribution_class + evidence only). Flag it so the UI says so
    # instead of rendering blank rows as if data were lost.
    parsed["partial"] = not bool(
        parsed["final_score"] or parsed["winning_outcome"]
    )
    return parsed




def _experiment_detail(data_root: "Path", experiment_id: str) -> dict:
    """i556-eval: full experiment detail incl. paired-eval promotion gate."""
    import json as _json

    root = Path(data_root) / "evolution" / "experiments" / experiment_id
    if not root.is_dir():
        return {"found": False, "reason": "experiment dir not found"}
    payload: dict[str, Any] = {"found": True, "experiment_id": experiment_id}
    tracker_dir = Path(data_root) / "evolution" / "experiments" / "tracker"
    tracker = {}
    if tracker_dir.is_dir():
        tp = tracker_dir / (experiment_id + ".json")
        if tp.is_file():
            try:
                tracker = _json.loads(tp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                tracker = {}
    payload["tracker"] = tracker
    paired = root / "paired-eval.json"
    if paired.is_file():
        try:
            payload["paired_eval"] = _json.loads(paired.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            payload["paired_eval"] = None
    # receipts by fingerprint dir
    receipts = {}
    if root.is_dir():
        for rp in sorted(root.glob("receipt*.json")):
            try:
                receipts[rp.name] = _json.loads(rp.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
    if receipts:
        payload["receipts"] = receipts
    return payload


def _eval_report_detail(data_root: "Path", report_id: str) -> dict:
    """i556-eval: full eval report incl. case_results."""
    import json as _json

    root = Path(data_root) / "eval-reports"
    path = root / (report_id + ".json")
    if not path.is_file():
        return {"found": False, "reason": "report file not found"}
    try:
        doc = _json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return {"found": False, "reason": f"unreadable: {exc}"}
    return {"found": True, "report_id": report_id, "report": doc}


def _lesson_events_and_lineage(data_root: "Path") -> dict:
    """i556-lessons: event stream + lineage from the lesson registry."""
    import json as _json

    root = Path(data_root) / "lesson-registry"
    events: list[dict[str, Any]] = []
    ev_path = root / "lesson-events.jsonl"
    if ev_path.is_file():
        for line in ev_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                events.append(_json.loads(line))
            except ValueError:
                continue
    events.reverse()  # newest first
    lineage: list[dict[str, Any]] = []
    lin_path = root / "lineage.jsonl"
    if lin_path.is_file():
        for line in lin_path.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                lineage.append(_json.loads(line))
            except ValueError:
                continue
    return {"events": events[:200], "lineage": lineage[:50]}


class DashboardHandler(BaseHTTPRequestHandler):
    server: DashboardHTTPServer

    def do_GET(self) -> None:
        path = unquote(urlsplit(self.path).path)
        try:
            if path == "/api/meta":
                return self._json(HTTPStatus.OK, self._meta())
            if path == "/api/overview":
                return self._json(
                    HTTPStatus.OK,
                    self.server.dashboard_store.overview(self.server.dashboard_clock()),
                )
            if path == "/api/performance":
                return self._json(
                    HTTPStatus.OK,
                    self.server.dashboard_store.performance(
                        self.server.dashboard_clock()
                    ),
                )
            if path == "/api/performance/paper":
                return self._json(
                    HTTPStatus.OK,
                    self.server.dashboard_store.paper_performance(
                        self.server.dashboard_clock()
                    ),
                )
            if path == "/api/diagnostics":
                return self._json(
                    HTTPStatus.OK,
                    self.server.dashboard_store.diagnostics(
                        self.server.dashboard_clock()
                    ),
                )
            if path == "/api/research":
                # P2-2: _research_page returns (status, payload) or raises
                # ValueError; the single _json call happens here only.
                return self._respond(self._research_page())
            if path == "/api/predictions":
                # i595 pagination: offset/limit via parse_qs (bounded, default 100)
                from urllib.parse import parse_qs
                q = parse_qs(urlsplit(self.path).query)
                offset = self._int_query(q, "offset", 0, minimum=0)
                limit = self._int_query(q, "limit", 100, minimum=1, maximum=200)
                league = (q.get("league") or [None])[0]
                return self._json(
                    HTTPStatus.OK,
                    self.server.dashboard_store.predictions(
                        self.server.dashboard_clock(), offset=offset, limit=limit,
                        league=league if league else None,
                    ),
                )
            if path == "/api/automation":
                return self._respond(self._automation_page())
            if path == "/api/delegations":
                return self._respond(self._delegations_page())
            if path == "/api/cron-gateway":
                from urllib.parse import parse_qs as _pq
                from urllib.parse import urlsplit as _us

                _q = _pq(_us(self.path).query, keep_blank_values=True)
                try:
                    _limit = max(10, min(200, int(_q.get("limit", ["30"])[0])))
                except (TypeError, ValueError):
                    _limit = 30
                _rjob = _q.get("receipts_job", [""])[0] or None
                _rlimit = max(10, min(300, int(_q.get("receipts_limit", ["100"])[0])))
                _roffset = max(0, int(_q.get("receipts_offset", ["0"])[0]))
                store = self.server.dashboard_store
                return self._json(
                    HTTPStatus.OK,
                    store.gateway_cron_page(
                        self.server.dashboard_clock(),
                        limit=_limit,
                        receipts_job=_rjob,
                        receipts_limit=_rlimit,
                        receipts_offset=_roffset,
                    ),
                )
            if path == "/api/cron":
                return self._json(
                    HTTPStatus.OK,
                    self.server.dashboard_store.cron_manifest(
                        self.server.dashboard_clock()
                    ),
                )
            if path == "/api/experiments":
                return self._json(
                    HTTPStatus.OK,
                    self._experiments_page(),
                )
            if path == "/api/eval":
                return self._json(
                    HTTPStatus.OK,
                    self._eval_page(),
                )
            if path == "/api/judge":
                return self._json(HTTPStatus.OK, self._judge_page())
            if path == "/api/football/summary":
                return self._json(
                    HTTPStatus.OK,
                    self._football_summary(),
                )
            if path == "/api/football/fixtures":
                return self._json(
                    HTTPStatus.OK,
                    self._football_fixtures(),
                )
            if path == "/api/shadow/experiments":
                return self._json(
                    HTTPStatus.OK,
                    self._shadow_experiments_page(),
                )
            shadow_fixture_match = _SHADOW_FIXTURE_ROUTE.fullmatch(path)
            if shadow_fixture_match:
                return self._json(
                    HTTPStatus.OK,
                    self._shadow_fixture_page(
                        unquote(shadow_fixture_match.group(1))
                    ),
                )
            if path == "/api/delegation-input":
                from urllib.parse import parse_qs as _pq2
                from urllib.parse import urlsplit as _us2

                _task = (_pq2(_us2(self.path).query).get("task", [""])[0] or "").strip()
                if not _task:
                    return self._json(HTTPStatus.BAD_REQUEST, {"error": "missing_task"})
                result = _delegation_input_lookup(_repo_root(), _task)
                return self._json(HTTPStatus.OK, result)
            if path == "/api/delegation-transcript":
                from urllib.parse import parse_qs as _pq3
                from urllib.parse import urlsplit as _us3

                _task = (_pq3(_us3(self.path).query).get("task", [""])[0] or "").strip()
                if not _task:
                    return self._json(HTTPStatus.BAD_REQUEST, {"error": "missing_task"})
                result = _delegation_transcript_lookup(_repo_root(), _task)
                return self._json(HTTPStatus.OK, result)
            experiment_detail_match = re.fullmatch(
                r"/api/experiment/([A-Za-z0-9_-]+)", path
            )
            if experiment_detail_match:
                return self._json(
                    HTTPStatus.OK,
                    _experiment_detail(self._data_root(), experiment_detail_match.group(1)),
                )
            eval_report_detail_match = re.fullmatch(
                r"/api/eval-report/([A-Za-z0-9._-]+)", path
            )
            if eval_report_detail_match:
                return self._json(
                    HTTPStatus.OK,
                    _eval_report_detail(self._data_root(), eval_report_detail_match.group(1)),
                )
            if path == "/api/lessons":
                return self._respond(self._lessons_page())
            if path == "/api/lesson-events":
                return self._json(
                    HTTPStatus.OK,
                    _lesson_events_and_lineage(self._data_root()),
                )
            if path == "/api/delegation-artifact":
                from urllib.parse import parse_qs
                from urllib.parse import urlsplit as _us
                q = parse_qs(_us(self.path).query, keep_blank_values=True)
                rel = (q.get("path", [""])[0] or "").strip()
                if not rel or ".." in rel or rel.startswith("/"):
                    return self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid_path"})
                base = Path.cwd()
                target = (base / rel).resolve()
                if not str(target).startswith(str(base.resolve())):
                    return self._json(HTTPStatus.BAD_REQUEST, {"error": "invalid_path"})
                if not target.is_file():
                    return self._json(HTTPStatus.NOT_FOUND, {"error": "artifact_not_found"})
                text = target.read_text(encoding="utf-8", errors="replace")
                return self._json(HTTPStatus.OK, {"path": rel, "content": text[:20000]})
            if path == "/api/football/observations":
                return self._json(
                    HTTPStatus.OK,
                    self._football_observations(),
                )
            football_fixture_match = _FOOTBALL_FIXTURE_ROUTE.fullmatch(path)
            if football_fixture_match:
                store = self.server.football_store
                if store is None:
                    return self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "football_unavailable"})
                return self._json(
                    HTTPStatus.OK,
                    store.football_fixture_detail(football_fixture_match.group(1)),
                )
            football_obs_match = _FOOTBALL_OBS_ROUTE.fullmatch(path)
            if football_obs_match:
                store = self.server.football_store
                if store is None:
                    return self._json(HTTPStatus.SERVICE_UNAVAILABLE, {"error": "football_unavailable"})
                return self._json(
                    HTTPStatus.OK,
                    store.football_observation_detail(int(football_obs_match.group(1))),
                )
            lifecycle_match = _MATCH_LIFECYCLE_ROUTE.fullmatch(path)
            if lifecycle_match:
                return self._respond(self._match_lifecycle_page(lifecycle_match.group(1)))
            hindsight_match = _HINDSIGHT_DETAIL_ROUTE.fullmatch(path)
            if hindsight_match:
                return self._json(
                    HTTPStatus.OK,
                    self._hindsight_page(hindsight_match.group(1)),
                )
            research_detail_match = _RESEARCH_DETAIL_ROUTE.fullmatch(path)
            if research_detail_match:
                return self._json(
                    HTTPStatus.OK,
                    self.server.dashboard_store.research_detail(
                        research_detail_match.group(1),
                        self.server.dashboard_clock(),
                    ),
                )
            workflow_match = _WORKFLOW_ROUTE.fullmatch(path)
            if workflow_match:
                return self._json(
                    HTTPStatus.OK,
                    self.server.dashboard_store.workflow(
                        workflow_match.group(1), self.server.dashboard_clock()
                    ),
                )
            order_match = _ORDER_TIMELINE_ROUTE.fullmatch(path)
            if order_match:
                raw_order_id = order_match.group(1)
                if _POSITIVE_ASCII_INTEGER.fullmatch(raw_order_id) is None:
                    return self._json(
                        HTTPStatus.BAD_REQUEST, {"error": "invalid_id"}
                    )
                order_id = int(raw_order_id)
                return self._json(
                    HTTPStatus.OK,
                    self.server.dashboard_store.order_timeline(
                        order_id, self.server.dashboard_clock()
                    ),
                )
        except LookupError:
            return self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
        except (sqlite3.Error, InvalidOperation, ValueError, TypeError):
            return self._json(
                HTTPStatus.SERVICE_UNAVAILABLE,
                {"error": "dashboard_data_unavailable"},
            )
        if path == "/api" or path.startswith("/api/"):
            return self._json(HTTPStatus.NOT_FOUND, {"error": "not_found"})
        return self._static(path)

    def do_POST(self) -> None:
        self._json(
            HTTPStatus.METHOD_NOT_ALLOWED,
            {"error": "method_not_allowed"},
            extra_headers={"Allow": "GET"},
        )

    do_PUT = do_POST
    do_PATCH = do_POST
    do_DELETE = do_POST
    do_OPTIONS = do_POST

    def do_HEAD(self) -> None:
        self._json(
            HTTPStatus.METHOD_NOT_ALLOWED,
            {"error": "method_not_allowed"},
            extra_headers={"Allow": "GET"},
            include_body=False,
        )

    # ---- issue #597: sports data assets (football.db, read-only) ----

    def _football_summary(self) -> dict[str, Any]:
        store = self.server.football_store
        if store is None:
            raise LookupError("football warehouse unavailable")
        return store.football_summary(self.server.dashboard_clock())

    def _football_fixtures(self) -> dict[str, Any]:
        store = self.server.football_store
        if store is None:
            raise LookupError("football warehouse unavailable")
        params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        league = params.get("league", [None])[0]
        limit = self._int_query(
            params, "limit", 20, minimum=1, maximum=200
        )
        offset = self._int_query(params, "offset", 0, minimum=0)
        played_raw = params.get("played", [None])[0]
        played = played_raw == "1" if played_raw is not None else False
        return store.football_fixtures(
            league=league if league else None,
            limit=limit,
            offset=offset,
            played=played,
        )

    def _football_observations(self) -> dict[str, Any]:
        # i597-b: provider observation records (read-only, paginated)
        store = self.server.football_store
        if store is None:
            raise LookupError("football warehouse unavailable")
        params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        provider = params.get("provider", [None])[0]
        limit = self._int_query(
            params, "limit", 50, minimum=1, maximum=200
        )
        offset = self._int_query(params, "offset", 0, minimum=0)
        return store.football_observations(
            provider=provider if provider else None,
            limit=limit,
            offset=offset,
        )

    def _int_query(self, query, key, default, minimum=None, maximum=None):
        try:
            value = int((query.get(key) or [default])[0])
        except (TypeError, ValueError):
            return default
        if minimum is not None and value < minimum:
            return minimum
        if maximum is not None and value > maximum:
            return maximum
        return value

    # ---- issue #664: generic shadow experiments (read-only) ----

    def _shadow_store(self) -> ShadowDashboardStore | None:
        return self.server.shadow_store

    def _shadow_experiments_page(self) -> dict[str, Any]:
        """#664: list + aggregate view over every shadow experiment.

        A missing ledgers.db degrades to ``available: false`` with
        empty collections (the frontend empty state), never an error —
        the shadow layer is additive by contract.
        """
        params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        experiment = (params.get("experiment", [None])[0] or "").strip() or None
        decision_point = (
            params.get("decision_point", [None])[0] or ""
        ).strip() or None
        limit = self._int_query(
            params, "limit", 50, minimum=1, maximum=200
        )
        offset = self._int_query(params, "offset", 0, minimum=0)
        store = self._shadow_store()
        if store is None:
            return {
                "generated_at": self.server.dashboard_clock(),
                "available": False,
                "experiments": [],
                "decisions": [],
                "decisions_total": 0,
                "count": 0,
                "total": 0,
                "offset": offset,
                "limit": limit,
            }
        return store.shadow_experiments(
            self.server.dashboard_clock(),
            experiment=experiment,
            decision_point=decision_point,
            limit=limit,
            offset=offset,
        )

    def _shadow_fixture_page(self, fixture_id: str) -> dict[str, Any]:
        """#664: per-fixture same-match comparison across experiments."""
        store = self._shadow_store()
        if store is None:
            return {"found": False, "fixture_id": fixture_id, "available": False}
        return store.shadow_fixture(fixture_id)

    def _research_page(self) -> tuple[HTTPStatus, dict[str, Any] | object]:
        query = urlsplit(self.path).query
        params = parse_qs(query, keep_blank_values=True)
        phase = params.get("phase", [None])[0]
        date = params.get("date", [None])[0]
        offset_raw = params.get("offset", ["0"])[0]
        limit_raw = params.get("limit", ["50"])[0]
        if phase is not None and phase not in _RESEARCH_PHASEES:
            return HTTPStatus.BAD_REQUEST, {"error": "invalid_phase"}
        if date is not None and _DATE_FILTER.fullmatch(date) is None:
            return HTTPStatus.BAD_REQUEST, {"error": "invalid_date"}
        try:
            offset = int(offset_raw)
            limit = int(limit_raw)
        except ValueError:
            return HTTPStatus.BAD_REQUEST, {"error": "invalid_paging"}
        if offset < 0 or limit < 1 or limit > 200:
            return HTTPStatus.BAD_REQUEST, {"error": "invalid_paging"}
        return HTTPStatus.OK, self.server.dashboard_store.research_page(
            self.server.dashboard_clock(),
            phase=phase,
            date=date,
            offset=offset,
            limit=limit,
        )

    def _automation_page(self) -> tuple[HTTPStatus, dict[str, Any] | object]:
        params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        kind = params.get("kind", [None])[0]
        status = params.get("status", [None])[0]
        offset, limit, error = _parse_paging_params(params)
        if error is not None:
            return HTTPStatus.BAD_REQUEST, {"error": error}
        if kind is not None and kind not in _AUTOMATION_KINDS:
            return HTTPStatus.BAD_REQUEST, {"error": "invalid_kind"}
        if status is not None and status not in _AUTOMATION_STATUSES:
            return HTTPStatus.BAD_REQUEST, {"error": "invalid_status"}
        return HTTPStatus.OK, self.server.dashboard_store.automation_page(
            self.server.dashboard_clock(),
            kind=kind,
            status=status,
            offset=offset,
            limit=limit,
        )

    def _delegations_page(self) -> tuple[HTTPStatus, dict[str, Any] | object]:
        params = parse_qs(urlsplit(self.path).query, keep_blank_values=True)
        offset, limit, error = _parse_paging_params(params)
        if error is not None:
            return HTTPStatus.BAD_REQUEST, {"error": error}
        return HTTPStatus.OK, self.server.dashboard_store.delegations_page(
            self.server.dashboard_clock(),
            offset=offset,
            limit=limit,
        )

    def _experiments_page(self) -> dict[str, Any]:
        page = load_experiments(self._data_root())
        return {
            "generated_at": self.server.dashboard_clock(),
            "experiments": [
                {
                    "experiment_id": row.experiment_id,
                    "proposal_id": row.proposal_id,
                    "status": row.status,
                    "created_at": row.created_at,
                    "closed_at": row.closed_at,
                    "base_version": row.base_version,
                    "shadow_version": row.shadow_version,
                    "summary": row.summary,
                    "conclusion": row.conclusion,
                    "parameter_diff": row.parameter_diff,
                    "resolved_parameters": row.resolved_parameters,
                    "checks": row.checks,
                }
                for row in page.experiments
            ],
            "proposals": list(page.proposals),
            "skipped_sources": list(page.skipped_sources),
        }

    def _eval_page(self) -> dict[str, Any]:
        page = load_eval_reports(self._data_root())
        return {
            "generated_at": self.server.dashboard_clock(),
            "reports": [
                {
                    "report_id": card.report_id,
                    "passed": card.passed,
                    "pass_rate": card.pass_rate,
                    "case_count": card.case_count,
                    "failed_case_count": card.failed_case_count,
                    "trace_count": card.trace_count,
                    "supported_count": card.supported_count,
                    "unsupported_count": card.unsupported_count,
                }
                for card in page.reports
            ],
            "production_report_id": page.production_report_id,
            "production_failed_cases": [
                {
                    "case_id": case.case_id,
                    "category": case.category,
                    "reason": case.reason,
                }
                for case in page.production_failed_cases
            ],
            "skipped_sources": list(page.skipped_sources),
        }

    def _lessons_page(self) -> tuple[HTTPStatus, dict[str, Any]]:
        page = load_lessons(self._data_root(), _REPO_ROOT)
        return (HTTPStatus.OK, {
            "generated_at": self.server.dashboard_clock(),
            "lessons": [
                {
                    "lesson_id": row.lesson_id,
                    "statement": row.statement,
                    "lesson_type": row.lesson_type,
                    "origin": row.origin,
                    "hypothesis": {
                        "metric": row.metric,
                        "direction": row.direction,
                        "min_effect": row.min_effect,
                        "n_min": row.n_min,
                        "population_league": row.population_league,
                        "probability_bucket": list(row.probability_bucket)
                        if row.probability_bucket
                        else None,
                        "revalidate_every_days": row.revalidate_every_days,
                    },
                    "fingerprint": row.fingerprint,
                    "freshness_status": row.freshness_status,
                    "created_at": row.created_at,
                    "expired": row.expired,
                    "last_validation_gate": row.last_validation_gate,
                    "last_validation_at": row.last_validation_at,
                    "inconclusive_attempt_streak": row.inconclusive_attempt_streak,
                    "next_retry_at": row.next_retry_at,
                    "usable_as_evolution_evidence": row.usable_as_evolution_evidence,
                }
                for row in page.lessons
            ],
            "total": page.total,
            "event_count": page.event_count,
            "event_malformed_count": page.event_malformed_count,
            "validations": list(page.validations),
            "parameter_snapshot": dict(page.parameter_snapshot),
            "snapshot_source": page.snapshot_source,
            "snapshot_note": page.snapshot_note,
        })

    def _data_root(self) -> Path:
        # Same resolution as the delegations endpoint (P2 pattern): the
        # explicitly pointed data root, else the conventional data/ beside
        # the database.
        store = self.server.dashboard_store
        root = store._resolve_data_root()
        return Path(root) if root else Path("data")

    def _judge_page(self) -> dict[str, Any]:
        # Issue #551: read-only dual-judge aggregation. bench root lives
        # under the resolved data root; attributions mirror under
        # memory/data-assets/hindsight-gaps when the data/ copy is absent
        # (production layout keeps the mirror as the durable copy).
        data_root = self._data_root()
        bench_root = data_root / "research-bench"
        # R588-P1: judges/ 与 registry 持久副本在 memory/data-assets 镜像（data/research-bench 只有 review/）。
        # 仅生产布局（repo 的 data/）启用镜像回退；测试 tmp data root 不回退以保持隔离。
        if not (bench_root / "judges").is_dir() and data_root == _REPO_ROOT / "data":
            mirror_bench = _REPO_ROOT / "memory" / "data-assets" / "research-bench"
            if (mirror_bench / "judges").is_dir():
                bench_root = mirror_bench
        attributions = data_root / "hindsight-gaps" / "attributions"
        if not attributions.is_dir():
            mirror = (
                _REPO_ROOT / "memory" / "data-assets"
                / "hindsight-gaps" / "attributions"
            )
            if mirror.is_dir():
                attributions = mirror
        page = load_judge_page(
            bench_root,
            conn=self.server.dashboard_store.conn,
            attributions_dir=attributions,
            now_iso=self.server.dashboard_clock().isoformat(),
        )

        def _verdict(v: object) -> dict[str, Any] | None:
            if v is None:
                return None
            return {
                "judge_id": v.judge_id,
                "label": v.label,
                "confidence": v.confidence,
                "rationale": v.rationale,
            }

        return {
            "generated_at": self.server.dashboard_clock(),
            "total_markets": page.total_markets,
            "consistent_count": page.consistent_count,
            "disagreement_count": page.disagreement_count,
            "unadjudicated_human_review_count": (
                page.unadjudicated_human_review_count
            ),
            "warnings": list(page.warnings),
            "sources": dict(page.sources),
            "markets": [
                {
                    "market_id": row.market_id,
                    "status": row.status,
                    "label": row.label,
                    "judge_a": _verdict(row.judge_a),
                    "judge_b": _verdict(row.judge_b),
                    "human_review": row.human_review,
                    "adjudicated": row.adjudicated,
                    "adjudication_note": row.adjudication_note,
                    "attribution_class": row.attribution_class,
                    "attributed_at": row.attributed_at,
                    "case_count": row.case_count,
                }
                for row in page.rows
            ],
        }

    def _match_lifecycle_page(self, market_id: str) -> tuple[HTTPStatus, dict[str, Any]]:
        """i603-lifecycle: single-match full lifecycle timeline (read-only)."""
        import json as _json
        import sqlite3 as _sq

        conn = self.server.dashboard_store.conn
        market_id = unquote(market_id)
        market = conn.execute(
            "SELECT market_id, event_id, league, title, starts_at FROM markets WHERE market_id = ?",
            (market_id,),
        ).fetchone()
        if market is None:
            return (HTTPStatus.NOT_FOUND, {"found": False, "reason": "market not found"})
        payload: dict[str, Any] = {
            "found": True,
            "market": {
                "market_id": market["market_id"],
                "event_id": market["event_id"],
                "league": market["league"],
                "title": market["title"],
                "starts_at": market["starts_at"],
            },
        }
        research: dict[str, Any] = {}
        try:
            for row in conn.execute(
                "SELECT phase, created_at, assessment_json FROM research_runs WHERE market_id = ? ORDER BY created_at DESC, id DESC",
                (market_id,),
            ).fetchall():
                if row["phase"] in research:
                    continue
                try:
                    assess = _json.loads(row["assessment_json"])
                except (ValueError, TypeError):
                    assess = {}
                research[row["phase"]] = {
                    "phase": row["phase"],
                    "researched_at": row["created_at"],
                    "confidence": assess.get("confidence"),
                    "summary": assess.get("summary"),
                    "veto_reasons": assess.get("veto_reasons") or [],
                    "forecast_probabilities": assess.get("forecast_probabilities") or {},
                    "contrary_case": assess.get("contrary_case"),
                    "limitations": assess.get("limitations"),
                }
        except _sq.Error:
            research = {}
        payload["research"] = research
        strategies = []
        try:
            for row in conn.execute(
                "SELECT id, decision_phase, mode, is_baseline, status, created_at, payload_json FROM strategies WHERE market_id = ? ORDER BY created_at",
                (market_id,),
            ).fetchall():
                try:
                    sp = _json.loads(row["payload_json"]) if row["payload_json"] else {}
                except (ValueError, TypeError):
                    sp = {}
                strategies.append({
                    "strategy_id": row["id"],
                    "decision_phase": row["decision_phase"],
                    "mode": row["mode"],
                    "is_baseline": row["is_baseline"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "decision": sp.get("decision") or sp.get("choice") or sp.get("outcome"),
                    "mode": sp.get("mode"),
                    "side": sp.get("side"),
                    "limit_price": sp.get("limit_price"),
                    "excluded_outcome": sp.get("excluded_outcome"),
                    "covered_outcomes": sp.get("covered_outcomes"),
                })
        except _sq.Error:
            strategies = []
        payload["strategies"] = strategies
        executions = []
        try:
            for row in conn.execute(
                "SELECT strategy_id, resolved_at, winning_outcome, decision_hit, decision_return_per_share, execution_status, executed_shares, executed_cost, fee_amount, payout, realized_pnl FROM strategy_results WHERE market_id = ?",
                (market_id,),
            ).fetchall():
                executions.append(dict(row))
        except _sq.Error:
            executions = []
        payload["executions"] = executions
        # paper/live orders via strategy_id join (i603: strategy_results only fills after resolution)
        orders = []
        try:
            strat_ids = [str(x["strategy_id"]) for x in strategies]
            for sid in strat_ids:
                for row in conn.execute(
                    "SELECT id, status, created_at, payload_json FROM orders WHERE strategy_id = ? ORDER BY rowid",
                    (sid,),
                ).fetchall():
                    try:
                        op = _json.loads(row["payload_json"]) if row["payload_json"] else {}
                    except (ValueError, TypeError):
                        op = {}
                    orders.append({
                        "order_id": row["id"],
                        "strategy_id": sid,
                        "status": row["status"],
                        "created_at": row["created_at"],
                        "paper_trading": bool(op.get("paper_trading")),
                        "side": op.get("side"),
                        "price": op.get("price"),
                        "size": op.get("size"),
                    })
        except _sq.Error:
            orders = []
        payload["orders"] = orders

        resolution = None
        try:
            row = conn.execute(
                "SELECT resolved_at, winning_outcome, source FROM market_resolutions WHERE market_id = ?",
                (market_id,),
            ).fetchone()
            if row is not None:
                resolution = dict(row)
        except _sq.Error:
            resolution = None
        payload["resolution"] = resolution
        hindsight = None
        try:
            att_path = self._data_root() / "hindsight-gaps" / "attributions" / (market_id + ".json")
            mirror = Path.home() / ".openclaw" / "workspace" / "memory" / "data-assets" / "hindsight-gaps" / "attributions" / (market_id + ".json")
            src = att_path if att_path.is_file() else (mirror if mirror.is_file() else None)
            if src is not None:
                hindsight = {"source": str(src), "data": _json.loads(src.read_text(encoding="utf-8"))}
        except (OSError, ValueError):
            hindsight = None
        payload["hindsight"] = hindsight
        evolution = []
        try:
            for row in conn.execute(
                "SELECT id, mutation_description, accepted, created_at FROM evolution_events WHERE mutation_description LIKE ? ORDER BY created_at DESC LIMIT 10",
                ("%" + market_id + "%",),
            ).fetchall():
                evolution.append(dict(row))
        except _sq.Error:
            evolution = []
        # i603-v2: 最近一次 T-24/T-2 finalize 的 per-candidate blockers（工作流级错误可见性）
        finalize_blockers = {}
        # #664: 该市场最近一次 finalize 携带的 T-24 确认条件（#658 契约：
        # condition_id / description / severity / evidence_key），供
        # lifecycle T-24 详情与临场终决判定连线展示。
        confirmation_conditions: list[dict[str, str]] | None = None
        try:
            for row in conn.execute(
                "SELECT output_json FROM workflow_stage_attempts WHERE stage IN ('t24_finalized','t2_finalized') AND completed_at > '2026-11-01' ORDER BY completed_at DESC LIMIT 40",
            ).fetchall():
                try:
                    out = _json.loads(row["output_json"]) if row["output_json"] else {}
                except (ValueError, TypeError):
                    continue
                plan = out.get("plan") or {}
                for cand in plan.get("candidates") or []:
                    if str(cand.get("market_id")) != market_id:
                        continue
                    if cand.get("blockers"):
                        finalize_blockers.setdefault("t24" if out.get("operation") == "finalize_t24" else "t2", {
                            "blockers": [str(b) for b in cand.get("blockers") or []],
                            "decision": cand.get("decision"),
                            "research_status": cand.get("research_status"),
                        })
                    if confirmation_conditions is None:
                        raw_conditions = cand.get("confirmation_conditions")
                        if isinstance(raw_conditions, list) and raw_conditions:
                            confirmation_conditions = [
                                {
                                    "condition_id": str(c.get("condition_id") or ""),
                                    "description": str(c.get("description") or ""),
                                    "severity": str(c.get("severity") or "downgrade"),
                                    "evidence_key": str(c.get("evidence_key") or ""),
                                }
                                for c in raw_conditions
                                if isinstance(c, dict)
                            ]
        except _sq.Error:
            finalize_blockers = {}
        payload["finalize_blockers"] = finalize_blockers
        payload["confirmation_conditions"] = confirmation_conditions or []
        # #664: generic shadow-experiment decisions bound to this
        # market — the lifecycle decision-point slot(s) render from
        # this data (every experiment's decision_point discovered from
        # the rows themselves; absent store degrades to an empty list).
        shadow_decisions: list[dict[str, Any]] = []
        shadow_store = self.server.shadow_store
        if shadow_store is not None:
            try:
                shadow_decisions = shadow_store.shadow_decisions_for_market(
                    market_id
                )
            except _sq.Error:
                shadow_decisions = []
        payload["shadow_decisions"] = shadow_decisions
        payload["evolution"] = evolution
        return (HTTPStatus.OK, payload)

    def _hindsight_page(self, market_id: str) -> dict[str, Any]:
        # i596: single-match post-match review (hindsight attribution) — read-only.
        data_root = self._data_root()
        att_dir = data_root / "hindsight-gaps" / "attributions"
        if not att_dir.is_dir():
            mirror = _REPO_ROOT / "memory" / "data-assets" / "hindsight-gaps" / "attributions"
            if mirror.is_dir():
                att_dir = mirror
        payload: dict[str, Any] = {"market_id": market_id, "found": False}
        att_file = att_dir / (market_id + ".json")
        if att_file.is_file():
            try:
                raw = json.loads(att_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                payload["error"] = "unreadable_attribution_file"
                return payload
            payload["found"] = True
            payload["attribution_class"] = raw.get("attribution_class")
            payload["attribution_rationale"] = raw.get("attribution_rationale")
            payload["notes"] = raw.get("notes")
            payload["match"] = _hindsight_parse_match(raw)
            payload["post_match_evidence"] = [
                {
                    "source_name": e.get("post_match_source_name"),
                    "source_type": e.get("post_match_source_type"),
                    "url": e.get("post_match_source_url"),
                    "claim": e.get("post_match_claim"),
                    "published_at": e.get("post_match_published_at"),
                    "reliability_note": e.get("reliability_note"),
                }
                for e in (raw.get("post_match_evidence") or [])
                if isinstance(e, dict)
            ]
            payload["missing_signal_candidates"] = [
                {
                    "signal": c.get("signal") or c.get("name"),
                    "description": c.get("description") or c.get("rationale"),
                }
                for c in (raw.get("missing_signal_candidates") or [])
                if isinstance(c, dict)
            ]
        return payload

    def _meta(self) -> dict[str, Any]:
        row = self.server.dashboard_store.conn.execute(
            "SELECT MAX(version) AS schema_version FROM schema_migrations"
        ).fetchone()
        return {
            "generated_at": self.server.dashboard_clock(),
            "schema_version": row["schema_version"],
            "freshness": "fresh",
        }

    def _respond(
        self, outcome: tuple[HTTPStatus, dict[str, Any] | object]
    ) -> None:
        """Single-response dispatcher for page helpers (P2-2).

        Helpers return (status, payload) instead of writing the response
        themselves, so exactly one _json call happens per request and the
        double-response/BrokenPipe pattern cannot recur.
        """
        status, payload = outcome
        return self._json(status, payload)

    def _json(
        self,
        status: HTTPStatus,
        payload: BaseModel | dict[str, Any],
        *,
        extra_headers: dict[str, str] | None = None,
        include_body: bool = True,
    ) -> None:
        value = (
            payload.model_dump(mode="json")
            if isinstance(payload, BaseModel)
            else payload
        )
        body = json.dumps(
            value,
            ensure_ascii=False,
            separators=(",", ":"),
            default=_json_default,
        ).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cache-Control", "no-store")
        for name, value in (extra_headers or {}).items():
            self.send_header(name, value)
        self.end_headers()
        if include_body:
            self.wfile.write(body)

    def _static(self, path: str) -> None:
        static = _STATIC_FILES.get(path)
        if static is None:
            return self._plain_not_found()
        filename, content_type = static
        try:
            body = (
                resources.files("trader")
                .joinpath("dashboard_static", filename)
                .read_bytes()
            )
        except (FileNotFoundError, IsADirectoryError):
            return self._plain_not_found()
        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        # i556: HTML always revalidate (references versioned asset URLs);
        # versioned static assets cache 1h at the edge.
        if content_type.startswith("text/html"):
            self.send_header("Cache-Control", "no-cache, must-revalidate")
        else:
            self.send_header("Cache-Control", "public, max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def _plain_not_found(self) -> None:
        body = b"not found"
        self.send_response(HTTPStatus.NOT_FOUND)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Content-Security-Policy", "default-src 'self'")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(body)

    def log_request(self, code: int | str = "-", size: int | str = "-") -> None:
        del size
        _LOGGER.info(
            "dashboard_request method=%s path=%s status=%s",
            self.command,
            urlsplit(self.path).path,
            code,
        )

    def log_message(self, format: str, *args: object) -> None:
        del format, args


def create_dashboard_server(
    db_path: Path,
    host: str = "127.0.0.1",
    port: int = 0,
    football_db_path: Path | None = None,
    ledgers_db_path: Path | None = None,
) -> ThreadingHTTPServer:
    if host != "127.0.0.1":
        raise ValueError("dashboard server must bind to the loopback address")
    store = DashboardReadStore.open(Path(db_path))
    # Issue #597: attach the football warehouse read-only when the
    # DB exists; a missing file degrades only the football endpoints.
    football_store = None
    if football_db_path is not None:
        try:
            football_store = FootballDashboardStore.open(Path(football_db_path))
        except FileNotFoundError:
            _LOGGER.warning(
                "football warehouse %s not found; sports-assets "
                "endpoints report unavailable",
                football_db_path,
            )
    # Issue #664: attach the shadow-experiment ledger read-only when
    # the DB exists; a missing file degrades only the shadow endpoints
    # (they serve their empty payloads with available: false).
    shadow_store = None
    if ledgers_db_path is not None:
        try:
            shadow_store = ShadowDashboardStore.open(
                Path(ledgers_db_path), trader_conn=store.conn
            )
        except FileNotFoundError:
            _LOGGER.warning(
                "shadow ledger %s not found; shadow-experiment "
                "endpoints report unavailable",
                ledgers_db_path,
            )
    return DashboardHTTPServer((host, port), store, football_store, shadow_store)


def _parse_paging_params(params: dict[str, list[str]]) -> tuple[int, int, str | None]:
    """Shared offset/limit parsing for the P2 paginated endpoints."""
    offset_raw = params.get("offset", ["0"])[0]
    limit_raw = params.get("limit", ["50"])[0]
    try:
        offset = int(offset_raw)
        limit = int(limit_raw)
    except ValueError:
        return 0, 50, "invalid_paging"
    if offset < 0 or limit < 1 or limit > 200:
        return 0, 50, "invalid_paging"
    return offset, limit, None


def serve_dashboard(
    db_path: Path = Path("data/trader.db"),
    host: str = "127.0.0.1",
    port: int = 8765,
) -> None:
    server = create_dashboard_server(
        db_path,
        host=host,
        port=port,
        # Issue #597: serve the sports-data-assets page from the
        # canonical football warehouse next to trader.db.
        football_db_path=Path("data/football/football.db"),
        # Issue #664: serve the shadow-experiment views from the
        # strategy-v2 shadow ledger next to trader.db.
        ledgers_db_path=Path("data/strategy-v2/ledgers.db"),
    )
    try:
        server.serve_forever()
    finally:
        server.server_close()


def _json_default(value: object) -> str:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    raise TypeError(f"not JSON serializable: {type(value).__name__}")
