/*
 *  Copyright (c) 2011-2013 ACCESS CO., LTD. All rights reserved.
 *
 *  This library is free software; you can redistribute it and/or
 *  modify it under the terms of the GNU Library General Public
 *  License as published by the Free Software Foundation; either
 *  version 2 of the License, or (at your option) any later version.
 *
 *  This library is distributed in the hope that it will be useful,
 *  but WITHOUT ANY WARRANTY; without even the implied warranty of
 *  MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the GNU
 *  Library General Public License for more details.
 *
 *  You should have received a copy of the GNU Library General Public
 *  License along with this library; if not, write to the
 *  Free Software Foundation, Inc., 51 Franklin St, Fifth Floor,
 *  Boston, MA  02110-1301, USA.
 */

// Real scalar backend for the slim simdutf surface WTF uses on Wii U (see
// stubs/wtf/simdutf/simdutf_impl.h for why the vendored amalgamation is not
// built here). These are straightforward, endian-aware scalar implementations
// of exactly the functions StringImpl / StringCommon / Base64 / UTF8Conversion
// call. UTF-8 -> UTF-16 delegates to WTF's own tested converter; UTF-16 -> UTF-8
// is implemented directly, because WTF::Unicode::convert(UTF16->UTF8) itself
// routes through simdutf and delegating back would recurse.

#include "config.h"
#include <wtf/simdutf/simdutf_impl.h>

#include <wtf/unicode/UTF8Conversion.h>

namespace simdutf {
namespace detail {

static inline uint16_t loadUnit(char16_t c, bool littleEndian)
{
    uint16_t v = static_cast<uint16_t>(c);
    if (littleEndian)
        v = static_cast<uint16_t>((v >> 8) | (v << 8));
    return v;
}

static inline error_code decodeUTF8(const char8_t* input, size_t length, size_t& offset, uint32_t& codePoint)
{
    const size_t start = offset;
    const uint8_t first = static_cast<uint8_t>(input[offset]);
    if (first < 0x80) {
        codePoint = first;
        ++offset;
        return SUCCESS;
    }

    size_t extra = 0;
    uint32_t minimum = 0;
    if (first >= 0xC2 && first <= 0xDF) {
        extra = 1;
        minimum = 0x80;
        codePoint = first & 0x1F;
    } else if (first >= 0xE0 && first <= 0xEF) {
        extra = 2;
        minimum = 0x800;
        codePoint = first & 0x0F;
    } else if (first >= 0xF0 && first <= 0xF4) {
        extra = 3;
        minimum = 0x10000;
        codePoint = first & 0x07;
    } else {
        return (first >= 0xF5 && first <= 0xF7) ? TOO_LARGE : HEADER_BITS;
    }

    if (extra > length - start - 1)
        return TOO_SHORT;

    for (size_t index = 1; index <= extra; ++index) {
        uint8_t continuation = static_cast<uint8_t>(input[start + index]);
        if ((continuation & 0xC0) != 0x80)
            return TOO_SHORT;
        codePoint = (codePoint << 6) | (continuation & 0x3F);
    }

    if (codePoint < minimum)
        return OVERLONG;
    if (codePoint >= 0xD800 && codePoint <= 0xDFFF)
        return SURROGATE;
    if (codePoint > 0x10FFFF)
        return TOO_LARGE;

    offset += extra + 1;
    return SUCCESS;
}

static inline size_t writeUTF8(uint32_t codePoint, char8_t* output)
{
    if (codePoint < 0x80) {
        output[0] = static_cast<char8_t>(codePoint);
        return 1;
    }
    if (codePoint < 0x800) {
        output[0] = static_cast<char8_t>(0xC0 | (codePoint >> 6));
        output[1] = static_cast<char8_t>(0x80 | (codePoint & 0x3F));
        return 2;
    }
    if (codePoint < 0x10000) {
        output[0] = static_cast<char8_t>(0xE0 | (codePoint >> 12));
        output[1] = static_cast<char8_t>(0x80 | ((codePoint >> 6) & 0x3F));
        output[2] = static_cast<char8_t>(0x80 | (codePoint & 0x3F));
        return 3;
    }
    output[0] = static_cast<char8_t>(0xF0 | (codePoint >> 18));
    output[1] = static_cast<char8_t>(0x80 | ((codePoint >> 12) & 0x3F));
    output[2] = static_cast<char8_t>(0x80 | ((codePoint >> 6) & 0x3F));
    output[3] = static_cast<char8_t>(0x80 | (codePoint & 0x3F));
    return 4;
}

static inline uint32_t readUtf16(const char16_t* input, size_t index, bool littleEndian)
{
    return loadUnit(input[index], littleEndian);
}

size_t convert_utf8_to_utf16(const char8_t* input, size_t length, char16_t* output) noexcept
{
    size_t inputOffset = 0;
    size_t outputOffset = 0;
    while (inputOffset < length) {
        uint32_t codePoint = 0;
        if (decodeUTF8(input, length, inputOffset, codePoint) != SUCCESS)
            return 0;
        if (codePoint <= 0xFFFF)
            output[outputOffset++] = static_cast<char16_t>(codePoint);
        else {
            codePoint -= 0x10000;
            output[outputOffset++] = static_cast<char16_t>(0xD800 + (codePoint >> 10));
            output[outputOffset++] = static_cast<char16_t>(0xDC00 + (codePoint & 0x3FF));
        }
    }
    return outputOffset;
}

result convert_utf8_to_utf16_with_errors(const char8_t* input, size_t length, char16_t* output, size_t outputCapacity) noexcept
{
    size_t inputOffset = 0;
    size_t outputOffset = 0;
    while (inputOffset < length) {
        const size_t errorOffset = inputOffset;
        uint32_t codePoint = 0;
        error_code error = decodeUTF8(input, length, inputOffset, codePoint);
        if (error != SUCCESS)
            return { error, errorOffset };

        size_t required = codePoint <= 0xFFFF ? 1 : 2;
        if (required > outputCapacity - outputOffset)
            return { OUTPUT_BUFFER_TOO_SMALL, errorOffset };

        if (required == 1)
            output[outputOffset++] = static_cast<char16_t>(codePoint);
        else {
            codePoint -= 0x10000;
            output[outputOffset++] = static_cast<char16_t>(0xD800 + (codePoint >> 10));
            output[outputOffset++] = static_cast<char16_t>(0xDC00 + (codePoint & 0x3FF));
        }
    }
    return { SUCCESS, outputOffset };
}

size_t convert_valid_utf8_to_utf16(const char8_t* input, size_t length, char16_t* output) noexcept
{
    return convert_utf8_to_utf16(input, length, output);
}

result convert_utf16_to_utf8_with_errors(const char16_t* input, size_t length, char8_t* output, size_t outputCapacity, bool littleEndian) noexcept
{
    size_t o = 0;
    for (size_t i = 0; i < length; ++i) {
        uint32_t c = loadUnit(input[i], littleEndian);
        if (c >= 0xD800 && c <= 0xDBFF) {
            if (i + 1 >= length)
                return { SURROGATE, i };
            uint32_t low = loadUnit(input[i + 1], littleEndian);
            if (low < 0xDC00 || low > 0xDFFF)
                return { SURROGATE, i };
            c = 0x10000 + ((c - 0xD800) << 10) + (low - 0xDC00);
            ++i;
        } else if (c >= 0xDC00 && c <= 0xDFFF)
            return { SURROGATE, i };

        size_t required = c < 0x80 ? 1 : c < 0x800 ? 2 : c < 0x10000 ? 3 : 4;
        if (required > outputCapacity - o)
            return { OUTPUT_BUFFER_TOO_SMALL, i };
        o += writeUTF8(c, output + o);
    }
    return { SUCCESS, o };
}

size_t convert_valid_utf16le_to_utf8(const char16_t* input, size_t length, char8_t* output) noexcept
{
    size_t out = 0;
    for (size_t i = 0; i < length; ++i) {
        uint32_t codePoint = readUtf16(input, i, true);
        if (codePoint >= 0xD800 && codePoint <= 0xDBFF && i + 1 < length) {
            uint32_t low = readUtf16(input, i + 1, true);
            if (low >= 0xDC00 && low <= 0xDFFF) {
                codePoint = 0x10000 + ((codePoint - 0xD800) << 10) + (low - 0xDC00);
                ++i;
            }
        }
        out += writeUTF8(codePoint, output + out);
    }
    return out;
}

result convert_utf8_to_latin1_with_errors(const char8_t* input, size_t length, char* output, size_t outputCapacity) noexcept
{
    size_t in = 0;
    size_t out = 0;
    while (in < length) {
        size_t start = in;
        uint32_t codePoint = 0;
        error_code error = decodeUTF8(input, length, in, codePoint);
        if (error != SUCCESS)
            return { error, start };
        if (codePoint > 0xFF)
            return { TOO_LARGE, start };
        if (out == outputCapacity)
            return { OUTPUT_BUFFER_TOO_SMALL, start };
        output[out++] = static_cast<char>(codePoint);
    }
    return { SUCCESS, out };
}

size_t convert_valid_utf8_to_latin1(const char8_t* input, size_t length, char* output) noexcept
{
    size_t in = 0;
    size_t out = 0;
    while (in < length) {
        uint32_t codePoint = 0;
        if (decodeUTF8(input, length, in, codePoint) != SUCCESS || codePoint > 0xFF)
            break;
        output[out++] = static_cast<char>(codePoint);
    }
    return out;
}

size_t convert_latin1_to_utf8(const uint8_t* input, size_t length, char8_t* output) noexcept
{
    size_t out = 0;
    for (size_t i = 0; i < length; ++i) {
        uint32_t codePoint = input[i];
        if (codePoint < 0x80)
            output[out++] = static_cast<char8_t>(codePoint);
        else {
            output[out++] = static_cast<char8_t>(0xC0 | (codePoint >> 6));
            output[out++] = static_cast<char8_t>(0x80 | (codePoint & 0x3F));
        }
    }
    return out;
}

full_result convert_latin1_to_utf8_safe_with_details(const uint8_t* input, size_t length, char8_t* output, size_t outputCapacity) noexcept
{
    size_t in = 0;
    size_t out = 0;
    while (in < length) {
        size_t required = input[in] < 0x80 ? 1 : 2;
        if (required > outputCapacity - out)
            break;
        uint32_t codePoint = input[in++];
        if (required == 1)
            output[out++] = static_cast<char8_t>(codePoint);
        else {
            output[out++] = static_cast<char8_t>(0xC0 | (codePoint >> 6));
            output[out++] = static_cast<char8_t>(0x80 | (codePoint & 0x3F));
        }
    }
    return { in, out };
}

full_result convert_utf16_to_utf8_with_replacement_safe(const char16_t* input, size_t length, char8_t* output, size_t outputCapacity) noexcept
{
    size_t in = 0;
    size_t out = 0;
    while (in < length) {
        uint32_t codePoint = static_cast<uint16_t>(input[in]);
        size_t consumed = 1;
        if (codePoint >= 0xD800 && codePoint <= 0xDBFF) {
            if (in + 1 < length) {
                uint32_t low = static_cast<uint16_t>(input[in + 1]);
                if (low >= 0xDC00 && low <= 0xDFFF) {
                    codePoint = 0x10000 + ((codePoint - 0xD800) << 10) + (low - 0xDC00);
                    consumed = 2;
                } else
                    codePoint = 0xFFFD;
            } else
                codePoint = 0xFFFD;
        } else if (codePoint >= 0xDC00 && codePoint <= 0xDFFF)
            codePoint = 0xFFFD;

        size_t required = codePoint < 0x80 ? 1 : codePoint < 0x800 ? 2 : codePoint < 0x10000 ? 3 : 4;
        if (required > outputCapacity - out)
            break;
        out += writeUTF8(codePoint, output + out);
        in += consumed;
    }
    return { in, out };
}

size_t convert_utf16le_to_utf8_with_replacement(const char16_t* input, size_t length, char8_t* output) noexcept
{
    size_t out = 0;
    for (size_t i = 0; i < length; ++i) {
        uint32_t codePoint = readUtf16(input, i, true);
        if (codePoint >= 0xD800 && codePoint <= 0xDBFF) {
            if (i + 1 < length) {
                uint32_t low = readUtf16(input, i + 1, true);
                if (low >= 0xDC00 && low <= 0xDFFF) {
                    codePoint = 0x10000 + ((codePoint - 0xD800) << 10) + (low - 0xDC00);
                    ++i;
                } else
                    codePoint = 0xFFFD;
            } else
                codePoint = 0xFFFD;
        } else if (codePoint >= 0xDC00 && codePoint <= 0xDFFF)
            codePoint = 0xFFFD;
        out += writeUTF8(codePoint, output + out);
    }
    return out;
}

size_t utf8_length_from_latin1(const uint8_t* input, size_t length) noexcept
{
    size_t out = 0;
    for (size_t i = 0; i < length; ++i)
        out += input[i] < 0x80 ? 1 : 2;
    return out;
}

size_t utf8_length_from_utf16_with_replacement(const char16_t* input, size_t length, bool littleEndian) noexcept
{
    size_t out = 0;
    for (size_t i = 0; i < length; ++i) {
        uint32_t codePoint = readUtf16(input, i, littleEndian);
        if (codePoint >= 0xD800 && codePoint <= 0xDBFF && i + 1 < length) {
            uint32_t low = readUtf16(input, i + 1, littleEndian);
            if (low >= 0xDC00 && low <= 0xDFFF) {
                out += 4;
                ++i;
                continue;
            }
        }
        out += codePoint < 0x80 ? 1 : codePoint < 0x800 ? 2 : 3;
    }
    return out;
}

size_t utf8_length_from_utf16(const char16_t* input, size_t length, bool littleEndian) noexcept
{
    size_t n = 0;
    for (size_t i = 0; i < length; ++i) {
        uint32_t c = loadUnit(input[i], littleEndian);
        if (c >= 0xD800 && c <= 0xDBFF && i + 1 < length) {
            uint32_t low = loadUnit(input[i + 1], littleEndian);
            if (low >= 0xDC00 && low <= 0xDFFF) {
                n += 4;
                ++i;
                continue;
            }
        }
        if (c < 0x80)
            n += 1;
        else if (c < 0x800)
            n += 2;
        else
            n += 3;
    }
    return n;
}

bool validate_utf16(const char16_t* input, size_t length) noexcept
{
    for (size_t i = 0; i < length; ++i) {
        uint32_t c = static_cast<uint16_t>(input[i]);
        if (c >= 0xD800 && c <= 0xDBFF) {
            if (i + 1 >= length)
                return false;
            uint32_t low = static_cast<uint16_t>(input[i + 1]);
            if (low < 0xDC00 || low > 0xDFFF)
                return false;
            ++i;
        } else if (c >= 0xDC00 && c <= 0xDFFF)
            return false;
    }
    return true;
}

void to_well_formed_utf16(const char16_t* input, size_t length, char16_t* output) noexcept
{
    for (size_t i = 0; i < length; ++i) {
        uint32_t c = static_cast<uint16_t>(input[i]);
        if (c >= 0xD800 && c <= 0xDBFF) {
            if (i + 1 < length) {
                uint32_t low = static_cast<uint16_t>(input[i + 1]);
                if (low >= 0xDC00 && low <= 0xDFFF) {
                    output[i] = input[i];
                    output[i + 1] = input[i + 1];
                    ++i;
                    continue;
                }
            }
            output[i] = static_cast<char16_t>(0xFFFD);
        } else if (c >= 0xDC00 && c <= 0xDFFF)
            output[i] = static_cast<char16_t>(0xFFFD);
        else
            output[i] = input[i];
    }
}

result validate_utf8_with_errors(const char8_t* input, size_t length) noexcept
{
    size_t offset = 0;
    while (offset < length) {
        size_t start = offset;
        uint32_t codePoint = 0;
        error_code error = decodeUTF8(input, length, offset, codePoint);
        if (error != SUCCESS)
            return { error, start };
    }
    return { SUCCESS, length };
}

size_t utf16_length_from_utf8(const char8_t* input, size_t length) noexcept
{
    size_t n = 0;
    size_t i = 0;
    while (i < length) {
        uint8_t b = static_cast<uint8_t>(input[i]);
        if (b < 0x80) {
            n += 1;
            i += 1;
        } else if ((b & 0xE0) == 0xC0) {
            n += 1;
            i += 2;
        } else if ((b & 0xF0) == 0xE0) {
            n += 1;
            i += 3;
        } else if ((b & 0xF8) == 0xF0) {
            n += 2; // encodes as a surrogate pair
            i += 4;
        } else {
            n += 1;
            i += 1;
        }
    }
    return n;
}

// ---- base64 ----

static inline const char* base64Alphabet(bool url)
{
    return url
        ? "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
        : "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
}

// Default alphabet pads by default; the URL alphabet does not. base64_reverse_padding flips that.
static inline bool base64WantsPadding(base64_options options)
{
    bool url = options & base64_url;
    bool reverse = options & base64_reverse_padding;
    bool defaultPad = !url;
    return reverse ? !defaultPad : defaultPad;
}

size_t binary_to_base64(const uint8_t* input, size_t length, char* output, base64_options options) noexcept
{
    const char* table = base64Alphabet(options & base64_url);
    bool pad = base64WantsPadding(options);
    size_t o = 0;
    size_t i = 0;
    for (; i + 3 <= length; i += 3) {
        uint32_t n = (static_cast<uint32_t>(input[i]) << 16) | (static_cast<uint32_t>(input[i + 1]) << 8) | input[i + 2];
        output[o++] = table[(n >> 18) & 0x3F];
        output[o++] = table[(n >> 12) & 0x3F];
        output[o++] = table[(n >> 6) & 0x3F];
        output[o++] = table[n & 0x3F];
    }
    size_t remainder = length - i;
    if (remainder == 1) {
        uint32_t n = static_cast<uint32_t>(input[i]) << 16;
        output[o++] = table[(n >> 18) & 0x3F];
        output[o++] = table[(n >> 12) & 0x3F];
        if (pad) {
            output[o++] = '=';
            output[o++] = '=';
        }
    } else if (remainder == 2) {
        uint32_t n = (static_cast<uint32_t>(input[i]) << 16) | (static_cast<uint32_t>(input[i + 1]) << 8);
        output[o++] = table[(n >> 18) & 0x3F];
        output[o++] = table[(n >> 12) & 0x3F];
        output[o++] = table[(n >> 6) & 0x3F];
        if (pad)
            output[o++] = '=';
    }
    return o;
}

size_t base64_length_from_binary(size_t length, base64_options options) noexcept
{
    if (base64WantsPadding(options))
        return ((length + 2) / 3) * 4;
    size_t full = (length / 3) * 4;
    size_t remainder = length % 3;
    if (remainder)
        full += remainder + 1;
    return full;
}

size_t maximal_binary_length_from_base64(size_t inputLength) noexcept
{
    return (inputLength + 3) / 4 * 3;
}

// Decodes base64 leniently: ASCII whitespace is skipped, '=' terminates input.
// This covers atob()/base64Decode and the common Uint8Array.fromBase64 paths;
// the strict / stop_before_partial last-chunk distinctions are treated as loose.
result base64_to_binary_safe(const uint8_t* input, size_t length, size_t /*bytesPerInputUnit*/, bool inputIs16, uint8_t* output, size_t& outlen, base64_options options, last_chunk_handling_options /*lastChunk*/, bool decodeUpToBadChar) noexcept
{
    bool url = options & base64_url;
    const size_t capacity = outlen;

    auto readChar = [&](size_t index) -> uint32_t {
        if (inputIs16)
            return static_cast<uint16_t>(reinterpret_cast<const char16_t*>(input)[index]);
        return input[index];
    };
    auto decodeValue = [&](uint32_t c) -> int {
        if (c >= 'A' && c <= 'Z')
            return static_cast<int>(c - 'A');
        if (c >= 'a' && c <= 'z')
            return static_cast<int>(c - 'a' + 26);
        if (c >= '0' && c <= '9')
            return static_cast<int>(c - '0' + 52);
        if (url) {
            if (c == '-')
                return 62;
            if (c == '_')
                return 63;
        } else {
            if (c == '+')
                return 62;
            if (c == '/')
                return 63;
        }
        return -1;
    };
    auto isWhitespace = [](uint32_t c) {
        return c == ' ' || c == '\t' || c == '\n' || c == '\r' || c == '\f';
    };

    size_t o = 0;
    uint32_t accumulator = 0;
    int bits = 0;
    size_t i = 0;
    for (; i < length; ++i) {
        uint32_t c = readChar(i);
        if (c == '=')
            break;
        if (isWhitespace(c))
            continue;
        int value = decodeValue(c);
        if (value < 0) {
            outlen = o;
            if (decodeUpToBadChar)
                return { SUCCESS, i };
            return { INVALID_BASE64_CHARACTER, i };
        }
        accumulator = (accumulator << 6) | static_cast<uint32_t>(value);
        bits += 6;
        if (bits >= 8) {
            bits -= 8;
            if (o >= capacity) {
                outlen = o;
                return { OUTPUT_BUFFER_TOO_SMALL, i };
            }
            output[o++] = static_cast<uint8_t>((accumulator >> bits) & 0xFF);
        }
    }
    outlen = o;
    return { SUCCESS, i };
}

} // namespace detail
} // namespace simdutf
