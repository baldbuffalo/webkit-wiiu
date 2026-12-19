#pragma once
#include <stdint.h>

#if defined(WKC_CUSTOMER_WIIU)
#include <netinet/in.h>

// WUT's IPv4-only netinet/in.h does not declare in6_addr, but upstream
// WebCore::IPAddress stores both address families in a Variant. Supply the
// standard 16-byte storage shape on the WKC side; this is a value type only
// and does not imply that CafeOS/WUT provides an IPv6 socket implementation.
struct in6_addr {
    union {
        uint8_t s6_addr[16];
        uint16_t s6_addr16[8];
        uint32_t s6_addr32[4];
    };
};
#endif

#if defined(WKC_CUSTOMER_WIIU)
// PlatformCPU.h currently checks CPU(PPC) before deriving CPU(BIG_ENDIAN),
// then rejects every non-little-endian CPU. Seed the Wii U's truthful native
// big-endian flag before that check, and temporarily satisfy only the
// little-endian guard while PlatformCPU.h is parsed. Remove that temporary
// flag immediately; all following headers see BIG_ENDIAN PowerPC only.
#if defined(WTF_CPU_LITTLE_ENDIAN)
#error "WKC Wii U must not inherit a little-endian CPU override"
#endif
#ifndef WTF_CPU_BIG_ENDIAN
#define WTF_CPU_BIG_ENDIAN 1
#endif
#define WTF_CPU_LITTLE_ENDIAN 1
#define WTF_PLATFORM_GUARD_AGAINST_INDIRECT_INCLUSION
#include <wtf/PlatformCPU.h>
#undef WTF_PLATFORM_GUARD_AGAINST_INDIRECT_INCLUSION
#undef WTF_CPU_LITTLE_ENDIAN
#if !CPU(PPC) || !CPU(BIG_ENDIAN) || CPU(LITTLE_ENDIAN)
#error "WKC must retain truthful big-endian PowerPC CPU macros"
#endif
#endif


// --- Wii U platform capability macros ---
// Force-included ahead of config.h/PlatformHave.h, so these win over the
// defaults there. Upstream only defines HAVE_LOCALTIME_R under OS(DARWIN),
// leaving it undefined on devkitPPC and driving wtf/DateMath.cpp and
// wtf/GregorianDateTime.cpp into the localtime_s() branch, which newlib does
// not provide. devkitPPC's newlib has the POSIX localtime_r(), so select it.
#if !defined(HAVE_LOCALTIME_R)
#define HAVE_LOCALTIME_R 1
#endif

// We provide the mmap surface for Wii U (see stubs/sys/mman.h + MmapSpan uses
// mmap/munmap/mprotect/msync). Declaring HAVE(MMAP) makes MappedFileData use its
// MmapSpan-backed branch -- the one that actually defines span()/mutableSpan() --
// instead of leaving the class an empty shell, which is what broke
// wtf/FileSystem.cpp (MappedFileData has no member 'mutableSpan').
#if !defined(HAVE_MMAP)
#define HAVE_MMAP 1
#endif

// Enable the video/media subsystem. wkcplatform.h sets these, but that header is
// not in the force-include chain, so ENABLE(VIDEO) evaluated to 0 during compile
// and left WebCore::HTMLMediaElement / TextTrack as incomplete types. Define them
// here (ahead of config.h) so the media backend (MediaPlayerPrivateWKC), the
// track glue and the media element wrappers see a complete WebCore video API.
#if !defined(ENABLE_VIDEO)
#define ENABLE_VIDEO 1
#endif
#if !defined(ENABLE_VIDEO_TRACK)
#define ENABLE_VIDEO_TRACK 1
#endif

// WTF string types must be complete before <optional> is included,
// otherwise GCC 16 SFINAE iterator probing triggers -Wsfinae-incomplete
// warnings when these types are later defined.
#include <wtf/text/WTFString.h>
#include <wtf/text/CString.h>
#include <wtf/text/AtomString.h>

#include "WebCore/PlatformPattern.h"
#include "WebCore/PlatformPath.h"

#include <wtf/StdLibExtras.h>
