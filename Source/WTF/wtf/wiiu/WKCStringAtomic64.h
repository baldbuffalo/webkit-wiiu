#pragma once

#include <stdint.h>
#include <wtf/Atomics.h>

namespace WTF {

// devkitPPC does not ship a libatomic runtime for 64-bit read-modify-write
// operations. A single shared 32-bit PPC reservation lock gives every
// StringImpl state word a sequentially consistent access path while keeping
// the upstream state exactly eight bytes.
extern volatile uint32_t wkcStringAtomic64Lock;

ALWAYS_INLINE void lockWKCStringAtomic64()
{
    while (__sync_lock_test_and_set(&wkcStringAtomic64Lock, 1u)) {
        while (wkcStringAtomic64Lock)
            asm volatile("nop" ::: "memory");
    }
    __sync_synchronize();
}

ALWAYS_INLINE void unlockWKCStringAtomic64()
{
    __sync_synchronize();
    __sync_lock_release(&wkcStringAtomic64Lock);
}

class WKCStringAtomic64 {
public:
    constexpr WKCStringAtomic64() = default;
    constexpr WKCStringAtomic64(uint64_t initialValue)
        : m_value(initialValue)
    {
    }

    WKCStringAtomic64(const WKCStringAtomic64&) = delete;
    WKCStringAtomic64& operator=(const WKCStringAtomic64&) = delete;

    template<MemoryOrder order = MemoryOrder::SeqCst>
    ALWAYS_INLINE uint64_t load() const
    {
        lockWKCStringAtomic64();
        uint64_t result = m_value;
        unlockWKCStringAtomic64();
        return result;
    }

    template<MemoryOrder order = MemoryOrder::SeqCst>
    ALWAYS_INLINE void store(uint64_t desired)
    {
        lockWKCStringAtomic64();
        m_value = desired;
        unlockWKCStringAtomic64();
    }

    template<MemoryOrder order = MemoryOrder::SeqCst, typename U>
    ALWAYS_INLINE uint64_t exchangeAdd(U operand)
    {
        lockWKCStringAtomic64();
        uint64_t previous = m_value;
        m_value = previous + static_cast<uint64_t>(operand);
        unlockWKCStringAtomic64();
        return previous;
    }

    template<MemoryOrder order = MemoryOrder::SeqCst, typename U>
    ALWAYS_INLINE uint64_t exchangeSub(U operand)
    {
        lockWKCStringAtomic64();
        uint64_t previous = m_value;
        m_value = previous - static_cast<uint64_t>(operand);
        unlockWKCStringAtomic64();
        return previous;
    }

    template<MemoryOrder order = MemoryOrder::SeqCst, typename U>
    ALWAYS_INLINE uint64_t exchangeOr(U operand)
    {
        lockWKCStringAtomic64();
        uint64_t previous = m_value;
        m_value = previous | static_cast<uint64_t>(operand);
        unlockWKCStringAtomic64();
        return previous;
    }

    template<MemoryOrder order = MemoryOrder::SeqCst, typename U>
    ALWAYS_INLINE uint64_t exchangeAnd(U operand)
    {
        lockWKCStringAtomic64();
        uint64_t previous = m_value;
        m_value = previous & static_cast<uint64_t>(operand);
        unlockWKCStringAtomic64();
        return previous;
    }

    template<MemoryOrder order = MemoryOrder::SeqCst, typename Function>
    ALWAYS_INLINE bool transaction(const Function& function)
    {
        lockWKCStringAtomic64();
        uint64_t updatedValue = m_value;
        if (!function(updatedValue)) {
            unlockWKCStringAtomic64();
            return false;
        }
        m_value = updatedValue;
        unlockWKCStringAtomic64();
        return true;
    }

private:
    alignas(uint64_t) mutable uint64_t m_value { 0 };
};

static_assert(sizeof(WKCStringAtomic64) == sizeof(uint64_t));
static_assert(alignof(WKCStringAtomic64) == alignof(uint64_t));

} // namespace WTF
