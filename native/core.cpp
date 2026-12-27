// The parts of the Twilight Princess 3D converter that take its Python the longest, as
// one library: forge_core.py calls it on a computer (ctypes) and in a browser
// (WebAssembly). forge_call(what, in, size, &out) answers with the length of `out`,
// which stays until the next call, or with -1 where it does not know better than the
// Python: that then does it, or says why it cannot be done.
//
// Everything here is little endian and none of it holds anything of the game.
#include "blocks.hpp"
#include "cook.hpp"
#include "geometry.hpp"
#include "images.hpp"
#include "known_levels.hpp"
#include "runtime/resource_archive.hpp"
#include <exception>

#if defined(_WIN32)
#define FORGE_API extern "C" __declspec(dllexport)
#else
#define FORGE_API extern "C" __attribute__((visibility("default")))
#endif

namespace {
using forge::Bytes;
using View = std::span<const std::uint8_t>;
Bytes answer;

struct Reader {
    View in;
    bool good = true;
    template <class T> T value() {
        T v{};
        if (in.size() < sizeof v) { good = false; return v; }
        std::memcpy(&v, in.data(), sizeof v);
        in = in.subspan(sizeof v);
        return v;
    }
    View bytes(std::size_t count) {
        if (in.size() < count) { good = false; return {}; }
        const auto out = in.first(count);
        in = in.subspan(count);
        return out;
    }
};
template <class T> void put(const T& v) { const auto* p = reinterpret_cast<const std::uint8_t*>(&v); answer.insert(answer.end(), p, p + sizeof v); }
template <class T> void put(const std::vector<T>& v) { const auto* p = reinterpret_cast<const std::uint8_t*>(v.data()); answer.insert(answer.end(), p, p + v.size() * sizeof(T)); }

bool yaz0(View in) {
    std::uint32_t size = 0;
    std::size_t written = 0;
    constexpr std::size_t most = 64u << 20;
    if (in.size() < 16 || dusk::native::yaz0ExpandedSize(in.data(), in.size(), most, size) != dusk::native::ResourceStatus::ready) return false;
    answer.resize(size);
    return dusk::native::decodeYaz0(in.data(), in.size(), answer.data(), size, most, written) == dusk::native::ResourceStatus::ready && written == size;
}

// VTX1 of the model whose shapes come next: too long to go along with each.
Bytes arrays;
bool packets(View request) {
    Reader in{request};
    const auto shape = in.value<std::uint32_t>(), kept = in.value<std::uint32_t>();
    const auto slots = in.value<std::array<std::int32_t, 10>>();
    if (!in.good || shape > 32 || kept > 4) return false;
    std::vector<forge::Attribute> attributes;
    std::vector<std::int32_t> keep;
    for (unsigned n = 0; n < shape; ++n) attributes.push_back(in.value<forge::Attribute>());
    for (unsigned n = 0; n < kept; ++n) keep.push_back(in.value<std::int32_t>());
    for (const auto k : keep) if (k < 0 || k > 20) return false;
    forge::Packets made;
    if (!in.good || !made.read(in.in, arrays, attributes, keep, slots)) return false;
    put(std::uint32_t(made.vertices.size() / 60)); put(std::uint32_t(made.indices.size())); put(std::uint32_t(made.palette.size())); put(made.count);
    put(made.palette); put(made.vertices); put(made.indices); put(made.sources);
    return true;
}

bool image(View request) {
    Reader in{request};
    const auto flags = in.value<std::uint32_t>(), worst = in.value<std::uint32_t>(), squares = in.value<std::uint32_t>();
    forge::Request levels;
    levels.asked = in.value<std::int32_t>() != 0;
    levels.reference = in.value<std::int32_t>();
    levels.keep = in.value<std::uint32_t>();
    const auto way = in.bytes(in.value<std::uint32_t>());
    if (!in.good) return false;
    levels.way.assign(reinterpret_cast<const char*>(way.data()), way.size());
    forge::Decoded made;
    if (const int refused = forge::decodeImage(in.in, levels, made)) { put(std::uint32_t(refused)); return true; }
    put(std::uint32_t(0)); put(made.width); put(made.height); put(made.levels);
    put(std::uint32_t(made.packed) | std::uint32_t(made.drawn) << 1);
    if (flags & 4) { put(made.bytes); return true; } // as the program leaves it
    // Drawn so that nothing shows up close.
    bool first = false, rest = false;
    if (made.drawn && !made.packed) {
        const std::size_t own = std::size_t(made.width) * made.height * 4;
        for (std::size_t n = 0; n < made.bytes.size(); n += 4) (n < own ? first : rest) |= made.bytes[n] != 0;
    }
    auto format = made.packed ? forge::rgb565 : flags & 1 ? forge::compact(made.bytes) : forge::rgba8;
    forge::Texels turned(made.bytes.size());
    std::size_t at = 0;
    for (unsigned n = 0; n < made.levels; ++n) {
        const unsigned w = made.width >> n, h = made.height >> n;
        if (w < 8 || h < 8) return false;
        forge::turn(&made.bytes[at], &turned[at], w, h, forge::texelBytes(format));
        at += std::size_t(w) * h * forge::texelBytes(format);
    }
    if (at != turned.size()) return false;
    put(std::uint32_t(rest && !first)); put(std::uint32_t(format)); put(std::uint32_t(turned.size())); put(forge::sha256(turned));
    static forge::Blocks blocks;
    std::vector<forge::Level> found;
    auto etc = forge::Etc::none;
    if (flags & 2 && (format == forge::rgba8 || format == forge::rgb565)) {
        etc = forge::compress(blocks, turned, format, made.width, made.height, made.levels, worst, squares, found);
        if (etc == forge::Etc::broken) return false;
    }
    put(std::uint32_t(etc)); put(std::uint32_t(format)); put(std::uint32_t(found.size()));
    for (const auto& l : found) { put(l.worst); put(l.squares); }
    put(turned);
    return true;
}

forge::KnownLevels known;
// A bank of the converter's: with its lists of fewer triangles, if this knows them, and
// then made ready and packed as data.twilight has it. `sure`: the bank has them already.
bool finish(View request, bool sure) {
    Reader in{request};
    const auto key = in.bytes(32), original = in.bytes(in.value<std::uint32_t>());
    if (!in.good) return false;
    Bytes made;
    auto what = forge::KnownLevels::Answer::whole;
    if (!sure) what = known.finish(key.data(), in.in, made);
    put(std::uint32_t(what));
    if (what == forge::KnownLevels::Answer::unknown) return true;
    forge::Ready ready;
    std::string why;
    const bool cooked = forge::cook(key.data(), original, what == forge::KnownLevels::Answer::made ? View(made) : in.in, ready, why);
    put(std::uint32_t(cooked));
    if (!cooked) { answer.insert(answer.end(), why.begin(), why.end()); return true; }
    Bytes().swap(made);
    forge::ReadyHeader head{};
    std::memcpy(head.magic, forge::readyMagic, 8);
    std::memcpy(head.key, key.data(), 32);
    head.version = ready.version; head.sourceBytes = ready.sourceBytes;
    head.cpuBytes = std::uint32_t(ready.cpu.size()); head.gpuBytes = std::uint32_t(ready.gpu.size());
    std::vector<forge::data::Block> rows;
    Bytes stored;
    forge::packBlocks(ready.cpu, rows, stored);
    forge::packBlocks(ready.gpu, rows, stored);
    put(head); put(rows); put(stored);
    return true;
}
}

FORGE_API std::int64_t forge_call(std::int32_t what, const std::uint8_t* in, std::uint64_t size, const std::uint8_t** out) {
    if (answer.capacity() > 1u << 20) Bytes().swap(answer);
    answer.clear();
    bool good = false;
    try {
        const View given(in, std::size_t(size));
        switch (what) {
        case 0: put(std::uint32_t(1)); good = true; break; // the version of what is agreed here
        case 1: good = yaz0(given); break;
        case 2: arrays.assign(given.begin(), given.end()); good = true; break;
        case 3: good = packets(given); break;
        case 4: answer.assign(given.begin(), given.end()); good = given.size() % 60 == 0 && forge::finishVertices(answer); break;
        case 5: good = image(given); break;
        case 6: good = known.open(Bytes(given.begin(), given.end())); break;
        case 7: good = finish(given, false); break;
        case 8: good = finish(given, true); break;
        }
    } catch (const std::exception&) { good = false; }
    if (!good) return -1;
    *out = answer.data();
    return std::int64_t(answer.size());
}
