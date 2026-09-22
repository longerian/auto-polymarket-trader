import tomllib
from importlib import resources

from conftest import PROJECT_ROOT


def test_repository_daily_operator_skill_is_checked_in() -> None:
    root = PROJECT_ROOT / ".agents" / "skills" / "run-polymarket-daily"
    expected = {
        root / "SKILL.md",
        root / "agents" / "openai.yaml",
        root / "references" / "workflow.md",
        root / "references" / "research-schema.md",
        root / "references" / "safety-rules.md",
        root / "references" / "automation.md",
    }

    assert all(path.is_file() for path in expected)


def test_wheel_explicitly_packages_trader() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as pyproject_file:
        pyproject = tomllib.load(pyproject_file)

    assert pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == [
        "trader"
    ]


def test_dashboard_static_resources_are_package_readable() -> None:
    index = (
        resources.files("trader")
        .joinpath("dashboard_static", "index.html")
        .read_text(encoding="utf-8")
    )

    assert '<main id="app"' in index


def test_dev_dependencies_are_available_as_installable_extra() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as pyproject_file:
        pyproject = tomllib.load(pyproject_file)

    assert set(pyproject["project"]["optional-dependencies"]["dev"]) == {
        "pytest>=8.3,<10",
        "pytest-cov>=6,<8",
        "pytest-timeout>=2.3,<3",
        "pytest-xdist>=3.6,<4",
        "ruff>=0.9,<1",
    }


def test_http_client_supports_sandbox_socks_proxy() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as pyproject_file:
        pyproject = tomllib.load(pyproject_file)

    assert "httpx[socks]>=0.28,<1" in pyproject["project"]["dependencies"]


def test_docs_describe_strategy_versioning_and_shadow_execution_gate() -> None:
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    agents = (PROJECT_ROOT / "AGENTS.md").read_text(encoding="utf-8")

    assert "[[strategies]]" in readme
    assert "strategy_versions.csv" in readme
    assert "shadow" in readme
    assert "cannot be executed" in readme
    assert "strategy definition is not live" in agents


def test_operations_and_scheduling_artifacts_ship() -> None:
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    assert "python trader.py health" in readme
    assert "python trader.py db-backup" in readme
    assert (
        "python trader.py strategy-promote --key <strategy-key> --version <version>"
        in readme
    )  # executable form (issue #87 R1): bare command fails argparse
    assert "python trader.py notify" in readme
    assert (PROJECT_ROOT / "scripts" / "daily-cycle.ps1").is_file()
    scheduling = (
        PROJECT_ROOT / "docs" / "scheduling.md"
    ).read_text(encoding="utf-8")
    assert "daily-cycle.ps1" in scheduling
    assert "Register-ScheduledTask" in scheduling
