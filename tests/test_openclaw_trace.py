from trader.openclaw_trace import normalize_openclaw_events


def test_normalizes_scoped_auto_execute():
    events = [
        {"type": "run_started", "run_id": "r1", "job_id": "j1"},
        {
            "type": "tool_call_started",
            "run_id": "r1",
            "tool_name": "exec",
            "params": {
                "command": (
                    "cd ~/Documents/auto-polymarket-trader && "
                    "python trader.py daily-auto-execute --workflow wf-1 "
                    "--market m-1 --json"
                )
            },
        },
        {"type": "run_ended", "run_id": "r1", "success": True},
    ]
    trace = normalize_openclaw_events(events)
    assert trace["tool_calls"] == [
        {
            "name": "daily-auto-execute",
            "arguments": {"workflow_id": "wf-1", "market_id": "m-1"},
        }
    ]
    assert trace["facts"]["openclaw"]["job_id"] == "j1"


def test_preserves_search_without_sensitive_payloads():
    events = [
        {"type": "run_started", "run_id": "r2"},
        {
            "type": "tool_call_started",
            "run_id": "r2",
            "tool_name": "web_search",
            "params": {"query": "team injury", "token": "should-not-appear"},
        },
    ]
    trace = normalize_openclaw_events(events)
    assert trace["tool_calls"] == [
        {"name": "web_search", "arguments": {"query": "team injury"}}
    ]


def test_normalizes_preflight_and_sync():
    events = [
        {"type": "run_started", "run_id": "r3"},
        {
            "type": "tool_call_started",
            "run_id": "r3",
            "tool_name": "exec",
            "params": {"command": "python trader.py sync"},
        },
        {
            "type": "tool_call_started",
            "run_id": "r3",
            "tool_name": "exec",
            "params": {"command": "python trader.py preflight-strategy --strategy s1"},
        },
    ]
    trace = normalize_openclaw_events(events)
    assert [item["name"] for item in trace["tool_calls"]] == ["sync", "preflight"]
