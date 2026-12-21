cmake_minimum_required(VERSION 3.16)
project(WebKitWiiU CXX C)

set(WKC_DIR     ${CMAKE_SOURCE_DIR})
set(WEBCORE_DIR ${CMAKE_SOURCE_DIR}/../../WebCore)
set(WTF_DIR     ${CMAKE_SOURCE_DIR}/../../WTF)
set(JSC_DIR     ${CMAKE_SOURCE_DIR}/../../JavaScriptCore)
set(BMALLOC_DIR ${CMAKE_SOURCE_DIR}/../../bmalloc)

get_filename_component(SOURCE_DIR "${CMAKE_SOURCE_DIR}/../.." ABSOLUTE)
get_filename_component(_WKC_REPO_ROOT "${CMAKE_SOURCE_DIR}/../../.." ABSOLUTE)

# Discover WKC translation units by filename instead of maintaining a list of
# individual source files or directories. A source is selected when its filename
# contains "WKC" (case-insensitive). CONFIGURE_DEPENDS makes newly added matching
# files enter the Wii U graph automatically.
function(_wkc_collect_sources_with_marker output_variable search_root)
    # Recursively scan the requested working-tree directory. The final caller
    # passes the repository root, so every repository directory participates.
    # No Git index or directory allowlist/denylist is consulted.
    set(_wkc_repo_root "${_WKC_REPO_ROOT}")
    file(RELATIVE_PATH _wkc_search_prefix "${_wkc_repo_root}" "${search_root}")
    file(TO_CMAKE_PATH "${_wkc_search_prefix}" _wkc_search_prefix)
    if (_wkc_search_prefix STREQUAL "" OR _wkc_search_prefix STREQUAL ".")
        set(_wkc_scan_root "${_wkc_repo_root}")
    else ()
        set(_wkc_scan_root "${search_root}")
    endif ()

    file(GLOB_RECURSE _wkc_repository_paths
        CONFIGURE_DEPENDS
        LIST_DIRECTORIES false
        "${_wkc_scan_root}/*"
    )

    set(_wkc_selected_sources)
    foreach (_wkc_source_path IN LISTS _wkc_repository_paths)
        # GLOB_RECURSE returns a CMake list. Full-repository test fixtures can
        # contain semicolons in their filenames, which CMake splits into
        # separate list elements. Reject those non-source fragments before
        # passing a candidate to file(RELATIVE_PATH).
        get_filename_component(_wkc_filename "${_wkc_source_path}" NAME)
        string(TOLOWER "${_wkc_filename}" _wkc_filename_lower)
        if (NOT _wkc_filename_lower MATCHES "wkc"
            OR NOT _wkc_filename_lower MATCHES "\\.(c|cc|cpp|cxx|m|mm)$")
            continue()
        endif ()
        if (NOT IS_ABSOLUTE "${_wkc_source_path}" OR NOT EXISTS "${_wkc_source_path}")
            continue()
        endif ()

        file(RELATIVE_PATH _wkc_relative_path "${_wkc_repo_root}" "${_wkc_source_path}")
        if (NOT _wkc_search_prefix STREQUAL ""
            AND NOT _wkc_search_prefix STREQUAL "."
            AND NOT _wkc_relative_path MATCHES "^${_wkc_search_prefix}/")
            continue()
        endif ()

        list(APPEND _wkc_selected_sources "${_wkc_source_path}")
    endforeach ()

    list(REMOVE_DUPLICATES _wkc_selected_sources)
    set(${output_variable} "${_wkc_selected_sources}" PARENT_SCOPE)
endfunction()

# Wii U's devkitPPC target is a bare-metal powerpc-eabi toolchain and does not
# provide GCC's libatomic fallback. Keep StringImpl's upstream packed 64-bit
# state layout, but expose it through a WKC-only wrapper whose operations are
# serialized by a native 32-bit PPC reservation lock. Generate this view only
# in the build tree; the tracked upstream StringImpl.h is never modified.
set(_WKC_COMPAT_INCLUDE_ROOT "${CMAKE_BINARY_DIR}/wkc-compat-include")
set(_WKC_STRING_IMPL_SOURCE "${WTF_DIR}/wtf/text/StringImpl.h")
set(_WKC_STRING_IMPL_OVERLAY "${_WKC_COMPAT_INCLUDE_ROOT}/wtf/text/StringImpl.h")
set(_WKC_STRING_IMPL_ASSERT "static_assert(std::atomic<uint64_t>::is_always_lock_free);")
set(_WKC_STRING_IMPL_STATE_MEMBER "mutable Atomic<uint64_t> m_state;")
set(_WKC_STRING_IMPL_COMPAT_STATE_MEMBER "mutable WKCStringAtomic64 m_state;")
file(READ "${_WKC_STRING_IMPL_SOURCE}" _WKC_STRING_IMPL_CONTENT)
foreach (_required_fragment IN ITEMS
    "${_WKC_STRING_IMPL_ASSERT}"
    "${_WKC_STRING_IMPL_STATE_MEMBER}"
    "#include <wtf/Atomics.h>")
    string(FIND "${_WKC_STRING_IMPL_CONTENT}" "${_required_fragment}" _required_fragment_index)
    if (_required_fragment_index LESS 0)
        message(FATAL_ERROR "StringImpl.h no longer matches the expected WKC atomic compatibility inputs; review the port overlay.")
    endif ()
endforeach ()
string(REGEX MATCHALL "Atomic<unsigned long long>" _WKC_STRING_STATS_ATOMIC_FIELDS "${_WKC_STRING_IMPL_CONTENT}")
list(LENGTH _WKC_STRING_STATS_ATOMIC_FIELDS _WKC_STRING_STATS_ATOMIC_FIELD_COUNT)
if (NOT _WKC_STRING_STATS_ATOMIC_FIELD_COUNT EQUAL 2)
    message(FATAL_ERROR "StringImpl.h no longer has the two expected 64-bit statistics atomics; review the WKC atomic compatibility overlay.")
endif ()
string(REPLACE
    "${_WKC_STRING_IMPL_ASSERT}"
    "// WKC: 64-bit state uses the WKC lock-backed atomic compatibility type."
    _WKC_STRING_IMPL_OVERLAY_CONTENT
    "${_WKC_STRING_IMPL_CONTENT}")
string(REPLACE
    "${_WKC_STRING_IMPL_STATE_MEMBER}"
    "${_WKC_STRING_IMPL_COMPAT_STATE_MEMBER}"
    _WKC_STRING_IMPL_OVERLAY_CONTENT
    "${_WKC_STRING_IMPL_OVERLAY_CONTENT}")
string(REPLACE
    "Atomic<unsigned long long>"
    "WKCStringAtomic64"
    _WKC_STRING_IMPL_OVERLAY_CONTENT
    "${_WKC_STRING_IMPL_OVERLAY_CONTENT}")
string(REPLACE
    "#include <wtf/Atomics.h>"
    "#include <wtf/Atomics.h>\n#include <wtf/wiiu/WKCStringAtomic64.h>"
    _WKC_STRING_IMPL_OVERLAY_CONTENT
    "${_WKC_STRING_IMPL_OVERLAY_CONTENT}")
file(MAKE_DIRECTORY "${_WKC_COMPAT_INCLUDE_ROOT}/wtf/text")
file(WRITE "${_WKC_STRING_IMPL_OVERLAY}" "${_WKC_STRING_IMPL_OVERLAY_CONTENT}")
message(STATUS "Generated WKC StringImpl atomic compatibility view; upstream source remains untouched.")

# Identifiers.h includes WTF's generated AtomStrings.h. The standalone WKC
# build does not run WTF's normal CMake generation graph, so generate both
# upstream-derived headers into the same build-only compatibility include
# root. AtomStrings.cpp includes AtomStringsData.h by its short filename,
# therefore keep that generated data header at the include root.
set(_WKC_ATOM_STRINGS_HEADER "${_WKC_COMPAT_INCLUDE_ROOT}/wtf/text/AtomStrings.h")
set(_WKC_ATOM_STRINGS_DATA "${_WKC_COMPAT_INCLUDE_ROOT}/AtomStringsData.h")
find_program(_WKC_RUBY_EXECUTABLE ruby)
if (NOT _WKC_RUBY_EXECUTABLE)
    message(FATAL_ERROR "Ruby is required to generate WTF AtomStrings for the standalone WKC build.")
endif ()
file(MAKE_DIRECTORY "${_WKC_COMPAT_INCLUDE_ROOT}/wtf/text")
execute_process(
    COMMAND "${_WKC_RUBY_EXECUTABLE}" "${WTF_DIR}/Scripts/GenerateAtomStrings.rb"
        --input "${WTF_DIR}/wtf/text/AtomStrings.yaml"
        --header "${_WKC_ATOM_STRINGS_HEADER}"
        --data "${_WKC_ATOM_STRINGS_DATA}"
    RESULT_VARIABLE _WKC_ATOM_STRINGS_RESULT
)
if (NOT _WKC_ATOM_STRINGS_RESULT EQUAL 0
    OR NOT EXISTS "${_WKC_ATOM_STRINGS_HEADER}"
    OR NOT EXISTS "${_WKC_ATOM_STRINGS_DATA}")
    message(FATAL_ERROR "Failed to generate WTF AtomStrings headers for the WKC build.")
endif ()
message(STATUS "Generated WTF AtomStrings headers in the build-only compatibility include root.")

# Upstream AXCoreObject currently provides native wrapper storage only for
# Cocoa, Windows, ATSPI, PlayStation and Haiku. WKC uses its own retained
# AccessibilityObject handle instead, so give the build-only header overlay
# the same empty RefCounted wrapper type used by PlayStation/Haiku. Never edit
# the tracked upstream AXCoreObject.h.
set(_WKC_AX_CORE_OBJECT_SOURCE "${WEBCORE_DIR}/accessibility/AXCoreObject.h")
set(_WKC_AX_CORE_OBJECT_OVERLAY "${_WKC_COMPAT_INCLUDE_ROOT}/WebCore/AXCoreObject.h")
file(READ "${_WKC_AX_CORE_OBJECT_SOURCE}" _WKC_AX_CORE_OBJECT_CONTENT)
set(_WKC_AX_CORE_OBJECT_PLATFORM_BRANCH "#elif PLATFORM(PLAYSTATION) || PLATFORM(HAIKU)")
set(_WKC_AX_CORE_OBJECT_PLATFORM_MARKER "__WKC_AX_CORE_OBJECT_PLATFORM_BRANCH__")
string(REPLACE
    "${_WKC_AX_CORE_OBJECT_PLATFORM_BRANCH}"
    "${_WKC_AX_CORE_OBJECT_PLATFORM_MARKER}"
    _WKC_AX_CORE_OBJECT_MARKED_CONTENT
    "${_WKC_AX_CORE_OBJECT_CONTENT}")
string(REGEX MATCHALL "__WKC_AX_CORE_OBJECT_PLATFORM_BRANCH__" _WKC_AX_CORE_OBJECT_PLATFORM_BRANCHES "${_WKC_AX_CORE_OBJECT_MARKED_CONTENT}")
list(LENGTH _WKC_AX_CORE_OBJECT_PLATFORM_BRANCHES _WKC_AX_CORE_OBJECT_PLATFORM_BRANCH_COUNT)
if (NOT _WKC_AX_CORE_OBJECT_PLATFORM_BRANCH_COUNT EQUAL 2)
    message(FATAL_ERROR "AXCoreObject.h no longer has the two expected platform wrapper branches; review the WKC accessibility compatibility overlay.")
endif ()
string(REPLACE
    "${_WKC_AX_CORE_OBJECT_PLATFORM_MARKER}"
    "${_WKC_AX_CORE_OBJECT_PLATFORM_BRANCH} || PLATFORM(WKC)"
    _WKC_AX_CORE_OBJECT_OVERLAY_CONTENT
    "${_WKC_AX_CORE_OBJECT_MARKED_CONTENT}")
file(MAKE_DIRECTORY "${_WKC_COMPAT_INCLUDE_ROOT}/WebCore")
file(WRITE "${_WKC_AX_CORE_OBJECT_OVERLAY}" "${_WKC_AX_CORE_OBJECT_OVERLAY_CONTENT}")
message(STATUS "Generated WKC AXCoreObject wrapper overlay; upstream source remains untouched.")

# ChromeClient exposes platform accessibility notifications only to the
# PlayStation/Haiku ports upstream. WKC already implements the same callbacks
# in ChromeClientWKC; expose those declarations through a build-only overlay
# rather than modifying the tracked upstream header.
set(_WKC_CHROME_CLIENT_SOURCE "${WEBCORE_DIR}/page/ChromeClient.h")
set(_WKC_CHROME_CLIENT_OVERLAY "${_WKC_COMPAT_INCLUDE_ROOT}/WebCore/ChromeClient.h")
file(READ "${_WKC_CHROME_CLIENT_SOURCE}" _WKC_CHROME_CLIENT_CONTENT)
set(_WKC_CHROME_CLIENT_PLATFORM_BRANCH "#if PLATFORM(PLAYSTATION) || PLATFORM(HAIKU)")
set(_WKC_CHROME_CLIENT_PLATFORM_MARKER "__WKC_CHROME_CLIENT_PLATFORM_BRANCH__")
string(REPLACE
    "${_WKC_CHROME_CLIENT_PLATFORM_BRANCH}"
    "${_WKC_CHROME_CLIENT_PLATFORM_MARKER}"
    _WKC_CHROME_CLIENT_MARKED_CONTENT
    "${_WKC_CHROME_CLIENT_CONTENT}")
string(REGEX MATCHALL "__WKC_CHROME_CLIENT_PLATFORM_BRANCH__" _WKC_CHROME_CLIENT_PLATFORM_BRANCHES "${_WKC_CHROME_CLIENT_MARKED_CONTENT}")
list(LENGTH _WKC_CHROME_CLIENT_PLATFORM_BRANCHES _WKC_CHROME_CLIENT_PLATFORM_BRANCH_COUNT)
if (NOT _WKC_CHROME_CLIENT_PLATFORM_BRANCH_COUNT EQUAL 1)
    message(FATAL_ERROR "ChromeClient.h no longer has the expected platform accessibility notification branch; review the WKC compatibility overlay.")
endif ()
string(REPLACE
    "${_WKC_CHROME_CLIENT_PLATFORM_MARKER}"
    "${_WKC_CHROME_CLIENT_PLATFORM_BRANCH} || PLATFORM(WKC)"
    _WKC_CHROME_CLIENT_OVERLAY_CONTENT
    "${_WKC_CHROME_CLIENT_MARKED_CONTENT}")
file(WRITE "${_WKC_CHROME_CLIENT_OVERLAY}" "${_WKC_CHROME_CLIENT_OVERLAY_CONTENT}")
message(STATUS "Generated WKC ChromeClient accessibility overlay; upstream source remains untouched.")



# The normal browser profile must include WebCore's DOM, HTML, CSS, loader and
# rendering sources; without them WKC can build a platform library but cannot
# display real webpages. Keep OFF available only for explicit bootstrap/diagnostic
# builds while the full port is being brought up.
option(WKC_ENABLE_FULL_WEBCORE "Compile the common WebCore sources required to render webpages on Wii U" ON)

# Preserve the historical bootstrap compiler flags for every non-crypto
# translation unit so successful cached WKC objects remain valid.
set(_WKC_OPENSSL_DEFINE 0)

if (WKC_ENABLE_FULL_WEBCORE)
    set(_WKC_WEB_AUDIO_DEFAULT ON)
    set(_WKC_INDEXED_DATABASE_DEFAULT ON)
    set(_WKC_GAMEPAD_DEFAULT ON)
    # WebCore's RSA/EC CryptoKey classes require an OpenSSL platform key
    # container. Keep the OpenSSL feature defines local to WebCore's crypto
    # translation units: setting them on the whole WebKitWKC target changes
    # every compiler command and needlessly invalidates the reusable bootstrap
    # WKC object cache when the full-WebCore profile is enabled.
    file(GLOB_RECURSE WEBCORE_CRYPTO_SOURCES CONFIGURE_DEPENDS
        "${WEBCORE_DIR}/crypto/*.cpp")
    if (NOT WEBCORE_CRYPTO_SOURCES)
        message(FATAL_ERROR "Full WebCore requires WebCore crypto translation units.")
    endif ()

    # SerializedScriptValue.cpp includes CryptoKeyEC.h and CryptoKeyRSA.h to
    # structured-clone CryptoKeys. Those headers expose their backend-specific
    # platform key-container aliases, so this consumer also needs USE_OPENSSL=1
    # even though it is outside the crypto/ source tree.
    set(WEBCORE_CRYPTO_OPENSSL_CONSUMER_SOURCES
        "${WEBCORE_DIR}/bindings/js/SerializedScriptValue.cpp"
    )

    # Override the target-wide USE_OPENSSL=0 only for crypto source files and
    # translation units that include the OpenSSL-backed CryptoKey headers.
    # Source COMPILE_OPTIONS are appended after global definitions, so the
    # final -U/-D pair selects OpenSSL without changing unrelated TU commands.
    set_source_files_properties(
        ${WEBCORE_CRYPTO_SOURCES}
        ${WEBCORE_CRYPTO_OPENSSL_CONSUMER_SOURCES}
        PROPERTIES COMPILE_OPTIONS "-UUSE_OPENSSL;-DUSE_OPENSSL=1"
    )

    # Compile the OpenSSL backend implementation files into WebKitWKC. The Wii U
    # SDK consumer supplies the OpenSSL port at final link time.
    file(GLOB WEBCORE_OPENSSL_CRYPTO_SOURCES CONFIGURE_DEPENDS
        "${WEBCORE_DIR}/crypto/openssl/*.cpp")
    list(LENGTH WEBCORE_OPENSSL_CRYPTO_SOURCES _WKC_OPENSSL_CRYPTO_SOURCE_COUNT)
    if (_WKC_OPENSSL_CRYPTO_SOURCE_COUNT EQUAL 0)
        message(FATAL_ERROR "Full WebCore requires WebCore's OpenSSL crypto implementation sources.")
    endif ()
    message(STATUS "WKC WebCrypto: ${_WKC_OPENSSL_CRYPTO_SOURCE_COUNT} OpenSSL backend sources selected")
else ()
    set(_WKC_WEB_AUDIO_DEFAULT OFF)
    set(_WKC_INDEXED_DATABASE_DEFAULT OFF)
    set(_WKC_GAMEPAD_DEFAULT OFF)
    set(WEBCORE_OPENSSL_CRYPTO_SOURCES)
endif ()

# The WKCWebView port bridges Wii U GamePad/Remote events to the standards-based
# navigator.getGamepads() API. Enable it together with the full WebCore DOM;
# the bootstrap-only archive stays lean until it includes the DOM-side provider.
option(WKC_ENABLE_GAMEPAD "Expose the W3C Gamepad API through Wii U controller events" ${_WKC_GAMEPAD_DEFAULT})
if (WKC_ENABLE_GAMEPAD)
    set(_WKC_GAMEPAD_DEFINE 1)
else ()
    set(_WKC_GAMEPAD_DEFINE 0)
    message(WARNING "WKC Gamepad API was disabled; Wii U controller support will be missing from this build.")
endif ()

# WebAssembly is not yet validated on 32-bit PowerPC. Keep the feature enabled
# by default and let the compiler expose any required porting work.
set(_WKC_WEBASSEMBLY_DEFAULT ON)

option(WKC_ENABLE_WEB_AUDIO "Compile Web Audio against the WKC audio backend" ${_WKC_WEB_AUDIO_DEFAULT})
if (WKC_ENABLE_WEB_AUDIO)
    set(_WKC_WEB_AUDIO_DEFINE 1)
else ()
    set(_WKC_WEB_AUDIO_DEFINE 0)
    message(WARNING "WKC Web Audio was disabled; audio APIs will be missing from this build.")
endif ()

# WebAssembly is not yet validated on the Wii U PowerPC 750 target. Keep its
# interpreter and JIT sources enabled so the build exposes porting failures
# instead of silently shipping a browser without the feature.
option(WKC_ENABLE_WEBASSEMBLY "Compile WebAssembly and its interpreter/JIT sources for Wii U" ${_WKC_WEBASSEMBLY_DEFAULT})
if (WKC_ENABLE_WEBASSEMBLY)
    set(_WKC_WEBASSEMBLY_DEFINE 1)
    message(WARNING "WKC WebAssembly is not yet validated on 32-bit PowerPC; all upstream WebAssembly sources are included and compilation may fail.")
else ()
    set(_WKC_WEBASSEMBLY_DEFINE 0)
    message(WARNING "WKC WebAssembly was explicitly disabled; the WebAssembly feature will be missing from this build.")
endif ()

# IndexedDB uses WebCore's SQLite layer with the WKC-specific SQLite filesystem.
option(WKC_ENABLE_INDEXED_DATABASE "Compile IndexedDB using the WKC SQLite backend" ${_WKC_INDEXED_DATABASE_DEFAULT})
if (WKC_ENABLE_INDEXED_DATABASE)
    set(_WKC_INDEXED_DATABASE_DEFINE 1)
else ()
    set(_WKC_INDEXED_DATABASE_DEFINE 0)
    message(WARNING "WKC IndexedDB was disabled; IndexedDB will be missing from this build.")
endif ()

# Use WebKit's existing Web Inspector implementation (Inspector agents and the
# DevTools Protocol), not a WKC-authored debugger. The legacy ENABLE_JAVASCRIPT_DEBUGGER
# feature macro gates this port bridge; it does not implement a second debugger.
# The browser embedder supplies/connects the frontend and chooses the transport.
# WKC deliberately does not open an unauthenticated network listener.
option(WKC_ENABLE_WEB_INSPECTOR "Compile WebKit Web Inspector and its WKC bridge" ON)
if (WKC_ENABLE_WEB_INSPECTOR)
    set(_WKC_WEB_INSPECTOR_DEFINE 1)
else ()
    set(_WKC_WEB_INSPECTOR_DEFINE 0)
    message(WARNING "WKC Web Inspector was disabled; browser inspection/debugging support will be missing from this build.")
endif ()

# WebGL uses the current GraphicsContextGLWKC adapter and CafeGLSL/GX2 backend.
# Keep it enabled; if its shader compiler dependency is absent, warn and still
# attempt the source build so the missing integration is visible.
option(WKC_ENABLE_WEBGL "Enable WebGL 1 through the native WUT/GX2 backend and CafeGLSL runtime compiler" ON)
if (WKC_ENABLE_WEBGL)
    if (NOT EXISTS "${WEBCORE_DIR}/platform/graphics/WKC/GraphicsContextGLWKC.cpp")
        message(FATAL_ERROR "WKC_ENABLE_WEBGL=ON, but the modern WKC GraphicsContextGLWKC.cpp backend is missing.")
    endif ()

    # WebGL needs a real GLSL-to-GX2 compiler at runtime. Do not build a
    # backend that accepts shader APIs but cannot produce native GX2 programs.
    find_path(CAFEGLSL_INCLUDE_DIR
        NAMES cafeglsl/CafeGLSLCompiler.h
        HINTS "${PORTLIBS}/include"
        NO_DEFAULT_PATH)
    find_library(CAFEGLSL_LIBRARY
        NAMES cafeglsl
        HINTS "${PORTLIBS}/lib"
        NO_DEFAULT_PATH)
    if (NOT CAFEGLSL_INCLUDE_DIR OR NOT CAFEGLSL_LIBRARY)
        message(WARNING "WKC WebGL is enabled but CafeGLSL headers/library were not found under ${PORTLIBS}; the WebGL sources remain included and compilation/linking may fail.")
    endif ()
    set(_WKC_WEBGL_DEFINE 1)
else ()
    set(_WKC_WEBGL_DEFINE 0)
    message(WARNING "WKC WebGL was disabled; WebGL will be missing from this build.")
endif ()

# WebGPU has no validated WKC/Wii U backend yet. Do not filter its upstream
# implementation or generated bindings out of Sources.txt: attempt to compile
# them and make the limitation visible in the configure log.
option(WKC_ENABLE_WEBGPU "Compile WebGPU for Wii U" ON)
if (WKC_ENABLE_WEBGPU)
    set(_WKC_WEBGPU_DEFINE 1)
    message(WARNING "WKC WebGPU is not yet supported/validated on Wii U; upstream WebGPU sources are included and the build may fail.")
else ()
    set(_WKC_WEBGPU_DEFINE 0)
    message(WARNING "WKC WebGPU was explicitly disabled; the WebGPU feature will be missing from this build.")
endif ()

# Enable Web Notifications only in the full WebCore profile by default.
# WebCore owns the JavaScript API; WKC forwards permission and display operations
# to the embedder so the Wii U application can supply UI and delivery. This does
# not by itself add entries to Nintendo's official Notifications inbox.
if (WKC_ENABLE_FULL_WEBCORE)
    set(_WKC_NOTIFICATIONS_DEFAULT ON)
else ()
    set(_WKC_NOTIFICATIONS_DEFAULT OFF)
endif ()
option(WKC_ENABLE_NOTIFICATIONS "Compile the Web Notifications API and WKC embedder bridge" ${_WKC_NOTIFICATIONS_DEFAULT})
if (WKC_ENABLE_NOTIFICATIONS)
    set(_WKC_NOTIFICATIONS_DEFINE 1)
else ()
    set(_WKC_NOTIFICATIONS_DEFINE 0)
    message(WARNING "WKC Web Notifications were disabled; notification APIs will be missing from this build.")
endif ()

# Include WebRTC in the full browser target. The Wii U port is not yet fully
# validated, so warn and attempt the sources instead of silently omitting RTC.
set(_WKC_WEBRTC_API_DEFAULT ON)
option(WKC_ENABLE_WEBRTC_API "Compile WebRTC API support for Wii U" ${_WKC_WEBRTC_API_DEFAULT})
if (WKC_ENABLE_WEBRTC_API)
    set(_WKC_WEBRTC_API_DEFINE 1)
    message(WARNING "WKC WebRTC/libwebrtc integration is not yet fully validated on Wii U; the engine and libwebrtc sources are included and compilation may fail.")
else ()
    set(_WKC_WEBRTC_API_DEFINE 0)
    message(WARNING "WKC WebRTC was explicitly disabled; media-stream/WebRTC features will be missing from this build.")
endif ()

include_directories(BEFORE "${_WKC_COMPAT_INCLUDE_ROOT}")

include_directories(
    ${WKC_DIR}/stubs
    ${SOURCE_DIR}
    ${JSC_DIR}
    ${JSC_DIR}/JavaScriptCore
    ${JSC_DIR}/runtime
    ${JSC_DIR}/bytecode
    ${JSC_DIR}/bytecompiler
    ${JSC_DIR}/heap
    ${JSC_DIR}/interpreter
    ${JSC_DIR}/llint
    ${JSC_DIR}/jit
    ${JSC_DIR}/assembler
    ${JSC_DIR}/parser
    ${JSC_DIR}/profiler
    ${JSC_DIR}/debugger
    ${JSC_DIR}/inspector
    ${JSC_DIR}/inspector/agents
    ${JSC_DIR}/dfg
    ${JSC_DIR}/ftl
    ${JSC_DIR}/b3
    ${JSC_DIR}/b3/air
    ${JSC_DIR}/wasm
    ${JSC_DIR}/wasm/js
    ${JSC_DIR}/yarr
    ${JSC_DIR}/API
    ${JSC_DIR}/domjit
    ${JSC_DIR}/tools
    ${JSC_DIR}/builtins
    ${JSC_DIR}/disassembler
    ${WEBCORE_DIR}
    ${WEBCORE_DIR}/WebCore
    ${WEBCORE_DIR}/PAL
    ${WEBCORE_DIR}/PAL/pal
    ${WEBCORE_DIR}/bindings
    ${WEBCORE_DIR}/bindings/js
    ${WEBCORE_DIR}/dom
    ${WEBCORE_DIR}/editing
    ${WEBCORE_DIR}/fileapi
    ${WEBCORE_DIR}/html
    ${WEBCORE_DIR}/html/shadow
    ${WEBCORE_DIR}/loader
    ${WEBCORE_DIR}/loader/cache
    ${WEBCORE_DIR}/page
    ${WEBCORE_DIR}/platform
    ${WEBCORE_DIR}/platform/WKC
    ${WEBCORE_DIR}/platform/graphics
    ${WEBCORE_DIR}/platform/graphics/WKC
    ${WEBCORE_DIR}/platform/network
    ${WEBCORE_DIR}/platform/network/curl
    ${SOURCE_DIR}/WebKit/Shared
    ${SOURCE_DIR}/WebKit/UIProcess
    ${SOURCE_DIR}/WebKit/NetworkProcess/curl
    ${WEBCORE_DIR}/platform/audio/WKC
    ${WEBCORE_DIR}/platform/text/WKC
    ${WEBCORE_DIR}/rendering
    ${WEBCORE_DIR}/style
    ${WEBCORE_DIR}/svg
    ${WTF_DIR}
    ${WTF_DIR}/wtf
    ${WTF_DIR}/wtf/wiiu
    ${WTF_DIR}/wtf/text
    ${BMALLOC_DIR}
    ${WKC_DIR}
    ${WKC_DIR}/include
    ${WKC_DIR}/include/wkc
    ${WKC_DIR}/webkit
    ${WKC_DIR}/WebCoreSupport
    ${WKC_DIR}/helpers
    ${WKC_DIR}/helpers/privates
    ${WKC_DIR}/accessor
    ${WKC_DIR}/accessor/privates
)

message(WARNING "WKC JavaScriptCore JIT/DFG/FTL tiers and XSLT are not validated for the Wii U PowerPC 750 toolchain; their upstream sources/features are being enabled and the build may fail.")
message(WARNING "WKC XSLT is enabled, but a Wii U-compatible libxslt dependency/backend has not been validated; the WebCore sources are included and compilation may fail.")

add_definitions(
    -DENABLE_WKC=1
    -DWTF_PLATFORM_WKC=1
    -DUSE_OPENSSL=${_WKC_OPENSSL_DEFINE}
    -DOPENSSL_API_COMPAT=0x10100000L
    -DUSE_CURL=1
    -DUSE_FREETYPE=1
    -DWTF_USE_BMALLOC=0
    -DUSE_SYSTEM_MALLOC=1
    -DUSE_PTHREADS=1
    -DENABLE_JAVASCRIPT_DEBUGGER=${_WKC_WEB_INSPECTOR_DEFINE}
    -DENABLE_WEBGL=${_WKC_WEBGL_DEFINE}
    -DENABLE_WEBGPU=${_WKC_WEBGPU_DEFINE}
    -DENABLE_WEB_AUDIO=${_WKC_WEB_AUDIO_DEFINE}
    -DENABLE_MEDIA_STREAM=${_WKC_WEBRTC_API_DEFINE}
    -DENABLE_GAMEPAD=${_WKC_GAMEPAD_DEFINE}
    -DENABLE_WEB_RTC=${_WKC_WEBRTC_API_DEFINE}
    -DENABLE_NOTIFICATIONS=${_WKC_NOTIFICATIONS_DEFINE}
    -DENABLE_FULLSCREEN_API=1
    -DENABLE_INDEXED_DATABASE=${_WKC_INDEXED_DATABASE_DEFINE}
    -DENABLE_SVG=1
    -DENABLE_CSS_ANIMATIONS=1
    -DENABLE_WEB_ARCHIVE=1
    -DENABLE_MHTML=1
    -DENABLE_XSLT=1
    # Attempt the complete JSC execution tiers. The Wii U PowerPC 750 JIT
    # backend is not validated; configure warnings below make that risk clear.
    -DENABLE_C_LOOP=1
    -DENABLE_JIT=1
    -DENABLE_DFG_JIT=1
    -DENABLE_FTL_JIT=1
    -DENABLE_WEBASSEMBLY=${_WKC_WEBASSEMBLY_DEFINE}
    -DENABLE_WEBASSEMBLY_BBQJIT=${_WKC_WEBASSEMBLY_DEFINE}
    -DENABLE_WEBASSEMBLY_OMGJIT=${_WKC_WEBASSEMBLY_DEFINE}
    -DENABLE_SAMPLING_PROFILER=1
    "-DWEBCORE_EXPORT="
    "-DPAL_EXPORT="
    "-DWTF_EXPORT_PRIVATE="
    "-DJSEXPORT="
    "-DJS_EXPORT_PRIVATE="
    -DWKC_CUSTOMER_WIIU
)

add_compile_options(
    -include ${WKC_DIR}/stubs/WKCPlatformStubs.h
    -Wno-sfinae-incomplete
    # PowerPC 750 has no AltiVec, so GCC emulates the SIMD vector types WTF uses
    # (e.g. BitVector's SIMD::isNonZero fast path) and warns that passing such a
    # vector by reference is a non-standard ABI extension. It is harmless here --
    # the whole library is built with one toolchain, so there is no cross-GCC ABI
    # mixing -- and it is the conventional flag to silence on PPC/ARM targets.
    -Wno-psabi
)

# ---------------------------------------------------------------------------
# Engine bring-up, step 1: WTF core (the base library).
# ---------------------------------------------------------------------------
file(GLOB WTF_CORE_SOURCES
    ${WTF_DIR}/wtf/*.cpp
    ${WTF_DIR}/wtf/text/*.cpp
    ${WTF_DIR}/wtf/dtoa/*.cpp
    ${WTF_DIR}/wtf/threads/*.cpp
    ${WTF_DIR}/wtf/persistence/*.cpp
    ${WTF_DIR}/wtf/unicode/*.cpp
    ${WTF_DIR}/wtf/unicode/icu/*.cpp
    ${WTF_DIR}/wtf/generic/*.cpp
    ${WTF_DIR}/wtf/wiiu/*.cpp
)

# Include every WKC-named or WKC-directory WTF source automatically, including
# any future platform adapter added outside the currently globbed directories.
_wkc_collect_sources_with_marker(_WKC_WTF_ADAPTER_SOURCES "${WTF_DIR}")
list(APPEND WTF_CORE_SOURCES ${_WKC_WTF_ADAPTER_SOURCES})
list(REMOVE_DUPLICATES WTF_CORE_SOURCES)
# NOTE: CollatorWKC.cpp and UnicodeWKC.cpp/.h were deleted -- they implemented the
# 2014 WTF::Collator / peer-based WTF::Unicode interfaces that modern WebKit removed.
# The modern equivalents are provided upstream (wtf/unicode/CollatorDefault.cpp and
# wtf/unicode/icu/*), which are already compiled here.
#
# Upstream WTF files with no Wii U platform branch are replaced by Wii U backends
# in wtf/wiiu/ (globbed above). Drop the upstream originals so their #error /
# missing-POSIX code paths never compile:
#  - StackBounds.cpp             -> wiiu/StackBoundsWKC.cpp  (peer stack query;
#                                   upstream ends in "#error Need a way to get the
#                                   stack bounds" and OS(UNIX) needs pthread_attr_getstack)
#  - PageBlock.cpp               -> wiiu/PageBlockWKC.cpp    (systemPageSize() is
#                                   only defined for OS(UNIX)/OS(WINDOWS))
#  - generic/MemoryFootprintGeneric.cpp -> wiiu/MemoryFootprintWKC.cpp (memoryStatus()
#                                   is unimplemented here; use the WKC heap peer)
#  - RandomDevice.cpp + OSRandomSource.cpp -> wiiu/OSRandomSourceWKC.cpp (RandomDevice.h
#                                   itself #errors without a strong randomness source;
#                                   we fill from wkcRandomNumbersPeer instead)
list(REMOVE_ITEM WTF_CORE_SOURCES
    ${WTF_DIR}/wtf/StackBounds.cpp
    ${WTF_DIR}/wtf/PageBlock.cpp
    ${WTF_DIR}/wtf/generic/MemoryFootprintGeneric.cpp
    ${WTF_DIR}/wtf/RandomDevice.cpp
    ${WTF_DIR}/wtf/OSRandomSource.cpp
    # SIMDUTF.cpp pulls the vendored simdutf amalgamation, which declares it does
    # not support 32-bit platforms; on 32-bit big-endian PowerPC its scalar
    # fallback fails to compile. wtf/wiiu/SIMDUTFWKC.cpp provides a real scalar
    # backend behind the slim stubs/wtf/simdutf/simdutf_impl.h header instead.
    ${WTF_DIR}/wtf/SIMDUTF.cpp
)
message(STATUS "WKC upstream conflicts: StackBounds.cpp, PageBlock.cpp, MemoryFootprintGeneric.cpp, RandomDevice.cpp, OSRandomSource.cpp and SIMDUTF.cpp are replaced by Wii U implementations; their services remain in the engine.")
#
# Threading strategy: the capability probe proved devkitPPC/WUT lacks POSIX
# semaphores (sem_t) and siginfo signals (sa_sigaction), so upstream
# ThreadingPOSIX.cpp cannot do the GC thread-suspend. Instead we keep the
# WKC-authored wtf/wiiu/ThreadingWKC.cpp (globbed above) and modernize it to the
# current Thread class on top of the wkcThread*Peer layer -- which already exposes
# thread suspend/resume and register capture (wkcThreadSuspendPeer /
# wkcThreadStoreThreadRegistersPeer / wkcThreadGetStackPointerPeer), purpose-built
# by ACCESS for GC stack scanning.
list(LENGTH WTF_CORE_SOURCES WTF_CORE_COUNT)
message(STATUS "WTF core: ${WTF_CORE_COUNT} source files selected (agnostic + generic + wiiu)")

# wtf/SIMDUTF.cpp textually includes the vendored simdutf amalgamation
# (wtf/simdutf/simdutf_impl.cpp.h). That third-party code is written against
# char16_t, but devkitPPC's GCC treats char16_t and uint16_t as distinct types
# and rejects the (ABI-identical) pointer conversions as errors rather than
# warnings. We must not edit the vendored amalgamation, so relax just this one
# translation unit with -fpermissive; every other file keeps strict diagnostics.
set_source_files_properties(${WTF_DIR}/wtf/SIMDUTF.cpp PROPERTIES COMPILE_OPTIONS "-fpermissive")

# The reusable GL-to-GX2 object managers convert std::bad_alloc into explicit
# backend failures. WebKit itself is compiled with -fno-exceptions, so isolate
# exception support to these small translator TUs rather than changing the
# policy for the WebCore/JavaScriptCore engine.
set_source_files_properties(
    ${WKC_DIR}/webkit/OpenGLToGX2Buffers.cpp
    ${WKC_DIR}/webkit/OpenGLToGX2Framebuffers.cpp
    ${WKC_DIR}/webkit/OpenGLToGX2Shaders.cpp
    ${WKC_DIR}/webkit/OpenGLToGX2Textures.cpp
    ${WKC_DIR}/webkit/OpenGLToGX2VertexArrays.cpp
    ${WKC_DIR}/webkit/OpenGLToGX2WUTResources.cpp
    PROPERTIES COMPILE_OPTIONS "-fexceptions"
)

# ---------------------------------------------------------------------------
# JavaScriptCore engine sources.
# Keep the CLoop interpreter and include the upstream JIT/DFG/FTL/B3, assembler,
# disassembler and WebAssembly source families. PowerPC backend gaps are reported
# as configure warnings and then tested by compilation.
# ---------------------------------------------------------------------------
file(GLOB JSC_CORE_SOURCES
    ${JSC_DIR}/runtime/*.cpp
    ${JSC_DIR}/bytecode/*.cpp
    ${JSC_DIR}/bytecompiler/*.cpp
    ${JSC_DIR}/parser/*.cpp
    ${JSC_DIR}/heap/*.cpp
    ${JSC_DIR}/interpreter/*.cpp
    ${JSC_DIR}/llint/*.cpp
    ${JSC_DIR}/yarr/*.cpp
    ${JSC_DIR}/debugger/*.cpp
    ${JSC_DIR}/profiler/*.cpp
    ${JSC_DIR}/domjit/*.cpp
    ${JSC_DIR}/builtins/*.cpp
    ${JSC_DIR}/API/*.cpp
    ${JSC_DIR}/tools/*.cpp
    ${JSC_DIR}/JavaScriptCore/YarrCanonicalizeUnicode.cpp
    ${JSC_DIR}/JavaScriptCore/BytecodeDumperGenerated.cpp
)

# Include the upstream JSC JIT, DFG, FTL, B3, assembler and disassembler
# source families. The Wii U PPC750 backend is not validated, but those sources
# must be attempted so unsupported code is reported by the compiler.
file(GLOB_RECURSE JSC_JIT_SOURCES CONFIGURE_DEPENDS
    "${JSC_DIR}/assembler/*.cpp"
    "${JSC_DIR}/b3/*.cpp"
    "${JSC_DIR}/dfg/*.cpp"
    "${JSC_DIR}/ftl/*.cpp"
    "${JSC_DIR}/jit/*.cpp"
    "${JSC_DIR}/lol/*.cpp"
    "${JSC_DIR}/disassembler/*.cpp"
    "${JSC_DIR}/disassembler/*.c"
)
list(APPEND JSC_CORE_SOURCES ${JSC_JIT_SOURCES})
message(WARNING "JavaScriptCore JIT/DFG/FTL/B3/assembler/disassembler sources are included but not validated for Wii U PowerPC 750; compilation may fail.")

if (WKC_ENABLE_WEBASSEMBLY)
    # Include all nested upstream WebAssembly sources, including its debugger.
    file(GLOB_RECURSE JSC_WASM_SOURCES CONFIGURE_DEPENDS
        "${JSC_DIR}/wasm/*.cpp"
        "${JSC_DIR}/wasm/*.c"
    )
    list(APPEND JSC_CORE_SOURCES ${JSC_WASM_SOURCES})
    include_directories("${CMAKE_BINARY_DIR}/wkc-generated/jsc")
endif ()
# These LLInt offset/settings extractors are standalone build-time tools, not
# JavaScriptCore engine features; keep their executable entry points out of the
# WebKitWKC archive. Windows BSTR, Apple CoreFoundation and experimental
# SideEffectCheckScope sources remain in the target so compatibility is tested.
list(REMOVE_ITEM JSC_CORE_SOURCES
    ${JSC_DIR}/llint/LLIntOffsetsExtractor.cpp
    ${JSC_DIR}/llint/LLIntSettingsExtractor.cpp
)
message(STATUS "JSC build-tool ownership: LLIntOffsetsExtractor.cpp and LLIntSettingsExtractor.cpp are standalone tools, not engine sources.")
message(WARNING "JSC Windows BSTR and Apple CoreFoundation glue is included for Wii U; these platform APIs are unsupported here and compilation may fail.")

# Include all WKC-named JavaScriptCore sources automatically, wherever they
# are added within the JSC source tree.
_wkc_collect_sources_with_marker(_WKC_JSC_ADAPTER_SOURCES "${JSC_DIR}")
list(APPEND JSC_CORE_SOURCES ${_WKC_JSC_ADAPTER_SOURCES})
list(REMOVE_DUPLICATES JSC_CORE_SOURCES)


# JavaScript Inspector is portable enough to use with the CLoop interpreter,
# but its protocol/agent sources must be compiled explicitly in this standalone
# target. Read the canonical JSC source list instead of globbing inspector/
# (which would accidentally pick up the separate remote-inspector transport).
if (WKC_ENABLE_WEB_INSPECTOR)
    file(STRINGS "${JSC_DIR}/Sources.txt" _WKC_JSC_SOURCE_LINES)
    set(_WKC_JSC_INSPECTOR_SOURCES)
    set(_WKC_JSC_INSPECTOR_MISSING_SOURCES)
    foreach (_source_line IN LISTS _WKC_JSC_SOURCE_LINES)
        string(STRIP "${_source_line}" _source_entry)
        if (_source_entry STREQUAL "" OR _source_entry MATCHES "^//")
            continue()
        endif ()
        string(REGEX REPLACE "[ \\t]+@.*$" "" _source_entry "${_source_entry}")
        string(STRIP "${_source_entry}" _source_entry)
        if (NOT _source_entry MATCHES "^inspector/.*\\.cpp$")
            continue()
        endif ()

        if (EXISTS "${JSC_DIR}/${_source_entry}")
            list(APPEND _WKC_JSC_INSPECTOR_SOURCES "${JSC_DIR}/${_source_entry}")
        else ()
            # The protocol generator writes these derived C++ files into the
            # JavaScriptCore forwarding directory as part of the CI build.
            get_filename_component(_inspector_basename "${_source_entry}" NAME)
            set(_generated_inspector_source "${JSC_DIR}/JavaScriptCore/${_inspector_basename}")
            if (EXISTS "${_generated_inspector_source}")
                list(APPEND _WKC_JSC_INSPECTOR_SOURCES "${_generated_inspector_source}")
            else ()
                list(APPEND _WKC_JSC_INSPECTOR_MISSING_SOURCES "${_source_entry}")
            endif ()
        endif ()
    endforeach ()

    if (_WKC_JSC_INSPECTOR_MISSING_SOURCES)
        string(JOIN "\\n" _WKC_JSC_INSPECTOR_MISSING_REPORT ${_WKC_JSC_INSPECTOR_MISSING_SOURCES})
        message(FATAL_ERROR "Web Inspector is enabled, but generated/source files are missing:\\n${_WKC_JSC_INSPECTOR_MISSING_REPORT}")
    endif ()

    list(APPEND JSC_CORE_SOURCES ${_WKC_JSC_INSPECTOR_SOURCES})

    # These protocol-generated implementations are necessary for a functional
    # Inspector backend. Do not let the archive build successfully if only the
    # source-list-selected agents are present but the protocol dispatchers were
    # not generated or were omitted from the CMake target.
    foreach (_required_inspector_source IN ITEMS
        "InspectorBackendDispatchers.cpp"
        "InspectorFrontendDispatchers.cpp"
        "InspectorProtocolObjects.cpp")
        set(_required_inspector_path "${JSC_DIR}/JavaScriptCore/${_required_inspector_source}")
        if (NOT EXISTS "${_required_inspector_path}")
            message(FATAL_ERROR "Web Inspector is enabled but the generated Inspector source is missing: ${_required_inspector_path}")
        endif ()
        list(FIND JSC_CORE_SOURCES "${_required_inspector_path}" _required_inspector_source_index)
        if (_required_inspector_source_index EQUAL -1)
            message(FATAL_ERROR "Web Inspector is enabled but the Inspector source is not included in JSC_CORE_SOURCES: ${_required_inspector_path}")
        endif ()
    endforeach ()

    list(LENGTH _WKC_JSC_INSPECTOR_SOURCES _WKC_JSC_INSPECTOR_COUNT)
    if (_WKC_JSC_INSPECTOR_COUNT LESS 1)
        message(FATAL_ERROR "Web Inspector is enabled but no portable JavaScriptCore Inspector sources were selected")
    endif ()
    message(STATUS "WKC Inspector: ${_WKC_JSC_INSPECTOR_COUNT} portable inspector/agent sources selected")
endif ()

list(LENGTH JSC_CORE_SOURCES JSC_CORE_COUNT)
message(STATUS "JSC core: ${JSC_CORE_COUNT} source files selected (CLoop, no JIT)")

# Start with the platform source groups used by the WKC port.
file(GLOB_RECURSE WEBCORE_PLATFORM_SOURCES CONFIGURE_DEPENDS
    ${WEBCORE_DIR}/platform/WKC/*.cpp
    ${WEBCORE_DIR}/platform/network/curl/*.cpp
    ${WEBCORE_DIR}/platform/network/wkc/*.cpp
    ${WEBCORE_DIR}/platform/graphics/WKC/*.cpp
    ${WEBCORE_DIR}/platform/sql/WKC/*.cpp
    ${WEBCORE_DIR}/platform/text/WKC/*.cpp
)

# Automatically discover every WebCore translation unit whose filename contains
# WKC. This includes current and future adapters wherever they live in WebCore.
_wkc_collect_sources_with_marker(_WKC_WEBCORE_ADAPTER_SOURCES "${WEBCORE_DIR}")
list(APPEND WEBCORE_PLATFORM_SOURCES ${_WKC_WEBCORE_ADAPTER_SOURCES})
list(REMOVE_DUPLICATES WEBCORE_PLATFORM_SOURCES)
list(LENGTH _WKC_WEBCORE_ADAPTER_SOURCES _WKC_AUTO_WEBCORE_ADAPTER_COUNT)
message(STATUS "WKC automatic WebCore discovery: ${_WKC_AUTO_WEBCORE_ADAPTER_COUNT} filename-marked sources selected")

# Upstream conflict: the original WKC filesystem peer still uses the removed
# String::utf8() API. Replace it with the fork-only compatible source while
# retaining the filesystem feature in the Wii U target.
set(_WKC_FILESYSTEM_UPSTREAM_SOURCE "${WEBCORE_DIR}/platform/WKC/FileSystemWKC.cpp")
set(_WKC_FILESYSTEM_COMPAT_SOURCE "${WKC_DIR}/compat/FileSystemWKC.cpp")
if (NOT EXISTS "${_WKC_FILESYSTEM_COMPAT_SOURCE}")
    message(FATAL_ERROR "The fork-only Wii U filesystem adapter is missing: ${_WKC_FILESYSTEM_COMPAT_SOURCE}")
endif ()
list(REMOVE_ITEM WEBCORE_PLATFORM_SOURCES "${_WKC_FILESYSTEM_UPSTREAM_SOURCE}")
list(APPEND WEBCORE_PLATFORM_SOURCES "${_WKC_FILESYSTEM_COMPAT_SOURCE}")
message(STATUS "WKC upstream conflict: ${_WKC_FILESYSTEM_UPSTREAM_SOURCE} is replaced by ${_WKC_FILESYSTEM_COMPAT_SOURCE}; filesystem support remains included.")

# The upstream mouse and pasteboard peers predate the current WebCore event
# and WTF string APIs. Compile their fork-only compatibility implementations
# instead of modifying upstream-owned platform sources.
set(_WKC_MOUSE_EVENT_UPSTREAM_SOURCE "${WEBCORE_DIR}/platform/WKC/MouseEventWKC.cpp")
set(_WKC_MOUSE_EVENT_COMPAT_SOURCE "${WKC_DIR}/compat/MouseEventWKC.cpp")
set(_WKC_PASTEBOARD_UPSTREAM_SOURCE "${WEBCORE_DIR}/platform/WKC/PasteboardWKC.cpp")
set(_WKC_PASTEBOARD_COMPAT_SOURCE "${WKC_DIR}/compat/PasteboardWKC.cpp")
foreach (_WKC_COMPAT_SOURCE IN ITEMS "${_WKC_MOUSE_EVENT_COMPAT_SOURCE}" "${_WKC_PASTEBOARD_COMPAT_SOURCE}")
    if (NOT EXISTS "${_WKC_COMPAT_SOURCE}")
        message(FATAL_ERROR "A required fork-only WKC compatibility source is missing: ${_WKC_COMPAT_SOURCE}")
    endif ()
endforeach ()
list(REMOVE_ITEM WEBCORE_PLATFORM_SOURCES
    "${_WKC_MOUSE_EVENT_UPSTREAM_SOURCE}"
    "${_WKC_PASTEBOARD_UPSTREAM_SOURCE}"
)
list(APPEND WEBCORE_PLATFORM_SOURCES
    "${_WKC_MOUSE_EVENT_COMPAT_SOURCE}"
    "${_WKC_PASTEBOARD_COMPAT_SOURCE}"
)
message(STATUS "WKC upstream conflict: MouseEventWKC.cpp and PasteboardWKC.cpp use fork-only API-compatible replacements; mouse and pasteboard features remain included.")


# The current GraphicsContextGL base class is normally selected from Sources.txt
# only in the full-WebCore profile. The WKC WebGL adapter depends on its common
# error mapping, context-attribute storage and pixel-buffer helpers even during
# the smaller bootstrap profile, so compile it explicitly and only once.
if (WKC_ENABLE_WEBGL)
    list(APPEND WEBCORE_PLATFORM_SOURCES
        ${WEBCORE_DIR}/platform/graphics/GraphicsContextGL.cpp
    )
endif ()

# A full in-process page engine must compile the WKC ResourceHandle bridge.
# Modern WebKit's default ResourceHandle.cpp delegates networking to the
# separate NetworkProcess, which this single-process Wii U port does not run.
# Fail configuration rather than publishing an archive that can render local
# content but cannot fetch the top-level document and its subresources.
if (WKC_ENABLE_FULL_WEBCORE)
    set(_WKC_RESOURCE_HANDLE_SOURCE "${WEBCORE_DIR}/platform/WKC/ResourceHandleWKC.cpp")
    if (NOT EXISTS "${_WKC_RESOURCE_HANDLE_SOURCE}")
        message(FATAL_ERROR "Full WebCore is enabled but the in-process WKC network backend is missing: ${_WKC_RESOURCE_HANDLE_SOURCE}")
    endif ()
    list(FIND WEBCORE_PLATFORM_SOURCES "${_WKC_RESOURCE_HANDLE_SOURCE}" _WKC_RESOURCE_HANDLE_SOURCE_INDEX)
    if (_WKC_RESOURCE_HANDLE_SOURCE_INDEX EQUAL -1)
        message(FATAL_ERROR "The in-process WKC network backend exists but is not selected for libWebKitWKC.a")
    endif ()
endif ()

file(GLOB_RECURSE WKC_WEBKIT_SOURCES CONFIGURE_DEPENDS
    ${WKC_DIR}/webkit/*.cpp
    ${WKC_DIR}/WebCoreSupport/*.cpp
    ${WKC_DIR}/helpers/*.cpp
    ${WKC_DIR}/accessor/*.cpp
)

# The in-process WKC ResourceHandle bridge uses the same CURL cookie database
# implementation as WebKit's NetworkProcess backend. Compile the storage-session
# core and CURL specialization into this single-process engine explicitly.
set(_WKC_NETWORK_STORAGE_SESSION_SOURCES
    "${SOURCE_DIR}/WebKit/Shared/NetworkStorageSession.cpp"
    "${SOURCE_DIR}/WebKit/NetworkProcess/curl/NetworkStorageSessionCurl.cpp"
)
foreach (_WKC_NETWORK_STORAGE_SESSION_SOURCE IN LISTS _WKC_NETWORK_STORAGE_SESSION_SOURCES)
    if (NOT EXISTS "${_WKC_NETWORK_STORAGE_SESSION_SOURCE}")
        message(FATAL_ERROR "WKC network storage session source is missing: ${_WKC_NETWORK_STORAGE_SESSION_SOURCE}")
    endif ()
endforeach ()
list(APPEND WKC_WEBKIT_SOURCES ${_WKC_NETWORK_STORAGE_SESSION_SOURCES})

# Discover every WKC-named translation unit in the complete WKC port tree,
# including CustomJS, InspectorServer, Wii U platform support and future folders.
# Sources already assigned to WTF/JSC/WebCore remain in their owning source list.
_wkc_collect_sources_with_marker(_WKC_WEBKIT_MARKED_SOURCES "${WKC_DIR}")
list(REMOVE_ITEM _WKC_WEBKIT_MARKED_SOURCES
    ${WTF_CORE_SOURCES}
    ${JSC_CORE_SOURCES}
    ${WEBCORE_PLATFORM_SOURCES}
)
list(APPEND WKC_WEBKIT_SOURCES ${_WKC_WEBKIT_MARKED_SOURCES})
list(REMOVE_DUPLICATES WKC_WEBKIT_SOURCES)

if (WKC_ENABLE_WEB_INSPECTOR)
    # InspectorBackendClientWKC is the boundary between WebCore's DevTools
    # Protocol implementation and the public ChromeClientIf message callbacks.
    # Its absence would leave the API looking enabled without a working bridge.
    set(_WKC_INSPECTOR_BACKEND_SOURCE "${WKC_DIR}/WebCoreSupport/InspectorBackendClientWKC.cpp")
    if (NOT EXISTS "${_WKC_INSPECTOR_BACKEND_SOURCE}")
        message(FATAL_ERROR "Web Inspector is enabled but the WKC Inspector bridge is missing: ${_WKC_INSPECTOR_BACKEND_SOURCE}")
    endif ()
    list(FIND WKC_WEBKIT_SOURCES "${_WKC_INSPECTOR_BACKEND_SOURCE}" _WKC_INSPECTOR_BACKEND_SOURCE_INDEX)
    if (_WKC_INSPECTOR_BACKEND_SOURCE_INDEX EQUAL -1)
        message(FATAL_ERROR "Web Inspector is enabled but the WKC Inspector bridge is not included in WKC_WEBKIT_SOURCES")
    endif ()
    message(STATUS "WKC Inspector bridge: ${_WKC_INSPECTOR_BACKEND_SOURCE}")
endif ()

# The default WKC target remains the known-good platform/engine bring-up set.
# The full source-list probe is opt-in while the Wii U port is being completed:
# it compiles all currently available common WebCore sources from upstream's
# Sources.txt, plus files generated by build.yml. This deliberately lives in WKC
# so the upstream source tree does not need a tracked modification.
set(WEBCORE_CORE_SOURCES)
if (WKC_ENABLE_FULL_WEBCORE)
    file(STRINGS "${WEBCORE_DIR}/Sources.txt" _WKC_WEBCORE_SOURCE_LINES)
    set(_WKC_WEBCORE_MISSING_SOURCES)
    foreach (_source_line IN LISTS _WKC_WEBCORE_SOURCE_LINES)
        string(STRIP "${_source_line}" _source_entry)
        if (_source_entry STREQUAL "" OR _source_entry MATCHES "^//")
            continue()
        endif ()

        # WebCore's source list annotates some TUs with @cost, @header, and
        # @no-unify-when metadata. Those annotations are for upstream's unified
        # build generator; a standalone CMake target only needs the source path.
        string(REGEX REPLACE "[ \t]+@.*$" "" _source_entry "${_source_entry}")
        string(STRIP "${_source_entry}" _source_entry)
        if (NOT _source_entry MATCHES "\\.cpp$")
            continue()
        endif ()

        if (EXISTS "${WEBCORE_DIR}/${_source_entry}")
            list(APPEND WEBCORE_CORE_SOURCES "${WEBCORE_DIR}/${_source_entry}")
        elseif (EXISTS "${WEBCORE_DIR}/WebCore/${_source_entry}")
            # Generated JSC DOM bindings are normally emitted into the derived
            # sources directory; build.yml's forwarding/copy steps put generated
            # copies in WebCore/WebCore when they are available.
            list(APPEND WEBCORE_CORE_SOURCES "${WEBCORE_DIR}/WebCore/${_source_entry}")
        else ()
            # Do not silently lose entries from Apple's canonical source list.
            # Record unresolved paths so engine bring-up can tell a deliberately
            # excluded platform feature from a missing generated source.
            list(APPEND _WKC_WEBCORE_MISSING_SOURCES "${_source_entry}")
        endif ()
    endforeach ()

    file(GLOB _WKC_GENERATED_WEBCORE_SOURCES "${WEBCORE_DIR}/WebCore/*.cpp")
    list(APPEND WEBCORE_CORE_SOURCES ${_WKC_GENERATED_WEBCORE_SOURCES})

    # Upstream conflict: ResourceHandle.cpp delegates to the NetworkProcess,
    # but WKC uses a single-process in-process implementation. Keep the WKC
    # replacement and report the substitution so it is never a silent omission.
    list(REMOVE_ITEM WEBCORE_CORE_SOURCES
        "${WEBCORE_DIR}/platform/network/ResourceHandle.cpp"
    )
    message(STATUS "WKC upstream conflict: upstream ResourceHandle.cpp is replaced by platform/WKC/ResourceHandleWKC.cpp; in-process networking remains included.")
    # Platform sources remain included in WEBCORE_PLATFORM_SOURCES; remove only
    # their duplicate entries from the common source-list collection.
    list(REMOVE_ITEM WEBCORE_CORE_SOURCES ${WEBCORE_PLATFORM_SOURCES})

    # WKC exposes WebCore's live accessibility tree and forwards its platform
    # notifications through ChromeClientWKC to the embedder.
    file(GLOB_RECURSE WEBCORE_ACCESSIBILITY_WKC_SOURCES CONFIGURE_DEPENDS
        "${WEBCORE_DIR}/accessibility/wkc/*.cpp")
    list(APPEND WEBCORE_PLATFORM_SOURCES ${WEBCORE_ACCESSIBILITY_WKC_SOURCES})

    list(REMOVE_DUPLICATES WEBCORE_CORE_SOURCES)
    list(LENGTH WEBCORE_CORE_SOURCES _WKC_WEBCORE_SOURCE_COUNT)
    message(STATUS "WKC full WebCore: ${_WKC_WEBCORE_SOURCE_COUNT} source files selected from Sources.txt/generated outputs")
    if (WKC_ENABLE_WEBGPU)
        message(WARNING "WKC WebGPU sources and generated bindings are included; no validated Wii U WebGPU backend is available yet, so compilation may fail.")
    endif ()

    # Emit a complete omission report even while the full engine is still being
    # brought up. This prevents missing Sources.txt entries from going unnoticed.
    if (_WKC_WEBCORE_MISSING_SOURCES)
        list(LENGTH _WKC_WEBCORE_MISSING_SOURCES _WKC_WEBCORE_MISSING_COUNT)
        string(JOIN "\n" _WKC_WEBCORE_MISSING_REPORT ${_WKC_WEBCORE_MISSING_SOURCES})
        file(WRITE "${CMAKE_BINARY_DIR}/wkc-missing-webcore-sources.txt" "${_WKC_WEBCORE_MISSING_REPORT}\n")
        message(WARNING "WKC full WebCore could not resolve ${_WKC_WEBCORE_MISSING_COUNT} upstream Sources.txt entries. They cannot be compiled until the missing/generated files are provided; full list: ${CMAKE_BINARY_DIR}/wkc-missing-webcore-sources.txt")
        set(_WKC_WEBCORE_MISSING_SAMPLE_COUNT 0)
        foreach (_missing_source IN LISTS _WKC_WEBCORE_MISSING_SOURCES)
            if (_WKC_WEBCORE_MISSING_SAMPLE_COUNT GREATER_EQUAL 40)
                break()
            endif ()
            message(STATUS "WKC missing WebCore source: ${_missing_source}")
            math(EXPR _WKC_WEBCORE_MISSING_SAMPLE_COUNT "${_WKC_WEBCORE_MISSING_SAMPLE_COUNT} + 1")
        endforeach ()
    else ()
        file(WRITE "${CMAKE_BINARY_DIR}/wkc-missing-webcore-sources.txt" "None\n")
        message(STATUS "WKC full WebCore resolved every .cpp entry in Sources.txt")
    endif ()
endif ()

# Include Web Audio and WebRTC platform sources in the full engine. These Wii U
# integrations are not yet fully validated, so warn rather than silently leaving
# their APIs and sources out of the browser.
if (WKC_ENABLE_FULL_WEBCORE AND WKC_ENABLE_WEB_AUDIO)
    message(WARNING "WKC Web Audio sources are enabled; the Wii U audio backend is not yet fully validated and compilation may fail.")
    file(GLOB_RECURSE WEBCORE_AUDIO_WKC_SOURCES CONFIGURE_DEPENDS "${WEBCORE_DIR}/platform/audio/WKC/*.cpp")
    file(GLOB WEBCORE_AUDIO_COMMON_SOURCES "${WEBCORE_DIR}/platform/audio/*.cpp")
    list(APPEND WEBCORE_PLATFORM_SOURCES
        ${WEBCORE_AUDIO_WKC_SOURCES}
        ${WEBCORE_AUDIO_COMMON_SOURCES}
    )
endif ()
if (WKC_ENABLE_FULL_WEBCORE AND WKC_ENABLE_WEBRTC_API)
    file(GLOB_RECURSE WEBCORE_MEDIASTREAM_WKC_SOURCES CONFIGURE_DEPENDS "${WEBCORE_DIR}/platform/mediastream/WKC/*.cpp")
    file(GLOB WEBCORE_MEDIASTREAM_COMMON_SOURCES "${WEBCORE_DIR}/platform/mediastream/*.cpp")
    list(APPEND WEBCORE_PLATFORM_SOURCES
        ${WEBCORE_MEDIASTREAM_WKC_SOURCES}
        ${WEBCORE_MEDIASTREAM_COMMON_SOURCES}
    )
endif ()
if (WKC_ENABLE_FULL_WEBCORE)
    list(REMOVE_DUPLICATES WEBCORE_PLATFORM_SOURCES)
    list(LENGTH WEBCORE_PLATFORM_SOURCES _WKC_PLATFORM_SOURCE_COUNT)
    message(STATUS "WKC full WebCore probe: ${_WKC_PLATFORM_SOURCE_COUNT} WKC/common platform sources selected")
endif ()
if (WKC_ENABLE_WEBRTC_API)
    add_definitions(-DUSE_LIBWEBRTC=1)

    # Give interface enumeration its own archive. It must be linked after
    # libwebrtc because the latter references getifaddrs/freeifaddrs.
    # WKCIfAddrs.cpp is moved into WKCNetworkCompat below and linked after
    # libwebrtc; it is not dropped from the WebRTC feature.
    list(REMOVE_ITEM WKC_WEBKIT_SOURCES "${WKC_DIR}/webkit/WKCIfAddrs.cpp")
    message(STATUS "WKC source ownership: WKCIfAddrs.cpp is compiled into WKCNetworkCompat to satisfy libwebrtc symbols.")

    list(APPEND WEBCORE_PLATFORM_SOURCES
        ${WEBCORE_DIR}/platform/mediastream/libwebrtc/LibWebRTCProvider.cpp
        ${WEBCORE_DIR}/platform/mediastream/libwebrtc/LibWebRTCAudioModule.cpp
        ${WEBCORE_DIR}/platform/mediastream/libwebrtc/LibWebRTCLogSink.cpp
        ${WEBCORE_DIR}/platform/mediastream/libwebrtc/LibWebRTCDTMFSenderBackend.cpp
        ${WEBCORE_DIR}/platform/mediastream/libwebrtc/LibWebRTCVideoFrameUtilities.cpp
        ${WEBCORE_DIR}/platform/mediastream/libwebrtc/VideoFrameLibWebRTC.cpp
    )

    # Reuse the Wii U-specific standalone wrapper so the engine and RTC library
    # share the same PPC toolchain, compatibility headers and temporary vendor
    # patches. This adds the real libwebrtc target to the same CMake graph.
    set(CMAKE_PROJECT_libwebrtc_wiiu_INCLUDE
        "${WKC_DIR}/cmake/WebRTCPlatform.cmake")
    # WKC compatibility edits are applied only to this fork-only overlay.
    # Never configure WebRTC against the upstream-owned vendored source tree.
    set(_WKC_LIBWEBRTC_OVERLAY "${SOURCE_DIR}/../.wkc-build/libwebrtc")
    if (NOT EXISTS "${_WKC_LIBWEBRTC_OVERLAY}/CMakeLists.txt")
        message(FATAL_ERROR "WKC WebRTC requires the fork-only patched source overlay. Run Source/WebKit/WKC/scripts/prepare-webrtc-wiiu.py first: ${_WKC_LIBWEBRTC_OVERLAY}")
    endif ()
    set(LIBWEBRTC_DIR "${_WKC_LIBWEBRTC_OVERLAY}" CACHE PATH "" FORCE)
    # Supply no-op legacy include shims to only the current WebKit provider
    # translation unit; no shared WebCore source is rewritten.
    set_property(SOURCE "${WEBCORE_DIR}/platform/mediastream/libwebrtc/LibWebRTCProvider.cpp"
        APPEND PROPERTY INCLUDE_DIRECTORIES "${WKC_DIR}/stubs")
    add_subdirectory(
        "${WKC_DIR}/../../../Tools/wiiu/libwebrtc"
        "${CMAKE_BINARY_DIR}/wiiu-libwebrtc")
else ()
    add_definitions(-DUSE_LIBWEBRTC=0)
endif ()

# JSC builtins — per-builtin .cpp files generated from .js sources
file(GLOB JSC_BUILTINS_SOURCES ${JSC_DIR}/JavaScriptCore/*Builtins.cpp)
if(JSC_BUILTINS_SOURCES)
    list(LENGTH JSC_BUILTINS_SOURCES JSC_BUILTINS_COUNT)
    message(STATUS "Found ${JSC_BUILTINS_COUNT} JSC builtin files — JS builtins will be compiled into engine")
else()
    message(WARNING "No JSC builtin .cpp files found — JS builtins (Promise, Array.map etc.) will not work")
endif()

# WebCore builtins (Fetch, Streams, etc.)
file(GLOB WEBCORE_BUILTINS_SOURCES
    ${JSC_DIR}/JavaScriptCore/WebCore*.cpp
)

# Route every WKC-named source found anywhere in the repository through the
# WKC target. Remove matches from component lists so each TU is compiled once.
_wkc_collect_sources_with_marker(_WKC_ALL_REPOSITORY_SOURCES "${_WKC_REPO_ROOT}")
list(REMOVE_ITEM WTF_CORE_SOURCES ${_WKC_ALL_REPOSITORY_SOURCES})
list(REMOVE_ITEM JSC_CORE_SOURCES ${_WKC_ALL_REPOSITORY_SOURCES})
list(REMOVE_ITEM WEBCORE_PLATFORM_SOURCES ${_WKC_ALL_REPOSITORY_SOURCES})
list(REMOVE_ITEM WEBCORE_CORE_SOURCES ${_WKC_ALL_REPOSITORY_SOURCES})
list(REMOVE_ITEM WKC_WEBKIT_SOURCES ${_WKC_ALL_REPOSITORY_SOURCES})
list(APPEND WKC_WEBKIT_SOURCES ${_WKC_ALL_REPOSITORY_SOURCES})
list(REMOVE_DUPLICATES WKC_WEBKIT_SOURCES)
add_library(WebKitWKC STATIC
    ${WTF_CORE_SOURCES}
    ${JSC_CORE_SOURCES}
    ${WEBCORE_PLATFORM_SOURCES}
    ${WKC_WEBKIT_SOURCES}
    ${WEBCORE_CORE_SOURCES}
    ${WEBCORE_OPENSSL_CRYPTO_SOURCES}
    ${JSC_BUILTINS_SOURCES}
    ${WEBCORE_BUILTINS_SOURCES}
)

# These upstream translation units rely on inline/type definitions that
# are not pulled in by their normal headers in the Wii U WKC target. Apply the
# missing includes only to the affected files so other bootstrap objects keep
# their existing dependency signatures and remain reusable from cache.
set_property(SOURCE "${JSC_DIR}/bytecode/Repatch.cpp"
    APPEND PROPERTY COMPILE_OPTIONS "-include;${JSC_DIR}/bytecode/CallLinkInfo.h")
set_property(SOURCE
    "${JSC_DIR}/bytecode/BytecodeDumper.cpp"
    "${JSC_DIR}/bytecode/UnlinkedCodeBlockGenerator.cpp"
    APPEND PROPERTY COMPILE_OPTIONS "-include;${JSC_DIR}/runtime/IdentifierInlines.h")

# GCC's 32-bit PowerPC optimizer reports a false positive in WTF::Vector's
# pointer-difference memset length when these typed-array paths instantiate
# dynamically sized byte buffers. Keep the suppression restricted to the
# three translation units that emit it; all other WKC warnings stay enabled.
set_property(SOURCE
    "${JSC_DIR}/runtime/JSTypedArrayViewPrototypeFunctions1.cpp"
    "${JSC_DIR}/runtime/JSTypedArrayViewPrototypeFunctions4.cpp"
    "${JSC_DIR}/runtime/JSTypedArrays.cpp"
    APPEND PROPERTY COMPILE_OPTIONS "-Wno-stringop-overflow")

# GCC 16's 32-bit PowerPC bounds analysis cannot infer the fixed four-byte
# HexNumberBuffer span used by OpenSSLHelper's IPv6 formatter. This warning is
# emitted only in that one upstream translation unit; leave it enabled for
# every other WKC source file.
set_property(SOURCE "${WEBCORE_DIR}/platform/network/curl/OpenSSLHelper.cpp"
    APPEND PROPERTY COMPILE_OPTIONS "-Wno-stringop-overread")

# The upstream CURL OpenSSL helper only defines its ASN.1 string converter on
# Windows. Supply the same conversion from a WKC-only force-include instead of
# changing the upstream source file.
set_property(SOURCE "${WEBCORE_DIR}/platform/network/curl/OpenSSLHelper.cpp"
    APPEND PROPERTY COMPILE_OPTIONS "-include;${WKC_DIR}/stubs/WKCOpenSSLHelperCompat.h")

# CurlProxySettings handles all current IPC modes; suppress GCC's missing
# fallback-return warning only for that exhaustive upstream switch.
if (CMAKE_CXX_COMPILER_ID STREQUAL "GNU")
    set_property(SOURCE "${WEBCORE_DIR}/platform/network/curl/CurlProxySettings.cpp"
        APPEND PROPERTY COMPILE_OPTIONS "-Wno-return-type")
endif ()

# Host development headers belong only to the WebKit/WKC target. A directory-
# wide include_directories() would leak host OpenSSL headers into nested
# third-party targets (notably BoringSSL in libwebrtc), where <openssl/...>
# must resolve to the vendored BoringSSL headers instead.
target_include_directories(WebKitWKC PRIVATE
    "${WEBCORE_DIR}/crypto/openssl"
    /tmp/icu-headers
    /tmp/ssl-headers
    /tmp/curl-headers
    /tmp/sqlite-headers
    /tmp/psl-headers
)

# XMLDocumentParser.h reaches libxml/parser.h from these two translation units.
# Restrict the host libxml2 include root to the affected files so cached WKC
# and unrelated full-WebCore compile commands remain unchanged.
set_property(SOURCE
    "${WEBCORE_DIR}/dom/Document.cpp"
    "${WEBCORE_DIR}/dom/DocumentFragment.cpp"
    "${WEBCORE_DIR}/dom/ProcessingInstruction.cpp"
    APPEND PROPERTY INCLUDE_DIRECTORIES
    "/tmp/libxml-headers"
)

# The full in-process browser must not quietly compile without its embedded
# trust store: that would make HTTPS depend on a conventional filesystem CA
# bundle which Wii U installations do not necessarily have. Validate the generated
# bundle at configure time instead of adding a profile-only definition to every
# translation unit; changing that definition would invalidate all cached WKC objects.
if (WKC_ENABLE_FULL_WEBCORE AND NOT EXISTS "/tmp/ssl-headers/WKCCACertBundle.h")
    message(FATAL_ERROR "The full WKC profile requires the generated embedded CA bundle at /tmp/ssl-headers/WKCCACertBundle.h.")
endif ()

if (WKC_ENABLE_WEBRTC_API)
    add_library(WKCNetworkCompat STATIC "${WKC_DIR}/webkit/WKCIfAddrs.cpp")
    target_include_directories(WKCNetworkCompat PRIVATE
        "${WKC_DIR}/stubs"
        "${WKC_DIR}/include"
        "${WKC_DIR}/include/wkc"
        "${WEBCORE_DIR}"
        "${WEBCORE_DIR}/WebCore"
    )
endif ()

target_include_directories(WebKitWKC PUBLIC
    ${WKC_DIR}/include
    ${WKC_DIR}/include/wkc
    ${WKC_DIR}/webkit
)

if (WKC_ENABLE_WEBGL)
    if (CAFEGLSL_INCLUDE_DIR)
        target_include_directories(WebKitWKC PRIVATE "${CAFEGLSL_INCLUDE_DIR}")
        install(DIRECTORY "${CAFEGLSL_INCLUDE_DIR}/cafeglsl/" DESTINATION include/cafeglsl
            FILES_MATCHING PATTERN "*.h")
    endif ()
    if (CAFEGLSL_LIBRARY)
        target_link_libraries(WebKitWKC PUBLIC "${CAFEGLSL_LIBRARY}")
        install(FILES "${CAFEGLSL_LIBRARY}" DESTINATION lib)
    endif ()
endif ()

if (WKC_ENABLE_WEBRTC_API)
    # WebKit's LibWebRTC provider includes libwebrtc and Abseil headers. Their
    # targets are built as a child project, so expose the source/generated
    # include roots explicitly to this static target.
    target_include_directories(WebKitWKC PRIVATE
        # WebCore's provider and wrapper headers are stored in the platform
        # directories, not all in the generated WebCore forwarding directory.
        "${WEBCORE_DIR}/platform/mediastream"
        "${WEBCORE_DIR}/platform/mediastream/libwebrtc"
        "${WEBCORE_DIR}/platform/audio"
        "${LIBWEBRTC_DIR}/Source"
        "${LIBWEBRTC_DIR}/Source/third_party/abseil-cpp"
        "${LIBWEBRTC_DIR}/Source/third_party/boringssl/src/include"
        "${CMAKE_BINARY_DIR}/libwebrtc/DerivedSources"
        "${CMAKE_BINARY_DIR}/libwebrtc/PrivateHeaders/libwebrtc"
    )

    # Propagate libwebrtc and its bundled dependency link requirements to the
    # final WKC consumer. The produced static archives still need a final link
    # test before RTC can be treated as production-ready.
    # WKCNetworkCompat comes after libwebrtc so its getifaddrs symbols
    # satisfy the unresolved references introduced by the RTC archive.
    target_link_libraries(WebKitWKC PUBLIC webrtc WKCNetworkCompat)
endif ()

install(TARGETS WebKitWKC DESTINATION lib)

# Export a consumer-ready SDK layout. Keep <wkc/...> headers at include/wkc,
# while WKCWebView/WKCClientBuilders and their helper headers are also required
# by embedders such as Wave Browser. Installing include/ wholesale under
# include/wkc would incorrectly produce include/wkc/wkc/wkcbase.h.
install(DIRECTORY ${WKC_DIR}/include/
    DESTINATION include
    FILES_MATCHING PATTERN "*.h"
    PATTERN "wkc" EXCLUDE
)
install(DIRECTORY ${WKC_DIR}/include/wkc/
    DESTINATION include/wkc
    FILES_MATCHING PATTERN "*.h"
)
install(DIRECTORY ${WKC_DIR}/webkit/
    DESTINATION include/wkc
    FILES_MATCHING PATTERN "*.h"
)
install(DIRECTORY ${WKC_DIR}/helpers/
    DESTINATION include/wkc/helpers
    FILES_MATCHING PATTERN "*.h"
)
