#!/usr/bin/env python3
"""Apply build-only Wii U compatibility edits to the temporary vendored WebRTC checkout."""

from __future__ import annotations

import argparse
import os
from pathlib import Path
import shutil
import sys



def write_text_atomically(path: Path, content: str) -> None:
    """Replace one overlay file without ever writing through a source hardlink."""
    temporary = path.with_name(path.name + ".wkc-tmp")
    temporary.write_text(content, encoding="utf-8", newline="\n")
    os.replace(temporary, path)


def patch_file(root: Path, relative_path: str, replacements: list[tuple[str, str]]) -> bool:
    path = root / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"Expected WebRTC source file is missing: {relative_path}")
    original = path.read_text(encoding="utf-8")
    updated = original
    for old, new in replacements:
        if new in updated:
            continue
        if old not in updated:
            raise RuntimeError(
                f"Could not find expected patch anchor in {relative_path}: {old[:100]!r}"
            )
        updated = updated.replace(old, new, 1)
    if updated == original:
        print(f"ALREADY PATCHED {relative_path}")
        return False
    write_text_atomically(path, updated)
    print(f"PATCHED {relative_path}")
    return True



def patch_big_endian_wav_header(root: Path, relative_path: str) -> bool:
    """Make RIFF/WAV integer fields endian-correct on Wii U PowerPC."""
    path = root / relative_path
    if not path.is_file():
        raise FileNotFoundError(f"Expected WebRTC source file is missing: {relative_path}")

    original = path.read_text(encoding="utf-8")
    updated = original

    def replace_all(old: str, new: str, expected: int) -> None:
        nonlocal updated
        old_count = updated.count(old)
        new_count = updated.count(new)
        if old_count == expected:
            updated = updated.replace(old, new)
        elif old_count == 0 and new_count >= expected:
            return
        else:
            raise RuntimeError(
                f"Unexpected patch anchor count in {relative_path}: "
                f"expected {expected} old occurrence(s), found {old_count}; "
                f"already-patched occurrences: {new_count}"
            )

    replace_all(
        """#ifndef WEBRTC_ARCH_LITTLE_ENDIAN
#error "Code not working properly for big endian platforms."
#endif""",
        """// RIFF/WAVE stores its numeric fields in little-endian order on every
// host. Wii U's PowerPC CPU is big-endian, so explicitly convert the integer
// fields when reading/writing packed WAV headers.
uint16_t HostToLittleEndian(uint16_t value) {
#if defined(WEBRTC_ARCH_BIG_ENDIAN)
  return __builtin_bswap16(value);
#else
  return value;
#endif
}

uint32_t HostToLittleEndian(uint32_t value) {
#if defined(WEBRTC_ARCH_BIG_ENDIAN)
  return __builtin_bswap32(value);
#else
  return value;
#endif
}

uint16_t LittleEndianToHost(uint16_t value) {
  return HostToLittleEndian(value);
}

uint32_t LittleEndianToHost(uint32_t value) {
  return HostToLittleEndian(value);
}""",
        1,
    )

    replace_all(
        """uint32_t PackFourCC(char a, char b, char c, char d) {
  uint32_t packed_value =
      static_cast<uint32_t>(a) | static_cast<uint32_t>(b) << 8 |
      static_cast<uint32_t>(c) << 16 | static_cast<uint32_t>(d) << 24;
  return packed_value;
}""",
        """uint32_t PackFourCC(char a, char b, char c, char d) {
#if defined(WEBRTC_ARCH_BIG_ENDIAN)
  return static_cast<uint32_t>(static_cast<uint8_t>(a)) << 24 |
         static_cast<uint32_t>(static_cast<uint8_t>(b)) << 16 |
         static_cast<uint32_t>(static_cast<uint8_t>(c)) << 8 |
         static_cast<uint32_t>(static_cast<uint8_t>(d));
#else
  return static_cast<uint32_t>(static_cast<uint8_t>(a)) |
         static_cast<uint32_t>(static_cast<uint8_t>(b)) << 8 |
         static_cast<uint32_t>(static_cast<uint8_t>(c)) << 16 |
         static_cast<uint32_t>(static_cast<uint8_t>(d)) << 24;
#endif
}""",
        1,
    )

    replacements = [
        (
            "header.riff.header.Size = RiffChunkSize(bytes_in_payload, *header_size);",
            "header.riff.header.Size = HostToLittleEndian(RiffChunkSize(bytes_in_payload, *header_size));",
            2,
        ),
        (
            "header.fmt.header.Size = kFmtPcmSubchunkSize;",
            "header.fmt.header.Size = HostToLittleEndian(kFmtPcmSubchunkSize);",
            1,
        ),
        (
            "header.fmt.header.Size = kFmtIeeeFloatSubchunkSize;",
            "header.fmt.header.Size = HostToLittleEndian(kFmtIeeeFloatSubchunkSize);",
            1,
        ),
        (
            "header.fmt.AudioFormat = MapWavFormatToHeaderField(WavFormat::kWavFormatPcm);",
            "header.fmt.AudioFormat = HostToLittleEndian(MapWavFormatToHeaderField(WavFormat::kWavFormatPcm));",
            1,
        ),
        (
            """header.fmt.AudioFormat =
      MapWavFormatToHeaderField(WavFormat::kWavFormatIeeeFloat);""",
            """header.fmt.AudioFormat = HostToLittleEndian(
      MapWavFormatToHeaderField(WavFormat::kWavFormatIeeeFloat));""",
            1,
        ),
        (
            "header.fmt.NumChannels = static_cast<uint16_t>(num_channels);",
            "header.fmt.NumChannels = HostToLittleEndian(static_cast<uint16_t>(num_channels));",
            2,
        ),
        (
            "header.fmt.SampleRate = sample_rate;",
            "header.fmt.SampleRate = HostToLittleEndian(static_cast<uint32_t>(sample_rate));",
            2,
        ),
        (
            "header.fmt.ByteRate = ByteRate(num_channels, sample_rate, bytes_per_sample);",
            "header.fmt.ByteRate = HostToLittleEndian(ByteRate(num_channels, sample_rate, bytes_per_sample));",
            2,
        ),
        (
            "header.fmt.BlockAlign = BlockAlign(num_channels, bytes_per_sample);",
            "header.fmt.BlockAlign = HostToLittleEndian(BlockAlign(num_channels, bytes_per_sample));",
            2,
        ),
        (
            "header.fmt.BitsPerSample = static_cast<uint16_t>(8 * bytes_per_sample);",
            "header.fmt.BitsPerSample = HostToLittleEndian(static_cast<uint16_t>(8 * bytes_per_sample));",
            2,
        ),
        (
            "header.fmt.ExtensionSize = 0;",
            "header.fmt.ExtensionSize = HostToLittleEndian(static_cast<uint16_t>(0));",
            1,
        ),
        (
            "header.fact.header.Size = 4;",
            "header.fact.header.Size = HostToLittleEndian(static_cast<uint32_t>(4));",
            1,
        ),
        (
            "header.fact.SampleLength = static_cast<uint32_t>(num_channels * num_samples);",
            "header.fact.SampleLength = HostToLittleEndian(static_cast<uint32_t>(num_channels * num_samples));",
            1,
        ),
        (
            "header.data.header.Size = static_cast<uint32_t>(bytes_in_payload);",
            "header.data.header.Size = HostToLittleEndian(static_cast<uint32_t>(bytes_in_payload));",
            2,
        ),
        (
            """    if (chunk_header->ID == sought_chunk_id)
      return true;  // Sought chunk found.""",
            """    chunk_header->Size = LittleEndianToHost(chunk_header->Size);
    if (chunk_header->ID == sought_chunk_id)
      return true;  // Sought chunk found.""",
            1,
        ),
        (
            """  const uint32_t fmt_size = fmt_subchunk->header.Size;""",
            """  fmt_subchunk->AudioFormat = LittleEndianToHost(fmt_subchunk->AudioFormat);
  fmt_subchunk->NumChannels = LittleEndianToHost(fmt_subchunk->NumChannels);
  fmt_subchunk->SampleRate = LittleEndianToHost(fmt_subchunk->SampleRate);
  fmt_subchunk->ByteRate = LittleEndianToHost(fmt_subchunk->ByteRate);
  fmt_subchunk->BlockAlign = LittleEndianToHost(fmt_subchunk->BlockAlign);
  fmt_subchunk->BitsPerSample = LittleEndianToHost(fmt_subchunk->BitsPerSample);
  const uint32_t fmt_size = fmt_subchunk->header.Size;""",
            1,
        ),
        (
            """    if (ext_size != 0)
      return false;""",
            """    ext_size = static_cast<int16_t>(
        LittleEndianToHost(static_cast<uint16_t>(ext_size)));
    if (ext_size != 0)
      return false;""",
            1,
        ),
        (
            """  if (header.riff.header.ID != PackFourCC('R', 'I', 'F', 'F'))""",
            """  header.riff.header.Size = LittleEndianToHost(header.riff.header.Size);
  if (header.riff.header.ID != PackFourCC('R', 'I', 'F', 'F'))""",
            1,
        ),
    ]

    for old, new, expected in replacements:
        replace_all(old, new, expected)

    if updated == original:
        print(f"ALREADY PATCHED {relative_path}")
        return False

    write_text_atomically(path, updated)
    print(f"PATCHED {relative_path} for big-endian RIFF/WAV fields")
    return True


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--repo-root", type=Path, required=True)
    root = parser.parse_args().repo_root.resolve()

    # The upstream vendored source tree is read-only. Build a private overlay
    # as independent copies. No file in the upstream-owned tree shares an inode
    # with the overlay, so later build tools cannot write through to it.
    source_tree = root / "Source/ThirdParty/libwebrtc"
    overlay_tree = root / ".wkc-build/libwebrtc"
    if not (source_tree / "CMakeLists.txt").is_file():
        raise FileNotFoundError(f"Upstream libwebrtc source tree is missing: {source_tree}")
    if overlay_tree.exists():
        shutil.rmtree(overlay_tree)
    overlay_tree.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(source_tree, overlay_tree, copy_function=shutil.copy2)
    vendor = Path(".wkc-build/libwebrtc/Source")

    # libvpx has x86-64, ARM64 and ARM32 target setup in upstream CMake, but
    # no 32-bit big-endian PowerPC target. Copy its portable generic config
    # into a Wii U-specific overlay directory and set the actual PPC endian.
    vpx_config_source = vendor / "third_party/libvpx/source/config/linux/generic"
    vpx_config_target = vendor / "third_party/libvpx/source/config/wiiu"
    if not (vpx_config_source / "vpx_config.h").is_file():
        raise FileNotFoundError(f"libvpx generic config is missing: {vpx_config_source}")
    shutil.copytree(vpx_config_source, vpx_config_target)

    patches = [
        (
            "third_party/abseil-cpp/absl/debugging/internal/elf_mem_image.h",
            [(
                "#if defined(__ELF__) && !defined(__OpenBSD__)",
                "#if defined(__ELF__) && !defined(WKC_WIIU_WEBRTC) && !defined(__OpenBSD__)",
            )],
        ),
        (
            "third_party/abseil-cpp/absl/debugging/failure_signal_handler.cc",
            [(
                "#if !defined(_WIN32) && !defined(__wasi__)",
                "#if !defined(_WIN32) && !defined(__wasi__) && !defined(WKC_WIIU_WEBRTC)",
            )],
        ),
        (
            "third_party/abseil-cpp/absl/time/internal/cctz/src/time_zone_libc.cc",
            [
                (
                    "namespace absl {\nABSL_NAMESPACE_BEGIN\nnamespace time_internal {\nnamespace cctz {",
                    """#if defined(WKC_WIIU_WEBRTC)
extern "C" {
extern long _timezone;
extern char *_tzname[2];
}
#endif

namespace absl {
ABSL_NAMESPACE_BEGIN
namespace time_internal {
namespace cctz {""",
                ),
                (
                    "#elif defined(__native_client__) || defined(__myriad2__) ||",
                    """#elif defined(WKC_WIIU_WEBRTC)
// Newlib omits tm_gmtoff/tm_zone in struct tm. Its _timezone uses seconds
// west of UTC, while cctz expects seconds east of UTC.
auto tm_gmtoff(const std::tm& tm) -> decltype(_timezone + 0) {
  return -_timezone + (tm.tm_isdst > 0 ? 60L * 60L : 0L);
}
auto tm_zone(const std::tm& tm) -> decltype(_tzname[0]) {
  return _tzname[tm.tm_isdst > 0];
}
#elif defined(__native_client__) || defined(__myriad2__) ||""",
                ),
            ],
        ),
        (
            "third_party/abseil-cpp/absl/base/internal/sysinfo.cc",
            [(
                "#else\n\n// Fallback implementation of",
                """#elif defined(WKC_WIIU_WEBRTC)

// Wii U pthread_t is a pointer-valued handle, not a numeric pid_t.
pid_t GetTID() {
  return static_cast<pid_t>(reinterpret_cast<unsigned long>(pthread_self()));
}

#else

// Fallback implementation of""",
            )],
        ),
        (
            "webrtc/rtc_base/cpu_time.cc",
            [
                (
                    '#else\n  // Not implemented yet.\n  static_assert(\n      false, "GetProcessCpuTimeNanos() platform support not yet implemented.");\n#endif',
                    '#elif defined(WKC_WIIU_WEBRTC)\n  // The Wii U SDK does not expose process CPU time; metrics are optional.\n  return -1;\n#else\n  // Not implemented yet.\n  static_assert(\n      false, "GetProcessCpuTimeNanos() platform support not yet implemented.");\n#endif',
                ),
                (
                    '#else\n  // Not implemented yet.\n  static_assert(\n      false, "GetThreadCpuTimeNanos() platform support not yet implemented.");\n#endif',
                    '#elif defined(WKC_WIIU_WEBRTC)\n  // The Wii U SDK does not expose thread CPU time; metrics are optional.\n  return -1;\n#else\n  // Not implemented yet.\n  static_assert(\n      false, "GetThreadCpuTimeNanos() platform support not yet implemented.");\n#endif',
                ),
            ],
        ),
        (
            "webrtc/rtc_base/memory_usage.cc",
            [(
                '#else\n  // Not implemented yet.\n  static_assert(false,\n                "GetProcessVirtualMemoryUsageBytes() platform support not yet "\n                "implemented.");\n#endif',
                '#elif defined(WKC_WIIU_WEBRTC)\n  // The Wii U SDK does not expose process resident-memory metrics.\n  return -1;\n#else\n  // Not implemented yet.\n  static_assert(false,\n                "GetProcessVirtualMemoryUsageBytes() platform support not yet "\n                "implemented.");\n#endif',
            )],
        ),
        (
            "third_party/boringssl/src/crypto/fipsmodule/bcm.cc",
            [(
                '#include "bcm_interface.h"\n',
                '''#include "bcm_interface.h"

#if defined(WKC_WIIU_WEBRTC)
// Wii U Espresso has no AES instruction-set acceleration. Use BoringSSL's
// existing software AES fallback rather than probing for hardware AES.
namespace bssl {
inline bool hwaes_capable() { return false; }
}  // namespace bssl
#endif
''',
            )],
        ),
        (
            "third_party/abseil-cpp/absl/random/internal/nanobenchmark.cc",
            [
                (
                    "#if defined(ABSL_ARCH_PPC)\n#include <sys/platform/ppc.h>  // NOLINT\n#endif",
                    "#if defined(ABSL_ARCH_PPC) && !defined(WKC_WIIU_WEBRTC)\n#include <sys/platform/ppc.h>  // NOLINT\n#endif",
                ),
                (
                    "#if defined(ABSL_ARCH_ARM) || defined(ABSL_ARCH_AARCH64)\n#include <time.h>  // NOLINT\n#endif",
                    "#if defined(ABSL_ARCH_ARM) || defined(ABSL_ARCH_AARCH64) || defined(WKC_WIIU_WEBRTC)\n#include <time.h>  // NOLINT\n#endif",
                ),
                (
                    "#if defined(ABSL_ARCH_PPC)\n  asm volatile(\"mfspr %0, %1\" : \"=r\"(t) : \"i\"(268));",
                    "#if defined(ABSL_ARCH_PPC) && !defined(WKC_WIIU_WEBRTC)\n  asm volatile(\"mfspr %0, %1\" : \"=r\"(t) : \"i\"(268));",
                ),
                (
                    "#if defined(ABSL_ARCH_PPC)\n  return __ppc_get_timebase_freq();",
                    "#if defined(ABSL_ARCH_PPC) && !defined(WKC_WIIU_WEBRTC)\n  return __ppc_get_timebase_freq();",
                ),
            ],
        ),
        (
            "webrtc/rtc_base/physical_socket_server.cc",
            [
                (
                    "  int received = 0;\n  iovec iov = {.iov_base = buffer, .iov_len = length};\n  msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1};",
                    """#if defined(WKC_WIIU_WEBRTC)
  // devkitPPC/newlib exposes recv/recvfrom but not recvmsg ancillary data.
  // Preserve IPv4 payload/address reads; timestamp and ECN metadata are unavailable.
  if (out_addr)
    out_addr->Clear();
  if (timestamp)
    *timestamp = -1;
  if (ecn)
    *ecn = EcnMarking::kNotEct;
  const int received = out_addr
      ? ::recvfrom(s_, buffer, length, 0, addr, &addr_len)
      : ::recv(s_, buffer, length, 0);
  if (received > 0 && out_addr)
    SocketAddressFromSockAddrStorage(addr_storage, out_addr);
  return received;
#else
  int received = 0;
  iovec iov = {.iov_base = buffer, .iov_len = length};
  msghdr msg = {.msg_iov = &iov, .msg_iovlen = 1};""",
                ),
                (
                    "  return received;\n\n#else\n  int received = 0;",
                    "  return received;\n#endif // WKC_WIIU_WEBRTC\n\n#else\n  int received = 0;",
                ),
                (
                    "  int value = 1;\n  // Attempt to get receive packet timestamp from the socket.\n  if (::setsockopt(s_, SOL_SOCKET, SO_TIMESTAMP, &value, sizeof(value)) != 0) {\n    RTC_DLOG(LS_ERROR) << \"::setsockopt failed. errno: \" << LAST_SYSTEM_ERROR;\n  }",
                    "  int value = 1;\n#if !defined(WKC_WIIU_WEBRTC)\n  // Attempt to get receive packet timestamp from the socket.\n  if (::setsockopt(s_, SOL_SOCKET, SO_TIMESTAMP, &value, sizeof(value)) != 0) {\n    RTC_DLOG(LS_ERROR) << \"::setsockopt failed. errno: \" << LAST_SYSTEM_ERROR;\n  }\n#endif // !WKC_WIIU_WEBRTC",
                ),
            ],
        ),
        (
            "third_party/libsrtp/srtp/srtp.c",
            [(
                "#include <limits.h>\n#ifdef HAVE_NETINET_IN_H",
                "#if defined(WKC_WIIU_WEBRTC) && defined(HAVE_ARPA_INET_H)\n#include <arpa/inet.h>\n#endif\n\n#include <limits.h>\n#ifdef HAVE_NETINET_IN_H",
            )],
        ),
    ]

    changed = 0
    for relative_path, replacements in patches:
        changed += patch_file(root, str(vendor / relative_path), replacements)

    # The upstream non-Apple dependency block assumes a desktop Linux host:
    # libevent, ALSA and system libopus. This is a Wii U cross-build. WKC
    # supplies the networking boundary and libwebrtc compiles its vendored
    # Opus sources, so those host audio/network packages must not be probed or
    # linked into the PowerPC archive. Keep the WebRTC source set intact.
    changed += patch_file(
        root,
        str(overlay_tree / "CMakeLists.txt"),
        [
            (
                "if (NOT APPLE)\n    find_package(LibEvent)",
                "if (NOT APPLE AND NOT WKC_WIIU_WEBRTC)\n    find_package(LibEvent)",
            ),
            (
                """else ()
    target_link_libraries(webrtc ${LIBEVENT_LIBRARY})
    target_link_libraries(webrtc ${LIBOPUS_LIBRARY})
endif ()""",
                """elseif (NOT WKC_WIIU_WEBRTC)
    target_link_libraries(webrtc ${LIBEVENT_LIBRARY})
    target_link_libraries(webrtc ${LIBOPUS_LIBRARY})
endif ()""",
            ),
            (
                """else ()
    target_compile_definitions(webrtc PRIVATE
        SCTP_PROCESS_LEVEL_LOCKS
        SCTP_SIMPLE_ALLOCATOR
        SCTP_USE_OPENSSL_SHA1
        WEBRTC_ENABLE_LINUX_ALSA
        WEBRTC_LINUX
        __Userspace__
        __Userspace_os_Linux
    )
endif ()""",
                """elseif (WKC_WIIU_WEBRTC)
    # Wii U uses the generic POSIX/SCTP userspace path, not Linux or ALSA.
    # Keep SCTP enabled while leaving desktop-only audio and OS macros unset.
    target_compile_definitions(webrtc PRIVATE
        SCTP_PROCESS_LEVEL_LOCKS
        SCTP_SIMPLE_ALLOCATOR
        SCTP_USE_OPENSSL_SHA1
        __Userspace__
    )
else ()
    target_compile_definitions(webrtc PRIVATE
        SCTP_PROCESS_LEVEL_LOCKS
        SCTP_SIMPLE_ALLOCATOR
        SCTP_USE_OPENSSL_SHA1
        WEBRTC_ENABLE_LINUX_ALSA
        WEBRTC_LINUX
        __Userspace__
        __Userspace_os_Linux
    )
endif ()""",
            ),
            (
                """if (APPLE)
    if (WTF_CPU_X86_64)
        list(APPEND vpx_INCLUDE_DIRECTORIES""",
                """if (WKC_WIIU_WEBRTC)
    list(APPEND vpx_INCLUDE_DIRECTORIES
        Source/third_party/libvpx/source/config/wiiu
    )
    list(APPEND vpx_SOURCES
        Source/third_party/libvpx/source/config/wiiu/vpx_config.c
    )
elseif (APPLE)
    if (WTF_CPU_X86_64)
        list(APPEND vpx_INCLUDE_DIRECTORIES""",
            ),
            (
                """elseif (WTF_CPU_ARM64)
    add_library(vpx OBJECT ${vpx_SOURCES})
    target_compile_options(vpx PRIVATE $<$<COMPILE_LANGUAGE:CXX>:-march=armv8.2-a+dotprod>)
    target_compile_options(vpx PRIVATE $<$<COMPILE_LANGUAGE:C>:-march=armv8.2-a+dotprod>)
endif ()

target_include_directories(vpx PRIVATE ${vpx_INCLUDE_DIRECTORIES})""",
                """elseif (WTF_CPU_ARM64)
    add_library(vpx OBJECT ${vpx_SOURCES})
    target_compile_options(vpx PRIVATE $<$<COMPILE_LANGUAGE:CXX>:-march=armv8.2-a+dotprod>)
    target_compile_options(vpx PRIVATE $<$<COMPILE_LANGUAGE:C>:-march=armv8.2-a+dotprod>)
elseif (WKC_WIIU_WEBRTC)
    # Use the portable codec sources and Wii U config for 32-bit big-endian PPC.
    add_library(vpx OBJECT ${vpx_SOURCES})
endif ()

target_include_directories(vpx PRIVATE ${vpx_INCLUDE_DIRECTORIES})""",
            ),
            (
                """if (APPLE AND WTF_CPU_ARM64)
    # Each generated file is #if-guarded for one OS and CPU the others assemble to nothing.
    list(FILTER BCM_SOURCES_ASM INCLUDE REGEX "armv8.*-apple\\.S$")
    list(FILTER CRYPTO_SOURCES_ASM INCLUDE REGEX "armv8.*-apple\\.S$")
endif ()""",
                """if (WKC_WIIU_WEBRTC)
    # The vendored BoringSSL perlasm inventory contains ARM and x86 outputs,
    # but no 32-bit PowerPC assembly. Keep WebRTC/crypto enabled and let
    # BoringSSL use its portable C implementations on Wii U.
    set(BCM_SOURCES_ASM "")
    set(CRYPTO_SOURCES_ASM "")
elseif (APPLE AND WTF_CPU_ARM64)
    # Each generated file is #if-guarded for one OS and CPU the others assemble to nothing.
    list(FILTER BCM_SOURCES_ASM INCLUDE REGEX "armv8.*-apple\\.S$")
    list(FILTER CRYPTO_SOURCES_ASM INCLUDE REGEX "armv8.*-apple\\.S$")
endif ()""",
            ),
        ],
    )
    changed += patch_file(
        root,
        str(vpx_config_target / "vpx_config.h"),
        [
            ("#define VPX_ARCH_PPC 0", "#define VPX_ARCH_PPC 1"),
            ("#define ARCH_PPC 0", "#define ARCH_PPC 1"),
            ("#define CONFIG_BIG_ENDIAN 0", "#define CONFIG_BIG_ENDIAN 1"),
        ],
    )
    changed += patch_big_endian_wav_header(
        root, str(vendor / "webrtc/common_audio/wav_header.cc")
    )

    # Shared WebKit provider sources and all other upstream-owned files remain
    # untouched. Missing compatibility includes are supplied by fork-only
    # headers under Source/WebKit/WKC/stubs.

    print(f"Wii U WebRTC compatibility patches complete ({changed} files changed).")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"Wii U WebRTC compatibility patch failed: {exc}", file=sys.stderr)
        raise SystemExit(1)
