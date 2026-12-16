/*
 * Copyright (c) 2011-2015 ACCESS CO., LTD. All rights reserved.
 *
 * This library is free software; you can redistribute it and/or
 * modify it under the terms of the GNU Library General Public
 * License as published by the Free Software Foundation; either
 * version 2 of the License, or (at your option) any later version.
 * 
 * This library is distributed in the hope that it will be useful,
 * but WITHOUT ANY WARRANTY; without even the implied warranty of
 * MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 * Library General Public License for more details.
 * 
 * You should have received a copy of the GNU Library General Public
 * License along with this library; if not, write to the
 * Free Software Foundation, Inc., 51 Franklin St, Fifth Floor,
 * Boston, MA  02110-1301, USA.
 */

#include "config.h"

#include "helpers/WKCResourceRequest.h"
#include "helpers/privates/WKCResourceRequestPrivate.h"

#include "ResourceRequest.h"

#include <wtf/text/WTFString.h>
#include <wtf/URL.h>

#include "helpers/WKCString.h"
#include "helpers/WKCURL.h"
#include <wkc/WKCInterop.h>
#include "helpers/WKCFormData.h"
#include "helpers/privates/WKCFormDataPrivate.h"

#include "NotImplemented.h"

namespace WKC {

ResourceRequestPrivate::ResourceRequestPrivate(const WebCore::ResourceRequest& parent)
    : m_webcore(parent)
    , m_wkc(*this)
    , m_httpMethod()
{
}


ResourceRequestPrivate::~ResourceRequestPrivate()
{
}


const URL&
ResourceRequestPrivate::url()
{
    m_url = WKCInterop::toWKCURL(m_webcore.url());
    return m_url;
}

void
ResourceRequestPrivate::setURL(const URL& url)
{
    // setURL now takes URL&&; bridge WKC::URL -> WTF::URL as a temporary.
    ((WebCore::ResourceRequest&)m_webcore).setURL(WKCInterop::toWTFURL(url));
}

void
ResourceRequestPrivate::clearHTTPReferrer()
{
    ((WebCore::ResourceRequest&)m_webcore).clearHTTPReferrer();
}

void
ResourceRequestPrivate::setHTTPHeaderField(const char* hdr, const char* str)
{
    // setHTTPHeaderField now takes const String& (no implicit const char*).
    ((WebCore::ResourceRequest&)m_webcore).setHTTPHeaderField(WTF::String::fromLatin1(hdr), WTF::String::fromLatin1(str));
}

void
ResourceRequestPrivate::setHTTPBody(FormData* httpBody)
{
    WTF::RefPtr<WebCore::FormData> rp = nullptr;
    if (httpBody)
        rp = httpBody->priv().webcore();
    // 2026: setHTTPBody takes RefPtr<FormData>&& (rvalue).
    ((WebCore::ResourceRequest&)m_webcore).setHTTPBody(WTF::move(rp));
}

void
ResourceRequestPrivate::setHTTPMethod(const String& httpMethod)
{
    ((WebCore::ResourceRequest&)m_webcore).setHTTPMethod(WKCInterop::toWTFString(httpMethod));
}

String
ResourceRequestPrivate::httpHeaderField(const char* name) const
{
    // httpHeaderField now takes StringView (String converts to it).
    return WKCInterop::toWKCString(((WebCore::ResourceRequest&)m_webcore).httpHeaderField(WTF::String::fromLatin1(name)));
}

const String&
ResourceRequestPrivate::httpMethod()
{
    m_httpMethod = WKCInterop::toWKCString(((WebCore::ResourceRequest&)m_webcore).httpMethod());
    return m_httpMethod;
}

bool
ResourceRequestPrivate::isNull() const
{
    return m_webcore.isNull();
}


ResourceRequest::TargetType
ResourceRequestPrivate::targetType() const
{
    // 2026: ResourceRequest's fine-grained targetType() was replaced by the coarse
    // requester() classification (the per-resource-type detail now lives on
    // CachedResource, not the request). Map what remains onto the WKC facade.
    switch (m_webcore.requester()) {
    case WebCore::ResourceRequestRequester::Main:   return ResourceRequest::TargetIsMainFrame;
    case WebCore::ResourceRequestRequester::XHR:    return ResourceRequest::TargetIsXHR;
    case WebCore::ResourceRequestRequester::Media:  return ResourceRequest::TargetIsMedia;
    case WebCore::ResourceRequestRequester::Fetch:
    case WebCore::ResourceRequestRequester::Model:
    case WebCore::ResourceRequestRequester::ImportScripts:
    case WebCore::ResourceRequestRequester::Ping:
    case WebCore::ResourceRequestRequester::Beacon:
    case WebCore::ResourceRequestRequester::EventSource:
        return ResourceRequest::TargetIsSubresource;
    case WebCore::ResourceRequestRequester::Unspecified:
    default:
        return ResourceRequest::TargetIsUnspecified;
    }
}

bool
ResourceRequestPrivate::isMainResource() const
{
    // 2026: ResourceRequest::isMainResource() was removed; the main-resource
    // request is the one whose requester is Main.
    return m_webcore.requester() == WebCore::ResourceRequestRequester::Main;
}

ResourceRequest::ResourceRequest(ResourceRequestPrivate& parent)
    : m_private(parent)
{
}

ResourceRequest::~ResourceRequest()
{
}

const URL&
ResourceRequest::url() const
{
    return m_private.url();
}

void
ResourceRequest::setURL(const URL& url)
{
    m_private.setURL(url);
}


void
ResourceRequest::clearHTTPReferrer()
{
    m_private.clearHTTPReferrer();
}

void
ResourceRequest::setHTTPHeaderField(const char* name, const char* value)
{
    m_private.setHTTPHeaderField(name, value);
}

void
ResourceRequest::setHTTPBody(FormData* httpBody)
{
    m_private.setHTTPBody(httpBody);
}

void
ResourceRequest::setHTTPMethod(const String& httpMethod)
{
    m_private.setHTTPMethod(httpMethod);
}

String
ResourceRequest::httpHeaderField(const char* name) const
{
    return m_private.httpHeaderField(name);
}

const String&
ResourceRequest::httpMethod() const
{
    return m_private.httpMethod();
}

bool 
ResourceRequest::isNull() const
{
    return m_private.isNull();
}

ResourceRequest::TargetType
ResourceRequest::targetType() const
{
    return m_private.targetType();
}

bool
ResourceRequest::compare(const ResourceRequest& other) const
{
    const WebCore::ResourceRequest& a_parent = this->priv().webcore();
    const WebCore::ResourceRequest& b_parent = other.priv().webcore();

    return a_parent == b_parent;// WebCore::ResourceRequestBase::operator==
}

bool 
ResourceRequest::isMainResource() const
{
    return m_private.isMainResource();
}

} // namespace
