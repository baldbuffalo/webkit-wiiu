/*
 * Fork-only compatibility shim.
 * The WKC build's current LibWebRTCProvider.cpp includes dlfcn.h but does not
 * use dynamic-loader APIs. Wii U/newlib does not provide this host header.
 */
#pragma once
