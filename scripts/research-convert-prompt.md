You are completing the structuring step of an audited Polymarket football
workflow. Work only inside this repository, and read `AGENTS.md` first.

A deep-research engine has already produced one markdown report per match.
Your job is to turn each report into a schema-valid research JSON file —
not to do new research.

Task:

1. Read `runs/{RUN_ID}/research-brief.md` and `runs/{RUN_ID}/candidates.json`.
2. For each candidate below, read its report at
   `runs/{RUN_ID}/{REPORT_DIR}/<candidate-key>.md`:

{CANDIDATES}

3. Write one file per candidate as
   `runs/{RUN_ID}/{RESEARCH_DIR}/<candidate-key>.json`, following the schema
   in the research brief exactly.

Hard rules:

- Use ONLY claims and URLs that appear in the report. Never invent a URL, a
  quote, or a probability, and do not add outside knowledge.
- `market_id` must be copied exactly from `candidates.json`.
- `ranking` is the honest home/draw/away ordering supported by the report.
  Compare its first result with the market-implied leader. Set
  `market_consistency` to `"conflict"` only when those leaders differ; a
  different ordering of second and third belongs in `limitations`.
- If the report is thin or unusual, set `confidence` to `"low"` and preserve
  the gap in `limitations`. Use `veto_reasons` only for a hard reason that
  should prevent any trade, including material contradiction or off-topic
  research. No trade is a valid outcome.
- Do not promote confidence when the report relies on a single betting or
  prediction site. Preserve any missing local-language, primary-source, or
  both-team coverage limitation in the summary and `limitations`.
- At T-24, absence of a confirmed lineup alone is not a veto when the report
  contains current availability and reliable expected-lineup evidence.
- `contrary_case` is mandatory and non-empty; take it from the report's own
  counter-arguments.
- Do not run any trading command (`execute`, `daily-execute`, `cancel-all`,
  `preflight-live`), do not edit code or config, and do not write outside
  `runs/{RUN_ID}/{RESEARCH_DIR}/`.

When finished, list the files you wrote.
