// Writes apple_arm64_sincos.bin: cos and sin of every joint angle
// (int16 * pi / 32768) as Apple's libm gives them on Apple silicon, the
// platform the reference zelda.lod is made on. model_lod_build.cpp computes
// both functions of one angle, so Apple clang calls __sincos_stret; this
// program has the same shape (check with `nm -u` that it does too).
//
// Run on an Apple silicon Mac only:
//   clang++ -std=c++20 -O2 make_apple_sincos.cpp -o make_apple_sincos
//   ./make_apple_sincos apple_arm64_sincos.bin
//
// Layout: for v = 0 .. 32768, little-endian f64 cos then f64 sin of v * k.
// Negative angles are not stored: the program checks that Apple's values are
// exactly symmetric (cos(-x) == cos(x), sin(-x) == -sin(x)) for all of them.
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>

int main(int argc, char** argv) {
#if !defined(__APPLE__) || !defined(__aarch64__)
    std::fprintf(stderr, "Run this generator on an Apple silicon Mac.\n");
    return 2;
#endif
    if (argc != 2) return 2;
    const double k = 3.14159265358979323846 / 32768.0;
    double c[65536], s[65536];
    for (int v = 0; v < 65536; ++v) {
        const double x = std::int16_t(std::uint16_t(v)) * k;
        c[v] = std::cos(x);
        s[v] = std::sin(x);
    }
    for (int v = 1; v < 32768; ++v) {
        const double negated = -s[v];
        if (std::memcmp(&c[v], &c[65536 - v], 8) || std::memcmp(&negated, &s[65536 - v], 8)) {
            std::fprintf(stderr, "Not symmetric at %d\n", v);
            return 1;
        }
    }
    std::FILE* f = std::fopen(argv[1], "wbx");
    if (!f) return 1;
    bool ok = true;
    for (int v = 0; v <= 32768; ++v) {
        // c[32768] and s[32768] belong to -32768 (int16): store the positive angle.
        const double cv = c[v], sv = v == 32768 ? -s[v] : s[v];
        ok = ok && std::fwrite(&cv, 8, 1, f) == 1 && std::fwrite(&sv, 8, 1, f) == 1;
    }
    return std::fclose(f) == 0 && ok ? 0 : 1;
}
