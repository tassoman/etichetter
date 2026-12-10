"""Tests for ``version.py``, the Python-version helpers used by CI.

The CI matrix depends on these functions to decide which interpreter is
"stable", so a mistake here would silently stop testing new Python releases.
"""

import pytest

import version
from version import (
    MINIMUM_MINOR,
    is_pre_release,
    minimum_satisfied,
    parse_version,
    stable_minor,
    stable_minors,
)


# --------------------------------------------------------------------------- #
# parse_version
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "text, expected",
    [
        ("3.14.0", (3, 14, "")),
        ("3.13.7", (3, 13, "")),
        ("3.14", (3, 14, "")),
        ("v3.14.2", (3, 14, "")),
        # python.org writes pre-releases glued to the patch number.
        ("3.16.0a1", (3, 16, "a1")),
        ("3.15.0rc2", (3, 15, "rc2")),
        ("3.14.5rc1", (3, 14, "rc1")),
        # ...and occasionally with a separator.
        ("3.15.0-rc.1", (3, 15, "rc.1")),
        ("3.16.0-dev", (3, 16, "dev")),
        ("3.14.0+local", (3, 14, "")),
        ("3", (3, None, "")),
        # Two-digit patch numbers must not be mistaken for a pre-release.
        ("3.14.10", (3, 14, "")),
        ("3.13.16", (3, 13, "")),
    ],
)
def test_parse_version(text, expected):
    """Versions split into major, minor and an optional pre-release suffix."""
    assert parse_version(text) == expected


def test_parse_version_rejects_nonsense():
    """A value that is not a version must raise, not guess."""
    with pytest.raises(ValueError):
        parse_version("banana")


# --------------------------------------------------------------------------- #
# stable_minors: what counts as a release
# --------------------------------------------------------------------------- #
def test_stable_minors_sorted_newest_first():
    """The newest release comes first, regardless of input order."""
    versions = ["3.12.4", "3.14.1", "3.13.9"]

    assert stable_minors(versions) == ["3.14", "3.13", "3.12"]


def test_stable_minors_deduplicates_patch_releases():
    """Several patch releases of one minor collapse to a single entry."""
    versions = ["3.14.0", "3.14.1", "3.14.2"]

    assert stable_minors(versions) == ["3.14"]


def test_stable_minors_excludes_pre_releases():
    """An rc must never be chosen as "stable" — that is the whole point."""
    versions = ["3.14.2", "3.15.0rc1", "3.16.0a2"]

    assert stable_minors(versions) == ["3.14"]


def test_glued_alpha_is_not_stable():
    """Regression: "3.16.0a1" used to be parsed as a stable 3.16.

    python.org glues the pre-release marker to the patch number, so a parser
    that only looks for "-" would treat an unreleased alpha as stable and CI
    would try to install a Python that does not exist.
    """
    assert stable_minors(["3.15.1", "3.16.0a1"]) == ["3.15"]


def test_two_digit_patch_is_stable():
    """Regression: "3.14.10" must not be read as a pre-release."""
    assert stable_minors(["3.14.10"]) == ["3.14"]


def test_next_minor_only_alphas_does_not_become_stable():
    """Only alpha builds of the next minor means the current one stays stable."""
    assert stable_minors(["3.14.3", "3.15.0a1", "3.15.0a2"]) == ["3.14"]


def test_stable_minors_excludes_dev_builds():
    """Development builds are candidates, not releases."""
    assert stable_minors(["3.15.0-dev", "3.14.1"]) == ["3.14"]


def test_stable_minors_keeps_newest_when_next_is_prerelease():
    """A brand-new rc does not displace the current stable release."""
    versions = ["3.14.3", "3.15.0b1"]

    assert stable_minor(versions) == "3.14"


def test_stable_minors_empty_input_raises():
    """Nothing usable must be a hard error so CI fails loudly."""
    with pytest.raises(SystemExit):
        stable_minor([])


def test_stable_minors_only_prereleases_raises():
    """A list made purely of pre-releases also yields nothing."""
    with pytest.raises(SystemExit):
        stable_minor(["3.16.0a1", "3.15.0rc2"])


# --------------------------------------------------------------------------- #
# is_pre_release
# --------------------------------------------------------------------------- #
@pytest.mark.parametrize(
    "text, expected",
    [
        ("3.14.0", False),
        ("3.14.2", False),
        ("3.15.0a1", True),
        ("3.15.0b2", True),
        ("3.15.0rc1", True),
        ("3.16.0-dev", True),
    ],
)
def test_is_pre_release(text, expected):
    """The suffix decides it: no suffix means a real release."""
    assert is_pre_release(text) is expected


# --------------------------------------------------------------------------- #
# minimum_satisfied
# --------------------------------------------------------------------------- #
def test_minimum_minor_itself_is_satisfied():
    """The declared floor is allowed."""
    assert minimum_satisfied(MINIMUM_MINOR) is True


def test_newer_than_minimum_is_satisfied():
    """Anything above the floor passes."""
    assert minimum_satisfied("3.20") is True


def test_older_than_minimum_is_rejected():
    """Dropping below the floor must be caught."""
    assert minimum_satisfied("3.11") is False


def test_major_version_ordering_is_respected():
    """Comparing 4.0 against 3.12 must not compare the minor alone."""
    assert minimum_satisfied("4.0") is True


# --------------------------------------------------------------------------- #
# floor consistency
# --------------------------------------------------------------------------- #
def test_minimum_minor_is_a_parseable_minor_version():
    """The hardcoded floor must be a plain major.minor string."""
    major, minor, suffix = parse_version(MINIMUM_MINOR)

    assert major == 3
    assert minor is not None
    assert suffix == ""


def test_floor_appears_in_the_ci_workflow():
    """CI builds its matrix from MINIMUM_MINOR, so the two cannot disagree.

    The workflow calls ``version.MINIMUM_MINOR`` at run time, and this test
    guards against someone hardcoding a different floor into the YAML.
    """
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parent.parent
        / ".github"
        / "workflows"
        / "tests.yml"
    ).read_text(encoding="utf-8")

    assert "version.MINIMUM_MINOR" in workflow, (
        "the workflow should read the floor from version.py rather than "
        "hardcoding it"
    )


def test_no_stable_version_is_hardcoded_in_the_workflow():
    """The newest Python must be resolved at run time, not pinned in the YAML.

    A pinned value is exactly the drift this change removes: it would keep
    testing an older release after a new one ships.
    """
    import re
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parent.parent
        / ".github"
        / "workflows"
        / "tests.yml"
    ).read_text(encoding="utf-8")

    matrix_line = next(
        line for line in workflow.splitlines() if "python-version:" in line
    )
    assert "fromJSON" in matrix_line, matrix_line
    assert not re.search(r'\[\s*["\']\d', matrix_line), matrix_line


def test_branch_protection_check_name_is_stable():
    """A fixed-name gate job must exist, because required checks match by name.

    The matrix job names embed the Python version, which changes on its own when
    a new release ships. Branch protection therefore must point at a job whose
    name never changes, otherwise every pull request is blocked the day the
    matrix moves to a new minor.

    Parsed as plain text on purpose: PyYAML is not a project dependency and a
    test should not drag one in.
    """
    from pathlib import Path

    workflow = (
        Path(__file__).resolve().parent.parent
        / ".github"
        / "workflows"
        / "tests.yml"
    ).read_text(encoding="utf-8")

    # The gate job exists under a fixed name.
    assert "\n  tests-passed:\n" in workflow
    assert "\n    name: tests-passed\n" in workflow
    # It must depend on the matrix job, or it could pass while tests failed.
    assert "needs: [python-versions, tests]" in workflow
    # And run even on failure, so the conclusion is always reported.
    assert "if: always()" in workflow