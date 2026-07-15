from types import SimpleNamespace

from trader.models import ExecutionMode


class FakeCliApp:
    def __init__(self):
        self.live_gateway_build_count = 0
        self.calls = []
        self.config = SimpleNamespace(
            trading=SimpleNamespace(mode=ExecutionMode.MANUAL)
        )

    def scan(self, *, hours: int) -> str:
        self.calls.append(("scan", hours))
        return "scan ok"

    def diagnose_leagues(self, *, days: int) -> str:
        self.calls.append(("diagnose-leagues", days))
        return "diagnose ok"

    def calculate(self, *, research_path: str, mode: str | None = None) -> str:
        self.calls.append(("calculate", research_path, mode))
        return "calculate ok"

    def execute(self, *, strategy_id: str, approved: bool) -> str:
        self.calls.append(("execute", strategy_id, approved))
        return "execute ok"

    def sync(self) -> str:
        self.calls.append(("sync",))
        return "sync ok"

    def preflight_live(self) -> str:
        self.calls.append(("preflight-live",))
        return "preflight ready"

    def report(self, *, days: int) -> str:
        self.calls.append(("report", days))
        return "report ok"

    def cancel_all(self) -> str:
        self.calls.append(("cancel-all",))
        return "cancel ok"


def test_execute_requires_approve_flag_in_manual_mode(capsys):
    from trader.cli import main

    app = FakeCliApp()

    code = main(["execute", "--strategy", "s1"], app=app)

    assert code == 2
    assert "--approve" in capsys.readouterr().err
    assert app.calls == []


def test_scan_and_calculate_do_not_initialize_live_gateway(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(["scan", "--hours", "24"], app=app) == 0
    assert (
        main(
            ["calculate", "--research", "tests/fixtures/research_high_aligned.json"],
            app=app,
        )
        == 0
    )
    assert main(["report", "--days", "30"], app=app) == 0
    assert main(["diagnose-leagues", "--days", "30"], app=app) == 0
    assert app.live_gateway_build_count == 0
    assert "scan ok" in capsys.readouterr().out


def test_preflight_live_dispatches_without_approval_flag(capsys):
    from trader.cli import main

    app = FakeCliApp()

    assert main(["preflight-live"], app=app) == 0
    assert app.calls == [("preflight-live",)]
    assert "preflight ready" in capsys.readouterr().out


def test_help_lists_all_commands(capsys):
    from trader.cli import main

    code = main(["--help"], app=FakeCliApp())

    assert code == 0
    help_text = capsys.readouterr().out
    for command in (
        "scan",
        "quote",
        "calculate",
        "execute",
        "sync",
        "preflight-live",
        "report",
        "cancel-all",
        "diagnose-leagues",
    ):
        assert command in help_text
