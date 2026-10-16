# P1-1 Elo visibility-buffer: old-vs-new impact comparison (#429)

Run: 2026-10-16, `.venv/bin/python elo_old_vs_new.py` (read-only,
production main-checkout warehouse
`auto-polymarket-trader/data/football/football.db` — the #422 backtest
input base, 42,871 observations / 9,205 deduped fixtures).

## Result (`result.json`)

- fixtures compared: **9,205** (18,410 home/away sides)
- sides with any Elo delta (old bare-kickoff bisect vs fixed
  kickoff+2h timeline keys, at as_of = kickoff−24h): **0**
- max |Δelo|: **0.0** ⇒ worst-case Brier impact bound: **0.0000**
  (≪ 0.01)

## Why zero

The two implementations differ exactly on matches still in play at
`as_of` (kickoff ∈ [as_of−2h, as_of], i.e. 24–26h before the target
fixture). While 5,192/9,205 fixtures DO have such in-window prior
matches in the warehouse, none can involve the target fixture's own
sides — a team cannot play twice within ~26 hours — and Elo entries
for *other* teams never enter the snapshot (only home/away ratings
are read). The old bug therefore produced **byte-identical** home/
away Elo on the entire #422 base.

## Declaration for the #422 backtest caliber

The #422 B-group backtest consumed Elo from the same lab code with
the bare-kickoff bisect. Because the observable payload (home/away
Elo per fixture at T-24) is byte-identical under the fix, the
backtest numbers (Brier 0.4935 vs A 0.5259, n=92) carry over
unchanged — no arm re-registration is needed; the P1-1 fix is a pure
correctness hardening for future as_of horizons (and for adversarial
fixtures the old code would have leaked live scores into).
