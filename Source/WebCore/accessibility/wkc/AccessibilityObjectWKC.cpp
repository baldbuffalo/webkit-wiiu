/*
 * Copyright (C) 2026 OpenAI. All rights reserved.
 *
 * This file is part of the WKC WebCore accessibility backend.
 */

#include "config.h"

#include "AccessibilityObject.h"

namespace WebCore {

void AccessibilityObject::detachPlatformWrapper(AccessibilityDetachmentType)
{
    // WKC's build-only compatibility wrapper is an empty RefCounted marker.
    // The WKC embedder retains its own AccessibilityObject handle, which is
    // invalidated by the normal AccessibilityObject detachment lifecycle.
}

bool AccessibilityObject::accessibilityIgnoreAttachment() const
{
    // WKC exposes embedded content through the same semantic tree as other objects.
    return false;
}

AccessibilityObjectInclusion AccessibilityObject::accessibilityPlatformIncludesObject() const
{
    // Let WebCore's common inclusion rules decide; WKC adds no platform-specific filtering.
    return AccessibilityObjectInclusion::DefaultBehavior;
}

} // namespace WebCore
