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
