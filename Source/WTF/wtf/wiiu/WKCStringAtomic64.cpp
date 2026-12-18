#include <wtf/wiiu/WKCStringAtomic64.h>

namespace WTF {

alignas(uint32_t) volatile uint32_t wkcStringAtomic64Lock = 0;

} // namespace WTF
