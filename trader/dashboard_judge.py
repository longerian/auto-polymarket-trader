'''Read-only dual-judge aggregation for the dashboard (issue #551).

Aggregates the Dual-Judge (judge-a / judge-b) verdict corpus under
`data/research-bench/` into a per-`market_id` index:

- `judges/*.json` - one file per (case, judge) pair with case_id,
  judge_id, label (CLEAR/WATCH/VETO), confidence, rationale;
- `review/*.json` - human-review queue entries carrying per-judge
  decisions and an optional `adjudication` block;
- `case-identity-registry.json` + read-only sqlite `research_runs`
  table supply the case_id -> market_id join key.

Everything parses defensively: unreadable JSON, wrong shapes or partial
records degrade to skipped entries counted in `warnings` instead of
failing the endpoint. No file is ever written; the sqlite connection
(read-only URI) is only used for the case->market join when provided.
'''

from __future__ import annotations

import json
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Any

_JUDGE_FILE_RE = re.compile(
    r'^(?P<case_id>.+)_(?:polymarket-)?judge-(?P<side>[ab])'
    r'_v(?P<version>[0-9]+)\.json$'
)
_LABELS = frozenset({'CLEAR', 'WATCH', 'VETO'})
_CONSISTENT = 'consistent'
_DISAGREEMENT = 'disagreement'
_MAX_TEXT = 160


def _load_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, UnicodeError, ValueError):
        return None


def _as_cases(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        return [payload]
    return []


def _summarize(text: Any, limit: int = _MAX_TEXT) -> str | None:
    if not isinstance(text, str) or not text.strip():
        return None
    cleaned = ' '.join(text.split())
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + '…'


@dataclass(frozen=True)
class JudgeVerdict:
    judge_id: str
    label: str
    confidence: float | None = None
    rationale: str | None = None


@dataclass(frozen=True)
class JudgeMarketRow:
    market_id: str
    status: str  # consistent | disagreement | single_judge
    label: str | None = None
    judge_a: JudgeVerdict | None = None
    judge_b: JudgeVerdict | None = None
    human_review: bool = False
    adjudicated: bool = False
    adjudication_note: str | None = None
    attribution_class: str | None = None
    attributed_at: str | None = None
    case_count: int = 1


@dataclass(frozen=True)
class JudgePage:
    generated_at: str
    rows: tuple[JudgeMarketRow, ...] = ()
    total_markets: int = 0
    consistent_count: int = 0
    disagreement_count: int = 0
    unadjudicated_human_review_count: int = 0
    warnings: tuple[str, ...] = ()
    sources: dict[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        if self.sources is None:
            object.__setattr__(self, 'sources', {})


def _case_market_registry(bench_root: Path) -> tuple[dict[str, str], list[str]]:
    warnings: list[str] = []
    mapping: dict[str, str] = {}
    registry = _load_json(bench_root / 'case-identity-registry.json')
    if registry is None:
        warnings.append('case-identity-registry.json unreadable')
        return mapping, warnings
    if not isinstance(registry, dict):
        warnings.append('case-identity-registry.json malformed')
        return mapping, warnings
    for entry in registry.values():
        if not isinstance(entry, dict):
            continue
        case_id = entry.get('case_id')
        market_id = entry.get('market_id')
        if isinstance(case_id, str) and isinstance(market_id, (str, int)):
            mapping.setdefault(case_id, str(market_id))
    return mapping, warnings


def _case_market_db(conn: sqlite3.Connection) -> tuple[dict[str, str], list[str]]:
    warnings: list[str] = []
    mapping: dict[str, str] = {}
    try:
        rows = conn.execute('SELECT id, market_id FROM research_runs').fetchall()
    except sqlite3.Error:
        warnings.append('research_runs join unavailable')
        return mapping, warnings
    for row in rows:
        try:
            case_id = str(row['id'])
            market_id = str(row['market_id'])
        except (KeyError, TypeError, ValueError):
            continue
        mapping[case_id] = market_id
    return mapping, warnings


def _normalize_case_id(case_id: str) -> str:
    '''Strip the -t2-<hash> / -t24-<hash> variant suffix (issue #318).'''
    return re.sub(r'-(?:t2|t24)-[0-9a-f]{6,}$', '', case_id)


def _parse_attribution(payload: Any) -> dict[str, Any] | None:
    if not isinstance(payload, dict):
        return None
    cls = payload.get('attribution_class')
    generated = (
        payload.get('attribution_completed_at')
        or payload.get('generated_at')
        or payload.get('created_at')
        or payload.get('resolved_at')
    )
    return {
        'attribution_class': cls if isinstance(cls, str) and cls else None,
        'attributed_at': (
            generated if isinstance(generated, str) and generated else None
        ),
        'human_review': isinstance(payload.get('human_review'), dict),
    }


def load_judge_page(
    bench_root: Path,
    conn: sqlite3.Connection | None = None,
    attributions_dir: Path | None = None,
    *,
    now_iso: str = '',
) -> JudgePage:
    '''Aggregate the dual-judge corpus into a per-market read-only view.'''
    bench_root = Path(bench_root)
    warnings: list[str] = []
    case_market, warn_registry = _case_market_registry(bench_root)
    warnings.extend(warn_registry)
    if conn is not None:
        db_map, warn_db = _case_market_db(conn)
        warnings.extend(warn_db)
        case_market = {**case_market, **db_map}

    # case_id(normalized) -> {side: verdict}
    cases: dict[str, dict[str, JudgeVerdict]] = {}
    judge_dir = bench_root / 'judges'
    if judge_dir.is_dir():
        for path in sorted(judge_dir.glob('*.json')):
            match = _JUDGE_FILE_RE.fullmatch(path.name)
            payload = _load_json(path)
            if match is None:
                if payload is not None:
                    warnings.append('judges: unrecognized filename ' + path.name)
                continue
            if not isinstance(payload, dict):
                warnings.append('judges: malformed JSON ' + path.name)
                continue
            case_id = payload.get('case_id') or match.group('case_id')
            if not isinstance(case_id, str) or not case_id:
                warnings.append('judges: missing case_id ' + path.name)
                continue
            judge_id = payload.get('judge_id')
            side = match.group('side')
            if not isinstance(judge_id, str) or not judge_id:
                judge_id = 'judge-' + side
            label = payload.get('label')
            # R588-P2: 写入侧 dual_judge.py 已 .upper().strip() 归一化，读取侧同步（真实语料有 11 份 title-case）
            if isinstance(label, str):
                label = label.upper().strip()
            if not isinstance(label, str) or label not in _LABELS:
                warnings.append('judges: invalid label ' + path.name)
                continue
            raw_conf = payload.get('confidence')
            if isinstance(raw_conf, (int, float)) and not isinstance(
                raw_conf, bool
            ):
                confidence: float | None = float(raw_conf)
            else:
                confidence = None
            verdict = JudgeVerdict(
                judge_id=judge_id,
                label=label,
                confidence=confidence,
                rationale=_summarize(payload.get('rationale')),
            )
            cases.setdefault(_normalize_case_id(case_id), {})[side] = verdict
    else:
        warnings.append('judges/ directory not found')

    # human-review / adjudication flags keyed by normalized case id
    human_review: dict[str, dict[str, Any]] = {}
    review_dir = bench_root / 'review'
    if review_dir.is_dir():
        for path in sorted(review_dir.glob('*.json')):
            payload = _load_json(path)
            if payload is None:
                warnings.append('review: malformed JSON ' + path.name)
                continue
            review_cases = _as_cases(payload)
            # R588-P2: legacy 双元素形态 [case记录, {"human_decision": {...}}]——
            # 无 case_id 的项聚合到首项 case_id 下（约 20 份已人工裁决样本不再误判待裁决）
            first_case_id = next((c.get('case_id') for c in review_cases if isinstance(c.get('case_id'), str)), None)
            for case in review_cases:
                case_id = case.get('case_id')
                if not isinstance(case_id, str):
                    if first_case_id is not None and ('human_decision' in case or 'adjudication' in case):
                        case_id = first_case_id
                    else:
                        warnings.append('review: missing case_id ' + path.name)
                        continue
                entry = human_review.setdefault(
                    _normalize_case_id(case_id), {}
                )
                entry['human_review'] = True
                adjudication = case.get('adjudication')
                if isinstance(adjudication, dict):
                    entry['adjudicated'] = True
                    entry['adjudication_note'] = _summarize(
                        adjudication.get('note')
                    )

    # attribution index (market_id -> class/time), defensively parsed
    attributions: dict[str, dict[str, Any]] = {}
    if attributions_dir is not None:
        attrib_path = Path(attributions_dir)
        if attrib_path.is_dir():
            for path in sorted(attrib_path.glob('*.json')):
                parsed = _parse_attribution(_load_json(path))
                if parsed is None:
                    warnings.append(
                        'attributions: malformed JSON ' + path.name
                    )
                    continue
                attributions[path.stem] = parsed

    _rank = {_CONSISTENT: 0, 'single_judge': 1, _DISAGREEMENT: 2}
    rows_by_market: dict[str, dict[str, Any]] = {}
    # Build lookup aliases: normalized id plus the variant-suffixed forms
    # (registry/DB keys may carry -t2-<hash>/-t24-<hash> suffixes).
    case_lookup: dict[str, str] = {}
    for key, market_id in case_market.items():
        case_lookup.setdefault(key, market_id)
        case_lookup.setdefault(_normalize_case_id(key), market_id)
    for case_id in sorted(cases):
        sides = cases[case_id]
        market_id = case_lookup.get(case_id)
        if market_id is None:
            continue  # cannot join to research list — skip defensively
        review = human_review.get(case_id, {})
        judge_a = sides.get('a')
        judge_b = sides.get('b')
        if judge_a is not None and judge_b is not None:
            status = (
                _CONSISTENT
                if judge_a.label == judge_b.label
                else _DISAGREEMENT
            )
        else:
            status = 'single_judge'
        attribution = attributions.get(market_id, {})
        existing = rows_by_market.get(market_id)
        row = {
            'market_id': market_id,
            'status': status,
            'label': (
                judge_a.label
                if status == _CONSISTENT and judge_a is not None
                else None
            ),
            'judge_a': judge_a,
            'judge_b': judge_b,
            'human_review': bool(review.get('human_review')),
            'adjudicated': bool(review.get('adjudicated')),
            'adjudication_note': review.get('adjudication_note'),
            'attribution_class': attribution.get('attribution_class'),
            'attributed_at': attribution.get('attributed_at'),
            'case_count': 1,
        }
        if existing is None:
            rows_by_market[market_id] = row
            continue
        existing['case_count'] += 1
        if _rank[row['status']] > _rank[existing['status']]:
            existing['status'] = row['status']
        if row['human_review'] and not existing['adjudicated']:
            existing['human_review'] = True
        if row['adjudicated']:
            existing['adjudicated'] = True
            if row['adjudication_note'] and not existing['adjudication_note']:
                existing['adjudication_note'] = row['adjudication_note']

    rows = tuple(
        JudgeMarketRow(
            market_id=row['market_id'],
            status=row['status'],
            label=row['label'],
            judge_a=row['judge_a'],
            judge_b=row['judge_b'],
            human_review=row['human_review'],
            adjudicated=row['adjudicated'],
            adjudication_note=row['adjudication_note'],
            attribution_class=row['attribution_class'],
            attributed_at=row['attributed_at'],
            case_count=row['case_count'],
        )
        for row in sorted(
            rows_by_market.values(), key=lambda item: item['market_id']
        )
    )
    consistent = sum(1 for row in rows if row.status == _CONSISTENT)
    disagreement = sum(1 for row in rows if row.status == _DISAGREEMENT)
    pending = sum(1 for row in rows if row.human_review and not row.adjudicated)
    return JudgePage(
        generated_at=now_iso,
        rows=rows,
        total_markets=len(rows),
        consistent_count=consistent,
        disagreement_count=disagreement,
        unadjudicated_human_review_count=pending,
        warnings=tuple(sorted(set(warnings))),
        sources={
            'bench_root': str(bench_root),
            'judge_case_count': len(cases),
            'attribution_count': len(attributions),
        },
    )
