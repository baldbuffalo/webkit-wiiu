#!/usr/bin/env python3
"""Tests for WKC-only object selection and its Page-build cache handoff."""

from __future__ import annotations

import json
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path

from wkc_source_inventory import (
    capture_inventory,
    finalize_inventory,
    is_wkc_source_file,
    load_inventory,
    prepare_inventory,
    restore_wkc_cache,
    snapshot_wkc_cache,
)


def write_build(build_dir: Path, sources: list[str], *, full_profile: bool) -> tuple[dict[str, str], Path]:
    build_dir.mkdir(parents=True, exist_ok=True)
    profile = "ON" if full_profile else "OFF"
    (build_dir / "CMakeCache.txt").write_text(
        f"WKC_ENABLE_FULL_WEBCORE:BOOL={profile}\n", encoding="utf-8"
    )
    source_root = build_dir.parent
    if not (source_root / ".git").exists():
        subprocess.run(
            ["git", "init", "--quiet"], cwd=source_root, check=True,
            capture_output=True, text=True,
        )
    commands = []
    output_by_source: dict[str, str] = {}
    for source in sources:
        source_file = source_root / source
        source_file.parent.mkdir(parents=True, exist_ok=True)
        source_file.touch(exist_ok=True)
        object_name = source.replace("/", "_")
        output = f"CMakeFiles/WebKitWKC.dir/{object_name}.obj"
        output_by_source[source] = output
        commands.append(
            f"cd {shlex.quote(str(build_dir.resolve()))} && "
            + shlex.join([
                "ccache",
                "powerpc-eabi-g++",
                "-o",
                output,
                "-c",
                str(source_root / source),
            ])
        )
    subprocess.run(
        ["git", "add", "--", *sources], cwd=source_root, check=True,
        capture_output=True, text=True,
    )
    ninja_commands = build_dir.parent / "ninja-commands.txt"
    ninja_commands.write_text("\n".join(commands) + "\n", encoding="utf-8")
    return output_by_source, ninja_commands


class WKCSourceInventoryTests(unittest.TestCase):
    def test_source_classifier_includes_only_wkc_owned_paths(self) -> None:
        included = [
            "Source/WebKit/WKC/helpers/WKCHelper.cpp",
            "Source/WebCore/platform/network/wkc/ResourceHandleWKC.cpp",
            "Source/WebCore/accessibility/wkc/AccessibilityObjectWKC.cpp",
            "Source/WTF/wtf/wiiu/ThreadingWKC.cpp",
            "Source/WebCore/platform/graphics/GraphicsContextGLWKC.cpp",
            "Source/WebCore/platform/graphics/GraphicsWKCContext.cpp",
            "Source/WebCore/platform/graphics/GraphicsContextWkCAdapter.mm",
            "Source/WebKit/UIProcess/API/C/WKContext.cpp",
            "Source/WebKit/Shared/WKCookieManager.cpp",
            "Tools/wiiu/WKCBuildHelper.cpp",
            "Tests/WKCRegression.mm",
            "WKCRootLevel.c",
            "Tools/wiiu/generated/GeneratedWKC.CPP",
        ]
        excluded = [
            "Source/WTF/wtf/ASCIICType.cpp",
            "Source/JavaScriptCore/runtime/CodeBlock.cpp",
            "Source/WebCore/dom/Document.cpp",
            "Source/WebKit/Shared/NetworkStorageSession.cpp",
            "Source/WebCore/platform/network/curl/ResourceHandleCurl.cpp",
            "Tools/wiiu/WKCBuildHelper.py",
            "Tests/Regression.cpp",
            "READMEWKC.md",
        ]
        for source in included:
            with self.subTest(source=source):
                self.assertTrue(is_wkc_source_file(source))
        for source in excluded:
            with self.subTest(source=source):
                self.assertFalse(is_wkc_source_file(source))

    def test_capture_selects_wkc_sources_from_the_full_profile_graph(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            build = root / "build"
            sources = [
                "Source/WebKit/WKC/helpers/privates/WKCFrameSelection.cpp",
                "Source/WebCore/platform/network/wkc/ResourceHandleWKC.cpp",
                "Source/WTF/wtf/wiiu/ThreadingWKC.cpp",
                "Source/WebCore/platform/graphics/GraphicsContextGLWKC.cpp",
                "Source/WTF/wtf/ASCIICType.cpp",
                "Source/JavaScriptCore/runtime/CodeBlock.cpp",
                "Source/WebCore/dom/Document.cpp",
                "Source/WebKit/Shared/NetworkStorageSession.cpp",
            ]
            outputs, ninja_commands = write_build(build, sources, full_profile=True)
            inventory_file = root / ".wkc-bootstrap-inventory.json"

            captured = capture_inventory(build, inventory_file, ninja_commands)

            expected = sorted(outputs[source] for source in sources if is_wkc_source_file(source))
            self.assertEqual(captured, expected)
            self.assertEqual(load_inventory(inventory_file), expected)

    def test_capture_rejects_bootstrap_only_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            build = root / "build"
            _, ninja_commands = write_build(
                build,
                ["Source/WebKit/WKC/helpers/WKCFrameSelection.cpp"],
                full_profile=False,
            )
            with self.assertRaisesRegex(ValueError, "full-WebCore"):
                capture_inventory(build, root / "inventory.json", ninja_commands)

    def test_prepare_filters_legacy_full_target_manifest_to_wkc_only(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            build = root / "build"
            sources = [
                "Source/WebKit/WKC/helpers/WKCFrameSelection.cpp",
                "Source/WTF/wtf/wiiu/ThreadingWKC.cpp",
                "Source/WTF/wtf/ASCIICType.cpp",
                "Source/JavaScriptCore/runtime/CodeBlock.cpp",
                "Source/WebCore/dom/Document.cpp",
            ]
            outputs, ninja_commands = write_build(build, sources, full_profile=True)
            inventory_file = root / "inventory.json"
            capture_inventory(build, inventory_file, ninja_commands)
            old_manifest = build / ".wkc-bootstrap-objects"
            old_manifest.write_text(
                "".join(f"{outputs[source]}\n" for source in sources),
                encoding="utf-8",
            )

            prepared = prepare_inventory(
                build,
                inventory_file,
                root / "progress.json",
                root / "targets.txt",
                ninja_commands,
            )

            expected = sorted(
                outputs[source] for source in sources if is_wkc_source_file(source)
            )
            self.assertEqual(prepared, expected)
            self.assertEqual(old_manifest.read_text(encoding="utf-8").splitlines(), expected)
            self.assertEqual(
                (root / "targets.txt").read_text(encoding="utf-8").splitlines(),
                expected,
            )
            self.assertEqual(
                json.loads((root / "progress.json").read_text(encoding="utf-8")),
                [str(build / value) for value in expected],
            )

    def test_prepare_rejects_wkc_sources_removed_from_active_graph(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            bootstrap = root / "bootstrap"
            build = root / "build"
            inventory_file = root / "inventory.json"
            _, bootstrap_commands = write_build(
                bootstrap,
                ["Source/WebKit/WKC/helpers/RemovedWKC.cpp"],
                full_profile=True,
            )
            capture_inventory(bootstrap, inventory_file, bootstrap_commands)
            _, build_commands = write_build(
                build,
                ["Source/WebKit/WKC/helpers/StillHereWKC.cpp"],
                full_profile=True,
            )
            with self.assertRaisesRegex(ValueError, "absent from the active WKC source graph"):
                prepare_inventory(
                    build, inventory_file, root / "progress.json", root / "targets.txt",
                    build_commands,
                )

    def test_finalize_and_wkc_cache_handoff_keep_only_wkc_objects(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            build = root / "build"
            sources = [
                "Source/WebKit/WKC/helpers/WKCFrameSelection.cpp",
                "Source/WTF/wtf/wiiu/ThreadingWKC.cpp",
                "Source/WTF/wtf/ASCIICType.cpp",
            ]
            outputs, ninja_commands = write_build(build, sources, full_profile=True)
            wkc_objects = sorted(
                outputs[source] for source in sources if is_wkc_source_file(source)
            )
            inventory_file = root / "inventory.json"
            capture_inventory(build, inventory_file, ninja_commands)
            for value in wkc_objects:
                output = build / value
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"compiled WKC object")
            manifest = build / ".wkc-bootstrap-objects"

            finalize_inventory(build, inventory_file, manifest, ninja_commands)

            cache = root / ".wkc-build-cache"
            self.assertEqual(snapshot_wkc_cache(build, inventory_file, cache), len(wkc_objects))
            for value in wkc_objects:
                (build / value).unlink()
            self.assertEqual(restore_wkc_cache(build, inventory_file, cache), len(wkc_objects))
            for value in wkc_objects:
                self.assertEqual((build / value).read_bytes(), b"compiled WKC object")
            self.assertFalse((cache / outputs["Source/WTF/wtf/ASCIICType.cpp"]).exists())


if __name__ == "__main__":
    unittest.main()
