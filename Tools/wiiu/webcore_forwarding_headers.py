#!/usr/bin/env python3
"""Cache WebCore forwarding-header symlinks inside the generated-WebCore cache."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

CACHE_FORMAT = 1
STUB_NAME = "WebCoreLogDefinitions.h"
STUB_CONTENT = "#pragma once\n"
EXCLUDED_DIRECTORIES = {
    "soup",
    "cf",
    "cocoa",
    "cg",
    "coretext",
    "ca",
    "avfoundation",
}
EXCLUDED_HEADERS = {
    "PlatformPattern.h",
    "PlatformImage.h",
    "PlatformPath.h",
    "FontCustomPlatformData.h",
}
PREFERRED_HEADERS = {
    "Logging.h": "platform/Logging.h",
    "ThreadGlobalData.h": "platform/ThreadGlobalData.h",
    "PopupMenu.h": "platform/PopupMenu.h",
    "SleepDisabler.h": "platform/SleepDisabler.h",
}


def absolute(path: Path) -> Path:
    return Path(os.path.abspath(path))


def build_link_map(webcore_root: Path, destination: Path) -> dict[str, str]:
    """Return basename -> relative symlink target, matching the workflow filters."""
    webcore_root = absolute(webcore_root)
    destination = absolute(destination)
    if not webcore_root.is_dir():
        raise ValueError(f"WebCore source directory is missing: {webcore_root}")

    links: dict[str, str] = {}
    for current_root, directory_names, file_names in os.walk(
        webcore_root, topdown=True, followlinks=False
    ):
        current = Path(current_root)

        # Match the old find exclusions and avoid recursively forwarding the
        # destination directory itself.
        kept_directories = []
        for name in directory_names:
            child = absolute(current / name)
            if name in EXCLUDED_DIRECTORIES:
                continue
            if child == destination or destination in child.parents:
                continue
            kept_directories.append(name)
        directory_names[:] = kept_directories

        for name in file_names:
            if not name.endswith(".h") or name in EXCLUDED_HEADERS:
                continue
            source = absolute(current / name)
            if source == destination or destination in source.parents:
                continue
            links[name] = os.path.relpath(source, destination)

    # Resolve the known ambiguous WebCore/PAL basenames exactly as the old
    # workflow did, with WebCore's platform declarations taking precedence.
    for name, relative_source in PREFERRED_HEADERS.items():
        source = webcore_root / relative_source
        if not source.is_file():
            raise ValueError(f"Required preferred WebCore header is missing: {source}")
        links[name] = os.path.relpath(source, destination)

    # The logging include is satisfied by a small WKC-specific generated stub.
    links.pop(STUB_NAME, None)
    return dict(sorted(links.items()))


def manifest_for(links: dict[str, str]) -> dict:
    return {
        "format": CACHE_FORMAT,
        "links": links,
        "stub_name": STUB_NAME,
        "stub_content": STUB_CONTENT,
    }


def remove_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.exists():
        shutil.rmtree(path)


def write_cache(cache_directory: Path, links: dict[str, str]) -> None:
    cache_directory = absolute(cache_directory)
    remove_path(cache_directory)
    cache_directory.mkdir(parents=True, exist_ok=True)

    # Store link text relative to the final Source/WebCore/WebCore directory,
    # not relative to this staging directory. The symlinks are moved unchanged
    # into that directory on restore.
    for name, target in links.items():
        os.symlink(target, cache_directory / name)

    (cache_directory / STUB_NAME).write_text(STUB_CONTENT, encoding="utf-8")
    (cache_directory / "manifest.json").write_text(
        json.dumps(manifest_for(links), sort_keys=True, indent=2) + "\n",
        encoding="utf-8",
    )


def cache_matches(cache_directory: Path, links: dict[str, str]) -> bool:
    cache_directory = absolute(cache_directory)
    manifest_path = cache_directory / "manifest.json"
    if not manifest_path.is_file():
        return False

    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return False
    if manifest != manifest_for(links):
        return False

    expected_names = set(links) | {STUB_NAME, "manifest.json"}
    try:
        actual_names = {path.name for path in cache_directory.iterdir()}
    except OSError:
        return False
    if actual_names != expected_names:
        return False

    for name, target in links.items():
        cached_link = cache_directory / name
        if not cached_link.is_symlink() or os.readlink(cached_link) != target:
            return False

    stub = cache_directory / STUB_NAME
    return (
        stub.is_file()
        and not stub.is_symlink()
        and stub.read_text(encoding="utf-8") == STUB_CONTENT
    )


def install_cache(
    cache_directory: Path,
    destination: Path,
    links: dict[str, str],
) -> None:
    cache_directory = absolute(cache_directory)
    destination = absolute(destination)
    destination.mkdir(parents=True, exist_ok=True)

    for name, target in links.items():
        cached_link = cache_directory / name
        if not cached_link.is_symlink() or os.readlink(cached_link) != target:
            raise ValueError(f"Cached forwarding header is missing or invalid: {cached_link}")
        destination_link = destination / name
        if destination_link.exists() or destination_link.is_symlink():
            destination_link.unlink()
        os.symlink(target, destination_link)

    cached_stub = cache_directory / STUB_NAME
    if not cached_stub.is_file() or cached_stub.is_symlink():
        raise ValueError(f"Cached WebCore logging stub is missing: {cached_stub}")
    destination_stub = destination / STUB_NAME
    if destination_stub.exists() or destination_stub.is_symlink():
        destination_stub.unlink()
    shutil.copy2(cached_stub, destination_stub)


def write_github_output(path: str | None, cache_hit: bool) -> None:
    if not path:
        return
    with Path(path).open("a", encoding="utf-8") as output:
        output.write(f"cache-hit={'true' if cache_hit else 'false'}\n")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("restore", "create"))
    parser.add_argument("--webcore-root", type=Path, default=Path("Source/WebCore"))
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=Path(".generated-cache/forwarding-headers"),
    )
    parser.add_argument(
        "--destination",
        type=Path,
        default=Path("Source/WebCore/WebCore"),
    )
    parser.add_argument("--github-output")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        links = build_link_map(args.webcore_root, args.destination)
        if args.action == "restore":
            hit = cache_matches(args.cache_dir, links)
            if hit:
                install_cache(args.cache_dir, args.destination, links)
                print(f"Restored {len(links)} WebCore forwarding-header symlinks from cache.")
            else:
                print("WebCore forwarding-header cache is missing or stale; creating it now.")
            write_github_output(args.github_output, hit)
            return 0

        write_cache(args.cache_dir, links)
        install_cache(args.cache_dir, args.destination, links)
        print(f"Created and cached {len(links)} WebCore forwarding-header symlinks.")
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
