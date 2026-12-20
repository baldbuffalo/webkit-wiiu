#!/usr/bin/env python3
"""Tests for the WebKit source-file progress display."""

from __future__ import annotations

import json
import shlex
import tempfile
import unittest
from pathlib import Path

from webkit_source_progress import pending_outputs_from_lines, prepare_full_target_inventory, read_initial_outputs, rewrite_ninja_lines


class WebKitSourceProgressTests(unittest.TestCase):
    def test_full_profile_inventory_counts_cached_objects_without_statting_each_output(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            build_dir = root / "build"
            build_dir.mkdir()
            wkc_object = build_dir / "CMakeFiles/WebKitWKC.dir/Source/WebKit/WKC/WKC.cpp.obj"
            webcore_object = build_dir / "CMakeFiles/WebKitWKC.dir/Source/WebCore/dom/Node.cpp.obj"
            unrelated_object = build_dir / "CMakeFiles/OtherTarget.dir/Source/Other.cpp.obj"
            for path in (wkc_object, webcore_object, unrelated_object):
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(b"object")

            ninja_commands = root / "ninja-commands.txt"
            command_lines = [
                shlex.join([
                    "ccache", "c++", "-o",
                    str(wkc_object.relative_to(build_dir)), "-c",
                    str(root / "Source/WebKit/WKC/WKC.cpp"),
                ]),
                shlex.join([
                    "ccache", "c++", "-o",
                    str(webcore_object.relative_to(build_dir)), "-c",
                    str(root / "Source/WebCore/dom/Node.cpp"),
                ]),
                shlex.join([
                    "ccache", "c++", "-o",
                    str(unrelated_object.relative_to(build_dir)), "-c",
                    str(root / "Source/Other/Other.cpp"),
                ]),
            ]
            ninja_commands.write_text("\n".join(command_lines) + "\n", encoding="utf-8")
            (build_dir / ".ninja_log").write_text(
                "# ninja log v5\n"
                "0\t1\t2\tCMakeFiles/WebKitWKC.dir/Source/WebKit/WKC/WKC.cpp.obj\t0\n",
                encoding="utf-8",
            )
            dry_run = root / "ninja-dry-run.log"
            dry_run.write_text(
                "[1/1] Building CXX object CMakeFiles/WebKitWKC.dir/Source/WebCore/dom/Node.cpp.obj\n",
                encoding="utf-8",
            )
            inventory_path = root / "inventory.json"
            initial_count_path = root / "initial-count"
            # Ninja's dry-run is the source of truth for missing/dirty outputs;
            # the progress preparation must not stat every saved object.
            wkc_object.unlink()

            total, initial = prepare_full_target_inventory(
                build_dir=build_dir,
                ninja_commands_path=ninja_commands,
                inventory_path=inventory_path,
                dry_run_log=dry_run,
                initial_count_output=initial_count_path,
            )

            inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
            self.assertEqual(total, 2)
            self.assertEqual(initial, 1)
            self.assertEqual(set(inventory), {str(wkc_object), str(webcore_object)})
            self.assertEqual(initial_count_path.read_text(encoding="utf-8"), "1\n")

    def test_starts_at_cached_file_count_and_counts_only_unique_target_objects(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            build_dir = Path(temporary) / "build"
            cached_object = build_dir / "CMakeFiles/WebKitWKC.dir/__w/webkit-wiiu/webkit-wiiu/Source/WebCore/html/Cached.cpp.obj"
            object_one = build_dir / "CMakeFiles/WebKitWKC.dir/__w/webkit-wiiu/webkit-wiiu/Source/WebCore/html/HTMLBodyElement.cpp.obj"
            object_two = build_dir / "CMakeFiles/WebKitWKC.dir/__w/webkit-wiiu/webkit-wiiu/Source/WebCore/html/HTMLBRElement.cpp.obj"
            inventory = {str(cached_object), str(object_one), str(object_two)}
            lines = [
                "[100/6557] Building CXX object CMakeFiles/WebKitWKC.dir/__w/webkit-wiiu/webkit-wiiu/Source/WebCore/html/HTMLBodyElement.cpp.obj",
                "[101/6557] Linking CXX static library libWebKitWKC.a",
                "[102/6557] Building CXX object CMakeFiles/OtherTarget.dir/not-in-webkit-inventory.cpp.obj",
                "[103/6557] Building CXX object CMakeFiles/WebKitWKC.dir/__w/webkit-wiiu/webkit-wiiu/Source/WebCore/html/HTMLBodyElement.cpp.obj",
                "[104/6557] Building CXX object CMakeFiles/WebKitWKC.dir/__w/webkit-wiiu/webkit-wiiu/Source/WebCore/html/HTMLBRElement.cpp.obj",
            ]

            output = list(
                rewrite_ninja_lines(
                    lines,
                    build_dir=build_dir,
                    inventory=inventory,
                    total_count=3,
                    initial_count=1,
                )
            )

            self.assertEqual(
                output[0],
                "WebKit source files processed: 2/3 — Building Source/WebCore/html/HTMLBodyElement.cpp",
            )
            self.assertEqual(output[1], "Linking CXX static library libWebKitWKC.a")
            self.assertEqual(
                output[2],
                "Building CXX object CMakeFiles/OtherTarget.dir/not-in-webkit-inventory.cpp.obj",
            )
            self.assertEqual(
                output[3],
                "WebKit source files processed: 2/3 — Building Source/WebCore/html/HTMLBodyElement.cpp",
            )
            self.assertEqual(
                output[4],
                "WebKit source files processed: 3/3 — Building Source/WebCore/html/HTMLBRElement.cpp",
            )
            self.assertFalse(any("[100/6557]" in line for line in output))
            self.assertFalse(any("[101/6557]" in line for line in output))

    def test_cached_objects_scheduled_by_ninja_are_recounted_as_current_work(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            build_dir = Path(temporary) / "build"
            cached_object = build_dir / "CMakeFiles/WebKitWKC.dir/Source/WebCore/html/Cached.cpp.obj"
            clean_cached_object = build_dir / "CMakeFiles/WebKitWKC.dir/Source/WebCore/html/CleanCached.cpp.obj"
            new_object = build_dir / "CMakeFiles/WebKitWKC.dir/Source/WebCore/html/NewElement.cpp.obj"
            inventory = {str(cached_object), str(clean_cached_object), str(new_object)}
            saved_manifest = {str(cached_object), str(clean_cached_object)}
            pending = pending_outputs_from_lines(
                [
                    "[1/2] Building CXX object CMakeFiles/WebKitWKC.dir/Source/WebCore/html/Cached.cpp.obj",
                    "[2/2] Building CXX object CMakeFiles/WebKitWKC.dir/Source/WebCore/html/NewElement.cpp.obj",
                ],
                build_dir=build_dir,
                inventory=inventory,
            )
            unchanged_cached = saved_manifest - pending

            self.assertEqual(pending, {str(cached_object), str(new_object)})
            self.assertEqual(unchanged_cached, {str(clean_cached_object)})

            output = list(
                rewrite_ninja_lines(
                    [
                        "[1/2] Building CXX object CMakeFiles/WebKitWKC.dir/Source/WebCore/html/Cached.cpp.obj",
                        "[2/2] Building CXX object CMakeFiles/WebKitWKC.dir/Source/WebCore/html/NewElement.cpp.obj",
                    ],
                    build_dir=build_dir,
                    inventory=inventory,
                    total_count=3,
                    initial_count=len(unchanged_cached),
                    initial_outputs=unchanged_cached,
                )
            )

            self.assertEqual(
                output[0],
                "WebKit source files processed: 2/3 — Building Source/WebCore/html/Cached.cpp",
            )
            self.assertEqual(
                output[1],
                "WebKit source files processed: 3/3 — Building Source/WebCore/html/NewElement.cpp",
            )

    def test_missing_successful_manifest_is_an_empty_cache(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            build_dir = root / "build"
            cached_object = build_dir / "CMakeFiles/WebKitWKC.dir/Source/WebCore/html/Cached.cpp.obj"
            result = read_initial_outputs(root / "missing-manifest.txt", build_dir, {str(cached_object)})
            self.assertEqual(result, set())

    def test_wkc_counter_uses_wkc_label(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            build_dir = Path(temporary) / "build"
            object_output = build_dir / "CMakeFiles/WebKitWKC.dir/Source/WebKit/WKC/helpers/WKCHelper.cpp.obj"
            output = list(
                rewrite_ninja_lines(
                    ["[1/1] Building CXX object CMakeFiles/WebKitWKC.dir/Source/WebKit/WKC/helpers/WKCHelper.cpp.obj"],
                    build_dir=build_dir,
                    inventory={str(object_output)},
                    total_count=1,
                    initial_count=0,
                    label="WKC",
                )
            )
            self.assertEqual(
                output[0],
                "WKC source files processed: 1/1 — Building Source/WebKit/WKC/helpers/WKCHelper.cpp",
            )

    def test_handles_carriage_return_separated_ninja_updates(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            build_dir = Path(temporary) / "build"
            object_output = build_dir / "CMakeFiles/WebKitWKC.dir/Source/WTF/wtf/Example.cpp.obj"
            output = list(
                rewrite_ninja_lines(
                    [
                        "[7/99] Building CXX object CMakeFiles/WebKitWKC.dir/Source/WTF/wtf/Example.cpp.obj\r"
                        "[8/99] Linking CXX static library libWebKitWKC.a\n"
                    ],
                    build_dir=build_dir,
                    inventory={str(object_output)},
                    total_count=1,
                    initial_count=0,
                )
            )

            self.assertEqual(len(output), 2)
            self.assertEqual(
                output[0],
                "WebKit source files processed: 1/1 — Building Source/WTF/wtf/Example.cpp",
            )
            self.assertEqual(output[1], "Linking CXX static library libWebKitWKC.a")


if __name__ == "__main__":
    unittest.main()
