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
CREATE INDEX IF NOT EXISTS idx_snapshots_market_time ON market_snapshots(market_id, captured_at);
CREATE INDEX IF NOT EXISTS idx_orders_strategy ON orders(strategy_id);
CREATE INDEX IF NOT EXISTS idx_order_fills_order ON order_fills(order_id);
CREATE INDEX IF NOT EXISTS idx_strategy_results_market ON strategy_results(market_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_one_live_strategy_definition
  ON strategy_definitions(strategy_key) WHERE lifecycle = 'live';
