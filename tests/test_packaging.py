import tomllib

from conftest import PROJECT_ROOT


def test_wheel_explicitly_packages_trader() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as pyproject_file:
        pyproject = tomllib.load(pyproject_file)

    assert pyproject["tool"]["hatch"]["build"]["targets"]["wheel"]["packages"] == [
        "trader"
    ]


def test_dev_dependencies_are_available_as_installable_extra() -> None:
    with (PROJECT_ROOT / "pyproject.toml").open("rb") as pyproject_file:
        pyproject = tomllib.load(pyproject_file)

    assert set(pyproject["project"]["optional-dependencies"]["dev"]) == {
        "pytest>=8.3,<10",
        "pytest-cov>=6,<8",
        "ruff>=0.9,<1",
    }


def test_docs_describe_strategy_versioning_and_shadow_execution_gate() -> None:
    readme = (PROJECT_ROOT / "README.md").read_text(encoding="utf-8")
    agents = (PROJECT_ROOT / "AGENTS.md").read_text(encoding="utf-8")

    assert "[[strategies]]" in readme
    assert "strategy_versions.csv" in readme
    assert "shadow" in readme
    assert "cannot be executed" in readme
    assert "strategy definition is not live" in agents
