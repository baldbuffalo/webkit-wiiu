#!/usr/bin/env python3
"""Tests for the WebKit source-file progress display."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from webkit_source_progress import rewrite_ninja_lines


class WebKitSourceProgressTests(unittest.TestCase):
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
