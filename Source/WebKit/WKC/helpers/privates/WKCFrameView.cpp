/*
 * Copyright (c) 2011, 2012 ACCESS CO., LTD. All rights reserved.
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

#include "helpers/WKCFrameView.h"
#include "helpers/privates/WKCFrameViewPrivate.h"

#include "FrameView.h"
#include "LocalFrameView.h"
#include <wkc/WKCInterop.h>
#include "helpers/privates/WKCScrollbarPrivate.h"

namespace WKC {

FrameViewPrivate::FrameViewPrivate(WebCore::FrameView* parent)
    : m_webcore(parent)
    , m_wkc(*this)
    , m_verticalScrollbar(0)
    , m_horizontalScrollbar(0)
{
}

FrameViewPrivate::~FrameViewPrivate()
{
    delete m_verticalScrollbar;
    delete m_horizontalScrollbar;
}

void
FrameViewPrivate::scrollPositionChanged()
{
    // 2026: the public no-arg FrameView::scrollPositionChanged() notify was removed;
    // scroll changes are now propagated internally via didChangeScrollOffset(). This
    // external hook is retained as a no-op for API compatibility.
}


WKCPoint
FrameViewPrivate::contentsToWindow(const WKCPoint& pos)
{
    return WKCInterop::toWKCPoint(m_webcore->contentsToWindow(WKCInterop::toIntPoint(pos)));
}

WKCRect
FrameViewPrivate::contentsToWindow(const WKCRect& rect)
{
    return WKCInterop::toWKCRect(m_webcore->contentsToWindow(WKCInterop::toIntRect(rect)));
}

void
FrameViewPrivate::setCannotBlitToWindow()
{
    // 2026: setCannotBlitToWindow() lives on the concrete LocalFrameView.
    if (auto* local = dynamicDowncast<WebCore::LocalFrameView>(m_webcore))
        local->setCannotBlitToWindow();
}

void
FrameViewPrivate::updateLayoutAndStyleIfNeededRecursive()
{
    // 2026: this recursive layout entry point lives on LocalFrameView.
    if (auto* local = dynamicDowncast<WebCore::LocalFrameView>(m_webcore))
        local->updateLayoutAndStyleIfNeededRecursive();
}

void
FrameViewPrivate::forceLayout()
{
    // 2026: forceLayout() lives on the concrete LocalFrameView.
    if (auto* local = dynamicDowncast<WebCore::LocalFrameView>(m_webcore))
        local->forceLayout();
}

WKCPoint
FrameViewPrivate::windowToContents(const WKCPoint& pos)
{
    return WKCInterop::toWKCPoint(m_webcore->windowToContents(WKCInterop::toIntPoint(pos)));
}

WKCRect
FrameViewPrivate::convertToContainingWindow(const WKCRect& rect) const
{
    return WKCInterop::toWKCRect(m_webcore->convertToContainingWindow(WKCInterop::toIntRect(rect)));
}

Scrollbar*
FrameViewPrivate::verticalScrollbar()
{
    WebCore::Scrollbar* bar = m_webcore->verticalScrollbar();
    if (!bar)
        return 0;
    if (!m_verticalScrollbar || m_verticalScrollbar->webcore()!=bar) {
        delete m_verticalScrollbar ;
        m_verticalScrollbar = new ScrollbarPrivate(bar);
    }
    return &m_verticalScrollbar->wkc();
}

Scrollbar*
FrameViewPrivate::horizontalScrollbar()
{
    WebCore::Scrollbar* bar = m_webcore->horizontalScrollbar();
    if (!bar)
        return 0;
    if (!m_horizontalScrollbar || m_horizontalScrollbar->webcore()!=bar) {
        delete m_horizontalScrollbar ;
        m_horizontalScrollbar = new ScrollbarPrivate(bar);
    }
    return &m_horizontalScrollbar->wkc();
}

Color
FrameViewPrivate::documentBackgroundColor() const
{
    // 2026: documentBackgroundColor() lives on the concrete LocalFrameView.
    WebCore::Color c;
    if (auto* local = dynamicDowncast<WebCore::LocalFrameView>(m_webcore))
        c = local->documentBackgroundColor();
    return Color((ColorPrivate*)&c);
}

FrameView::FrameView(FrameViewPrivate& parent)
    : m_private(parent)
{
}

FrameView::~FrameView()
{
}


void
FrameView::scrollPositionChanged()
{
    m_private.scrollPositionChanged();
}


WKCPoint
FrameView::contentsToWindow(const WKCPoint& pos)
{
    return m_private.contentsToWindow(pos);
}

WKCRect
FrameView::contentsToWindow(const WKCRect& rect)
{
    return m_private.contentsToWindow(rect);
}

void
FrameView::setCannotBlitToWindow()
{
    m_private.setCannotBlitToWindow();
}

void
FrameView::updateLayoutAndStyleIfNeededRecursive()
{
    m_private.updateLayoutAndStyleIfNeededRecursive();
}

void
FrameView::forceLayout()
{
    m_private.forceLayout();
}

WKCPoint
FrameView::windowToContents(const WKCPoint& pos)
{
    return m_private.windowToContents(pos);
}

WKCRect
FrameView::convertToContainingWindow(const WKCRect& rect) const
{
    return m_private.convertToContainingWindow(rect);
}


Scrollbar*
FrameView::verticalScrollbar() const
{
    return m_private.verticalScrollbar();
}

Scrollbar*
FrameView::horizontalScrollbar() const
{
    return m_private.horizontalScrollbar();
}

Color
FrameView::documentBackgroundColor() const
{
    return m_private.documentBackgroundColor();
}

} // namespace

