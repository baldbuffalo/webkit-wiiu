#!/usr/bin/env python3
"""Show WebKit source-object progress without exposing Ninja's task counter."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path
from typing import Iterable, Iterator

_PROGRESS = re.compile(r"^\s*\[\d+/\d+\]\s*(.*)$")
_BUILD_OBJECT = re.compile(r"^Building (?:C|CXX) object\s+(.+?\.(?:obj|o))(?:\s|$)")


def normalize_output(value: str, build_dir: Path) -> str:
    path = Path(value)
    if not path.is_absolute():
        path = build_dir / path
    return os.path.abspath(str(path))


def prepare_full_target_inventory(
    *,
    build_dir: Path,
    inventory_path: Path,
    dry_run_log: Path,
    initial_count_output: Path,
) -> tuple[int, int]:
    """Capture every WebKitWKC target translation unit, including WKC and full WebCore."""
    build_dir = build_dir.resolve()
    compile_commands = build_dir / "compile_commands.json"
    try:
        entries = json.loads(compile_commands.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ValueError(f"Could not read full-profile compile database: {error}") from error
    if not isinstance(entries, list):
        raise ValueError("Full-profile compile database must contain a JSON array.")

    inventory: set[str] = set()
    target_directory = "CMakeFiles/WebKitWKC.dir/"
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        raw_arguments = entry.get("arguments")
        if isinstance(raw_arguments, list):
            arguments = [str(value) for value in raw_arguments]
        else:
            command = entry.get("command")
            if not isinstance(command, str):
                continue
            try:
                arguments = shlex.split(command)
            except ValueError as error:
                raise ValueError(f"Could not parse a full-profile compile command: {error}") from error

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

        directory = Path(entry.get("directory") or str(build_dir))
        if not directory.is_absolute():
            directory = build_dir / directory
        output = Path(output_value)
        if not output.is_absolute():
            output = directory / output
        output = Path(os.path.abspath(str(output)))
        try:
            relative = output.relative_to(build_dir).as_posix()
        except ValueError:
            continue
        if relative.startswith(target_directory) and output.suffix in (".obj", ".o"):
            inventory.add(str(output))

    if not inventory:
        raise ValueError(
            "No WebKitWKC target object outputs were found in the full-profile compile database."
        )

    inventory_path.parent.mkdir(parents=True, exist_ok=True)
    inventory_path.write_text(
        json.dumps(sorted(inventory), indent=2) + "\n",
        encoding="utf-8",
    )

    successful_outputs: set[str] = set()
    ninja_log = build_dir / ".ninja_log"
    if ninja_log.is_file():
        for raw_line in ninja_log.read_text(encoding="utf-8", errors="replace").splitlines():
            if not raw_line or raw_line.startswith("#"):
                continue
            fields = raw_line.split("\t")
            if len(fields) >= 5:
                successful_outputs.add(normalize_output(fields[3], build_dir))

    pending_outputs: set[str] = set()
    try:
        dry_run_lines = dry_run_log.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError as error:
        raise ValueError(f"Could not read the full-profile Ninja dry-run: {error}") from error
    for line in dry_run_lines:
        progress_match = _PROGRESS.match(line)
        if not progress_match:
            continue
        object_match = _BUILD_OBJECT.match(progress_match.group(1))
        if object_match:
            output = normalize_output(object_match.group(1), build_dir)
            if output in inventory:
                pending_outputs.add(output)

    cached_outputs = {
        output for output in inventory
        if Path(output).is_file()
        and output in successful_outputs
        and output not in pending_outputs
    }
    initial_count = len(cached_outputs)
    initial_count_output.parent.mkdir(parents=True, exist_ok=True)
    initial_count_output.write_text(f"{initial_count}\n", encoding="utf-8")
    return len(inventory), initial_count


def read_initial_outputs(manifest_path: Path, build_dir: Path, inventory: set[str]) -> set[str]:
    """Read trusted successful output paths without checking the output files."""
    try:
        values = manifest_path.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        # The first build has no prior successful-output manifest.
        return set()
    except OSError as error:
        raise ValueError(f"Could not read successful-output manifest {manifest_path}: {error}") from error
    return {
        normalize_output(value.strip(), build_dir)
        for value in values
        if value.strip()
    } & inventory




def pending_outputs_from_lines(
    lines: Iterable[str],
    *,
    build_dir: Path,
    inventory: set[str],
) -> set[str]:
    """Return WebKit object outputs Ninja schedules in the current build."""
    pending: set[str] = set()
    for raw_line in lines:
        for line in re.split(r"[\\r\\n]+", raw_line):
            match = _PROGRESS.match(line)
            if not match:
                continue
            object_match = _BUILD_OBJECT.match(match.group(1))
            if not object_match:
                continue
            output = normalize_output(object_match.group(1), build_dir)
            if output in inventory:
                pending.add(output)
    return pending


def read_pending_outputs_from_ninja(
    build_dir: Path,
    target_list_path: Path,
    inventory: set[str],
) -> set[str]:
    """Ask Ninja which inventory objects it will build; do not inspect cache files."""
    try:
        targets = [
            line.strip()
            for line in target_list_path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
    except OSError as error:
        raise ValueError(f"Could not read WKC target list {target_list_path}: {error}") from error
    if not targets:
        raise ValueError(f"WKC target list is empty: {target_list_path}")

    result = subprocess.run(
        ["ninja", "-C", str(build_dir), "-n", *targets],
        cwd=build_dir.parent,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip()
        raise ValueError(f"Could not query pending WKC object targets with Ninja: {detail}")

    return pending_outputs_from_lines(
        (result.stdout + "\\n" + result.stderr).splitlines(),
        build_dir=build_dir,
        inventory=inventory,
    )


def source_name(object_output: str) -> str:
    source = object_output
    if source.endswith(".obj"):
        source = source[:-4]
    elif source.endswith(".o"):
        source = source[:-2]
    marker = "/Source/"
    if marker in source:
        return "Source/" + source.split(marker, 1)[1]
    return Path(source).name


def rewrite_ninja_lines(
    lines: Iterable[str],
    *,
    build_dir: Path,
    inventory: set[str],
    total_count: int,
    initial_count: int,
    initial_outputs: set[str] | None = None,
) -> Iterator[str]:
    """Strip Ninja counters and count unique WebKit object outputs only."""
    processed = initial_count
    seen: set[str] = set(initial_outputs or ())

    for raw_line in lines:
        for line in re.split(r"[\r\n]+", raw_line):
            if not line:
                continue

            match = _PROGRESS.match(line)
            if not match:
                yield line
                continue

            description = match.group(1)
            if "Re-checking globbed directories" in description:
                continue

            object_match = _BUILD_OBJECT.match(description)
            if object_match:
                output = normalize_output(object_match.group(1), build_dir)
                if output in inventory:
                    if output not in seen:
                        seen.add(output)
                        processed += 1
                    yield (
                        f"WebKit source files processed: {processed}/{total_count} "
                        f"— Building {source_name(output)}"
                    )
                    continue

            # Keep useful Ninja status text, but never its unrelated [current/total].
            yield description


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--build-dir", required=True, help="CMake/Ninja build directory")
    parser.add_argument("--inventory", required=True, help="JSON array of absolute object-output paths")
    parser.add_argument("--initial-count", type=int, help="Successful cached object outputs")
    parser.add_argument("--initial-manifest", help="newline-separated successful-output manifest")
    parser.add_argument("--target-list", help="WKC object-target list used to identify objects Ninja will rebuild")
    parser.add_argument(
        "--prepare-full-target",
        action="store_true",
        help="capture all WebKitWKC target objects, including WKC and full WebCore, from compile_commands.json",
    )
    parser.add_argument("--dry-run-log", help="saved full-target Ninja dry-run used to identify pending objects")
    parser.add_argument("--initial-count-output", help="write the clean cached-object count to this file")
    args = parser.parse_args()
    if args.prepare_full_target:
        if not args.dry_run_log or not args.initial_count_output:
            parser.error("--prepare-full-target requires --dry-run-log and --initial-count-output")
    elif args.initial_count is None:
        parser.error("--initial-count is required when filtering build output")
    return args


def main() -> int:
    args = parse_args()
    build_dir = Path(args.build_dir).resolve()
    inventory_path = Path(args.inventory)
    if args.prepare_full_target:
        try:
            total_count, initial_count = prepare_full_target_inventory(
                build_dir=build_dir,
                inventory_path=inventory_path,
                dry_run_log=Path(args.dry_run_log),
                initial_count_output=Path(args.initial_count_output),
            )
        except (OSError, ValueError) as error:
            print(f"Could not prepare full WebKit source inventory: {error}", file=sys.stderr)
            return 2
        print(
            "Full WebKit source inventory (including WKC): "
            f"{total_count} translation units; {initial_count} already built and clean; "
            f"{total_count - initial_count} remaining."
        )
        return 0

    try:
        values = json.loads(inventory_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        print(f"Could not read WebKit source-object inventory: {error}", file=sys.stderr)
        return 2
    if not isinstance(values, list) or not values or not all(isinstance(item, str) for item in values):
        print("WebKit source-object inventory must be a non-empty JSON array of paths.", file=sys.stderr)
        return 2

    inventory = {normalize_output(value, build_dir) for value in values}
    total_count = len(inventory)
    initial_outputs: set[str] = set()
    if args.initial_manifest:
        try:
            initial_outputs = read_initial_outputs(Path(args.initial_manifest), build_dir, inventory)
        except ValueError as error:
            print(str(error), file=sys.stderr)
            return 2
        if args.target_list and initial_outputs:
            pending_outputs = read_pending_outputs_from_ninja(
                build_dir,
                Path(args.target_list),
                inventory,
            )
            pending_cached_outputs = initial_outputs & pending_outputs
            initial_outputs -= pending_outputs
            print(
                f"Saved successful WKC objects: {len(initial_outputs) + len(pending_cached_outputs)}; "
                f"scheduled for rebuild: {len(pending_cached_outputs)}; "
                f"unchanged cached objects: {len(initial_outputs)}."
            )
        # Only cached outputs Ninja will leave untouched belong in the starting count.
        args.initial_count = len(initial_outputs)
    if args.initial_count < 0 or args.initial_count > total_count:
        print(
            f"Cached WebKit source-file count {args.initial_count} is outside the inventory "
            f"of {total_count} files.",
            file=sys.stderr,
        )
        return 2

    for line in rewrite_ninja_lines(
        sys.stdin,
        build_dir=build_dir,
        inventory=inventory,
        total_count=total_count,
        initial_count=args.initial_count,
        initial_outputs=initial_outputs,
    ):
        print(line, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
