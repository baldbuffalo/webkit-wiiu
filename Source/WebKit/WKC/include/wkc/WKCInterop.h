/*
 * Fork-only WKC to WebKit interoperability helpers.
 *
 * Keep platform conversion code here instead of adding WKC declarations or
 * overloads to shared upstream WebKit headers.
 */
#pragma once

#include <wkc/wkcbase.h>

namespace WKC {
class String;
class URL;
}

namespace WTF {
class String;
class URL;
}

namespace WebCore {
class IntPoint;
class IntSize;
class IntRect;
class FloatPoint;
class FloatSize;
class FloatRect;
}

namespace WKCInterop {

WTF::String toWTFString(const WKC::String&);
WKC::String toWKCString(const WTF::String&);

WTF::URL toWTFURL(const WKC::URL&);
WKC::URL toWKCURL(const WTF::URL&);

WebCore::IntPoint toIntPoint(const WKCPoint&);
WKCPoint toWKCPoint(const WebCore::IntPoint&);
WKCPoint toWKCPoint(const WebCore::FloatPoint&);
WebCore::IntSize toIntSize(const WKCSize&);
WKCSize toWKCSize(const WebCore::IntSize&);
WebCore::IntRect toIntRect(const WKCRect&);
WKCRect toWKCRect(const WebCore::IntRect&);

WebCore::FloatPoint toFloatPoint(const WKCFloatPoint&);
WKCFloatPoint toWKCFloatPoint(const WebCore::FloatPoint&);
WebCore::FloatSize toFloatSize(const WKCFloatSize&);
WKCFloatSize toWKCFloatSize(const WebCore::FloatSize&);
WebCore::FloatRect toFloatRect(const WKCFloatRect&);
WKCFloatRect toWKCFloatRect(const WebCore::FloatRect&);

} // namespace WKCInterop
