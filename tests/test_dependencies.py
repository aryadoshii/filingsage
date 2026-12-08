"""Tests and containers must run identical versions (decision #43). The images
install from the lock files; these check the locks are complete and that the
environment running the tests matches them."""

import re
import tomllib
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).parent.parent
PIN = re.compile(r"^([A-Za-z0-9][A-Za-z0-9_.-]*)==([^\s;#]+)$")


def _lock(relative: str) -> dict[str, str]:
    pins = {}
    for line in (ROOT / relative).read_text().splitlines():
        if not line.strip() or line.startswith("#"):
            continue
        match = PIN.match(line)
        assert match, f"{relative}: not an exact pin: {line!r}"
        pins[canonicalize_name(match.group(1))] = match.group(2)
    return pins


def _project() -> dict:
    return tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]


def _requirements(lines: list[str]) -> list[Requirement]:
    return [Requirement(x) for x in lines if x.strip() and not x.startswith("#")]


@pytest.mark.parametrize(("direct", "locks"), [
    (lambda: _project()["dependencies"], ["requirements/api.lock"]),
    (lambda: _project()["optional-dependencies"]["dev"],
     ["requirements/api.lock", "requirements/dev.lock"]),
    (lambda: (ROOT / "ui" / "requirements.txt").read_text().splitlines(),
     ["ui/requirements.lock"]),
], ids=["backend", "dev-tools", "dashboard"])
def test_every_direct_dependency_is_pinned_within_its_allowed_range(direct, locks):
    pins: dict[str, str] = {}
    for lock in locks:
        pins |= _lock(lock)

    for requirement in _requirements(direct()):
        name = canonicalize_name(requirement.name)
        assert name in pins, f"{name} is not pinned: run make lock"
        assert pins[name] in requirement.specifier, f"{name}=={pins[name]} vs {requirement}"


def test_dev_lock_never_overrides_what_the_image_runs():
    assert not set(_lock("requirements/api.lock")) & set(_lock("requirements/dev.lock"))


def test_this_environment_runs_the_locked_versions():
    wrong = {}
    for lock in ("requirements/api.lock", "requirements/dev.lock"):
        for name, pinned in _lock(lock).items():
            try:
                installed = version(name)
            except PackageNotFoundError:
                continue  # platform-specific packages (e.g. none on this OS)
            if installed != pinned:
                wrong[name] = f"installed {installed}, locked {pinned}"
    for requirement in _requirements(_project()["dependencies"]):
        version(requirement.name)  # a direct dependency missing altogether is an error

    assert not wrong, f"run `make venv`: {wrong}"


@pytest.mark.parametrize(("dockerfile", "lock"), [
    ("Dockerfile", "requirements/api.lock"),
    ("ui/Dockerfile", "requirements.lock"),
])
def test_images_install_from_the_lock(dockerfile, lock):
    text = (ROOT / dockerfile).read_text()

    assert f"-c {lock}" in text
    assert f"grep -vxFf {lock}" in text  # the build fails on anything unpinned


def test_code_changes_do_not_invalidate_the_baked_models():
    text = (ROOT / "Dockerfile").read_text()

    lock, models, source = (text.index(x) for x in (
        "COPY requirements/api.lock", "TextEmbedding(", "COPY src/"
    ))
    assert lock < models < source
