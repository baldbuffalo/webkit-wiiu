#!/usr/bin/env python3
"""Audit WKC-named source discovery across the complete repository working tree."""
from pathlib import Path
import os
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

    # Walk the full repository working tree without Git membership checks,
    # a Source/ prefix, or directory allowlists/denylists.
    repository_sources = [
        path for path in ROOT.rglob("*")
        if path.is_file() and is_wkc_source_file(path)
    ]
    if not repository_sources:
        error("No WKC-named source files were found anywhere in the repository.")
        return 1

    cmake = CMAKE.read_text(encoding="utf-8")
    required_cmake_fragments = (
        "function(_wkc_collect_sources_with_marker",
        "file(GLOB_RECURSE _wkc_repository_paths",
        "CONFIGURE_DEPENDS",
        "LIST_DIRECTORIES false",
        '_wkc_collect_sources_with_marker(_WKC_ALL_REPOSITORY_SOURCES "${_WKC_REPO_ROOT}")',
        "list(APPEND WKC_WEBKIT_SOURCES ${_WKC_ALL_REPOSITORY_SOURCES})",
    )
    missing = [fragment for fragment in required_cmake_fragments if fragment not in cmake]
    if missing:
        for fragment in missing:
            error("Full-repository WKC source discovery is missing from CMake: " + fragment)
        return 1

    if "git -C" in cmake and "ls-files" in cmake:
        error("The CMake WKC inventory still depends on Git-tracked file membership.")
        return 1

    if "WKCBrowserNavigation.cpp" in cmake:
        error("A one-off WKCBrowserNavigation.cpp source exclusion remains in CMake.")
        return 1

    print(f"WKC-named source files found across the repository working tree: {len(repository_sources)}")
    print("WKC source audit passed: recursive filesystem discovery has no path allowlist or denylist.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
