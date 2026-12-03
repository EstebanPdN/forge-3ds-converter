// Reads a finished zelda.lod back with the DuskLight runtime's own reader
// (model_lod_store.cpp): the header, index and trailer checks of
// ModelLodStore::open, then every record found by its key, read and parsed
// with every bound checked (ModelLodRecord::parse). Prints one JSON line.
//   model_lod_check zelda.lod
#include "dusklight/Source/platforms/3ds/runtime/model_lod_store.hpp"
#include <cstdio>
#include <vector>

using namespace dusk::native;

namespace {
std::uint64_t le(const std::uint8_t* p, unsigned bytes) {
    std::uint64_t v = 0;
    for (unsigned i = 0; i < bytes; ++i) v |= std::uint64_t(p[i]) << (8 * i);
    return v;
}
int fail(const char* message) {
    std::printf("{\"ok\": false, \"error\": \"%s\"}\n", message);
    return 1;
}
}  // namespace

int main(int argc, char** argv) {
    if (argc != 2) return fail("usage: model_lod_check zelda.lod");
    ModelLodStore store;
    const auto status = store.open(argv[1]);
    if (status != ModelLodStore::Status::ready) return fail(ModelLodStore::statusText(status));
    // The keys, in index order (the reader keeps the index private).
    std::FILE* f = std::fopen(argv[1], "rb");
    if (!f) return fail("cannot reopen the store");
    std::vector<std::uint8_t> index(store.indexBytes());
    const bool read = std::fseek(f, long(modelLodHeaderBytes), SEEK_SET) == 0 &&
                      std::fread(index.data(), 1, index.size(), f) == index.size();
    std::fclose(f);
    if (!read) return fail("cannot read the index");
    std::uint64_t shapes = 0, batches = 0, recordBytes = 0;
    std::vector<std::uint8_t> record;
    for (std::uint32_t i = 0; i < store.models(); ++i) {
        const std::uint64_t key = le(index.data() + std::size_t(i) * modelLodIndexBytes, 8);
        ModelLodEntry entry;
        if (!store.find(key, entry)) return fail("a key of the index is not found");
        if (entry.bytes > store.largestRecord()) return fail("a record is larger than the header says");
        record.assign(entry.bytes, 0);
        if (!store.read(entry, record.data(), record.size())) return fail("a record cannot be read");
        ModelLodRecord parsed;
        if (!parsed.parse(std::span<const std::uint8_t>(record.data(), record.size()), store.formatVersion()))
            return fail("a record does not parse");
        shapes += parsed.shapes();
        batches += parsed.batches();
        recordBytes += entry.bytes;
    }
    std::printf("{\"ok\": true, \"format\": %u, \"models\": %u, \"shapes\": %llu, \"batches\": %llu, \"record_bytes\": %llu}\n",
                unsigned(store.formatVersion()), unsigned(store.models()), (unsigned long long)shapes,
                (unsigned long long)batches, (unsigned long long)recordBytes);
    return 0;
}
