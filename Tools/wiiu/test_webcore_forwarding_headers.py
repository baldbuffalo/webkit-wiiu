#!/usr/bin/env python3
"""Tests for cached WebCore forwarding headers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from webcore_forwarding_headers import (
    STUB_CONTENT,
    STUB_NAME,
    build_link_map,
    cache_matches,
    install_cache,
    write_cache,
)


class WebCoreForwardingHeaderCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.webcore = self.root / "Source" / "WebCore"
        self.destination = self.webcore / "WebCore"
        self.cache = self.root / ".generated-cache" / "forwarding-headers"
        self.webcore.mkdir(parents=True)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def add_header(self, relative: str) -> Path:
        path = self.webcore / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("#pragma once\n", encoding="utf-8")
        return path

    def add_required_overrides(self) -> None:
        for header in (
            "platform/Logging.h",
            "platform/ThreadGlobalData.h",
            "platform/PopupMenu.h",
            "platform/SleepDisabler.h",
        ):
            self.add_header(header)

    def test_creates_relative_links_and_applies_webcore_overrides(self) -> None:
        self.add_header("dom/Node.h")
        self.add_required_overrides()
        self.add_header("PAL/pal/Logging.h")
        for excluded in (
            "network/soup/Excluded.h",
            "platform/soup/ExcludedPlatform.h",
            "cf/ExcludedCF.h",
            "cocoa/ExcludedCocoa.h",
            "cg/ExcludedCG.h",
            "coretext/ExcludedCoreText.h",
            "ca/ExcludedCA.h",
            "avfoundation/ExcludedAVFoundation.h",
            "dom/PlatformPattern.h",
            "dom/PlatformImage.h",
            "dom/PlatformPath.h",
            "dom/FontCustomPlatformData.h",
        ):
            self.add_header(excluded)

        links = build_link_map(self.webcore, self.destination)

        self.assertEqual(links["Node.h"], "../dom/Node.h")
        self.assertEqual(links["Logging.h"], "../platform/Logging.h")
        self.assertEqual(links["ThreadGlobalData.h"], "../platform/ThreadGlobalData.h")
        self.assertEqual(links["PopupMenu.h"], "../platform/PopupMenu.h")
        self.assertEqual(links["SleepDisabler.h"], "../platform/SleepDisabler.h")
        for name in (
            "Excluded.h",
            "ExcludedPlatform.h",
            "ExcludedCF.h",
            "ExcludedCocoa.h",
            "ExcludedCG.h",
            "ExcludedCoreText.h",
            "ExcludedCA.h",
            "ExcludedAVFoundation.h",
            "PlatformPattern.h",
            "PlatformImage.h",
            "PlatformPath.h",
            "FontCustomPlatformData.h",
        ):
            self.assertNotIn(name, links)
        self.assertNotIn(STUB_NAME, links)

    def test_cache_round_trip_restores_all_links_and_stub(self) -> None:
        self.add_header("dom/Node.h")
        self.add_required_overrides()
        links = build_link_map(self.webcore, self.destination)

        write_cache(self.cache, links)
        self.assertTrue(cache_matches(self.cache, links))

        install_cache(self.cache, self.destination, links)
        self.assertTrue((self.destination / "Node.h").is_symlink())
        self.assertEqual(
            (self.destination / "Node.h").readlink(),
            Path("../dom/Node.h"),
        )
        self.assertEqual(
            (self.destination / STUB_NAME).read_text(encoding="utf-8"),
            STUB_CONTENT,
        )
        self.assertEqual(
            (self.destination / "Node.h").resolve(),
            (self.webcore / "dom" / "Node.h").resolve(),
        )

    def test_added_or_removed_header_invalidates_forwarder_cache_only(self) -> None:
        self.add_header("dom/Node.h")
        self.add_required_overrides()
        original_links = build_link_map(self.webcore, self.destination)
        write_cache(self.cache, original_links)

        self.add_header("dom/NewInterface.h")
        updated_links = build_link_map(self.webcore, self.destination)
        self.assertFalse(cache_matches(self.cache, updated_links))
        self.assertTrue(cache_matches(self.cache, original_links))

        (self.webcore / "dom" / "NewInterface.h").unlink()
        (self.webcore / "dom" / "Node.h").unlink()
        removed_links = build_link_map(self.webcore, self.destination)
        self.assertFalse(cache_matches(self.cache, removed_links))


if __name__ == "__main__":
    unittest.main()
