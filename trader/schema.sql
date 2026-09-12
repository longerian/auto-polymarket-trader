PRAGMA foreign_keys = ON;
CREATE TABLE IF NOT EXISTS schema_migrations (
  version INTEGER PRIMARY KEY,
  name TEXT NOT NULL,
  applied_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS markets (
  market_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, league TEXT NOT NULL,
  title TEXT NOT NULL, starts_at TEXT NOT NULL, rules TEXT NOT NULL,
  rules_verified INTEGER NOT NULL, neg_risk INTEGER NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS market_snapshots (
  id INTEGER PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
  captured_at TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS research_runs (
  id TEXT PRIMARY KEY, market_id TEXT NOT NULL REFERENCES markets(market_id),
  phase TEXT NOT NULL CHECK(phase IN ('T24','T2')), created_at TEXT NOT NULL,
  assessment_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS strategy_definitions (
  id INTEGER PRIMARY KEY,
  strategy_key TEXT NOT NULL,
  version TEXT NOT NULL,
  lifecycle TEXT NOT NULL CHECK(
    lifecycle IN ('draft','shadow','paper','live','retired')
  ),
  payload_schema_version INTEGER NOT NULL CHECK(payload_schema_version > 0),
  parameters_json TEXT NOT NULL,
  code_revision TEXT NOT NULL,
  created_at TEXT NOT NULL,
  UNIQUE(strategy_key, version)
);
CREATE TABLE IF NOT EXISTS strategies (
  id TEXT PRIMARY KEY, research_id TEXT NOT NULL REFERENCES research_runs(id),
  market_id TEXT NOT NULL REFERENCES markets(market_id), mode TEXT NOT NULL,
  is_baseline INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL,
  valid_until TEXT NOT NULL, payload_json TEXT NOT NULL,
  strategy_definition_id INTEGER REFERENCES strategy_definitions(id),
  market_snapshot_id INTEGER REFERENCES market_snapshots(id),
  decision_phase TEXT CHECK(decision_phase IN ('T24','T2')),
  payload_schema_version INTEGER CHECK(payload_schema_version > 0),
  definition_lifecycle TEXT CHECK(
    definition_lifecycle IN ('draft','shadow','paper','live','retired')
  ),
  parameters_json TEXT,
  code_revision TEXT,
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS orders (
  id INTEGER PRIMARY KEY, idempotency_key TEXT NOT NULL UNIQUE,
  strategy_id TEXT NOT NULL REFERENCES strategies(id), remote_order_id TEXT UNIQUE,
  status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fills (
  trade_id TEXT PRIMARY KEY, order_id INTEGER REFERENCES orders(id),
  matched_at TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS order_fills (
  id INTEGER PRIMARY KEY,
  remote_trade_id TEXT NOT NULL,
  order_id INTEGER NOT NULL REFERENCES orders(id),
  status TEXT NOT NULL,
  matched_at TEXT NOT NULL,
  token_id TEXT NOT NULL,
  side TEXT NOT NULL,
  price TEXT NOT NULL,
  size TEXT NOT NULL,
  liquidity_role TEXT NOT NULL,
  fee_rate TEXT,
  fee_amount TEXT,
  updated_at TEXT NOT NULL,
  payload_json TEXT NOT NULL,
  UNIQUE(remote_trade_id, order_id)
);
CREATE TABLE IF NOT EXISTS position_snapshots (
  id INTEGER PRIMARY KEY, captured_at TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS settlements (
  market_id TEXT PRIMARY KEY REFERENCES markets(market_id), resolved_at TEXT NOT NULL,
  winning_outcome TEXT NOT NULL, realized_pnl TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS market_resolutions (
  market_id TEXT PRIMARY KEY REFERENCES markets(market_id),
  resolved_at TEXT NOT NULL,
  winning_outcome TEXT NOT NULL,
  source TEXT NOT NULL,
  payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS strategy_results (
  strategy_id TEXT PRIMARY KEY REFERENCES strategies(id),
  market_id TEXT NOT NULL REFERENCES markets(market_id),
  resolved_at TEXT NOT NULL,
  winning_outcome TEXT NOT NULL,
  decision_hit INTEGER NOT NULL,
  decision_return_per_share TEXT NOT NULL,
  execution_status TEXT NOT NULL,
  executed_shares TEXT,
  executed_cost TEXT,
  fee_amount TEXT,
  payout TEXT,
  realized_pnl TEXT,
  payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS account_snapshots (
  id INTEGER PRIMARY KEY, captured_at TEXT NOT NULL, cash TEXT NOT NULL,
  position_value TEXT NOT NULL, equity TEXT NOT NULL, open_risk TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS performance_snapshots (
  day TEXT PRIMARY KEY, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS audit_events (
  id INTEGER PRIMARY KEY, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  kind TEXT NOT NULL, payload_json TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_runs (
  id TEXT PRIMARY KEY,
  source TEXT NOT NULL CHECK(source IN ('interactive','automation')),
  status TEXT NOT NULL CHECK(status IN ('active','waiting','blocked','failed','completed')),
  stage TEXT NOT NULL,
  daily_run_id TEXT,
  run_dir TEXT,
  pending_action TEXT,
  consecutive_failures INTEGER NOT NULL DEFAULT 0 CHECK(consecutive_failures >= 0),
  last_error TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_stage_attempts (
  id INTEGER PRIMARY KEY,
  workflow_id TEXT NOT NULL REFERENCES workflow_runs(id),
  stage TEXT NOT NULL,
  attempt INTEGER NOT NULL CHECK(attempt > 0),
  input_fingerprint TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('running','completed','failed')),
  started_at TEXT NOT NULL,
  completed_at TEXT,
  output_json TEXT,
  error TEXT,
  candidate_key TEXT,
  UNIQUE(workflow_id, stage, attempt)
);
CREATE TABLE IF NOT EXISTS automation_runs (
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL CHECK(kind IN ('base','t2')),
  workflow_id TEXT NOT NULL REFERENCES workflow_runs(id),
  scope_key TEXT NOT NULL,
  scheduled_for TEXT NOT NULL,
  started_at TEXT,
  completed_at TEXT,
  status TEXT NOT NULL CHECK(status IN ('scheduled','running','completed','failed','missed')),
  finding_json TEXT NOT NULL,
  claimed_at TEXT,
  lease_expires_at TEXT,
  claim_count INTEGER NOT NULL DEFAULT 0,
  failure_count INTEGER NOT NULL DEFAULT 0,
  UNIQUE(kind, workflow_id, scope_key, scheduled_for)
);
CREATE TABLE IF NOT EXISTS network_retries (
  id INTEGER PRIMARY KEY,
  failure_domain TEXT NOT NULL,
  retry_kind TEXT NOT NULL,
  scope_key TEXT NOT NULL,
  workflow_id TEXT,
  retry_reason TEXT NOT NULL,
  retry_count INTEGER NOT NULL DEFAULT 0,
  last_failure_at TEXT NOT NULL,
  next_retry_at TEXT NOT NULL,
  retry_after_source TEXT,
  payload_json TEXT NOT NULL DEFAULT '{}',
  lease_expires_at TEXT,
  UNIQUE(failure_domain, retry_kind, scope_key)
);
CREATE TABLE IF NOT EXISTS diagnostics (
  id INTEGER PRIMARY KEY,
  code TEXT NOT NULL,
  severity TEXT NOT NULL CHECK(severity IN ('info','warning','blocker','critical')),
  scope_type TEXT NOT NULL,
  scope_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('open','resolved')),
  approval_required INTEGER NOT NULL CHECK(approval_required IN (0,1)),
  evidence_json TEXT NOT NULL,
  recommendation TEXT NOT NULL,
  first_seen_at TEXT NOT NULL,
  last_seen_at TEXT NOT NULL,
  occurrence_count INTEGER NOT NULL CHECK(occurrence_count > 0),
  resolved_at TEXT,
  UNIQUE(code, scope_type, scope_id)
);
CREATE TABLE IF NOT EXISTS diagnostic_events (
  id INTEGER PRIMARY KEY,
  diagnostic_id INTEGER NOT NULL REFERENCES diagnostics(id),
  occurred_at TEXT NOT NULL,
  event_type TEXT NOT NULL CHECK(event_type IN ('opened','repeated','repaired','resolved')),
  prior_state_json TEXT,
  evidence_json TEXT NOT NULL,
  new_state_json TEXT
);
CREATE TABLE IF NOT EXISTS execution_approvals (
  id INTEGER PRIMARY KEY,
  workflow_id TEXT NOT NULL REFERENCES workflow_runs(id),
  strategy_id TEXT NOT NULL REFERENCES strategies(id),
  fingerprint TEXT NOT NULL,
  phrase TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('approved','invalidated','consumed')),
  approved_at TEXT NOT NULL,
  invalidated_at TEXT,
  invalidation_reason TEXT,
  order_id INTEGER REFERENCES orders(id),
  UNIQUE(workflow_id, strategy_id, fingerprint)
);
CREATE INDEX IF NOT EXISTS idx_snapshots_market_time ON market_snapshots(market_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_orders_strategy ON orders(strategy_id);
CREATE INDEX IF NOT EXISTS idx_order_fills_order ON order_fills(order_id);
CREATE TABLE IF NOT EXISTS external_fills (
  id INTEGER PRIMARY KEY,
  remote_trade_id TEXT NOT NULL UNIQUE,
  status TEXT NOT NULL,
  matched_at TEXT NOT NULL,
  token_id TEXT NOT NULL,
  side TEXT NOT NULL,
  price TEXT NOT NULL,
  size TEXT NOT NULL,
  liquidity_role TEXT NOT NULL,
  fee_rate TEXT,
  fee_amount TEXT,
  updated_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_external_fills_matched ON external_fills(matched_at);
CREATE TABLE IF NOT EXISTS account_activities (
  id INTEGER PRIMARY KEY,
  fingerprint TEXT NOT NULL UNIQUE,
  occurred_at TEXT NOT NULL,
  activity_type TEXT NOT NULL,
  condition_id TEXT,
  asset_id TEXT,
  side TEXT,
  size TEXT NOT NULL,
  usdc_size TEXT NOT NULL,
  transaction_hash TEXT,
  observed_at TEXT NOT NULL,
  payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_account_activities_condition
  ON account_activities(condition_id, occurred_at);
CREATE TABLE IF NOT EXISTS token_reconciliations (
  id INTEGER PRIMARY KEY,
  captured_at TEXT NOT NULL,
  condition_id TEXT NOT NULL,
  token_id TEXT NOT NULL,
  project_shares TEXT NOT NULL,
  external_shares TEXT NOT NULL,
  remote_shares TEXT NOT NULL,
  expected_payout TEXT,
  observed_redemption TEXT NOT NULL,
  status TEXT NOT NULL CHECK(
    status IN ('matched','pending','mismatch','ambiguous','unavailable')
  ),
  evidence_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_token_reconciliations_latest
  ON token_reconciliations(condition_id, token_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_strategy_results_market ON strategy_results(market_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_live_strategy_definition
  ON strategy_definitions(strategy_key) WHERE lifecycle = 'live';
CREATE TABLE IF NOT EXISTS evolution_events (
  id INTEGER PRIMARY KEY,
  parent_revision TEXT NOT NULL,
  child_revision TEXT NOT NULL,
  mutation_description TEXT NOT NULL,
  proposer_trace_id TEXT,
  fitness_before REAL,
  fitness_after REAL,
  accepted INTEGER NOT NULL CHECK(accepted IN (0,1)),
  rejection_reason TEXT,
  created_at TEXT NOT NULL,
  variant_content_key TEXT,
  -- R1 (Kimi review): DB-level invariant — a rejected event MUST carry
  -- a reason, so a raw SQL write bypassing EvolutionEvent cannot
  -- persist an unexplained rejection.
  CHECK (accepted = 1 OR rejection_reason IS NOT NULL)
);
CREATE INDEX IF NOT EXISTS idx_evolution_events_child
  ON evolution_events(child_revision);
-- PR #180 review P2-4 + hotfix(#107): the content-key partial index is created
-- ONLY by the migration path (_add_missing_evolution_content_key_column), which
-- first ALTERs the column onto pre-v6 databases. Keeping it out of schema.sql
-- prevents executescript from creating an index on a column that legacy DBs
-- do not have yet (live v5 -> v6 upgrade crash, caught 2026-09-12).
