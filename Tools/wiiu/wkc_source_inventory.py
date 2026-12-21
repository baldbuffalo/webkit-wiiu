#!/usr/bin/env python3
"""Select, cache and restore only WKC-owned source objects in the full WebKit graph."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath

FORMAT_VERSION = 3
TARGET = "WKC-owned-objects"
_BUILD_OBJECT = re.compile(r"Building (?:C|CXX) object\s+(.+?\.(?:obj|o))(?:\s|$)")
_SOURCE_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".m", ".mm"}


def _ninja_object_sources(build_dir: Path, ninja_commands: Path) -> dict[str, str]:
    """Map WebKitWKC object outputs to source files using Ninja's real build graph."""
    build_dir = build_dir.resolve()
    ninja_commands = ninja_commands.resolve()
    if not ninja_commands.is_file():
        raise ValueError(f"Ninja command listing is missing: {ninja_commands}")

    objects: dict[str, str] = {}
    try:
        command_lines = ninja_commands.read_text(encoding="utf-8").splitlines()
    except OSError as error:
        raise ValueError(f"Could not read Ninja command listing: {error}") from error

    for command in command_lines:
        try:
            arguments = shlex.split(command)
        except ValueError as error:
            raise ValueError(f"Could not parse a Ninja compile command: {error}") from error
        # Ninja emits CMake compile commands as either a direct compiler
        # invocation or "cd <working-directory> && <compiler> ...".
        command_directory = build_dir
        if len(arguments) >= 4 and arguments[0] == "cd" and arguments[2] == "&&":
            command_directory = Path(arguments[1])
            if not command_directory.is_absolute():
                command_directory = build_dir / command_directory
            command_directory = command_directory.resolve()
            arguments = arguments[3:]

        try:
            compile_index = arguments.index("-c")
        except ValueError:
            continue
        if compile_index + 1 >= len(arguments):
            continue

        output_value = None
        for index, argument in enumerate(arguments):
            if argument == "-o" and index + 1 < len(arguments):
                output_value = arguments[index + 1]
                break
            if argument.startswith("-o") and argument != "-o":
                output_value = argument[2:]
                break
        if not output_value:
            continue

        output = Path(output_value)
        if not output.is_absolute():
            output = command_directory / output
        output = Path(os.path.abspath(str(output)))
        try:
            relative_output = output.relative_to(build_dir).as_posix()
        except ValueError:
            continue
        output_parts = PurePosixPath(relative_output).parts
        if (
            output.suffix not in (".obj", ".o")
            or "CMakeFiles" not in output_parts
            or "WebKitWKC.dir" not in output_parts
        ):
            continue

        source = Path(arguments[compile_index + 1])
        if not source.is_absolute():
            source = command_directory / source
        source_text = Path(os.path.abspath(str(source))).as_posix()

        previous_source = objects.get(relative_output)
        if previous_source is not None and previous_source != source_text:
            raise ValueError(
                f"WebKitWKC output {relative_output} maps to multiple sources: "
                f"{previous_source} and {source_text}"
            )
        objects[relative_output] = source_text

    if not objects:
        raise ValueError(
            f"No WebKitWKC object outputs were found in Ninja command listing {ninja_commands}."
        )
    return objects


def is_wkc_source_file(source_path: str | Path) -> bool:
    """Match source translation units anywhere in the repository by filename.

    The Git-tracked repository scan is responsible for excluding untracked
    generated files and build outputs. This predicate deliberately has no
    directory restriction: a matching file may live anywhere in the repo.
    """
    path = PurePosixPath(str(source_path).replace("\\", "/"))
    return (
        path.suffix.casefold() in _SOURCE_SUFFIXES
        and "wkc" in path.stem.casefold()
    )

def _git_tracked_wkc_source_paths(build_dir: Path) -> set[str]:
    """Return absolute paths for all Git-tracked WKC-named sources in the repo."""
    root_result = subprocess.run(
        ["git", "-c", "safe.directory=*", "-C", str(build_dir.resolve()),
         "rev-parse", "--show-toplevel"],
        check=False, capture_output=True, text=True, encoding="utf-8",
    )
    if root_result.returncode:
        raise ValueError(
            "Could not locate the Git repository for the WKC build inventory: "
            + root_result.stderr.strip()
        )
    repo_root = Path(root_result.stdout.strip()).resolve()

    tracked_result = subprocess.run(
        ["git", "-c", f"safe.directory={repo_root}", "-C", str(repo_root),
         "ls-files", "--full-name"],
        check=False, capture_output=True, text=True, encoding="utf-8",
    )
    if tracked_result.returncode:
        raise ValueError(
            "Could not enumerate Git-tracked repository files for the WKC build inventory: "
            + tracked_result.stderr.strip()
        )

    return {
        (repo_root / relative_path).resolve().as_posix()
        for relative_path in tracked_result.stdout.splitlines()
        if is_wkc_source_file(relative_path)
    }

def read_target_object_inventory(build_dir: Path, ninja_commands: Path) -> list[str]:
    """Return all WebKitWKC object outputs from the active Ninja graph."""
    return sorted(_ninja_object_sources(build_dir, ninja_commands))


def read_wkc_source_object_inventory(build_dir: Path, ninja_commands: Path) -> list[str]:
    """Return WebKitWKC objects backed by Git-tracked WKC-named repo sources."""
    source_by_object = _ninja_object_sources(build_dir, ninja_commands)
    tracked_sources = _git_tracked_wkc_source_paths(build_dir)
    objects = sorted(
        output for output, source in source_by_object.items()
        if Path(source).resolve().as_posix() in tracked_sources
    )
    if not objects:
        raise ValueError("No WKC-named repository source objects were found in the WebKitWKC Ninja graph.")
    return objects


def _validate_object_paths(values: object) -> list[str]:
    if not isinstance(values, list) or not values:
        raise ValueError("The WKC-only object inventory must be a non-empty JSON array.")
    objects: list[str] = []
    seen: set[str] = set()
    for index, value in enumerate(values, 1):
        if not isinstance(value, str) or not value:
            raise ValueError(f"Invalid WKC object path at inventory entry {index}.")
        path = PurePosixPath(value)
        if path.is_absolute() or ".." in path.parts:
            raise ValueError(f"WKC object path escapes the build directory: {value}")
        if "CMakeFiles" not in path.parts or path.suffix not in (".obj", ".o"):
            raise ValueError(f"Not a CMake object output: {value}")
        normalized = path.as_posix()
        if normalized in seen:
            raise ValueError(f"Duplicate WKC object path in inventory: {normalized}")
        seen.add(normalized)
        objects.append(normalized)
    return sorted(objects)


def load_inventory(path: Path) -> list[str]:
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read WKC-only object inventory {path}: {error}") from error
    if not isinstance(payload, dict):
        raise ValueError("WKC-only object inventory must be a JSON object.")
    if payload.get("format_version") != FORMAT_VERSION or payload.get("target") != TARGET:
        raise ValueError("WKC-only object inventory has an unsupported format or target.")
    return _validate_object_paths(payload.get("objects"))


def _write_json(path: Path, payload: dict | list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def capture_inventory(source_build_dir: Path, output: Path, ninja_commands: Path) -> list[str]:
    """Capture WKC-owned objects from the same full-profile graph used by Page build."""
    source_build_dir = source_build_dir.resolve()
    cache_file = source_build_dir / "CMakeCache.txt"
    if not cache_file.is_file():
        raise ValueError(f"CMake cache is missing: {cache_file}")
    cache_text = cache_file.read_text(encoding="utf-8", errors="replace")
    if not re.search(r"^WKC_ENABLE_FULL_WEBCORE:BOOL=ON$", cache_text, re.MULTILINE):
        raise ValueError(
            "WKC-only source capture requires the full-WebCore CMake profile. "
            "WKC and Page build must use the same compile graph and flags."
        )

    objects = read_wkc_source_object_inventory(source_build_dir, ninja_commands)
    _write_json(
        output,
        {"format_version": FORMAT_VERSION, "target": TARGET, "objects": objects},
    )
    print(f"Captured WKC-only source inventory: {len(objects)} WKC-owned translation units.")
    return objects


def prepare_inventory(
    build_dir: Path,
    inventory_file: Path,
    progress_inventory: Path,
    target_list: Path,
    ninja_commands: Path,
) -> list[str]:
    """Emit WKC-only Ninja object targets and the matching progress inventory."""
    build_dir = build_dir.resolve()
    objects = load_inventory(inventory_file)
    current_objects = set(read_wkc_source_object_inventory(build_dir, ninja_commands))
    missing = sorted(set(objects) - current_objects)
    if missing:
        preview = "\n".join(f"  - {value}" for value in missing[:30])
        raise ValueError(
            f"{len(missing)} saved WKC object(s) are absent from the active WKC source graph:\n{preview}"
        )

    # Migrate old manifests that also listed shared WTF/JSC/WebCore objects.
    old_manifest = build_dir / ".wkc-bootstrap-objects"
    if old_manifest.is_file():
        previous = {
            line.strip()
            for line in old_manifest.read_text(encoding="utf-8", errors="replace").splitlines()
            if line.strip()
        }
        retained = sorted(set(objects) & previous)
        old_manifest.write_text(
            "".join(f"{value}\n" for value in retained), encoding="utf-8"
        )

    absolute_inventory = [
        os.path.abspath(str(build_dir / PurePosixPath(value))) for value in objects
    ]
    _write_json(progress_inventory, absolute_inventory)
    target_list.parent.mkdir(parents=True, exist_ok=True)
    target_list.write_text("".join(f"{value}\n" for value in objects), encoding="utf-8")
    print(
        f"Prepared WKC-only build inventory: {len(objects)} WKC-owned translation units. "
        "Non-WKC shared engine sources are excluded."
    )
    return objects


def finalize_inventory(build_dir: Path, inventory_file: Path, manifest: Path, ninja_commands: Path) -> list[str]:
    """Record WKC membership after Ninja successfully builds the explicit object targets."""
    build_dir = build_dir.resolve()
    objects = load_inventory(inventory_file)
    current_objects = set(read_wkc_source_object_inventory(build_dir, ninja_commands))
    missing_from_graph = sorted(set(objects) - current_objects)
    if missing_from_graph:
        raise ValueError(
            f"{len(missing_from_graph)} WKC-owned object(s) are absent from the active graph."
        )

    # The preceding Ninja command already built these explicit object targets
    # successfully. Record their membership without hashing or probing each file.
    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("".join(f"{value}\n" for value in objects), encoding="utf-8")
    print(f"Recorded WKC-only object manifest after successful Ninja build: {len(objects)} objects.")
    return objects


def snapshot_wkc_cache(build_dir: Path, inventory_file: Path, cache_dir: Path) -> int:
    """Stage only successfully completed WKC objects for the following Page build step."""
    build_dir = build_dir.resolve()
    cache_dir = cache_dir.resolve()
    if cache_dir == build_dir or cache_dir.is_relative_to(build_dir) or build_dir.is_relative_to(cache_dir):
        raise ValueError("WKC cache staging directory must be separate from the active build directory.")
    if cache_dir.exists() or cache_dir.is_symlink():
        raise ValueError(f"Refusing to overwrite an existing WKC cache staging directory: {cache_dir}")

    objects = load_inventory(inventory_file)
    manifest = build_dir / ".wkc-bootstrap-objects"
    saved = {
        line.strip()
        for line in manifest.read_text(encoding="utf-8").splitlines()
        if line.strip()
    } if manifest.is_file() else set()
    if saved != set(objects):
        raise ValueError(
            "The WKC-only manifest is incomplete; refusing to snapshot a partial WKC cache."
        )

    cache_dir.mkdir(parents=True)
    for value in objects:
        source = build_dir / PurePosixPath(value)
        destination = cache_dir / PurePosixPath(value)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    (cache_dir / ".wkc-bootstrap-objects").write_text(
        "".join(f"{value}\n" for value in objects), encoding="utf-8"
    )
    print(f"Snapshotted WKC-only cache: {len(objects)} successful object files.")
    return len(objects)


def restore_wkc_cache(build_dir: Path, inventory_file: Path, cache_dir: Path) -> int:
    """Restore the WKC-only object subset into the full page build directory."""
    build_dir = build_dir.resolve()
    cache_dir = cache_dir.resolve()
    if cache_dir == build_dir or cache_dir.is_relative_to(build_dir) or build_dir.is_relative_to(cache_dir):
        raise ValueError("WKC cache directory must be separate from the active build directory.")

    objects = load_inventory(inventory_file)
    manifest_path = cache_dir / ".wkc-bootstrap-objects"
    try:
        cached = {
            line.strip()
            for line in manifest_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        }
    except OSError as error:
        raise ValueError(f"WKC cache manifest is missing: {manifest_path}") from error
    if cached != set(objects):
        raise ValueError("Restored WKC cache does not match the active WKC source inventory.")

    for value in objects:
        source = cache_dir / PurePosixPath(value)
        destination = build_dir / PurePosixPath(value)
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    print(f"Restored WKC-only cache into Page build: {len(objects)} object files.")
    return len(objects)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)

    capture = subparsers.add_parser("capture")
    capture.add_argument("--source-build-dir", required=True)
    capture.add_argument("--ninja-commands", required=True)
    capture.add_argument("--output", required=True)

    prepare = subparsers.add_parser("prepare")
    prepare.add_argument("--build-dir", required=True)
    prepare.add_argument("--inventory-file", required=True)
    prepare.add_argument("--progress-inventory", required=True)
    prepare.add_argument("--target-list", required=True)
    prepare.add_argument("--ninja-commands", required=True)

    finalize = subparsers.add_parser("finalize")
    finalize.add_argument("--build-dir", required=True)
    finalize.add_argument("--inventory-file", required=True)
    finalize.add_argument("--manifest", required=True)
    finalize.add_argument("--ninja-commands", required=True)

    snapshot = subparsers.add_parser("snapshot")
    snapshot.add_argument("--build-dir", required=True)
    snapshot.add_argument("--inventory-file", required=True)
    snapshot.add_argument("--cache-dir", required=True)

    restore = subparsers.add_parser("restore")
    restore.add_argument("--build-dir", required=True)
    restore.add_argument("--inventory-file", required=True)
    restore.add_argument("--cache-dir", required=True)

    return parser.parse_args()


def main() -> int:
    args = parse_args()
    try:
        if args.command == "capture":
            capture_inventory(Path(args.source_build_dir), Path(args.output), Path(args.ninja_commands))
        elif args.command == "prepare":
            prepare_inventory(
                Path(args.build_dir),
                Path(args.inventory_file),
                Path(args.progress_inventory),
                Path(args.target_list),
                Path(args.ninja_commands),
            )
        elif args.command == "finalize":
            finalize_inventory(
                Path(args.build_dir), Path(args.inventory_file), Path(args.manifest),
                Path(args.ninja_commands)
            )
        elif args.command == "snapshot":
            snapshot_wkc_cache(
                Path(args.build_dir), Path(args.inventory_file), Path(args.cache_dir)
            )
        elif args.command == "restore":
            restore_wkc_cache(
                Path(args.build_dir), Path(args.inventory_file), Path(args.cache_dir)
            )
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(f"::error::{error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
