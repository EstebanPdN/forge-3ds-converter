#pragma once
// SHA-256, with the processor's own instructions where every one of its kind has them.
#include <array>
#include <cstdint>
#include <cstring>
#include <span>
#if defined(__ARM_FEATURE_SHA2)
#include <arm_neon.h>
#endif

namespace forge {
class Sha256 {
public:
    void add(std::span<const std::uint8_t> bytes) {
        const auto* p = bytes.data();
        auto n = bytes.size();
        total += n;
        if (held) {
            const auto take = n < 64 - held ? n : 64 - held;
            std::memcpy(rest + held, p, take);
            held += take; p += take; n -= take;
            if (held < 64) return;
            blocks(rest, 1);
            held = 0;
        }
        blocks(p, n / 64);
        p += n / 64 * 64; n %= 64;
        if (n) std::memcpy(rest, p, n);
        held = n;
    }
    std::array<std::uint8_t, 32> finish() {
        const std::uint64_t bits = total * 8;
        std::uint8_t tail[72]{0x80};
        const std::size_t zeros = (held < 56 ? 56 : 120) - held;
        for (int n = 0; n < 8; ++n) tail[zeros + std::size_t(n)] = std::uint8_t(bits >> (56 - 8 * n));
        add({tail, zeros + 8});
        std::array<std::uint8_t, 32> out;
        for (std::size_t n = 0; n < 32; ++n) out[n] = std::uint8_t(state[n / 4] >> (24 - 8 * (n % 4)));
        return out;
    }

private:
    static constexpr std::uint32_t k[64]{
        0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
        0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
        0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
        0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2};
    static std::uint32_t turn(std::uint32_t v, int by) { return v >> by | v << (32 - by); }
#if defined(__ARM_FEATURE_SHA2)
    void blocks(const std::uint8_t* p, std::size_t n) {
        auto a = vld1q_u32(state), e = vld1q_u32(state + 4);
        for (; n; --n, p += 64) {
            const auto a0 = a, e0 = e;
            uint32x4_t w[4];
            for (int i = 0; i < 4; ++i) w[i] = vreinterpretq_u32_u8(vrev32q_u8(vld1q_u8(p + 16 * i)));
            for (int i = 0; i < 16; ++i) {
                const auto now = vaddq_u32(w[i & 3], vld1q_u32(k + 4 * i));
                if (i < 12) w[i & 3] = vsha256su1q_u32(vsha256su0q_u32(w[i & 3], w[(i + 1) & 3]), w[(i + 2) & 3], w[(i + 3) & 3]);
                const auto was = a;
                a = vsha256hq_u32(a, e, now);
                e = vsha256h2q_u32(e, was, now);
            }
            a = vaddq_u32(a, a0); e = vaddq_u32(e, e0);
        }
        vst1q_u32(state, a); vst1q_u32(state + 4, e);
    }
#else
    void blocks(const std::uint8_t* p, std::size_t n) {
        for (; n; --n, p += 64) {
            std::uint32_t w[64], s[8];
            for (int i = 0; i < 16; ++i) w[i] = std::uint32_t(p[4 * i]) << 24 | std::uint32_t(p[4 * i + 1]) << 16 | std::uint32_t(p[4 * i + 2]) << 8 | p[4 * i + 3];
            for (int i = 16; i < 64; ++i)
                w[i] = w[i - 16] + (turn(w[i - 15], 7) ^ turn(w[i - 15], 18) ^ w[i - 15] >> 3) + w[i - 7] + (turn(w[i - 2], 17) ^ turn(w[i - 2], 19) ^ w[i - 2] >> 10);
            std::memcpy(s, state, 32);
            for (int i = 0; i < 64; ++i) {
                const auto x = s[7] + (turn(s[4], 6) ^ turn(s[4], 11) ^ turn(s[4], 25)) + ((s[4] & s[5]) ^ (~s[4] & s[6])) + k[i] + w[i];
                const auto y = (turn(s[0], 2) ^ turn(s[0], 13) ^ turn(s[0], 22)) + ((s[0] & s[1]) ^ (s[0] & s[2]) ^ (s[1] & s[2]));
                s[7] = s[6]; s[6] = s[5]; s[5] = s[4]; s[4] = s[3] + x; s[3] = s[2]; s[2] = s[1]; s[1] = s[0]; s[0] = x + y;
            }
            for (int i = 0; i < 8; ++i) state[i] += s[i];
        }
    }
#endif
    std::uint32_t state[8]{0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19};
    std::uint8_t rest[64]{};
    std::size_t held{};
    std::uint64_t total{};
};
inline std::array<std::uint8_t, 32> sha256(std::span<const std::uint8_t> bytes) {
    Sha256 sum;
    sum.add(bytes);
    return sum.finish();
}
}
