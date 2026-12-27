#pragma once
// A texture of the disc into the one a bank has, in memory: what the converter does
// with two programs and four files for each (compile_native_texture.cpp,
// texture_lab_etc_host.cpp) and the Python between them (compact_texels, native_rows).
// Both programs are compiled in as they are, for their decoder, their mip levels and
// their encoder of blocks.
#define main compile_native_texture_main
#include "compile_native_texture.cpp"
#undef main
#include "etc1_blocks.hpp"
#include "sha256.hpp"
#include <algorithm>
#include <array>
#include <cstdint>
#include <cstring>
#include <iterator>
#include <optional>
#include <span>
#include <string>
#include <unordered_map>
#include <vector>

namespace forge {
using Texels = std::vector<std::uint8_t>;

struct Request { // of world levels: what the program's arguments say
    bool asked{};
    int reference{-1};
    unsigned keep{1};
    std::string way;
};
struct Decoded {
    unsigned width{}, height{}, levels{};
    bool packed{}, drawn{}; // RGB565, else ABGR8; levels an artist drew
    Texels bytes;
};
// As compile() of compile_native_texture.cpp; 0, or why not.
inline int decodeImage(std::span<const std::uint8_t> source, const Request& request, Decoded& out) {
    Ramp ramp;
    char rest = 0;
    const bool ramped = request.way.starts_with("ramp:");
    if (ramped && (std::sscanf(request.way.c_str(), "ramp:%lf:%lf%c", &ramp.from, &ramp.to, &rest) != 2 || !(ramp.from >= 0 && ramp.from < ramp.to && ramp.to <= 255))) return 2;
    if (!request.way.empty() && request.way != "weight" && request.way != "plain" && request.way != "spread" && !ramped) return 2;
    if (request.asked && (request.reference < -1 || request.reference > 255 || request.keep < 1 || request.keep > 8)) return 2;
    const bool weight = request.way == "weight", shown = request.way == "plain" || request.way == "spread" || ramped;
    if (source.size() < 32 || source.size() > 16 * 1024 * 1024) return 4;
    dusk::native::NativeTexturePlan plan;
    if (!dusk::native::inspectNativeTexture(source, plan)) return 6;
    const auto nearest = [](unsigned x) { unsigned up = 8; while (up < x) up <<= 1; const unsigned down = up / 2;
        return down >= 8 && std::uint64_t(x) * x < std::uint64_t(up) * down ? down : up; };
    const bool resample = plan.width != plan.paddedWidth || plan.height != plan.paddedHeight;
    if (resample && plan.mipCount != 1) return 6;
    Texels decoded(plan.outputBytes);
    if (!dusk::native::decodeNativeTexture(source, plan, decoded)) return 7;
    const auto bpp = dusk::native::nativeTextureBytesPerPixel(plan.format);
    const bool packed = plan.format == dusk::native::NativeTextureFormat::rgb565;
    Texels output;
    if (packed || bpp == 4) output = std::move(decoded);
    else {
        output.resize(decoded.size() / bpp * 4);
        for (std::size_t n = 0; n < decoded.size() / bpp; ++n) {
            const auto intensity = bpp == 2 ? decoded[n * 2 + 1] : std::uint8_t((decoded[n] >> 4) * 17);
            const auto alpha = bpp == 2 ? decoded[n * 2] : std::uint8_t((decoded[n] & 15) * 17);
            output[n * 4] = alpha; output[n * 4 + 1] = output[n * 4 + 2] = output[n * 4 + 3] = intensity;
        }
    }
    out.drawn = drawnLevels(output, packed, plan.width, plan.height, plan.mipCount);
    if (resample) {
        const unsigned pw = plan.paddedWidth, w = plan.width, h = plan.height, stride = packed ? 2u : 4u;
        const unsigned tw = nearest(w), th = nearest(h);
        const auto tiled = [&](unsigned x, unsigned y, unsigned width) {
            unsigned morton = 0;
            for (unsigned b = 0; b < 3; ++b) morton |= ((x >> b) & 1u) << (2 * b) | ((y >> b) & 1u) << (2 * b + 1);
            return (std::size_t((y >> 3) * (width >> 3) + (x >> 3)) * 64 + morton) * stride;
        };
        Texels scaled(std::size_t(tw) * th * stride);
        for (unsigned y = 0; y < th; ++y) for (unsigned x = 0; x < tw; ++x) {
            const float fx = (x + 0.5f) * w / tw - 0.5f, fy = (y + 0.5f) * h / th - 0.5f;
            const int x0 = fx < 0 ? 0 : int(fx), y0 = fy < 0 ? 0 : int(fy);
            const int x1 = x0 + 1 < int(w) ? x0 + 1 : int(w) - 1, y1 = y0 + 1 < int(h) ? y0 + 1 : int(h) - 1;
            const float ax = fx < 0 ? 0.f : fx - x0, ay = fy < 0 ? 0.f : fy - y0;
            auto* to = &scaled[tiled(x, y, tw)];
            if (packed) {
                const auto* in = &output[tiled(ax < 0.5f ? x0 : x1, ay < 0.5f ? y0 : y1, pw)];
                to[0] = in[0]; to[1] = in[1];
            } else {
                const auto *a = &output[tiled(x0, y0, pw)], *b = &output[tiled(x1, y0, pw)], *c = &output[tiled(x0, y1, pw)], *d = &output[tiled(x1, y1, pw)];
                for (unsigned k = 0; k < 4; ++k) {
                    const float top = a[k] + (b[k] - a[k]) * ax, bottom = c[k] + (d[k] - c[k]) * ax;
                    to[k] = std::uint8_t(top + (bottom - top) * ay + 0.5f);
                }
            }
        }
        output = std::move(scaled);
        plan.width = tw; plan.height = th;
    }
    if (request.asked && !resample) {
        Texels tail;
        unsigned levels = 0;
        if (shown && !packed && shownTail(source, request.keep, request.way == "spread", ramped ? &ramp : nullptr, output, levels)) plan.mipCount = std::uint8_t(levels);
        else if (generatedTail(source, shown ? 0 : request.reference, request.keep, weight, packed, tail, levels)) {
            output.insert(output.end(), tail.begin(), tail.end());
            plan.mipCount = std::uint8_t(levels);
        }
    }
    out.width = plan.width; out.height = plan.height; out.levels = plan.mipCount; out.packed = packed;
    out.bytes = std::move(output);
    return 0;
}

enum Format : std::uint32_t { rgba8, rgb565, etc1, etc1a4, la8, l8 }; // native_texture_pack.FORMATS
constexpr std::size_t texelBytes(Format f) { return f == rgba8 ? 4 : f == rgb565 || f == la8 ? 2 : 1; }

// Every alpha value stays, over all levels (compact_texels of j3d_native_textures.py).
inline Format compact(Texels& tiled) {
    bool opaque = true, grey = true;
    for (std::size_t n = 0; n < tiled.size(); n += 4) {
        opaque &= tiled[n] == 255;
        grey &= tiled[n + 1] == tiled[n + 2] && tiled[n + 2] == tiled[n + 3];
    }
    if (!opaque && !grey) return rgba8;
    const auto count = tiled.size() / 4;
    if (grey) {
        for (std::size_t n = 0; n < count; ++n) if (opaque) tiled[n] = tiled[4 * n + 1]; else { const auto a = tiled[4 * n], v = tiled[4 * n + 1]; tiled[2 * n] = a; tiled[2 * n + 1] = v; }
        tiled.resize(opaque ? count : 2 * count);
        return opaque ? l8 : la8;
    }
    for (std::size_t n = 0; n < count; ++n) {
        const unsigned b = (tiled[4 * n + 1] * 31u + 127) / 255, g = (tiled[4 * n + 2] * 63u + 127) / 255, r = (tiled[4 * n + 3] * 31u + 127) / 255, v = r << 11 | g << 5 | b;
        tiled[2 * n] = std::uint8_t(v); tiled[2 * n + 1] = std::uint8_t(v >> 8);
    }
    tiled.resize(2 * count);
    return rgb565;
}
// Tiles in source order to the console's texture T, once (native_rows).
inline void turn(const std::uint8_t* in, std::uint8_t* out, unsigned width, unsigned height, std::size_t bpp) {
    const std::size_t pair = 2 * bpp, tile = 64 * bpp, row = width / 8 * tile, rows = height / 8;
    for (std::size_t y = 0; y < rows; ++y) for (std::size_t x = 0; x < width / 8; ++x) {
        const auto* from = in + (rows - 1 - y) * row + x * tile;
        auto* to = out + y * row + x * tile;
        for (std::size_t n = 0; n < 32; ++n) std::memcpy(to + n * pair, from + (n ^ 21) * pair, pair);
    }
}

// The block of sixteen texels and how far its colours are from theirs, as pack() of
// texture_lab_etc_host.cpp. A third of the game's blocks are the same as another: the
// ones of late are kept, a fixed number of them.
struct Block { std::uint8_t bytes[8]; std::uint32_t worst, squares; };
using Sixteen = std::array<std::uint32_t, 16>;
inline bool unpackBlock(const std::uint8_t* block, std::uint8_t (&out)[16][3]) {
    static constexpr int modifiers[8][4] = {{2, 8, -2, -8}, {5, 17, -5, -17}, {9, 29, -9, -29}, {13, 42, -13, -42},
                                            {18, 60, -18, -60}, {24, 80, -24, -80}, {33, 106, -33, -106}, {47, 183, -47, -183}};
    const bool differential = block[3] >> 1 & 1, flip = block[3] & 1;
    const int tables[2] = {block[3] >> 5, block[3] >> 2 & 7};
    const unsigned selectors = unsigned(block[4]) << 24 | unsigned(block[5]) << 16 | unsigned(block[6]) << 8 | block[7];
    int colours[2][3];
    for (int c = 0; c < 3; ++c) {
        if (differential) {
            const int base = block[c] >> 3, delta = block[c] & 7, second = base + (delta < 4 ? delta : delta - 8);
            if (second < 0 || second > 31) return false;
            colours[0][c] = base << 3 | base >> 2;
            colours[1][c] = second << 3 | second >> 2;
        } else {
            colours[0][c] = (block[c] >> 4) * 17;
            colours[1][c] = (block[c] & 15) * 17;
        }
    }
    for (int y = 0; y < 4; ++y) for (int x = 0; x < 4; ++x) {
        const int half = flip ? y >= 2 : x >= 2, bit = x * 4 + y;
        const int modifier = modifiers[tables[half]][(selectors >> bit & 1) | (selectors >> (bit + 16) & 1) << 1];
        for (int c = 0; c < 3; ++c) out[y * 4 + x][c] = std::uint8_t(std::clamp(colours[half][c] + modifier, 0, 255));
    }
    return true;
}
class Blocks {
public:
    Blocks() : kept(places) { rg_etc1::pack_etc1_block_init(); }
    const Block* pack(const Sixteen& texels) {
        std::uint64_t h = 0;
        for (unsigned i = 0; i < 16; i += 2) { h = (h ^ (std::uint64_t(texels[i]) << 32 | texels[i + 1])) * 0x9e3779b97f4a7c15u; h ^= h >> 32; }
        auto& at = kept[h % places];
        if (at.there && at.texels == texels) return &at.block;
        at.there = false;
        unsigned char made[8];
        etc1_blocks::pack(made, texels.data());
        std::uint8_t shown[16][3];
        if (!unpackBlock(made, shown)) return nullptr;
        std::memcpy(at.block.bytes, made, 8);
        at.block.worst = at.block.squares = 0;
        for (unsigned i = 0; i < 16; ++i) for (unsigned c = 0; c < 3; ++c) {
            const int error = int(texels[i] >> (8 * c) & 255) - shown[i][c];
            at.block.worst = std::max(at.block.worst, std::uint32_t(std::abs(error)));
            at.block.squares += std::uint32_t(error * error);
        }
        at.texels = texels;
        at.there = true;
        return &at.block;
    }

private:
    static constexpr std::size_t places = 16381; // 1.4 MB
    struct Kept { Sixteen texels; Block block; bool there; };
    std::vector<Kept> kept;
};

// What became of the ETC1 of an image (compile_profile of native_texture_compression.py).
enum class Etc : std::uint32_t { none, stored, alpha, colours, broken };
struct Level { std::uint32_t worst; std::uint64_t squares; };

// ETC1, or ETC1A4 with alpha, of the levels in `stored`, RGB565 or ABGR8 in the order
// of the console. It stays as it is where four bits do not hold its alpha, or where a
// level's colours are further from its own than the converter allows.
inline Etc compress(Blocks& blocks, Texels& stored, Format& format, unsigned width, unsigned height, unsigned levels,
                    std::uint32_t mostWorst, std::uint32_t mostSquares, std::vector<Level>& found) {
    const bool packed = format == rgb565;
    bool opaque = true;
    if (!packed) for (std::size_t n = 0; n < stored.size(); n += 4) {
        if (stored[n] % 17) return Etc::alpha;
        opaque &= stored[n] == 255;
    }
    Texels out;
    out.reserve(stored.size() / (packed ? 4 : opaque ? 8 : 4));
    // The four blocks of a tile have its texels in this order: 4x4 of them, row by row.
    static constexpr auto order = [] {
        std::array<std::array<std::uint8_t, 16>, 4> o{};
        for (unsigned b = 0; b < 4; ++b) for (unsigned i = 0; i < 16; ++i) {
            const unsigned x = b % 2 * 4 + i % 4, y = b / 2 * 4 + i / 4;
            unsigned morton = 0;
            for (unsigned k = 0; k < 3; ++k) morton |= (x >> k & 1) << (2 * k) | (y >> k & 1) << (2 * k + 1);
            o[b][i] = std::uint8_t(morton);
        }
        return o;
    }();
    const std::uint8_t* tile = stored.data();
    for (unsigned level = 0; level < levels; ++level) {
        const unsigned w = width >> level, h = height >> level;
        std::uint32_t worst = 0;
        std::uint64_t squares = 0;
        const auto limit = std::uint64_t(mostSquares) * w * h * 3;
        for (unsigned t = 0; t < w * h / 64; ++t, tile += packed ? 128 : 256) for (unsigned b = 0; b < 4; ++b) {
            Sixteen texels;
            std::uint64_t alpha = 0;
            for (unsigned i = 0; i < 16; ++i) {
                const auto* p = tile + order[b][i] * (packed ? 2u : 4u);
                if (packed) {
                    const unsigned v = p[0] | unsigned(p[1]) << 8, r = v >> 11, g = v >> 5 & 63, a = v & 31;
                    texels[i] = (r << 3 | r >> 2) | (g << 2 | g >> 4) << 8 | (a << 3 | a >> 2) << 16 | 0xff000000u;
                } else {
                    texels[i] = p[3] | std::uint32_t(p[2]) << 8 | std::uint32_t(p[1]) << 16 | 0xff000000u;
                    alpha |= std::uint64_t(p[0] >> 4) << (4 * (i % 4 * 4 + i / 4));
                }
            }
            const auto* block = blocks.pack(texels);
            if (!block) return Etc::broken;
            worst = std::max(worst, block->worst);
            squares += block->squares;
            if (worst > mostWorst || squares > limit) return Etc::colours;
            if (!opaque) for (unsigned i = 0; i < 8; ++i) out.push_back(std::uint8_t(alpha >> (8 * i)));
            out.insert(out.end(), std::reverse_iterator(block->bytes + 8), std::reverse_iterator(block->bytes));
        }
        found.push_back({worst, squares});
    }
    stored = std::move(out);
    format = opaque ? etc1 : etc1a4;
    return Etc::stored;
}
}
