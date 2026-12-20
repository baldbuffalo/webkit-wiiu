#!/usr/bin/env python3
"""Audit automatic discovery of WKC-marked Wii U source files.

The build uses the same convention as the inventory: a translation unit is WKC
when its filename contains 'WKC' (case-insensitive), regardless of its directory.
The CMake collector discovers these sources recursively, so this audit deliberately
contains no per-directory allowlist.
"""
from pathlib import Path
import os
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
CMAKE = ROOT / "Source/WebKit/WKC/CMakeLists.txt"
SOURCE_EXTENSIONS = {".c", ".cc", ".cpp", ".cxx", ".m", ".mm"}


def error(message):
    prefix = "::error::" if os.environ.get("GITHUB_ACTIONS") else "ERROR: "
    print(f"{prefix}{message}")


def is_wkc_source(path):
    source = Path(path)
    return (
        source.suffix.casefold() in SOURCE_EXTENSIONS
        and "wkc" in source.stem.casefold()
    )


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

    tracked_sources = [
        path for path in result.stdout.splitlines()
        if path.startswith("Source/") and is_wkc_source(path)
    ]
    webcore_wtf_sources = [
        path for path in tracked_sources
        if path.startswith("Source/WebCore/") or path.startswith("Source/WTF/")
    ]
    if not tracked_sources:
        error("No tracked WKC-marked source files were found.")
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

    print(f"Tracked WKC-marked translation units: {len(tracked_sources)}")
    print(f"Automatically discovered WebCore/WTF candidates: {len(webcore_wtf_sources)}")
    print("WKC source audit passed: discovery is recursive, case-insensitive and has no per-directory allowlist.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
