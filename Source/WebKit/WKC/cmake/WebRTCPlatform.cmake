# Wii U-only compatibility include path for the standalone libwebrtc bring-up.
#
# The workflow passes this file via CMAKE_PROJECT_libwebrtc_wiiu_INCLUDE. It is
# loaded after project() and before Tools/wiiu/libwebrtc adds the vendored
# libwebrtc subdirectory, so these includes are inherited by its targets.
get_filename_component(WKC_WIIU_ROOT "${CMAKE_CURRENT_LIST_DIR}/.." ABSOLUTE)
get_filename_component(WKC_WIIU_REPO_ROOT "${CMAKE_CURRENT_LIST_DIR}/../../../.." ABSOLUTE)

# Expose the target platform to the copied upstream libwebrtc CMakeLists. It
# suppresses only desktop Linux package probes/linkage; bundled WebRTC sources
# and the WKC networking integration remain enabled.
set(WKC_WIIU_WEBRTC TRUE)

# Standalone libwebrtc builds do not load WebKit's full CMake macro set.
# Provide the same helper used upstream: enable the requested language and
# restore the empty PCH prologue after CMake resets it during language setup.
# This is defined in the project-level include before libwebrtc is added, so
# the vendored Source/ThirdParty/libwebrtc CMakeLists.txt remains untouched.
macro(WEBKIT_ENABLE_LANGUAGE)
    enable_language(${ARGN})
    set(CMAKE_PCH_PROLOGUE "")
endmacro()

# Use the existing toolchain compatibility headers first. They are outside
# upstream-shared WebKit sources and are consumed only by this Wii U build.
include_directories(BEFORE
    "${WKC_WIIU_ROOT}/stubs"
    "${WKC_WIIU_REPO_ROOT}/Tools/wiiu/libwebrtc/compat"
)

# The Espresso CPU has no supported Abseil cycle-clock implementation. Disable
# it so timing falls back to the portable clock implementation.
add_compile_definitions(
    WKC_WIIU_WEBRTC=1
    ABSL_USE_UNSCALED_CYCLECLOCK=0
)
