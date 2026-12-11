#!/usr/bin/env python3
"""Focused tests for the WebKitWKC target-aware cache inventory."""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))

import snapshot_successful_ninja_outputs as cache


class TargetObjectCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.workspace = self.root / "workspace"
        self.build = self.workspace / "build"
        self.bin = self.root / "bin"
        self.build.mkdir(parents=True)
        self.bin.mkdir()

        (self.build / "compile_commands.json").write_text(
            json.dumps(
                [
                    {
                        "directory": str(self.build),
                        "command": (
                            "powerpc-eabi-g++ -c one.cpp -o "
                            "CMakeFiles/WebKitWKC.dir/one.obj"
                        ),
                        "file": str(self.workspace / "one.cpp"),
                    },
                    {
                        "directory": str(self.build),
                        "arguments": [
                            "powerpc-eabi-g++",
                            "-c",
                            "two.cpp",
                            "-o",
                            "CMakeFiles/WebKitWKC.dir/two.obj",
                        ],
                        "file": str(self.workspace / "two.cpp"),
                    },
                    {
                        "directory": str(self.build),
                        "command": (
                            "powerpc-eabi-g++ -c unrelated.cpp -o "
                            "CMakeFiles/OtherTarget.dir/unrelated.obj"
                        ),
                        "file": str(self.workspace / "unrelated.cpp"),
                    },
                ]
            ),
            encoding="utf-8",
        )

        fake_ninja = self.bin / "ninja"
        fake_ninja.write_text(
            "#!/bin/sh\n"
            "printf '%s\\n' "
            "'[1/2] Building CXX object CMakeFiles/WebKitWKC.dir/two.obj' "
            "'[2/2] Building CXX object CMakeFiles/OtherTarget.dir/unrelated.obj'\n",
            encoding="utf-8",
        )
        fake_ninja.chmod(0o755)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def test_compile_database_is_complete_target_inventory(self) -> None:
        outputs = cache.read_target_object_outputs(self.build, self.workspace)
        relative = {path.relative_to(self.build).as_posix() for path in outputs}
        self.assertEqual(
            relative,
            {
                "CMakeFiles/WebKitWKC.dir/one.obj",
                "CMakeFiles/WebKitWKC.dir/two.obj",
            },
        )

    def test_pending_objects_come_from_the_real_target_dry_run(self) -> None:
        outputs = cache.read_target_object_outputs(self.build, self.workspace)
        with patch.dict(
            os.environ,
            {"PATH": str(self.bin) + os.pathsep + os.environ.get("PATH", "")},
        ):
            pending = cache.read_target_pending_objects(
                self.build, self.workspace, outputs, "WebKitWKC"
            )
        relative = {path.relative_to(self.build).as_posix() for path in pending}
        self.assertEqual(relative, {"CMakeFiles/WebKitWKC.dir/two.obj"})

    def test_bootstrap_dry_run_allows_cmake_regeneration(self) -> None:
        outputs = cache.read_target_object_outputs(self.build, self.workspace)
        result = SimpleNamespace(
            returncode=0,
            stdout=(
                "[0/1] Re-running CMake...\\n"
                "[1/1] Building CXX object CMakeFiles/WebKitWKC.dir/two.obj\\n"
            ),
            stderr="",
        )
        with patch.object(cache.subprocess, "run", return_value=result):
            pending = cache.read_target_pending_objects(
                self.build, self.workspace, outputs, "WebKitWKC"
            )
        self.assertEqual(
            {path.relative_to(self.build).as_posix() for path in pending},
            {"CMakeFiles/WebKitWKC.dir/two.obj"},
        )

    def test_full_profile_audit_rejects_cmake_regeneration(self) -> None:
        outputs = cache.read_target_object_outputs(self.build, self.workspace)
        result = SimpleNamespace(
            returncode=0,
            stdout="[0/1] Re-running CMake...\\n",
            stderr="",
        )
        with patch.object(cache.subprocess, "run", return_value=result):
            with self.assertRaisesRegex(ValueError, "CMake regeneration is still scheduled"):
                cache.read_target_pending_objects(
                    self.build,
                    self.workspace,
                    outputs,
                    "WebKitWKC",
                    require_no_cmake_regeneration=True,
                )

    def test_only_successful_existing_non_pending_objects_are_reusable(self) -> None:
        relative = [
            "CMakeFiles/WebKitWKC.dir/success.obj",
            "CMakeFiles/WebKitWKC.dir/pending.obj",
            "CMakeFiles/WebKitWKC.dir/failed.obj",
            "CMakeFiles/WebKitWKC.dir/missing.obj",
        ]
        paths = [self.build / item for item in relative]
        for path in paths[:3]:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"object")
        successful = set(paths)
        reusable = cache.verified_target_objects(
            set(paths),
            successful,
            {paths[1]},
            {paths[2]},
        )
        self.assertEqual(reusable, {paths[0]})

    def test_missing_compile_database_fails_closed(self) -> None:
        (self.build / "compile_commands.json").unlink()
        with self.assertRaisesRegex(ValueError, "Compile commands database is missing"):
            cache.read_target_object_outputs(self.build, self.workspace)


if __name__ == "__main__":
    unittest.main()
