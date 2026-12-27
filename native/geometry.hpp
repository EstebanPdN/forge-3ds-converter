#pragma once
// The two loops of the geometry converter that go over every vertex, for
// j3d_native_geometry.packets and native_mesh_pack.mesh_bytes. Both take the usual
// case alone: at anything else they say so, and the Python does it, with its reasons.
#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <span>
#include <string>
#include <unordered_map>
#include <vector>

namespace forge {
struct Attribute { // of a shape: its number, how a vertex names it, and its format in VTX1
    std::int32_t number, kind, count, type, fraction, offset, end;
};
// A display list to its different vertices, as records of 60 bytes, and its triangles.
class Packets {
public:
    std::vector<std::uint8_t> vertices;
    std::vector<std::uint16_t> sources;
    std::vector<std::uint32_t> indices;
    std::vector<std::int32_t> palette;
    std::uint32_t count{};

    bool read(std::span<const std::uint8_t> data, std::span<const std::uint8_t> arrays, std::span<const Attribute> shape,
              std::span<const std::int32_t> keep, const std::array<std::int32_t, 10>& slots) {
        std::size_t size = 0;
        for (const auto& a : shape) {
            const auto own = a.number <= 8 ? 1 : a.kind == 1 ? width(a) : a.kind - 1;
            if (own <= 0 || (a.number > 8 && !width(a))) return false;
            size += std::size_t(own);
        }
        std::unordered_map<std::string_view, std::uint32_t> same; // the same bytes are the same vertex
        std::unordered_map<std::string, std::uint32_t> lookup;
        std::vector<std::uint32_t> remap;
        std::size_t at = 0;
        while (at < data.size()) {
            const unsigned op = data[at++];
            if (!op) continue;
            if (op & 7 || data.size() - at < 2) return false;
            const unsigned corners = unsigned(data[at]) << 8 | data[at + 1];
            at += 2;
            if (data.size() - at < corners * size) return false;
            remap.clear();
            for (unsigned n = 0; n < corners; ++n, at += size) {
                const std::string_view raw(reinterpret_cast<const char*>(&data[at]), size);
                const auto [known, fresh] = same.try_emplace(raw, 0u);
                if (fresh && !vertex(data.subspan(at, size), arrays, shape, keep, slots, lookup, known->second)) return false;
                remap.push_back(known->second);
            }
            if (!triangles(op, remap)) return false;
            ++count;
            if (vertices.size() > std::size_t(60) << 20 || indices.size() > 3u << 20) return false;
        }
        return true;
    }

private:
    static int width(const Attribute& a) {
        static constexpr int bytes[]{1, 1, 2, 2, 4}, colours[]{2, 3, 4, 2, 3, 4};
        if (a.number == 11) return a.type >= 0 && a.type <= 5 ? colours[a.type] : 0;
        if (a.type < 0 || a.type > 4 || a.number < 9 || a.number == 12 || a.number > 20) return 0;
        return (a.number == 9 ? 2 + a.count : a.number == 10 ? 3 : 1 + a.count) * bytes[a.type];
    }
    static void put(std::uint8_t* to, float v) { std::memcpy(to, &v, 4); }
    static bool decode(const Attribute& a, const std::uint8_t* raw, std::uint8_t* record) {
        if (a.number == 11) {
            auto* c = record + 48;
            const unsigned two = unsigned(raw[0]) << 8 | raw[1];
            const auto six = [&](unsigned v) { v &= 63; return std::uint8_t(v << 2 | v >> 4); };
            switch (a.type) {
            case 0: { const unsigned r = two >> 11, g = two >> 5 & 63, b = two & 31; c[0] = std::uint8_t(r << 3 | r >> 2); c[1] = std::uint8_t(g << 2 | g >> 4); c[2] = std::uint8_t(b << 3 | b >> 2); c[3] = 255; break; }
            case 1: case 2: std::memcpy(c, raw, 3); c[3] = 255; break;
            case 3: for (int n = 0; n < 4; ++n) c[n] = std::uint8_t((two >> (12 - 4 * n) & 15) * 17); break;
            case 4: { const unsigned three = two << 8 | raw[2]; for (int n = 0; n < 4; ++n) c[n] = six(three >> (18 - 6 * n)); break; }
            default: std::memcpy(c, raw, 4);
            }
            return true;
        }
        const int parts = a.number == 9 ? 2 + a.count : a.number == 10 ? 3 : 1 + a.count;
        const int fraction = a.number == 10 && a.type == 1 ? 6 : a.number == 10 && a.type == 3 ? 14 : a.fraction;
        float out[3]{};
        for (int n = 0; n < parts; ++n) {
            switch (a.type) {
            case 0: out[n] = std::ldexp(float(raw[n]), -fraction); break;
            case 1: out[n] = std::ldexp(float(std::int8_t(raw[n])), -fraction); break;
            case 2: out[n] = std::ldexp(float(unsigned(raw[2 * n]) << 8 | raw[2 * n + 1]), -fraction); break;
            case 3: out[n] = std::ldexp(float(std::int16_t(raw[2 * n] << 8 | raw[2 * n + 1])), -fraction); break;
            default: {
                const std::uint32_t bits = std::uint32_t(raw[4 * n]) << 24 | std::uint32_t(raw[4 * n + 1]) << 16 | std::uint32_t(raw[4 * n + 2]) << 8 | raw[4 * n + 3];
                std::memcpy(&out[n], &bits, 4);
                if (!std::isfinite(out[n])) return false;
            }
            }
        }
        if (a.number > 15) return true; // read, and no vertex of ours has it
        auto* to = record + (a.number == 9 ? 0 : a.number == 10 ? 12 : 24 + 8 * (a.number - 13));
        for (int n = 0; n < (a.number >= 13 ? 2 : 3); ++n) put(to + 4 * n, out[n]);
        return true;
    }
    bool vertex(std::span<const std::uint8_t> raw, std::span<const std::uint8_t> arrays, std::span<const Attribute> shape, std::span<const std::int32_t> keep,
                const std::array<std::int32_t, 10>& slots, std::unordered_map<std::string, std::uint32_t>& lookup, std::uint32_t& number) {
        std::uint8_t record[60]{};
        put(record + 20, 1);
        std::memset(record + 48, 255, 4);
        record[56] = 255;
        unsigned selector = 0;
        std::uint32_t named[21]{};
        std::size_t at = 0;
        for (const auto& a : shape) {
            if (a.number == 0) { selector = raw[at++]; continue; }
            if (a.number <= 8) { ++at; continue; }
            if (a.kind == 1) {
                if (!decode(a, &raw[at], record)) return false;
                at += std::size_t(width(a));
                continue;
            }
            const std::uint32_t index = a.kind == 2 ? raw[at] : std::uint32_t(raw[at]) << 8 | raw[at + 1];
            at += std::size_t(a.kind - 1);
            const auto size = std::uint64_t(width(a)), start = std::uint64_t(a.offset) + index * size;
            if (a.offset <= 0 || start + size > std::uint64_t(a.end) || std::uint64_t(a.end) > arrays.size() || !decode(a, &arrays[start], record)) return false;
            named[a.number] = index;
        }
        if (selector % 3 || selector / 3 >= slots.size() || slots[selector / 3] < 0) return false;
        const auto matrix = slots[selector / 3];
        std::size_t local = 0;
        while (local < palette.size() && palette[local] != matrix) ++local;
        if (local == palette.size()) palette.push_back(matrix);
        if (palette.size() > 10) return false;
        record[52] = std::uint8_t(local * 3);
        std::string key(reinterpret_cast<const char*>(record), sizeof record);
        for (const auto k : keep) for (int n = 0; n < 2; ++n) key += char(named[k] >> 8 * n);
        const auto [known, fresh] = lookup.try_emplace(std::move(key), std::uint32_t(vertices.size() / sizeof record));
        if (fresh) {
            vertices.insert(vertices.end(), record, record + sizeof record);
            for (const auto k : keep) sources.push_back(std::uint16_t(named[k]));
        }
        number = known->second;
        return true;
    }
    bool triangles(unsigned op, const std::vector<std::uint32_t>& v) {
        const auto n = v.size();
        const auto add = [&](std::size_t a, std::size_t b, std::size_t c) { indices.insert(indices.end(), {v[a], v[b], v[c]}); };
        if (op == 0x90) {
            if (n < 3 || n % 3) return false;
            indices.insert(indices.end(), v.begin(), v.end());
        } else if (op == 0x80) {
            if (n < 4 || n % 4) return false;
            for (std::size_t i = 0; i < n; i += 4) { add(i, i + 1, i + 2); add(i + 2, i + 3, i); }
        } else if (op == 0x98 || op == 0xa0) {
            if (n < 3) return false;
            for (std::size_t i = 2; i < n; ++i) if (op == 0xa0) add(0, i - 1, i); else if (i % 2) add(i - 1, i - 2, i); else add(i - 2, i - 1, i);
        } else return false;
        return true;
    }
};

// Records whose bones are still their number, not their row, into the ones of a mesh
// pack. False: one that native_mesh_pack.mesh_bytes would refuse.
inline bool finishVertices(std::span<std::uint8_t> records) {
    int highest = 0;
    bool blended = false;
    for (std::size_t at = 0; at < records.size(); at += 60) {
        auto* v = &records[at];
        float number[12];
        std::memcpy(number, v, sizeof number);
        for (int n = 0; n < 12; ++n) {
            const float x = number[n], most = n < 3 ? 1048576.f : n < 6 ? 2.f : 32768.f;
            if (!(x >= -most && x <= most) || (x != 0 && x > -0x1p-62f && x < 0x1p-62f)) return false;
        }
        unsigned sum = 0;
        for (int n = 0; n < 4; ++n) {
            if (v[52 + n] > 15) return false;
            if (v[56 + n] && v[52 + n] > highest) highest = v[52 + n];
            v[52 + n] = std::uint8_t(v[52 + n] * 3);
            sum += v[56 + n];
        }
        if (sum != 255) return false;
        blended |= v[56] != 255;
    }
    return !blended || highest <= 7;
}
}
