#!/usr/bin/env python3
"""Audit automatic discovery of WKC-marked Wii U engine source files."""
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
        ["git", "-c", f"safe.directory={ROOT}", "ls-tree", "-r", "--name-only", "HEAD", "--", "Source"],
        cwd=ROOT, check=False, capture_output=True, text=True, encoding="utf-8",
    )
    if result.returncode:
        result = subprocess.run(
            ["git", "-c", f"safe.directory={ROOT}", "ls-files", "--cached", "--full-name", "--", "Source"],
            cwd=ROOT, check=False, capture_output=True, text=True, encoding="utf-8",
        )
        if result.returncode:
            error("Cannot enumerate tracked Source files: " + result.stderr.strip())
            return 1
        print("Git tree walk unavailable; using the tracked index for the source inventory.")

    # Source/WebKit's public API tree is not a WKC port directory: names such
    # as WKContext and WKCookieManager contain "WKC" by coincidence. The
    # WebKit port sources live under Source/WebKit/WKC; WebCore, WTF and JSC
    # are scanned recursively by their component collectors.
    tracked_sources = [
        path for path in result.stdout.splitlines()
        if is_wkc_source_file(path)
    ]
    if not tracked_sources:
        error("No tracked WKC-marked engine source files were found.")
        return 1

    cmake = CMAKE.read_text(encoding="utf-8")
    required_cmake_fragments = (
        "function(_wkc_collect_sources_with_marker",
        '_wkc_collect_sources_with_marker(_WKC_WTF_ADAPTER_SOURCES "${WTF_DIR}")',
        '_wkc_collect_sources_with_marker(_WKC_WEBCORE_ADAPTER_SOURCES "${WEBCORE_DIR}")',
        '_wkc_collect_sources_with_marker(_WKC_JSC_ADAPTER_SOURCES "${JSC_DIR}")',
        '_wkc_collect_sources_with_marker(_WKC_WEBKIT_MARKED_SOURCES "${WKC_DIR}")',
    )
    missing = [fragment for fragment in required_cmake_fragments if fragment not in cmake]
    if missing:
        for fragment in missing:
            error("Automatic WKC source discovery is missing from CMake: " + fragment)
        return 1

    if "WKCBrowserNavigation.cpp" in cmake:
        error("A one-off WKCBrowserNavigation.cpp source exclusion remains in CMake.")
        return 1

    print(f"Tracked WKC-port translation units in engine roots: {len(tracked_sources)}")
    print("WKC source audit passed: recursive filename discovery is case-insensitive and has no per-file allowlist.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
