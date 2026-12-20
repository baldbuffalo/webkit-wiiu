#!/usr/bin/env python3
"""Tests for WKC-only object selection and its Page-build cache handoff."""

from __future__ import annotations

import json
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


def write_build(build_dir: Path, sources: list[str], *, full_profile: bool) -> dict[str, str]:
    build_dir.mkdir(parents=True, exist_ok=True)
    profile = "ON" if full_profile else "OFF"
    (build_dir / "CMakeCache.txt").write_text(
        f"WKC_ENABLE_FULL_WEBCORE:BOOL={profile}\n", encoding="utf-8"
    )
    source_root = build_dir.parent
    entries = []
    output_by_source: dict[str, str] = {}
    for source in sources:
        if source.startswith("Source/WTF/"):
            target = "WTF"
        elif source.startswith("Source/WebCore/"):
            target = "WebCore"
        elif source.startswith("Source/JavaScriptCore/"):
            target = "JavaScriptCore"
        else:
            target = "WebKitWKC"
        object_name = source.removeprefix("Source/").replace("/", "_")
        if target == "WTF":
            output = f"Source/WTF/CMakeFiles/{target}.dir/{object_name}.obj"
        elif target == "WebCore":
            output = f"Source/WebCore/CMakeFiles/{target}.dir/{object_name}.obj"
        elif target == "JavaScriptCore":
            output = f"Source/JavaScriptCore/CMakeFiles/{target}.dir/{object_name}.obj"
        else:
            output = f"CMakeFiles/{target}.dir/{object_name}.obj"
        output_by_source[source] = output
        entries.append({
            "directory": str(build_dir),
            "file": str(source_root / source),
            "arguments": ["powerpc-eabi-g++", "-o", output, "-c", str(source_root / source)],
        })
    (build_dir / "compile_commands.json").write_text(
        json.dumps(entries), encoding="utf-8"
    )
    return output_by_source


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
        ]
        excluded = [
            "Source/WTF/wtf/ASCIICType.cpp",
            "Source/JavaScriptCore/runtime/CodeBlock.cpp",
            "Source/WebCore/dom/Document.cpp",
            "Source/WebKit/Shared/NetworkStorageSession.cpp",
            "Source/WebCore/platform/graphics/WKC/GraphicsContextGL.cpp",
            "Source/WebCore/html/shadow/WKC/MediaControlRootElement.cpp",
            "Source/WebCore/platform/network/curl/ResourceHandleCurl.cpp",
            "build/Source/WebCore/WKCGenerated.cpp",
            "Source/WebCore/DerivedSources/GeneratedWKC.cpp",
            "Source/WebCore/generated/GeneratedWKC.cpp",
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
            outputs = write_build(build, sources, full_profile=True)
            inventory_file = root / ".wkc-bootstrap-inventory.json"

            captured = capture_inventory(build, inventory_file)

            expected = sorted(outputs[source] for source in sources if is_wkc_source_file(source))
            self.assertEqual(captured, expected)
            self.assertEqual(load_inventory(inventory_file), expected)

    def test_capture_rejects_bootstrap_only_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            build = root / "build"
            write_build(
                build,
                ["Source/WebKit/WKC/helpers/WKCFrameSelection.cpp"],
                full_profile=False,
            )
            with self.assertRaisesRegex(ValueError, "full-WebCore"):
                capture_inventory(build, root / "inventory.json")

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
            outputs = write_build(build, sources, full_profile=True)
            inventory_file = root / "inventory.json"
            capture_inventory(build, inventory_file)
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
            write_build(
                bootstrap,
                ["Source/WebKit/WKC/helpers/RemovedWKC.cpp"],
                full_profile=True,
            )
            capture_inventory(bootstrap, inventory_file)
            write_build(
                build,
                ["Source/WebKit/WKC/helpers/StillHereWKC.cpp"],
                full_profile=True,
            )
            with self.assertRaisesRegex(ValueError, "absent from the active WKC source graph"):
                prepare_inventory(
                    build, inventory_file, root / "progress.json", root / "targets.txt"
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
            outputs = write_build(build, sources, full_profile=True)
            wkc_objects = sorted(
                outputs[source] for source in sources if is_wkc_source_file(source)
            )
            inventory_file = root / "inventory.json"
            capture_inventory(build, inventory_file)
            for value in wkc_objects:
                output = build / value
                output.parent.mkdir(parents=True, exist_ok=True)
                output.write_bytes(b"compiled WKC object")
            manifest = build / ".wkc-bootstrap-objects"

            finalize_inventory(build, inventory_file, manifest)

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
