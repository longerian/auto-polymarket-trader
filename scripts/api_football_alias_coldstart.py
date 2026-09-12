#!/usr/bin/env python
"""API-Football alias cold-start tooling (issue #126 Phase C).

The ops crons (``api_football_ops.py`` injuries-daily /
lineups-window) skip every fixture with ``skipped_no_alias`` because
ZERO api-football aliases exist. This script BOOTSTRAPS those aliases
with minimal, deterministic, quota-metered requests:

- ``teams`` — one ``/teams?league=&season=`` request per big-five
  league-season fetches the provider's team roster; each provider
  team is matched against canonical warehouse teams by normalized
  name. ONLY exact-normalized or curated-alias matches with a UNIQUE
  candidate are auto-written via ``warehouse.alias_team`` (immutable,
  fail-closed on drift). Ambiguous / unmatched teams go to a review
  report under the DB's directory — NEVER silently guessed.
- ``fixtures`` — one ``/fixtures?date=&league=&season=`` request per
  (kickoff-date, league) pair resolves upcoming canonical fixtures to
  api-football fixture ids using the team aliases + kickoff date +
  competition. Exactly-one candidate + same-UTC-day kickoff ⇒ alias
  written; anything else goes to review. The manual confirmation path
  stays authoritative: ``--api-football-fixture PROVIDER_ID=
  CANONICAL_ID`` (same format as football_ingest.py).

Quota discipline: EVERY real request checks-and-reserves against the
shared QuotaLedger (100/day UTC) BEFORE network traffic, plus a
script-enforced daily cap (:data:`COLDSTART_DAILY_CAP`) and a tier
limit per invocation. A run that would exceed the remaining budget
stops cleanly and reports; ``--dry-run`` performs no writes and no
network, printing the planned matching (quota cost estimate only).

NOT wired into any cron. Running against production is an explicit
user-approved step after PR review (issue #126 Phase C contract).
"""

from __future__ import annotations

import argparse
import json
import sys
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from football_ingest import _load_env_local_key  # noqa: E402

from trader.football.providers.api_football import (  # noqa: E402
    API_FOOTBALL_URL,
    ApiFootballQuotaExhaustedError,
    ApiFootballSecretMissingError,
    QuotaLedger,
    api_football_fetch,
    default_quota_ledger_path,
    parse_api_football_payload,
    resolve_api_key,
    utc_today,
)
from trader.football.timeutil import canonical_utc  # noqa: E402
from trader.football.warehouse import FootballWarehouse  # noqa: E402

PROVIDER = "api-football"

#: canonical competition id -> api-football league id (v3, add-only).
BIG_FIVE_LEAGUE_IDS: dict[str, int] = {
    "eng.1": 39,   # Premier League
    "ger.1": 78,   # Bundesliga
    "esp.1": 140,  # La Liga
    "ita.1": 135,  # Serie A
    "fra.1": 61,   # Ligue 1
}

#: Script-enforced daily ceiling for cold-start requests — far below
#: the ledger's 100/day so a cold-start can never eat the ops budget.
COLDSTART_DAILY_CAP = 20

#: Max requests per single invocation (tier budget).
COLDSTART_TIER_LIMIT = 12

#: Confidence bar: ONLY curated alias-table or exact normalized-name
#: matches with exactly one candidate auto-write. Everything else is
#: review material. (No fuzzy auto-writes, ever.)
CONFIDENCE_AUTO = "auto_exact"
CONFIDENCE_REVIEW = "review"


# -- name normalization ------------------------------------------------------


def normalize_name(name: str) -> str:
    """lowercase, strip accents/diacritics/punctuation, collapse ws."""
    text = unicodedata.normalize("NFKD", name or "")
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower()
    # keep alphanumerics + spaces; drop punctuation (F.C., C.F., dots)
    text = "".join(ch if ch.isalnum() or ch == " " else " " for ch in text)
    return " ".join(text.split())


#: Curated equivalence groups: every normalized variant in a group
#: aliases to the same team. Add-only; NEVER remove a variant once a
#: cold-start run has written aliases derived from it.
ALIAS_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"manchester united", "man utd", "man united",
               "manchester utd"}),
    frozenset({"manchester city", "man city"}),
    frozenset({"newcastle united", "newcastle", "newcastle utd"}),
    frozenset({"tottenham hotspur", "tottenham", "spurs"}),
    frozenset({"wolverhampton wanderers", "wolves",
               "wolverhampton"}),
    frozenset({"brighton and hove albion", "brighton",
               "brighton hove albion"}),
    frozenset({"west ham united", "west ham"}),
    frozenset({"leicester city", "leicester"}),
    frozenset({"internazionale", "inter", "inter milan"}),
    frozenset({"ac milan", "milan"}),
    frozenset({"as roma", "roma"}),
    frozenset({"ss lazio", "lazio"}),
    frozenset({"atalanta bc", "atalanta"}),
    frozenset({"hellas verona", "verona"}),
    frozenset({"juventus", "juve"}),
    frozenset({"ssc napoli", "napoli"}),
    frozenset({"paris saint germain", "psg", "paris sg"}),
    frozenset({"olympique lyonnais", "lyon"}),
    frozenset({"olympique de marseille", "olympique marseille",
               "marseille"}),
    frozenset({"as monaco", "monaco"}),
    frozenset({"lille osc", "lille"}),
    frozenset({"rc lens", "lens"}),
    frozenset({"stade rennais fc", "rennes"}),
    frozenset({"stade brestois 29", "stade brestois", "brest"}),
    frozenset({"saint etienne", "st etienne",
               "as saint etienne"}),
    frozenset({"fc nantes", "nantes"}),
    frozenset({"stade de reims", "reims"}),
    frozenset({"borussia dortmund", "dortmund"}),
    frozenset({"sc freiburg", "freiburg"}),
    frozenset({"vfl wolfsburg", "wolfsburg"}),
    frozenset({"fsv mainz 05", "mainz 05", "mainz"}),
    frozenset({"1899 hoffenheim", "tsg hoffenheim", "hoffenheim"}),
    frozenset({"fc augsburg", "augsburg"}),
    frozenset({"vfl bochum", "bochum"}),
    frozenset({"1 fc heidenheim", "fc heidenheim", "heidenheim"}),
    frozenset({"fc st pauli", "st pauli"}),
    frozenset({"sv elversberg", "elversberg"}),
    frozenset({"borussia monchengladbach", "monchengladbach",
               "gladbach", "m gladbach", "mgladbach"}),
    frozenset({"bayer 04 leverkusen", "bayer leverkusen",
               "leverkusen"}),
    frozenset({"eintracht frankfurt", "frankfurt",
               "ein frankfurt", "e frankfurt"}),
    frozenset({"fc bayern munchen", "bayern munchen", "bayern",
               "bayern munich"}),
    frozenset({"rb leipzig", "leipzig"}),
    frozenset({"vfb stuttgart", "stuttgart"}),
    frozenset({"sv werder bremen", "werder bremen", "bremen"}),
    frozenset({"fc schalke 04", "schalke 04", "schalke"}),
    frozenset({"hertha bsc", "hertha berlin", "hertha"}),
    frozenset({"1 fc koln", "koln", "fc koln"}),
    frozenset({"real madrid", "madrid"}),
    frozenset({"atletico de madrid", "atletico madrid",
               "atletico", "ath madrid"}),
    frozenset({"athletic club", "athletic bilbao", "athletic",
               "ath bilbao"}),
    frozenset({"real betis balompie", "real betis", "betis"}),
    frozenset({"rcd espanyol", "espanyol", "espanol"}),
    frozenset({"celta de vigo", "celta vigo", "celta"}),
    frozenset({"rayo vallecano", "rayo"}),
    frozenset({"ud las palmas", "las palmas"}),
    frozenset({"real sociedad", "sociedad"}),
    frozenset({"valencia cf", "valencia"}),
    frozenset({"villarreal cf", "villarreal", "villareal"}),
    frozenset({"sevilla fc", "sevilla"}),
    frozenset({"girona fc", "girona"}),
    frozenset({"getafe cf", "getafe"}),
    frozenset({"ca osasuna", "osasuna"}),
    frozenset({"rd mallorca", "mallorca"}),
    frozenset({"deportivo alaves", "alaves"}),
    frozenset({"nottingham forest", "nottingham",
               "nott m forest", "nottm forest"}),
    frozenset({"sporting gijon", "sporting de gijon", "sp gijon"}),
)

_ALIAS_INDEX: dict[str, frozenset[str]] = {}
for _group in ALIAS_GROUPS:
    for _variant in _group:
        _ALIAS_INDEX.setdefault(_variant, _group)

# P2-1 fail-fast: groups must be pairwise disjoint. Two groups
# sharing a variant would silently split one club's equivalence set
# (setdefault keeps only the first group), degrading matches into
# review for no visible reason. Static table -- validate at import so
# any future overlap edit crashes loudly (tests and CLI alike)
# instead of misbehaving.
_seen_variants: dict[str, int] = {}
for _i, _group in enumerate(ALIAS_GROUPS):
    for _variant in _group:
        if _variant in _seen_variants:
            raise RuntimeError(
                f"ALIAS_GROUPS overlap on {_variant!r} "
                f"(groups #{_seen_variants[_variant]} and #{_i}); "
                "merge them into one group"
            )
        _seen_variants[_variant] = _i


def alias_key(name: str) -> str | None:
    """Canonical equivalence-group key for a normalized name, if any."""
    group = _ALIAS_INDEX.get(normalize_name(name))
    return min(group) if group else None


@dataclass
class TeamCandidate:
    canonical_team_id: str
    name: str
    score: int  # 100 == at/above the auto bar


def _score_match(provider_name: str, canonical_name: str) -> int:
    """Deterministic score: 100 iff names normalize equal OR share a
    curated alias group; anything else is 0 (below the auto bar — we
    deliberately do NOT auto-write fuzzy/substring matches)."""
    pn, cn = normalize_name(provider_name), normalize_name(canonical_name)
    if not pn or not cn:
        return 0
    if pn == cn:
        return 100
    pa, ca = alias_key(pn), alias_key(cn)
    if pa is not None and pa == ca:
        return 100
    return 0


def match_team(
    provider_name: str, canonical_teams: list[tuple[str, str]]
) -> tuple[str | None, list[TeamCandidate]]:
    """Return (auto-writable canonical id or None, top candidates).

    Auto bar: exactly ONE canonical team scores 100. Ties at 100 are
    ambiguity; zero 100s ⇒ unmatched. Both return ``None`` — never a
    silent guess; the caller routes both to the review report.
    """
    scored = [
        TeamCandidate(cid, cname, _score_match(provider_name, cname))
        for cid, cname in canonical_teams
        if _score_match(provider_name, cname) > 0
    ]
    top = [c for c in scored if c.score == 100]
    if len(top) == 1:
        return top[0].canonical_team_id, scored
    return None, scored


# -- summaries ---------------------------------------------------------------


@dataclass
class ColdstartSummary:
    command: str
    dry_run: bool = False
    requests_planned: int = 0
    requests_made: int = 0
    auto_written: int = 0
    already_aliased: int = 0
    review_ambiguous: int = 0
    review_unmatched: int = 0
    fixtures_resolved: int = 0
    fixtures_review: int = 0
    skipped_budget: int = 0
    quota_used_start: int = 0
    quota_used_end: int = 0
    status: str = "ok"
    report_path: str | None = None

    def summary_line(self) -> str:
        return (
            f"{self.command}: status={self.status} dry_run={self.dry_run} "
            f"requests_planned={self.requests_planned} "
            f"requests_made={self.requests_made} "
            f"auto_written={self.auto_written} "
            f"already_aliased={self.already_aliased} "
            f"review_ambiguous={self.review_ambiguous} "
            f"review_unmatched={self.review_unmatched} "
            f"fixtures_resolved={self.fixtures_resolved} "
            f"fixtures_review={self.fixtures_review} "
            f"skipped_budget={self.skipped_budget} "
            f"quota_used_today={self.quota_used_end} "
            f"report={self.report_path}"
        )


def _default_season_label(now: str) -> str:
    """Derive the season label from `now` (review P3-2): European
    seasons start in July, so month>=7 is the season-start year,
    else the previous year. '2026-09-12' -> '2026-27' (never a
    stale hardcoded default that would silently burn quota on the
    wrong season)."""
    dt = datetime.fromisoformat(canonical_utc(now))
    start = dt.year if dt.month >= 7 else dt.year - 1
    return f"{start}-{str(start + 1)[2:]}"


def _season_to_api(season_label: str) -> int:
    """'2025-26' -> 2025 (api-football season = starting year)."""
    return int(season_label.split("-")[0])


def teams_url(league_id: int, season: int) -> str:
    return f"{API_FOOTBALL_URL}/teams?league={league_id}&season={season}"


def fixtures_by_date_url(date: str, league_id: int, season: int) -> str:
    return (
        f"{API_FOOTBALL_URL}/fixtures?date={date}"
        f"&league={league_id}&season={season}"
    )


def load_canonical_teams(warehouse) -> list[tuple[str, str]]:
    rows = warehouse.conn.execute(
        "SELECT canonical_team_id, name FROM teams ORDER BY canonical_team_id"
    ).fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


def load_canonical_teams_by_competition(
    warehouse, competition_id: str
) -> list[tuple[str, str]]:
    """Distinct teams appearing in fixtures of one competition."""
    rows = warehouse.conn.execute(
        """
        SELECT DISTINCT t.canonical_team_id, t.name
        FROM teams t
        JOIN fixtures f
          ON t.canonical_team_id IN (f.home_team_id, f.away_team_id)
        WHERE f.competition_id = ?
        ORDER BY t.canonical_team_id
        """,
        (competition_id,),
    ).fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


def _write_review_report(
    report_path: Path,
    *,
    command: str,
    generated_at: str,
    team_review: list[dict],
    fixture_review: list[dict],
) -> None:
    payload = {
        "command": command,
        "generated_at": canonical_utc(generated_at),
        "instructions": (
            "Review each entry; confirm by re-running "
            "scripts/api_football_alias_coldstart.py with "
            "--team-alias PROVIDER_TEAM_ID=CANONICAL_TEAM_ID (or "
            "--api-football-fixture PROVIDER_ID=CANONICAL_ID for "
            "fixtures). Manual confirmation stays authoritative."
        ),
        "teams": team_review,
        "fixtures": fixture_review,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False),
        encoding="utf-8",
    )
    # companion markdown for human review
    md = report_path.with_suffix(".md")
    lines = [
        f"# api-football alias cold-start review ({command})",
        "",
        f"generated_at: {payload['generated_at']}",
        "",
    ]
    if team_review:
        lines += ["## Teams needing human confirmation", ""]
        for item in team_review:
            lines.append(
                f"- {item['provider_team_id']} "
                f"({item['provider_name']!r}) -> ? | "
                f"reason={item['reason']} "
                f"candidates={item['candidates']}"
            )
        lines.append("")
    if fixture_review:
        lines += ["## Fixtures needing human confirmation", ""]
        for item in fixture_review:
            lines.append(
                f"- {item.get('canonical_fixture_id')} "
                f"reason={item['reason']} detail={item.get('detail')}"
            )
    md.write_text("\n".join(lines), encoding="utf-8")


# -- teams cold start ---------------------------------------------------------


def _default_coldstart_ledger_path(ledger: QuotaLedger) -> Path:
    """Sibling file next to the shared ledger — cold-start's OWN
    daily spend counter, so COLDSTART_DAILY_CAP is not eaten by the
    ops crons' usage of the shared 100/day ledger (review P1-1).

    NOTE (review r2 P3-3): the own cap is keyed to the shared
    ledger's PATH — ops and this script must point --quota-ledger-
    path at the same file (the default does) or the own-cap splits
    per file. """
    return Path(ledger.path).parent / "api_football_coldstart_quota.json"


def _remaining_budget(
    ledger: QuotaLedger,
    coldstart_ledger: QuotaLedger,
    daily_cap: int,
) -> int:
    """Effective remaining requests for THIS run: bounded by the
    shared provider ledger (100/day hard), the cold-start's own
    daily cap (counts ONLY cold-start requests), and the tier limit
    (applied by the caller)."""
    shared_remaining = ledger.limit - ledger.used_today()
    own_remaining = daily_cap - coldstart_ledger.used_today()
    return min(shared_remaining, own_remaining)


def _coldstart_fetch(
    url: str,
    *,
    api_key: str,
    ledger: QuotaLedger,
    coldstart_ledger: QuotaLedger,
    fetch=None,
) -> bytes:
    """Reserve on BOTH ledgers before network.

    Review r2 P2-1: the shared ledger is re-checked BEFORE the own
    reserve, so a shared-exhausted day burns at most ONE own slot
    (the TOCTOU window between check and reserve), never one per
    planned request; runners additionally break on exhaustion."""
    if ledger.used_today() >= ledger.limit:
        raise ApiFootballQuotaExhaustedError(
            "shared api-football quota exhausted (pre-check)"
        )
    coldstart_ledger.reserve()
    try:
        return api_football_fetch(
            url, api_key=api_key, ledger=ledger, fetch=fetch
        )
    except ApiFootballQuotaExhaustedError:
        # shared reserve failed after own was spent — burn that own
        # slot conservatively (over-count, never under-count) but do
        # not let the caller loop on to repeat the pattern.
        raise


def run_teams_coldstart(
    warehouse,
    *,
    now: str,
    api_key: str | None,
    ledger: QuotaLedger,
    season_label: str | None = None,
    dry_run: bool = False,
    report_dir: Path | None = None,
    fetch=None,
    tier_limit: int = COLDSTART_TIER_LIMIT,
    daily_cap: int = COLDSTART_DAILY_CAP,
    scope: dict[str, int] | None = None,
) -> ColdstartSummary:
    summary = ColdstartSummary(command="teams", dry_run=dry_run)
    leagues = dict(scope or BIG_FIVE_LEAGUE_IDS)
    season_label = season_label or _default_season_label(now)
    season = _season_to_api(season_label)

    plan: list[tuple[str, int, list[tuple[str, str]]]] = []
    for comp_id, league_id in sorted(leagues.items()):
        canonical = load_canonical_teams_by_competition(
            warehouse, comp_id
        )
        plan.append((comp_id, league_id, canonical))
    summary.requests_planned = len(plan)

    summary.quota_used_start = ledger.used_today()

    if dry_run:
        # NO network, NO writes: print the planned matching from
        # LOCAL data only (provider names are unknown without a
        # fetch, so the dry run reports per-league roster sizes).
        summary.status = "dry-run"
        for comp_id, league_id, canonical in plan:
            print(
                f"[dry-run] {comp_id} -> league={league_id} "
                f"season={season} canonical_teams={len(canonical)} "
                "requests=1 (/teams?league=&season=)"
            )
        print(
            f"[dry-run] planned_requests={summary.requests_planned} "
            f"quota_used_today={summary.quota_used_start} "
            f"tier_limit={tier_limit} daily_cap={daily_cap}"
        )
        return summary

    if api_key is None:
        summary.status = "unavailable:api-key-missing"
        return summary

    # review r2 P3-1: own ledger constructed AFTER the dry-run early
    # return so a dry-run has zero filesystem side effects.
    coldstart_ledger = QuotaLedger(
        _default_coldstart_ledger_path(ledger), limit=daily_cap, now=now
    )

    remaining = _remaining_budget(ledger, coldstart_ledger, daily_cap)
    if summary.requests_planned > min(remaining, tier_limit):
        # Fail-closed budget precheck: a run that cannot complete
        # within the remaining budget fetches nothing at all.
        summary.status = "skipped:insufficient-budget"
        summary.skipped_budget = summary.requests_planned
        print(
            f"teams: needs {summary.requests_planned} requests but only "
            f"{max(0, remaining)} remain under (daily_cap={daily_cap}, "
            f"tier_limit={tier_limit}); refusing to spend partially"
        )
        return summary

    team_review: list[dict] = []
    for comp_id, league_id, canonical in plan:
        url = teams_url(league_id, season)
        try:
            payload = _coldstart_fetch(
                url,
                api_key=api_key,
                ledger=ledger,
                coldstart_ledger=coldstart_ledger,
                fetch=fetch,
            )
        except ApiFootballQuotaExhaustedError:
            # review r2 P2-1: break, never continue — each retry of a
            # shared-exhausted day would burn one own-ledger slot for
            # zero requests.
            summary.skipped_budget += 1
            break
        summary.requests_made += 1
        envelope = parse_api_football_payload(payload)
        for item in envelope["response"]:
            team = (item or {}).get("team") or {}
            pid, pname = team.get("id"), team.get("name")
            if pid is None or not pname:
                continue
            pid = str(pid)
            existing = warehouse.resolve_team(PROVIDER, pid)
            if existing is not None:
                # idempotent: alias already exists (and alias_team
                # itself is immutable / drift-fail-closed)
                summary.already_aliased += 1
                continue
            match, candidates = match_team(str(pname), canonical)
            if match is not None:
                warehouse.alias_team(PROVIDER, pid, match)
                summary.auto_written += 1
            elif candidates:
                summary.review_ambiguous += 1
                team_review.append(
                    {
                        "provider_team_id": pid,
                        "provider_name": str(pname),
                        "reason": "ambiguous",
                        "candidates": [
                            {"canonical_team_id": c.canonical_team_id,
                             "name": c.name}
                            for c in candidates
                        ],
                        "competition_id": comp_id,
                    }
                )
            else:
                summary.review_unmatched += 1
                team_review.append(
                    {
                        "provider_team_id": pid,
                        "provider_name": str(pname),
                        "reason": "unmatched",
                        "candidates": [],
                        "competition_id": comp_id,
                    }
                )

    summary.quota_used_end = ledger.used_today()
    if summary.skipped_budget and summary.requests_made < summary.requests_planned:
        # P2-5: mid-run quota exhaustion is visible in status, not
        # just counters (a silent "ok" with half the plan unfetched
        # hides the TOCTOU window between precheck and reserves).
        summary.status = "partial:quota-exhausted"
    report_dir = report_dir or Path("data/football")
    _stamp = canonical_utc(now).replace("-", "").replace(":", "")
    report_path = (
        report_dir
        / f"api_football_alias_coldstart_teams_{_stamp[:15]}Z.json"
    )
    _write_review_report(
        report_path,
        command="teams",
        generated_at=now,
        team_review=team_review,
        fixture_review=[],
    )
    summary.report_path = str(report_path)
    return summary


# -- fixture alias resolution --------------------------------------------------


def _match_fixtures(
    *,
    canonical_fixture: dict,
    provider_fixtures: list[dict],
    resolve_provider_team,
) -> tuple[str | None, str]:
    """Deterministic (provider_fixture_id, reason) for one canonical
    fixture against one date+league payload.

    Candidate = provider fixture whose HOME and AWAY provider team
    ids both alias to the canonical home/away team ids AND whose
    kickoff (UTC date) equals the canonical fixture's kickoff UTC
    date (P2-2: a stale rescheduled entry in the provider payload
    must never become an immutable alias). Exactly one candidate
    wins; zero or many go to review (never a guess)."""
    want_home = canonical_fixture["home_team_id"]
    want_away = canonical_fixture["away_team_id"]
    want_date = canonical_utc(canonical_fixture["kickoff_at"])[:10]
    candidates = []
    for pf in provider_fixtures:
        teams = pf.get("teams") or {}
        p_home = (teams.get("home") or {}).get("id")
        p_away = (teams.get("away") or {}).get("id")
        if p_home is None or p_away is None:
            continue
        p_date = ((pf.get("fixture") or {}).get("date") or "")
        try:
            if canonical_utc(p_date)[:10] != want_date:
                continue
        except ValueError:
            continue  # missing/naive provider date: never a candidate
        if (
            resolve_provider_team(str(p_home)) == want_home
            and resolve_provider_team(str(p_away)) == want_away
        ):
            fid = (pf.get("fixture") or {}).get("id")
            if fid is not None:
                candidates.append(str(fid))
    if len(candidates) == 1:
        return candidates[0], "matched"
    if not candidates:
        return None, "no-team-pair-candidate"
    return None, "ambiguous-multiple-candidates"


def run_fixtures_coldstart(
    warehouse,
    *,
    now: str,
    api_key: str | None,
    ledger: QuotaLedger,
    season_label: str | None = None,
    window_days: int = 7,
    dry_run: bool = False,
    report_dir: Path | None = None,
    fetch=None,
    tier_limit: int = COLDSTART_TIER_LIMIT,
    daily_cap: int = COLDSTART_DAILY_CAP,
    scope: dict[str, int] | None = None,
) -> ColdstartSummary:
    summary = ColdstartSummary(command="fixtures", dry_run=dry_run)
    leagues = dict(scope or BIG_FIVE_LEAGUE_IDS)
    season_label = season_label or _default_season_label(now)
    season = _season_to_api(season_label)

    start = datetime.fromisoformat(canonical_utc(now))
    horizon = start + timedelta(days=window_days)
    placeholders = ",".join("?" for _ in leagues)
    rows = warehouse.conn.execute(
        f"""
        SELECT canonical_fixture_id, competition_id, kickoff_at,
               home_team_id, away_team_id
        FROM fixtures
        WHERE kickoff_at > ? AND kickoff_at <= ?
          AND competition_id IN ({placeholders})
        ORDER BY kickoff_at ASC
        """,
        (
            canonical_utc(now),
            canonical_utc(horizon.isoformat()),
            *sorted(leagues),
        ),
    ).fetchall()

    already = {
        row[0]
        for row in warehouse.conn.execute(
            "SELECT canonical_fixture_id FROM fixture_aliases "
            "WHERE provider = ?",
            (PROVIDER,),
        ).fetchall()
    }
    needed_by_request: dict[tuple[str, int], list[dict]] = {}
    for r in rows:
        if r[0] in already:
            continue  # idempotent: already resolved in an earlier run
        fixture = {
            "canonical_fixture_id": r[0],
            "competition_id": r[1],
            "kickoff_at": r[2],
            "home_team_id": r[3],
            "away_team_id": r[4],
        }
        date = canonical_utc(r[2])[:10]  # kickoff UTC date = query date
        needed_by_request.setdefault(
            (date, leagues[r[1]]), []
        ).append(fixture)
    summary.requests_planned = len(needed_by_request)
    summary.quota_used_start = ledger.used_today()

    if dry_run:
        summary.status = "dry-run"
        for (date, league_id), fixtures in sorted(
            needed_by_request.items()
        ):
            print(
                f"[dry-run] fixtures?date={date}&league={league_id}"
                f"&season={season} canonical_fixtures={len(fixtures)} "
                "requests=1"
            )
        print(
            f"[dry-run] planned_requests={summary.requests_planned} "
            f"quota_used_today={summary.quota_used_start} "
            f"tier_limit={tier_limit} daily_cap={daily_cap}"
        )
        return summary

    if api_key is None:
        summary.status = "unavailable:api-key-missing"
        return summary

    # review r2 P3-1: own ledger constructed AFTER the dry-run early
    # return so a dry-run has zero filesystem side effects.
    coldstart_ledger = QuotaLedger(
        _default_coldstart_ledger_path(ledger), limit=daily_cap, now=now
    )

    remaining = _remaining_budget(ledger, coldstart_ledger, daily_cap)
    if summary.requests_planned > min(remaining, tier_limit):
        summary.status = "skipped:insufficient-budget"
        summary.skipped_budget = summary.requests_planned
        print(
            f"fixtures: needs {summary.requests_planned} requests but "
            f"only {max(0, remaining)} remain under "
            f"(daily_cap={daily_cap}, tier_limit={tier_limit}); "
            "refusing to spend partially"
        )
        return summary

    def resolve_provider_team(pid: str) -> str | None:
        return warehouse.resolve_team(PROVIDER, pid)

    fixture_review: list[dict] = []
    for (date, league_id), fixtures in sorted(
        needed_by_request.items()
    ):
        url = fixtures_by_date_url(date, league_id, season)
        try:
            payload = _coldstart_fetch(
                url,
                api_key=api_key,
                ledger=ledger,
                coldstart_ledger=coldstart_ledger,
                fetch=fetch,
            )
        except ApiFootballQuotaExhaustedError:
            # review r2 P2-1: see run_teams_coldstart.
            summary.skipped_budget += len(fixtures)
            break
        summary.requests_made += 1
        envelope = parse_api_football_payload(payload)
        provider_fixtures = [
            item for item in envelope["response"]
            if isinstance(item, dict)
        ]
        for fixture in fixtures:
            pid, reason = _match_fixtures(
                canonical_fixture=fixture,
                provider_fixtures=provider_fixtures,
                resolve_provider_team=resolve_provider_team,
            )
            if pid is not None:
                warehouse.alias_fixture(
                    PROVIDER, pid, fixture["canonical_fixture_id"]
                )
                summary.fixtures_resolved += 1
            else:
                summary.fixtures_review += 1
                fixture_review.append(
                    {
                        "canonical_fixture_id": fixture[
                            "canonical_fixture_id"
                        ],
                        "kickoff_at": fixture["kickoff_at"],
                        "competition_id": fixture["competition_id"],
                        "reason": reason,
                        "detail": (
                            f"date={date} league={league_id} "
                            f"payload_rows={len(provider_fixtures)}"
                        ),
                    }
                )

    summary.quota_used_end = ledger.used_today()
    if summary.skipped_budget and summary.requests_made < summary.requests_planned:
        # P2-5: see run_teams_coldstart.
        summary.status = "partial:quota-exhausted"
    report_dir = report_dir or Path("data/football")
    _stamp = canonical_utc(now).replace("-", "").replace(":", "")
    report_path = (
        report_dir
        / f"api_football_alias_coldstart_fixtures_{_stamp[:15]}Z.json"
    )
    _write_review_report(
        report_path,
        command="fixtures",
        generated_at=now,
        team_review=[],
        fixture_review=fixture_review,
    )
    summary.report_path = str(report_path)
    return summary


# -- CLI ------------------------------------------------------------------------


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="api_football_alias_coldstart.py", description=__doc__
    )
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("teams", "fixtures"):
        p = sub.add_parser(name)
        p.add_argument(
            "--db", default=None,
            help="football.db path (default "
            "AUTO_POLYMARKET_FOOTBALL_DB_PATH or "
            "data/football/football.db)",
        )
        p.add_argument(
            "--season", default=None,
            help="season label e.g. 2025-26 (default: derived from "
            "--now; api season = start year)",
        )
        p.add_argument(
            "--now", default=None,
            help="override the clock (ISO timestamp; tests/catch-up)",
        )
        p.add_argument(
            "--quota-ledger-path", default=None,
            help="quota ledger path (default data/football/"
            "api_football_quota.json)",
        )
        p.add_argument(
            "--report-dir", default=None,
            help="review report directory (default: the DB's parent "
            "dir; use a tmp dir for smoke runs)",
        )
        p.add_argument(
            "--dry-run", action="store_true",
            help="no writes, no network: print the planned matching "
            "and quota cost estimate",
        )
        p.add_argument(
            "--tier-limit", type=int, default=COLDSTART_TIER_LIMIT,
            help="max requests for this invocation",
        )
        p.add_argument(
            "--daily-cap", type=int, default=COLDSTART_DAILY_CAP,
            help="cold-start daily ceiling (below the ledger's 100)",
        )
        p.add_argument(
            "--window-days", type=int, default=7,
            help="fixtures: kickoff horizon in days (fixtures command)",
        )
        p.add_argument(
            "--team-alias", action="append", default=[],
            metavar="PROVIDER_TEAM_ID=CANONICAL_TEAM_ID",
            help="manually confirmed team alias; repeatable "
            "(immutable, fail-closed on drift)",
        )
        p.add_argument(
            "--api-football-fixture", action="append", default=[],
            metavar="PROVIDER_ID=CANONICAL_ID",
            help="manually confirmed fixture alias; repeatable, same "
            "format/authority as football_ingest.py",
        )
    return parser


def _parse_pairs(pairs: list[str], option: str):
    parsed = []
    for pair in pairs:
        left, separator, right = pair.partition("=")
        if not separator or not left.strip() or not right.strip():
            print(f"bad {option} {pair!r}; expected LEFT=RIGHT")
            raise SystemExit(2)
        parsed.append((left.strip(), right.strip()))
    return parsed


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)

    team_pairs = _parse_pairs(args.team_alias, "--team-alias")
    fixture_pairs = _parse_pairs(
        args.api_football_fixture, "--api-football-fixture"
    )

    try:
        import os

        db_path = (
            args.db
            or os.environ.get("AUTO_POLYMARKET_FOOTBALL_DB_PATH")
            or "data/football/football.db"
        )
        warehouse = FootballWarehouse.open(db_path)
        _load_env_local_key()
        try:
            api_key = resolve_api_key()
        except ApiFootballSecretMissingError:
            api_key = None
        from trader.football.providers.orchestrator import utc_now_iso

        now = canonical_utc(args.now or utc_now_iso())
        ledger = QuotaLedger(
            args.quota_ledger_path or default_quota_ledger_path(),
            now=now,
        )
        report_dir = (
            Path(args.report_dir) if args.report_dir
            else Path(db_path).parent
        )

        if not args.dry_run:
            # manual confirmations first (authoritative, immutable,
            # fail-closed on drift — never overwrite)
            for provider_tid, canonical_tid in team_pairs:
                warehouse.alias_team(PROVIDER, provider_tid, canonical_tid)
            for provider_fid, canonical_fid in fixture_pairs:
                warehouse.alias_fixture(
                    PROVIDER, provider_fid, canonical_fid
                )
        elif team_pairs or fixture_pairs:
            # P3-1: never silently swallow manual pairs in dry-run.
            print(
                f"[dry-run] ignoring {len(team_pairs)} team alias "
                f"pair(s) and {len(fixture_pairs)} fixture alias "
                "pair(s): dry-run performs no writes. Re-run without "
                "--dry-run to apply them."
            )

        runner = (
            run_teams_coldstart
            if args.command == "teams"
            else run_fixtures_coldstart
        )
        kwargs: dict = dict(
            now=now,
            api_key=api_key,
            ledger=ledger,
            season_label=args.season,
            dry_run=args.dry_run,
            report_dir=report_dir,
            tier_limit=args.tier_limit,
            daily_cap=args.daily_cap,
        )
        if args.command == "fixtures":
            kwargs["window_days"] = args.window_days
        summary = runner(warehouse, **kwargs)
        warehouse.close()
        print(summary.summary_line())
    except SystemExit:
        raise
    except Exception as exc:  # noqa: BLE001
        print(
            f"{args.command}: status=degraded-clean "
            f"error={type(exc).__name__}: {exc}"
        )
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
