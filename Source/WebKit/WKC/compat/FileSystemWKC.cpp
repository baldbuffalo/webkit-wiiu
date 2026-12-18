#include "config.h"
#include <wtf/FileSystem.h>
#include <wtf/WallTime.h>
#include <wtf/text/CString.h>
#include <wtf/text/StringView.h>
#include "NotImplemented.h"
#include <wkc/wkcpeer.h>
#include <sys/stat.h>

#ifndef MAX_PATH
#define MAX_PATH 4096
#endif

namespace WTF::FileSystemImpl {

bool fileExists(const String& path)
{
    auto pathUTF8 = makeUTF8CString(StringView(path));
    void* fp = wkcFileFOpenPeer(WKC_FILEOPEN_USAGE_WEBCORE, pathUTF8.legacyCStringPointer(), "rb");
    if (!fp)
        return false;
    wkcFileFClosePeer(fp);
    return true;
}

bool deleteFile(const String& path)
{
    if (path.isEmpty())
        return false;

    auto pathUTF8 = makeUTF8CString(StringView(path));
    return wkcFileUnlinkPeer(pathUTF8.legacyCStringPointer());
}

bool deleteEmptyDirectory(const String& path)
{
    notImplemented();
    return false;
}

std::optional<uint64_t> fileSize(const String& path)
{
    if (path.isEmpty())
        return std::nullopt;

    auto pathUTF8 = makeUTF8CString(StringView(path));
    struct stat st;
    void* fp = wkcFileFOpenPeer(WKC_FILEOPEN_USAGE_WEBCORE, pathUTF8.legacyCStringPointer(), "rb");
    if (!fp)
        return std::nullopt;

    int err = wkcFileFStatPeer(fp, &st);
    wkcFileFClosePeer(fp);
    if (err == -1)
        return std::nullopt;

    return static_cast<uint64_t>(st.st_size);
}

std::optional<WallTime> fileModificationTime(const String& path)
{
    if (path.isEmpty())
        return std::nullopt;

    auto pathUTF8 = makeUTF8CString(StringView(path));
    struct stat st;
    void* fp = wkcFileFOpenPeer(WKC_FILEOPEN_USAGE_WEBCORE, pathUTF8.legacyCStringPointer(), "rb");
    if (!fp)
        return std::nullopt;

    int err = wkcFileFStatPeer(fp, &st);
    wkcFileFClosePeer(fp);
    if (err == -1)
        return std::nullopt;

    return WallTime::fromRawSeconds(st.st_mtime);
}

String pathByAppendingComponent(const String& path, const String& component)
{
    auto pathUTF8 = makeUTF8CString(StringView(path));
    auto componentUTF8 = makeUTF8CString(StringView(component));
    char buf[MAX_PATH] = {0};
    int ret = wkcFilePathByAppendingComponentPeer(pathUTF8.legacyCStringPointer(), componentUTF8.legacyCStringPointer(), buf, MAX_PATH);
    if (!ret)
        return String();
    return String::fromUTF8(buf);
}

bool makeAllDirectories(const String& path)
{
    auto pathUTF8 = makeUTF8CString(StringView(path));
    return wkcFileMakeAllDirectoriesPeer(pathUTF8.legacyCStringPointer());
}

String homeDirectoryPath()
{
    char buf[MAX_PATH] = {0};
    int ret = wkcFileHomeDirectoryPathPeer(buf, MAX_PATH);
    if (!ret)
        return String();
    return String::fromUTF8(buf);
}

String pathFileName(const String& pathName)
{
    char buf[MAX_PATH] = {0};
    if (pathName.isEmpty())
        return String();
    auto pathUTF8 = makeUTF8CString(StringView(pathName));
    int ret = wkcFilePathGetFileNamePeer(pathUTF8.legacyCStringPointer(), buf, MAX_PATH);
    if (!ret)
        return String();
    return String::fromUTF8(buf);
}

String directoryName(const String& path)
{
    auto pathUTF8 = makeUTF8CString(StringView(path));
    char buf[MAX_PATH] = {0};
    int ret = wkcFileDirectoryNamePeer(pathUTF8.legacyCStringPointer(), buf, MAX_PATH);
    if (!ret)
        return String();
    return String::fromUTF8(buf);
}

Vector<String> listDirectory(const String& path)
{
    Vector<String> entries;
    char name[MAX_PATH];
    char fullpath[MAX_PATH];

    auto pathUTF8 = makeUTF8CString(StringView(path));
    void* dir = wkcFileOpenDirectoryPeer(WKC_FILEOPEN_USAGE_WEBCORE, pathUTF8.legacyCStringPointer(), "*");
    if (!dir)
        return entries;

    while (0 == wkcFileReadDirectoryPeer(dir, name, MAX_PATH)) {
        int ret = wkcFilePathByAppendingComponentPeer(pathUTF8.legacyCStringPointer(), name, fullpath, MAX_PATH);
        if (!ret)
            break;
        entries.append(String::fromUTF8(fullpath));
    }

    wkcFileCloseDirectoryPeer(dir);
    return entries;
}

} // namespace WTF::FileSystemImpl
