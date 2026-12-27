#pragma once
// The distant models of discs this converter knows, without looking for them again.
//
// mesh_levels.cpp of Twilight Princess 3D takes most of a conversion to decide which
// triangles of a model can go when it is small. The disc is always the same, so are
// its decisions: they come with the converter (levels.known) and are repeated here on
// the player's own model. The file holds numbers alone: which triangles go, which
// vertex takes the place of which, and from what size on. Nothing of the game.
//
// Every bank made here is compared with the SHA-256 of the one the whole search makes.
// One that is not the same, or that the file does not name, is left for the search.
//
// levels.known, little endian: "FORGELV1", u32 count, u32 bytes of the notes; `count`
// rows, sorted by key, of the first 16 bytes of the bank's key, the first 16 of the
// SHA-256 of the finished bank, u32 offset and u32 length of its notes (0: it stays
// as it is); the notes. Those of a bank, with numbers of 7 bits a byte, low ones first:
//   meshes; of each: id, vertices, indices, then a byte each: rows for the picture,
//   rows for the shadow, lists, together, bones; f32 reach; of each row f32 error and
//   its list + 1 (0: the mesh's own); of each list a byte, whether its triangles are
//   put in the order that suits the console's vertex store, a bit for every triangle
//   that stays, and for every vertex those use how far its place is taken by another.
#include "sha256.hpp"
#include "vertex_order.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <memory>
#include <span>
#include <vector>

namespace forge {
using Bytes = std::vector<std::uint8_t>;
using View = std::span<const std::uint8_t>;

struct Crc32 { // four bytes at a time
    std::uint32_t t[4][256];
    constexpr Crc32() : t() {
        for (std::uint32_t i = 0; i < 256; ++i) {
            std::uint32_t c = i;
            for (int n = 0; n < 8; ++n) c = (c >> 1) ^ ((c & 1) ? 0xedb88320u : 0);
            t[0][i] = c;
        }
        for (std::uint32_t i = 0; i < 256; ++i) for (int n = 1; n < 4; ++n) t[n][i] = (t[n - 1][i] >> 8) ^ t[0][t[n - 1][i] & 255];
    }
    std::uint32_t operator()(View bytes, std::uint32_t before = 0) const {
        std::uint32_t c = ~before;
        const auto* p = bytes.data();
        auto n = bytes.size();
        for (; n >= 4; n -= 4, p += 4) {
            c ^= std::uint32_t(p[0]) | std::uint32_t(p[1]) << 8 | std::uint32_t(p[2]) << 16 | std::uint32_t(p[3]) << 24;
            c = t[3][c & 255] ^ t[2][c >> 8 & 255] ^ t[1][c >> 16 & 255] ^ t[0][c >> 24];
        }
        for (; n; --n, ++p) c = (c >> 8) ^ t[0][(c ^ *p) & 255];
        return ~c;
    }
};
inline constexpr Crc32 crc32;

class KnownLevels {
public:
    enum class Answer { unknown, whole, made };

    bool open(Bytes bytes) {
        file = std::move(bytes);
        count = 0;
        if (file.size() < 16 || std::memcmp(file.data(), "FORGELV1", 8)) return false;
        const std::uint64_t rows = word(file, 8), notes = word(file, 12);
        if (16 + rows * rowBytes + notes != file.size()) return false;
        count = std::uint32_t(rows);
        return true;
    }
    // `key`: the first 16 bytes of the bank's key. The finished bank is `bank` where it stays whole.
    Answer finish(const std::uint8_t* key, View bank, Bytes& out) const {
        const auto* row = find(key);
        // Two models with the same key have different banks on the PAL and USA discs.
        const auto* end = file.data() + 16 + std::size_t(count) * rowBytes;
        for (; row && row < end && !std::memcmp(row, key, 16); row += rowBytes) {
            out.clear();
            const auto result = tryRow(row, bank, out);
            if (result != Answer::unknown) return result;
        }
        return Answer::unknown;
    }
    Answer tryRow(const std::uint8_t* row, View bank, Bytes& out) const {
        const std::uint32_t at = word(row, 32), size = word(row, 36);
        const std::size_t start = 16 + std::size_t(count) * rowBytes;
        if (at > file.size() - start || size > file.size() - start - at) return Answer::unknown;
        if (!size) return same(bank, row + 16) ? Answer::whole : Answer::unknown;
        Bytes section;
        if (!compile(bank, View(file).subspan(start + at, size), section)) return Answer::unknown;
        seal(bank, section, out);
        return same(out, row + 16) ? Answer::made : Answer::unknown;
    }

private:
    static constexpr std::size_t rowBytes = 40;
    static std::uint32_t word(const std::uint8_t* p, std::size_t at) {
        return std::uint32_t(p[at]) | std::uint32_t(p[at + 1]) << 8 | std::uint32_t(p[at + 2]) << 16 | std::uint32_t(p[at + 3]) << 24;
    }
    static std::uint32_t word(View b, std::size_t at) { return word(b.data(), at); }
    static void put(std::uint8_t* p, std::uint32_t v) { for (int n = 0; n < 4; ++n) p[n] = std::uint8_t(v >> 8 * n); }
    static void add(Bytes& out, std::uint32_t v) { out.resize(out.size() + 4); put(&out[out.size() - 4], v); }
    static void add(Bytes& out, float v) { std::uint32_t raw; std::memcpy(&raw, &v, 4); add(out, raw); }
    static void pad(Bytes& out) { out.resize((out.size() + 15) & ~std::size_t(15)); }
    static bool same(View bank, const std::uint8_t* wanted) { const auto sum = sha256(bank); return !std::memcmp(sum.data(), wanted, 16); }

    const std::uint8_t* find(const std::uint8_t* key) const {
        std::uint32_t low = 0, high = count;
        while (low < high) {
            const auto middle = low + (high - low) / 2;
            const auto* row = file.data() + 16 + std::size_t(middle) * rowBytes;
            const int order = std::memcmp(row, key, 16);
            if (!order) {
                while (row > file.data() + 16 && !std::memcmp(row - rowBytes, key, 16)) row -= rowBytes;
                return row;
            }
            if (order < 0) low = middle + 1; else high = middle;
        }
        return nullptr;
    }

    struct Reader { // of the notes; `good` is false once it went past the end
        const std::uint8_t *at, *end;
        bool good = true;
        unsigned byte() { if (at == end) { good = false; return 0; } return *at++; }
        std::uint32_t number() {
            std::uint32_t v = 0;
            for (unsigned shift = 0; shift < 32; shift += 7) { const unsigned b = byte(); v |= std::uint32_t(b & 127) << shift; if (b < 128) return v; }
            good = false;
            return 0;
        }
        float real() {
            std::uint32_t raw = 0;
            for (int n = 0; n < 4; ++n) raw |= std::uint32_t(byte()) << 8 * n;
            float v;
            std::memcpy(&v, &raw, 4);
            return v;
        }
    };
    // What the converter's Python makes of a number of nine digits.
    static float written(double v) {
        if (v == 0) return 0; // "-0" is a whole number, and those have no sign at zero
        char text[32];
        std::snprintf(text, sizeof text, "%.9g", v);
        return float(std::strtod(text, nullptr));
    }

    static bool compile(View bank, View notes, Bytes& out) {
        if (bank.size() < 128 || std::memcmp(bank.data(), "DUSKNA01", 8) || word(bank, 12) != bank.size()) return false;
        const std::size_t meshAt = word(bank, 56), meshBytes = word(bank, 60);
        if (meshAt > bank.size() || meshBytes > bank.size() - meshAt || meshBytes < 32) return false;
        const auto pack = bank.subspan(meshAt, meshBytes);
        const std::size_t packed = word(pack, 16);
        if (std::memcmp(pack.data(), "DUSKPN01", 8) || packed > 1024 || 32 + packed * 32 > pack.size()) return false;

        Reader in{notes.data(), notes.data() + notes.size()};
        const unsigned meshes = in.number();
        if (!meshes || meshes > packed) return false;
        struct Made { std::uint32_t id, vertices, indices; Bytes run; };
        std::vector<Made> made;
        for (unsigned n = 0; n < meshes; ++n) {
            Made m{in.number(), in.number(), in.number(), {}};
            const unsigned picture = in.byte(), caster = in.byte(), lists = in.byte(), together = in.byte(), bones = in.byte();
            const float reach = in.real();
            std::size_t row = 0;
            while (row < packed && word(pack, 32 + row * 32) != m.id) ++row;
            if (!in.good || row == packed || bones > 16 || !lists || !m.vertices || m.vertices > 65536 || !m.indices || m.indices > 65535 || m.indices % 3) return false;
            const std::size_t entry = 32 + row * 32, vertexAt = word(pack, entry + 12), indexAt = word(pack, entry + 16);
            if (word(pack, entry + 4) != m.vertices || (word(pack, entry + 8) & 65535) != m.indices ||
                vertexAt > pack.size() || std::size_t(m.vertices) * 60 > pack.size() - vertexAt || indexAt > pack.size() || m.indices * 2 > pack.size() - indexAt) return false;
            std::vector<std::uint16_t> own(m.indices);
            for (unsigned i = 0; i < m.indices; ++i) {
                own[i] = std::uint16_t(pack[indexAt + 2 * i] | pack[indexAt + 2 * i + 1] << 8);
                if (own[i] >= m.vertices) return false;
            }
            struct Row { float error; unsigned list; };
            std::vector<Row> rows(picture + caster);
            for (auto& r : rows) { r.error = in.real(); r.list = in.byte(); if (r.list > lists) return false; }
            std::vector<std::vector<std::uint16_t>> found;
            for (unsigned l = 0; l < lists; ++l) {
                found.push_back(list(in, own, m.vertices));
                if (!in.good) return false; // An empty one is a mesh that is gone from there on.
            }
            // As compile_map of native_mesh_levels.py.
            auto& run = m.run;
            for (const unsigned v : {picture, caster, bones, together}) run.push_back(std::uint8_t(v));
            add(run, reach);
            std::vector<std::uint32_t> places;
            std::size_t first = (8 + 12 * rows.size() + 24 * bones + 15) & ~std::size_t(15);
            for (const auto& l : found) { places.push_back(std::uint32_t(first)); first += (l.size() * 2 + 15) & ~std::size_t(15); }
            for (const auto& r : rows) {
                add(run, r.error);
                add(run, r.list ? places[r.list - 1] : 0u);
                add(run, r.list ? std::uint32_t(found[r.list - 1].size()) : m.indices);
            }
            for (unsigned b = 0; b < bones; ++b) box(run, pack.subspan(vertexAt, std::size_t(m.vertices) * 60), b);
            pad(run);
            for (const auto& l : found) {
                for (const auto i : l) { run.push_back(std::uint8_t(i)); run.push_back(std::uint8_t(i >> 8)); }
                pad(run);
            }
            made.push_back(std::move(m));
        }
        if (in.at != in.end) return false;
        std::stable_sort(made.begin(), made.end(), [](const Made& a, const Made& b) { return a.id < b.id; });
        const std::size_t start = (32 + 20 * made.size() + 15) & ~std::size_t(15);
        out.assign(start, 0);
        std::size_t at = start, row = 32;
        for (const auto& m : made) {
            for (const std::uint32_t v : {m.id, m.vertices, m.indices, std::uint32_t(at), std::uint32_t(m.run.size())}) { put(&out[row], v); row += 4; }
            at += m.run.size();
        }
        for (const auto& m : made) out.insert(out.end(), m.run.begin(), m.run.end());
        std::memcpy(out.data(), "DUSKLV01", 8);
        put(&out[8], 1); put(&out[12], std::uint32_t(out.size())); put(&out[16], std::uint32_t(made.size()));
        put(&out[28], crc32(View(out).subspan(32), crc32(View(out).first(28))));
        return true;
    }
    static std::vector<std::uint16_t> list(Reader& in, const std::vector<std::uint16_t>& own, unsigned vertices) {
        const unsigned triangles = unsigned(own.size() / 3), better = in.byte();
        if (std::size_t(in.end - in.at) < (triangles + 7) / 8) { in.good = false; return {}; }
        const auto* stays = in.at;
        in.at += (triangles + 7) / 8;
        std::vector<std::uint8_t> used(vertices);
        std::vector<std::uint16_t> out, becomes(vertices);
        for (unsigned t = 0; t < triangles; ++t) if (stays[t / 8] >> t % 8 & 1) for (int k = 0; k < 3; ++k) { used[own[3 * t + k]] = 1; out.push_back(own[3 * t + k]); }
        for (unsigned v = 0; v < vertices; ++v) if (used[v]) {
            const std::uint32_t by = in.number();
            const std::int64_t to = std::int64_t(v) + (by & 1 ? -std::int64_t(by / 2) - 1 : std::int64_t(by / 2));
            if (to < 0 || to >= vertices) { in.good = false; return {}; }
            becomes[v] = std::uint16_t(to);
        }
        for (auto& i : out) i = becomes[i];
        if (!better || out.empty()) return out;
        static const auto work = std::make_unique<dusk::native::vertex_order::Scratch>();
        std::vector<std::uint16_t> sorted(out.size());
        dusk::native::vertex_order::order(out.data(), sorted.data(), unsigned(out.size()), *work);
        return sorted;
    }
    static void box(Bytes& run, View vertices, unsigned bone) {
        float low[3]{1e30f, 1e30f, 1e30f}, high[3]{-1e30f, -1e30f, -1e30f};
        for (std::size_t at = 0; at < vertices.size(); at += 60) if (vertices[at + 52] == 3 * bone) for (int r = 0; r < 3; ++r) {
            float v;
            std::memcpy(&v, &vertices[at + 4 * std::size_t(r)], 4);
            low[r] = std::min(low[r], v); high[r] = std::max(high[r], v);
        }
        for (int r = 0; r < 3; ++r) add(run, low[0] > high[0] ? 0.f : written((double(low[r]) + high[r]) / 2));
        for (int r = 0; r < 3; ++r) add(run, low[0] > high[0] ? -1.f : written((double(high[r]) - low[r]) / 2 * (1 + 1e-6)));
    }
    // As with_levels of native_asset_pack.py: the section is the bank's last.
    static void seal(View bank, const Bytes& section, Bytes& out) {
        const std::size_t before = word(bank, 116), end = before ? std::min<std::size_t>(before, bank.size()) : bank.size();
        out.assign(bank.begin(), bank.begin() + std::ptrdiff_t(end));
        out.insert(out.end(), section.begin(), section.end());
        out.resize(end + ((section.size() + 15) & ~std::size_t(15)));
        put(&out[116], std::uint32_t(end)); put(&out[120], std::uint32_t(section.size()));
        put(&out[12], std::uint32_t(out.size()));
        put(&out[124], crc32(View(out).subspan(128), crc32(View(out).first(124))));
    }

    Bytes file;
    std::uint32_t count{};
};
}
