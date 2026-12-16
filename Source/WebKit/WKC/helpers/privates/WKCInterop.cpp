/*
 * Fork-only WKC to WebKit interoperability implementation.
 *
 * The corresponding declarations deliberately live outside upstream WebKit
 * headers. This keeps the upstream source tree unchanged and makes all WKC
 * conversions explicit at the platform boundary.
 */
#include "config.h"

#include <wkc/WKCInterop.h>

#include "FloatPoint.h"
#include "FloatRect.h"
#include "FloatSize.h"
#include "IntPoint.h"
#include "IntRect.h"
#include "IntSize.h"
#include <wtf/URL.h>
#include <wtf/text/WTFString.h>
#include "StringImpl.h"
#include "helpers/WKCString.h"
#include "helpers/WKCURL.h"

#include <span>
#include <vector>

namespace WKCInterop {

WTF::String toWTFString(const WKC::String& value)
{
    const auto* characters = value.characters();
    if (!characters)
        return { };
    return WTF::String(WTF::StringImpl::create(std::span<const char16_t> {
        reinterpret_cast<const char16_t*>(characters), value.length()
    }));
}

WKC::String toWKCString(const WTF::String& value)
{
    if (value.isNull())
        return { };
    std::vector<unsigned short> characters;
    characters.reserve(value.length());
    for (unsigned i = 0; i < value.length(); ++i)
        characters.push_back(static_cast<unsigned short>(value[i]));
    return WKC::String(characters.data(), static_cast<unsigned>(characters.size()));
}

WTF::URL toWTFURL(const WKC::URL& value)
{
    auto* parent = reinterpret_cast<const WTF::URL*>(value.parent());
    return parent ? *parent : WTF::URL { };
}

WKC::URL toWKCURL(const WTF::URL& value)
{
    return WKC::URL(reinterpret_cast<WKC::URLPrivate*>(const_cast<WTF::URL*>(&value)));
}

WebCore::IntPoint toIntPoint(const WKCPoint& value)
{
    return { value.fX, value.fY };
}

WKCPoint toWKCPoint(const WebCore::IntPoint& value)
{
    return { value.x(), value.y() };
}

WKCPoint toWKCPoint(const WebCore::FloatPoint& value)
{
    return { static_cast<int>(value.x()), static_cast<int>(value.y()) };
}

WebCore::IntSize toIntSize(const WKCSize& value)
{
    return { value.fWidth, value.fHeight };
}

WKCSize toWKCSize(const WebCore::IntSize& value)
{
    return { value.width(), value.height() };
}

WebCore::IntRect toIntRect(const WKCRect& value)
{
    return { value.fPoint.fX, value.fPoint.fY, value.fSize.fWidth, value.fSize.fHeight };
}

WKCRect toWKCRect(const WebCore::IntRect& value)
{
    return { { value.x(), value.y() }, { value.width(), value.height() } };
}

WebCore::FloatPoint toFloatPoint(const WKCFloatPoint& value)
{
    return { value.fX, value.fY };
}

WKCFloatPoint toWKCFloatPoint(const WebCore::FloatPoint& value)
{
    return { value.x(), value.y() };
}

WebCore::FloatSize toFloatSize(const WKCFloatSize& value)
{
    return { value.fWidth, value.fHeight };
}

WKCFloatSize toWKCFloatSize(const WebCore::FloatSize& value)
{
    return { value.width(), value.height() };
}

WebCore::FloatRect toFloatRect(const WKCFloatRect& value)
{
    return { value.fPoint.fX, value.fPoint.fY, value.fSize.fWidth, value.fSize.fHeight };
}

WKCFloatRect toWKCFloatRect(const WebCore::FloatRect& value)
{
    return { { value.x(), value.y() }, { value.width(), value.height() } };
}

} // namespace WKCInterop
