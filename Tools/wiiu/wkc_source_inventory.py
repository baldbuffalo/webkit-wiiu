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

FORMAT_VERSION = 2
TARGET = "WebKitWKC"
_TARGET_MARKER = f"CMakeFiles/{TARGET}.dir/"
_BUILD_OBJECT = re.compile(r"Building (?:C|CXX) object\s+(.+?\.(?:obj|o))(?:\s|$)")
_SOURCE_SUFFIXES = {".c", ".cc", ".cpp", ".cxx", ".m", ".mm"}


def _arguments(entry: dict) -> list[str]:
    raw = entry.get("arguments")
    if isinstance(raw, list):
        return [str(value) for value in raw]
    command = entry.get("command")
    if not isinstance(command, str):
        return []
    return shlex.split(command)


def _compile_object_sources(build_dir: Path) -> dict[str, str]:
    """Map WebKitWKC object outputs to their translation-unit source paths."""
    build_dir = build_dir.resolve()
    compile_commands = build_dir / "compile_commands.json"
    if not compile_commands.is_file():
        raise ValueError(f"Compile commands database is missing: {compile_commands}")
    try:
        entries = json.loads(compile_commands.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read compile commands database: {error}") from error
    if not isinstance(entries, list):
        raise ValueError("Compile commands database must contain a JSON array.")

    objects: dict[str, str] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        arguments = _arguments(entry)
        if not arguments:
            continue

        output_value = None
        for index, argument in enumerate(arguments):
            if argument == "-o" and index + 1 < len(arguments):
                output_value = arguments[index + 1]
                break
            if argument.startswith("-o") and argument != "-o":
                output_value = argument[2:]
                break
        source_value = entry.get("file")
        if not output_value or not isinstance(source_value, str) or not source_value:
            continue

        directory = Path(entry.get("directory") or str(build_dir))
        if not directory.is_absolute():
            directory = build_dir / directory

        output = Path(output_value)
        if not output.is_absolute():
            output = directory / output
        output = Path(os.path.abspath(str(output)))
        try:
            relative_output = output.relative_to(build_dir).as_posix()
        except ValueError:
            continue
        if output.suffix not in (".obj", ".o") or _TARGET_MARKER not in relative_output:
            continue

        source = Path(source_value)
        if not source.is_absolute():
            source = directory / source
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
            f"No {TARGET} compiler object outputs were found in {compile_commands}."
        )
    return objects


def is_wkc_source_file(source_path: str | Path) -> bool:
    """Identify WKC adapters and Wii U/WKC platform sources, excluding shared engine TUs."""
    normalized = str(source_path).replace("\\", "/")
    path = PurePosixPath(normalized)
    parts = tuple(part.casefold() for part in path.parts)
    if path.suffix.casefold() not in _SOURCE_SUFFIXES:
        return False

    def has_sequence(sequence: tuple[str, ...]) -> bool:
        width = len(sequence)
        return any(
            parts[index:index + width] == sequence
            for index in range(len(parts) - width + 1)
        )

    if has_sequence(("source", "webkit", "wkc")):
        return True
    if has_sequence(("source", "wtf", "wtf", "wiiu")):
        return True

    webcore_index = next(
        (
            index for index in range(len(parts) - 1)
            if parts[index:index + 2] == ("source", "webcore")
        ),
        None,
    )
    if webcore_index is not None and any(
        part in {"wkc", "wiiu"} for part in parts[webcore_index + 2:]
    ):
        return True

    return path.stem.casefold().endswith("wkc")


def read_target_object_inventory(build_dir: Path) -> list[str]:
    """Return all WebKitWKC object outputs from the active compile database."""
    return sorted(_compile_object_sources(build_dir))


def read_wkc_source_object_inventory(build_dir: Path) -> list[str]:
    """Return only object outputs owned by WKC adapters/platform implementations."""
    source_by_object = _compile_object_sources(build_dir)
    objects = sorted(
        output for output, source in source_by_object.items()
        if is_wkc_source_file(source)
    )
    if not objects:
        raise ValueError(
            f"No WKC-owned source objects were found in {build_dir / 'compile_commands.json'}."
        )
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
        if _TARGET_MARKER not in value or path.suffix not in (".obj", ".o"):
            raise ValueError(f"Not a {TARGET} object output: {value}")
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


def capture_inventory(source_build_dir: Path, output: Path) -> list[str]:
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

    objects = read_wkc_source_object_inventory(source_build_dir)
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
) -> list[str]:
    """Emit WKC-only Ninja object targets and the matching progress inventory."""
    build_dir = build_dir.resolve()
    objects = load_inventory(inventory_file)
    current_objects = set(read_wkc_source_object_inventory(build_dir))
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
        "Shared WTF, JavaScriptCore and full-page WebCore sources are excluded."
    )
    return objects


def finalize_inventory(build_dir: Path, inventory_file: Path, manifest: Path) -> list[str]:
    """Confirm only the selected WKC object targets are clean and write their manifest."""
    build_dir = build_dir.resolve()
    objects = load_inventory(inventory_file)
    current_objects = set(read_wkc_source_object_inventory(build_dir))
    missing_from_graph = sorted(set(objects) - current_objects)
    if missing_from_graph:
        raise ValueError(
            f"{len(missing_from_graph)} WKC-owned object(s) are absent from the active graph."
        )

    missing_files = [
        value for value in objects
        if not (build_dir / PurePosixPath(value)).is_file()
    ]
    if missing_files:
        preview = "\n".join(f"  - {value}" for value in missing_files[:30])
        raise ValueError(
            f"{len(missing_files)} WKC object output(s) are missing after the WKC build:\n{preview}"
        )

    result = subprocess.run(
        ["ninja", "-C", str(build_dir), "-n", "-d", "explain", *objects],
        cwd=build_dir.parent,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise ValueError(f"Could not inspect completed WKC object targets with Ninja: {detail}")

    inventory_absolute = {
        os.path.abspath(str(build_dir / PurePosixPath(value))) for value in objects
    }
    pending: set[str] = set()
    for line in (result.stdout + "\n" + result.stderr).splitlines():
        match = _BUILD_OBJECT.search(line)
        if not match:
            continue
        output = Path(match.group(1))
        if not output.is_absolute():
            output = build_dir / output
        normalized = os.path.abspath(str(output))
        if normalized in inventory_absolute:
            pending.add(normalized)
    if pending:
        preview = "\n".join(
            f"  - {Path(value).relative_to(build_dir).as_posix()}"
            for value in sorted(pending)[:30]
        )
        raise ValueError(
            f"Ninja still has {len(pending)} WKC object(s) pending after the WKC build:\n{preview}"
        )

    manifest.parent.mkdir(parents=True, exist_ok=True)
    manifest.write_text("".join(f"{value}\n" for value in objects), encoding="utf-8")
    print(f"Saved WKC-only object manifest: {len(objects)} objects.")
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
        if not source.is_file():
            raise ValueError(f"Successful WKC object is missing: {value}")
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
        if not source.is_file():
            raise ValueError(f"Restored WKC cache object is missing: {value}")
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
    capture.add_argument("--output", required=True)

    prepare = subparsers.add_parser("prepare")
    prepare.add_argument("--build-dir", required=True)
    prepare.add_argument("--inventory-file", required=True)
    prepare.add_argument("--progress-inventory", required=True)
    prepare.add_argument("--target-list", required=True)

    finalize = subparsers.add_parser("finalize")
    finalize.add_argument("--build-dir", required=True)
    finalize.add_argument("--inventory-file", required=True)
    finalize.add_argument("--manifest", required=True)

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
            capture_inventory(Path(args.source_build_dir), Path(args.output))
        elif args.command == "prepare":
            prepare_inventory(
                Path(args.build_dir),
                Path(args.inventory_file),
                Path(args.progress_inventory),
                Path(args.target_list),
            )
        elif args.command == "finalize":
            finalize_inventory(
                Path(args.build_dir), Path(args.inventory_file), Path(args.manifest)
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
