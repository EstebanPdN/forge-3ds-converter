/* cos and sin for the WebAssembly build of model_lod_build.cpp.
 *
 * The reference zelda.lod is made on Apple silicon, where the joint bind
 * transforms take cos and sin from Apple's libm (__sincos_stret). WASI libc
 * rounds 4146 of those 131072 values differently, and the simplifier is
 * sensitive enough that one changed bit changes the file. The builder only
 * asks for angles int16 * pi / 32768, so this table holds Apple's exact
 * values for all of them (make_apple_sincos.cpp). Any other argument goes to
 * WASI libc unchanged. Linked with --wrap=cos --wrap=sin.
 */
#include <math.h>
#include <string.h>

static const unsigned char table[] = {
#embed "apple_arm64_sincos.bin"
};
_Static_assert(sizeof(table) == 32769 * 16, "apple_arm64_sincos.bin size");

double __real_cos(double);
double __real_sin(double);

static int angle(double x, unsigned* index, int* negative) {
    const double k = 3.14159265358979323846 / 32768.0;
    if (!(x >= -32768.0 * k && x <= 32767.0 * k)) return 0;
    const int v = (int)nearbyint(x / k);
    if ((double)v * k != x || (v == 0 && signbit(x))) return 0;
    *negative = v < 0;
    *index = (unsigned)(v < 0 ? -v : v);
    return 1;
}

static double entry(unsigned index, unsigned which) {
    double value;
    memcpy(&value, table + 16 * index + 8 * which, 8);
    return value;
}

double __wrap_cos(double x) {
    unsigned index;
    int negative;
    return angle(x, &index, &negative) ? entry(index, 0) : __real_cos(x);
}

double __wrap_sin(double x) {
    unsigned index;
    int negative;
    if (!angle(x, &index, &negative)) return __real_sin(x);
    const double value = entry(index, 1);
    return negative ? -value : value;
}
