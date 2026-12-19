/*
 * Copyright (c) 2011 ACCESS CO., LTD. All rights reserved.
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

#include "helpers/WKCDocumentLoader.h"
#include "helpers/privates/WKCDocumentLoaderPrivate.h"

#include "DocumentLoader.h"
#include "helpers/WKCDocumentLoader.h"
#include "helpers/privates/WKCResourceRequestPrivate.h"
#include "helpers/privates/WKCResourceResponsePrivate.h"
#include <wkc/WKCInterop.h>

namespace WKC {
DocumentLoaderPrivate::DocumentLoaderPrivate(WebCore::DocumentLoader* parent)
    : m_webcore(parent)
    , m_wkc(*this)
    , m_request(0)
    , m_response(0)
    , m_url()
    , m_urlForHistory()
    , m_responseMIMEType()
{
}

DocumentLoaderPrivate::~DocumentLoaderPrivate()
{
    delete m_request;
    delete m_response;
}


bool
DocumentLoaderPrivate::isLoadingMainResource() const
{
    return m_webcore->isLoadingMainResource();
}

void
DocumentLoaderPrivate::clearMainResourceData()
{
    // The public clearMainResourceData() was removed; the modern
    // clearMainResource() is a private internal-lifecycle method the loader calls
    // itself, so there is nothing to do here.
}

bool
DocumentLoaderPrivate::isLoadingSubresources() const
{
    return !m_webcore->isLoadingMainResource();
}

const String&
DocumentLoaderPrivate::responseMIMEType()
{
    m_responseMIMEType = WKCInterop::toWKCString(m_webcore->responseMIMEType());
    return m_responseMIMEType;
}

const URL&
DocumentLoaderPrivate::url()
{
    m_url = WKCInterop::toWKCURL(m_webcore->url());
    return m_url;
}

const ResourceResponse&
DocumentLoaderPrivate::response()
{
    const WebCore::ResourceResponse& rsp = m_webcore->response();
    // 2026: ResourceResponse no longer defines operator!=; compare by URL identity.
    if (!m_response || m_response->webcore().url() != rsp.url()) {
        delete m_response;
        m_response = new ResourceResponsePrivate(rsp);
    }
    return m_response->wkc();
}

ResourceRequest&
DocumentLoaderPrivate::request()
{
    WebCore::ResourceRequest& req = m_webcore->request();
    if (!m_request || req != m_request->webcore()) {
        delete m_request;
        m_request = new ResourceRequestPrivate(req);
    }
    return m_request->wkc();
}

URL DocumentLoaderPrivate::urlForHistory()
{
	m_urlForHistory = WKCInterop::toWKCURL(m_webcore->urlForHistory());
	return m_urlForHistory;
}

void DocumentLoaderPrivate::replaceRequestURLForSameDocumentNavigation(const URL& url)
{
    m_webcore->replaceRequestURLForSameDocumentNavigation(WKCInterop::toWTFURL(url));
}

DocumentLoader::DocumentLoader(DocumentLoaderPrivate& parent)
    : m_private(parent)
{
}

DocumentLoader::~DocumentLoader()
{
}


bool
DocumentLoader::isLoadingMainResource() const
{
    return m_private.isLoadingMainResource();
}

void
DocumentLoader::clearMainResourceData()
{
    m_private.clearMainResourceData();
}

bool
DocumentLoader::isLoadingSubresources() const
{
    return m_private.isLoadingSubresources();
}

const String&
DocumentLoader::responseMIMEType() const
{
    return m_private.responseMIMEType();
}

const URL&
DocumentLoader::url() const
{
    return m_private.url();
}


const ResourceResponse&
DocumentLoader::response() const
{
    return m_private.response();
}

const ResourceRequest&
DocumentLoader::request() const
{
    return m_private.request();
}

ResourceRequest&
DocumentLoader::request()
{
    return m_private.request();
}

URL DocumentLoader::urlForHistory() const
{
	return m_private.urlForHistory();
}

void DocumentLoader::replaceRequestURLForSameDocumentNavigation(const URL& url)
{
    m_private.replaceRequestURLForSameDocumentNavigation(url);
}

} // namespace
