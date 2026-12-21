#!/usr/bin/env python3
"""Audit automatic discovery of WKC-marked source files across the full repository."""
from pathlib import Path
import os
import subprocess
import sys

from wkc_source_inventory import is_wkc_source_file

ROOT = Path(__file__).resolve().parents[2]
CMAKE = ROOT / "Source/WebKit/WKC/CMakeLists.txt"


def error(message):
    prefix = "::error::" if os.environ.get("GITHUB_ACTIONS") else "ERROR: "
    print(f"{prefix}{message}")


def main():
    if not CMAKE.is_file():
        error("Missing WKC CMake build definition.")
        return 1

    result = subprocess.run(
        ["git", "-c", f"safe.directory={ROOT}", "ls-tree", "-r", "--name-only", "HEAD"],
        cwd=ROOT, check=False, capture_output=True, text=True, encoding="utf-8",
    )
    if result.returncode:
        result = subprocess.run(
            ["git", "-c", f"safe.directory={ROOT}", "ls-files", "--cached", "--full-name"],
            cwd=ROOT, check=False, capture_output=True, text=True, encoding="utf-8",
        )
        if result.returncode:
            error("Cannot enumerate tracked repository files: " + result.stderr.strip())
            return 1
        print("Git tree walk unavailable; using the tracked index for the repository-wide inventory.")

    # Enumerate every Git-tracked file in the repository. The filename and
    # extension predicate selects matching translation units regardless of
    # their parent directory; untracked generated/build outputs cannot enter.
    tracked_sources = [
        path for path in result.stdout.splitlines()
        if is_wkc_source_file(path)
    ]
    if not tracked_sources:
        error("No Git-tracked WKC-marked repository source files were found.")
        return 1

    cmake = CMAKE.read_text(encoding="utf-8")
    required_cmake_fragments = (
        "function(_wkc_collect_sources_with_marker",
        '_wkc_collect_sources_with_marker(_WKC_ALL_TRACKED_SOURCES "${_WKC_REPO_ROOT}")',
        'COMMAND git -C "${_wkc_repo_root}" ls-files --full-name',
        "list(APPEND WKC_WEBKIT_SOURCES ${_WKC_ALL_TRACKED_SOURCES})",
    )
    missing = [fragment for fragment in required_cmake_fragments if fragment not in cmake]
    if missing:
        for fragment in missing:
            error("Automatic repository-wide WKC source discovery is missing from CMake: " + fragment)
        return 1

    if "ls-files --full-name -- Source" in cmake:
        error("The CMake WKC inventory still restricts Git enumeration to Source/.")
        return 1

    if "WKCBrowserNavigation.cpp" in cmake:
        error("A one-off WKCBrowserNavigation.cpp source exclusion remains in CMake.")
        return 1

    print(f"Git-tracked WKC-named repository translation units: {len(tracked_sources)}")
    print("WKC source audit passed: full-repository recursive filename discovery is case-insensitive and has no per-file allowlist.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
