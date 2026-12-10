"""Python version helpers used by CI.

The test matrix must always include the current *stable* Python release. Pinning
it by hand goes stale silently: when the next minor ships, CI keeps testing the
previous one and the newest code paths go unexercised.

The workflow therefore resolves the stable release at run time and asks this
module two questions:

* which minor version is currently stable?
* is the minimum supported version still consistent with it?

Only the *floor* is written down (``MINIMUM_MINOR``); the newest entry is
discovered on every run.

Run it directly to see what CI would pick::

    python version.py --candidates 3.12.4,3.13.1,3.14.0
"""

from __future__ import annotations

import argparse
import sys
from typing import Iterable

#: Oldest supported minor. This is the floor of the CI matrix and the only
#: Python version in the matrix that is chosen by a human.
#:
#: The *newest* entry is resolved at run time from the published release list,
#: so a new Python release is picked up without editing this file. Raising the
#: floor is a deliberate decision: it means dropping support for older
#: interpreters. Keep it in sync with the "Requirements" section of README.md.
MINIMUM_MINOR = "3.12"


def parse_version(text: str) -> tuple[int, int | None, str]:
    """Split a version string into ``(major, minor, suffix)``.

    ``suffix`` holds any pre-release marker, because a version is only stable
    when there is none. Python writes those markers two different ways, and both
    must be recognised:

    * with a separator — ``"3.15.0-rc.1"``, ``"3.16.0-dev"``
    * glued to the patch number — ``"3.15.0a1"``, ``"3.14.5rc1"``

    The second form is the one python.org actually uses, so treating
    ``"3.16.0a1"`` as stable would make CI test an unreleased alpha.

    Raises ``ValueError`` for anything that is not a version. Real release lists
    contain entries such as ``"Python install manager 25.0"``, so callers should
    be prepared to skip them.
    """
    cleaned = text.strip().lstrip("vV").split("+", 1)[0]
    head, separator, suffix = cleaned.partition("-")
    if separator:
        suffix = suffix.strip()

    parts = head.split(".")
    if not parts or not parts[0].isdigit():
        raise ValueError(f"cannot parse Python version: {text!r}")

    major = int(parts[0])

    minor: int | None = None
    if len(parts) > 1:
        if not parts[1].isdigit():
            raise ValueError(f"cannot parse Python version: {text!r}")
        minor = int(parts[1])

    # Any remaining component must be a patch number, optionally followed by a
    # glued pre-release marker: "0" -> patch, "0a1" -> patch 0 + "a1".
    if len(parts) > 2:
        patch_digits = ""
        for char in parts[2]:
            if not char.isdigit():
                break
            patch_digits += char
        if not patch_digits:
            raise ValueError(f"cannot parse Python version: {text!r}")
        glued = parts[2][len(patch_digits):]
        if glued:
            suffix = glued + suffix

    return major, minor, suffix


def stable_minors(versions: Iterable[str]) -> list[str]:
    """Return the stable minor versions in ``versions``, newest first.

    Pre-releases and development builds are excluded: those are candidates, not
    releases, and CI must run on the release users actually have. Entries that
    are not versions at all are ignored rather than raising, because upstream
    feeds mix in non-release rows.
    """
    minors: set[tuple[int, int]] = set()
    for text in versions:
        try:
            major, minor, suffix = parse_version(text)
        except ValueError:
            continue
        if minor is None or suffix:
            continue
        minors.add((major, minor))
    return [f"{major}.{minor}" for major, minor in sorted(minors, reverse=True)]


def stable_minor(versions: Iterable[str]) -> str:
    """Return only the newest stable minor version."""
    found = stable_minors(versions)
    if not found:
        raise SystemExit("no stable Python release found in the provided list")
    return found[0]


def is_pre_release(text: str) -> bool:
    """True for alpha/beta/rc/dev builds, which must never define "stable"."""
    return bool(parse_version(text)[2])


def minimum_satisfied(resolved: str) -> bool:
    """True when ``resolved`` is at least the minimum supported minor."""
    major, minor, _ = parse_version(resolved)
    min_major, min_minor, _ = parse_version(MINIMUM_MINOR)
    return (major, minor or 0) >= (min_major, min_minor or 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--candidates",
        help=(
            "versions to pick from, comma separated "
            "(default: the running interpreter only)"
        ),
    )
    parser.add_argument(
        "--all",
        action="store_true",
        help="print every stable minor found, not just the newest",
    )
    args = parser.parse_args(argv)

    if args.candidates:
        candidates = [item for item in args.candidates.split(",") if item.strip()]
    else:
        candidates = [sys.version.split()[0]]

    found = stable_minors(candidates)
    if not found:
        print("error: no stable release among the given versions", file=sys.stderr)
        return 2

    chosen = found[0]
    if args.all:
        for minor in found:
            print(minor)
        return 0

    print(chosen)

    if not minimum_satisfied(chosen):
        print(
            f"error: resolved stable Python {chosen} is below the supported "
            f"floor {MINIMUM_MINOR}. Raise MINIMUM_MINOR only if dropping "
            f"older versions is intended.",
            file=sys.stderr,
        )
        return 1

    return 0


if __name__ == "__main__":
    raise SystemExit(main())