#pragma once
// data_twilight.cpp of Twilight Princess 3D reads the two parts of a ready model as two
// files. Here both are in one, packed already (blocks.hpp): "FILE|cpu" and "FILE|gpu"
// name them in a plan, and this takes the place of its std::ifstream, so that it reads
// them, and compares them, as if they lay there.
#include "blocks.hpp"
#include <algorithm>
#include <atomic>
#include <condition_variable>
#include <cstdio>
#include <cstring>
#include <fstream>
#include <functional>
#include <iostream>
#include <istream>
#include <lz4.h>
#include <map>
#include <memory>
#include <mutex>
#include <random>
#include <set>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <vector>

namespace forge {
// One part of a packed model as it lies in its file.
struct PackedPart { std::uint32_t raw{}; std::vector<data::Block> rows; std::vector<std::uint8_t> stored; };
struct PackedModel { ReadyHeader head{}; PackedPart part[2]; };
inline bool partName(const std::string& name, std::string& file, unsigned& part) {
    if (name.size() < 5 || name[name.size() - 4] != '|') return false;
    file = name.substr(0, name.size() - 4);
    part = name.back() == 'u' && name[name.size() - 3] == 'g';
    return true;
}
inline PackedModel readPacked(const std::string& file, bool headOnly = false) {
    PackedModel out;
    std::ifstream in(file, std::ios::binary | std::ios::ate);
    const auto damaged = [&]() -> void { throw std::runtime_error("damaged model: " + file); };
    if (!in) throw std::runtime_error("cannot open " + file);
    const auto size = std::uint64_t(in.tellg());
    if (size < sizeof out.head || !in.seekg(0).read(reinterpret_cast<char*>(&out.head), sizeof out.head) || std::memcmp(out.head.magic, readyMagic, 8)) damaged();
    out.part[0].raw = out.head.cpuBytes; out.part[1].raw = out.head.gpuBytes;
    if (headOnly) return out;
    std::uint64_t at = sizeof out.head;
    for (auto& p : out.part) {
        p.rows.resize(blockCount(p.raw));
        at += p.rows.size() * sizeof(data::Block);
        if (at > size || !in.read(reinterpret_cast<char*>(p.rows.data()), std::streamsize(p.rows.size() * sizeof(data::Block)))) damaged();
    }
    for (auto& p : out.part) {
        std::uint64_t count = 0;
        std::uint32_t left = p.raw;
        for (const auto& row : p.rows) {
            const auto want = std::min(left, data::blockBytes);
            if (!row.stored() || row.stored() > want || ((row.size & data::Block::kept) && row.stored() != want)) damaged();
            count += words(row.stored());
            left -= want;
        }
        at += count;
        if (at > size) damaged();
        p.stored.resize(std::size_t(count));
        if (!in.read(reinterpret_cast<char*>(p.stored.data()), std::streamsize(count))) damaged();
    }
    if (at != size) damaged();
    return out;
}
inline std::string unpacked(const PackedPart& p) {
    std::string out(p.raw, '\0');
    std::size_t at = 0, from = 0;
    for (const auto& row : p.rows) {
        const auto want = int(std::min<std::size_t>(data::blockBytes, out.size() - at));
        const auto* stored = reinterpret_cast<const char*>(p.stored.data() + from);
        if (row.size & data::Block::kept) std::memcpy(&out[at], stored, std::size_t(want));
        else if (LZ4_decompress_safe(stored, &out[at], int(row.stored()), want) != want) throw std::runtime_error("damaged block of a model");
        at += std::size_t(want); from += words(row.stored());
    }
    return out;
}
}
namespace std {
class forgePart : public istream {
    filebuf file;
    stringbuf memory;
public:
    explicit forgePart(const string& path, ios_base::openmode mode = ios_base::in) : istream(nullptr) {
        string name;
        unsigned part = 0;
        if (forge::partName(path, name, part)) {
            memory = stringbuf(forge::unpacked(forge::readPacked(name).part[part]), ios_base::in | (mode & ios_base::ate));
            rdbuf(&memory);
            if (mode & ios_base::ate) seekg(0, ios_base::end);
        } else if (file.open(path, mode | ios_base::in)) rdbuf(&file);
        else { rdbuf(&file); setstate(ios_base::failbit); }
    }
};
#if defined(__EMSCRIPTEN__)
class forgeThread { // one after another
public:
    template <class Work> explicit forgeThread(Work work) { work(); }
    void join() {}
};
#endif
}
