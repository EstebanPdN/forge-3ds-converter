#pragma once
// The blocks of data.twilight (runtime/data_file.hpp), made in one place for whoever
// makes them: the library, a model at a time, and the writer, the files of the disc.
#include "runtime/data_file.hpp"
#include <algorithm>
#include <cstdint>
#include <cstring>
#include <lz4hc.h>
#include <memory>
#include <span>
#include <stdexcept>
#include <vector>

namespace forge {
namespace data = dusk::native::data;
// Of twelve levels. The last one takes twice as long for a file 0.3 % smaller.
#if !defined(FORGE_LZ4_LEVEL)
#define FORGE_LZ4_LEVEL 12
#endif
constexpr std::uint32_t words(std::uint32_t bytes) { return (bytes + 3) & ~3u; }
constexpr std::uint32_t blockCount(std::size_t raw) { return std::uint32_t((raw + data::blockBytes - 1) / data::blockBytes); }

// Adds `raw`, one block's bytes, to `stored`, and its row.
inline void packBlock(const std::uint8_t* raw, std::uint32_t bytes, std::vector<data::Block>& rows, std::vector<std::uint8_t>& stored) {
    thread_local const auto state = std::make_unique<std::uint64_t[]>(std::size_t(LZ4_sizeofStateHC()) / 8 + 1);
    const std::size_t at = stored.size();
    // Under 5 % smaller, copying the plain bytes is quicker than decoding: little more room
    // than that, for it stops where it runs out (and a few bytes early).
    const auto most = std::uint32_t(std::uint64_t(bytes) * 95 / 100), room = most + 64;
    stored.resize(at + words(std::max(room, bytes)));
    const int size = LZ4_compress_HC_extStateHC(state.get(), reinterpret_cast<const char*>(raw), reinterpret_cast<char*>(&stored[at]), int(bytes), int(room), FORGE_LZ4_LEVEL);
    const bool keep = size <= 0 || std::uint32_t(size) > most;
    const std::uint32_t count = keep ? bytes : std::uint32_t(size);
    if (keep) std::memcpy(&stored[at], raw, bytes);
    rows.push_back({count | (keep ? data::Block::kept : 0), data::sumOf(&stored[at], count)});
    stored.resize(at + count);
    stored.resize(at + words(count)); // zeros
}
inline void packBlocks(std::span<const std::uint8_t> raw, std::vector<data::Block>& rows, std::vector<std::uint8_t>& stored) {
    for (std::size_t at = 0; at < raw.size(); at += data::blockBytes) packBlock(&raw[at], std::uint32_t(std::min<std::size_t>(data::blockBytes, raw.size() - at)), rows, stored);
}

// A ready model on its way to data.twilight: this, the rows of both parts, their blocks.
struct ReadyHeader {
    char magic[8];
    std::uint8_t key[32];
    std::uint32_t version, sourceBytes, cpuBytes, gpuBytes; // decoded ones, but for the first
};
static_assert(sizeof(ReadyHeader) == 56);
inline constexpr char readyMagic[8]{'F', 'O', 'R', 'G', 'E', 'R', 'M', '1'};
}
