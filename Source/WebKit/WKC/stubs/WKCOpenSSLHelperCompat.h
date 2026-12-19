#pragma once

#include <openssl/asn1.h>
#include <openssl/crypto.h>
#include <wtf/StdLibExtras.h>
#include <wtf/text/WTFString.h>

namespace OpenSSL {

inline String toString(const ASN1_STRING* name)
{
    if (!name)
        return String();

    unsigned char* data { nullptr };
    auto length = ASN1_STRING_to_UTF8(&data, name);
    if (length <= 0) {
        OPENSSL_free(data);
        return String();
    }

    String result({ byteCast<Latin1Character>(data), static_cast<size_t>(length) });
    OPENSSL_free(data);
    return result;
}

} // namespace OpenSSL
