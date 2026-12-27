// Makes data.twilight from the player's own disc and the models that the library packed.
// Its plan, its look at the disc, the order of the file and the comparison of all of it
// with the disc are those of data_twilight.cpp of Twilight Princess 3D, compiled in as
// they are; only the writing is another: no piece is loaded to know its length, no more
// than so many bytes are in memory at a time, and the models come packed.
//
//   data_twilight build PLAN OUT THREADS MEMORY   writes OUT, the same for any THREADS and any MEMORY (MiB)
//   data_twilight check PLAN FILE THREADS         reads all of FILE as the game does and compares it with the disc
//   data_twilight verify FILE                     reads all of FILE again, with the sum of each block, and prints the
//                                                 SHA-256 of its head and index, which name every block by its sum
#include "part_stream.hpp"
#define ifstream forgePart
#define main data_twilight_main
#if defined(__EMSCRIPTEN__)
#define thread forgeThread
#endif
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wreturn-type" // its main() is no main here
#include "data_twilight.cpp"
#pragma clang diagnostic pop
#undef main
#undef ifstream
#undef thread
#include "sha256.hpp"

namespace {
struct Row { u32 entry{}, raw{}; bool blocks{}; std::vector<data::Block> rows; Bytes stored; std::vector<u32> sums; };
struct Made { std::vector<Row> rows; std::array<std::uint8_t, 32> sha{}; };
struct Task { u64 cost{}; std::string label; std::function<Made()> make; const DiscFile* stream{}; bool twin{}; };

// Makes the tasks on every thread and uses them here in their order, with at most `room`
// bytes of them made and not used yet.
void inOrder(const std::vector<Task>& tasks, u64 room, const std::function<void(std::size_t, Made)>& use) {
#if defined(__EMSCRIPTEN__)
    (void)room;
    for (std::size_t i = 0; i < tasks.size(); ++i) use(i, tasks[i].make());
#else
    std::mutex lock;
    std::condition_variable change;
    std::map<std::size_t, Made> made;
    std::size_t next = 0;
    u64 held = 0;
    std::string failure;
    std::vector<std::thread> threads;
    for (unsigned n = 0; n < threadLimit; ++n) threads.emplace_back([&] {
        std::unique_lock hold(lock);
        for (;;) {
            change.wait(hold, [&] { return !failure.empty() || next == tasks.size() || !held || held + tasks[next].cost <= room; });
            if (!failure.empty() || next == tasks.size()) return;
            const auto i = next++;
            held += tasks[i].cost;
            hold.unlock();
            Made result;
            std::string wrong;
            try { result = tasks[i].make(); } catch (const std::exception& error) { wrong = error.what(); if (wrong.empty()) wrong = "stopped"; }
            hold.lock();
            if (!wrong.empty() && failure.empty()) failure = wrong;
            made.emplace(i, std::move(result));
            change.notify_all();
        }
    });
    const auto end = [&](const std::string& why) {
        { std::lock_guard hold(lock); if (failure.empty()) failure = why; }
        change.notify_all();
        for (auto& t : threads) t.join();
    };
    for (std::size_t i = 0; i < tasks.size(); ++i) {
        Made one;
        {
            std::unique_lock hold(lock);
            change.wait(hold, [&] { return !failure.empty() || made.count(i); });
            if (!failure.empty()) { const auto why = failure; hold.unlock(); end(why); stop(why); }
            one = std::move(made.at(i));
            made.erase(i);
        }
        try { use(i, std::move(one)); } catch (...) { end("stopped"); throw; }
        { std::lock_guard hold(lock); held -= tasks[i].cost; }
        change.notify_all();
    }
    for (auto& t : threads) t.join();
#endif
}

// The bytes of the disc from `at` on, a part at a time.
template <class Each> void discParts(const DiscImage& disc, u64 at, u64 count, Each each) {
    std::ifstream in(disc.path, std::ios::binary);
    in.seekg(std::streamoff(at));
    Bytes part(std::min<u64>(count, 8 * data::blockBytes));
    while (count) {
        const auto n = std::size_t(std::min<u64>(count, part.size()));
        if (!in.read(reinterpret_cast<char*>(part.data()), std::streamsize(n))) stop("the disc image ends early");
        each(std::span<const unsigned char>(part.data(), n));
        count -= n;
    }
}

void write(const Plan& plan, const std::string& path, u64 room) {
    std::map<std::string, forge::ReadyHeader> heads;
    Plan loose = plan; // what the version is asked of by opening it
    for (const auto& [sha, model] : plan.models) {
        std::string file;
        unsigned part;
        if (!forge::partName(model.cpu, file, part)) continue;
        const auto head = forge::readPacked(file, true).head;
        if (head.version != dusk::pica::cooked::version) stop("a model of another version: " + file);
        if (std::memcmp(head.key, sha.data(), 32) || head.sourceBytes != model.bytes) stop("another model: " + file);
        heads.emplace(file, head);
        loose.models.at(sha).cpu.clear();
    }
    requireOneVersion(loose);
    const DiscImage disc(plan.iso);
    auto known = survey(disc, plan);
    const auto layout = layoutOf(disc, plan, known);
    std::cout << disc.files.size() << " disc files, " << known.table.models.size() << " models, " << known.table.variants.size() << " variants\n";

    std::map<u32, const DiscFile*> discFiles;
    for (const auto& f : disc.files) discFiles.emplace(f.row, &f);
    std::map<u32, std::string> files; // by entry, what comes from a file of its own
    for (const auto& [sha, model] : plan.models) if (!model.cpu.empty()) {
        const u32 first = known.table.models[known.table.numberOf(sha)].entry;
        files[first] = model.cpu; files[first + 1] = model.gpu;
    }
    for (const auto& name : layout.names) for (const auto& [text, file] : plan.banks) if (text == name.text.data()) files[name.entry] = file;
    // The index goes first and depends on the decoded lengths only, which nothing has to be decoded for.
    std::vector<u32> sizes(layout.pieces.size());
    std::map<u32, unsigned> lengths;
    for (std::size_t i = 0; i < sizes.size(); ++i) {
        const auto entry = layout.pieces[i].entry;
        if (const auto f = discFiles.find(entry); f != discFiles.end()) {
            const auto& file = *f->second;
            sizes[i] = unused(file.path) ? 0 : file.bytes;
            if (ends(file.path, ".arc") && file.bytes >= 16) if (const auto head = disc.read(file.offset, 16); !std::memcmp(head.data(), "Yaz0", 4)) sizes[i] = be32(head.data() + 4);
            if (sizes[i]) ++lengths[sizes[i]];
            continue;
        }
        std::string file;
        unsigned part;
        if (forge::partName(files.at(entry), file, part)) sizes[i] = part ? heads.at(file).gpuBytes : heads.at(file).cpuBytes;
        else sizes[i] = u32(std::ifstream(files.at(entry), std::ios::binary | std::ios::ate).tellg());
    }
    u32 rows = 0, plain = 0;
    u64 all = 0;
    for (std::size_t i = 0; i < sizes.size(); ++i) { (layout.pieces[i].blocks ? rows : plain) += blockCount(sizes[i]); all += sizes[i]; }
    auto table = disc.table;
    const u64 indexBytes = words(layout.entries * sizeof(data::Entry)) + u64(rows) * sizeof(data::Block) + words(u32(table.size())) +
        known.table.models.size() * sizeof(data::Model) + known.table.variants.size() * sizeof(data::Variant) + layout.names.size() * sizeof(data::Name) +
        u64(plain) * sizeof(u32);
    u64 at = (data::sectorBytes + indexBytes + data::sectorBytes - 1) / data::sectorBytes * data::sectorBytes;
    const Bytes gap(at, 0);

    std::vector<Task> tasks;
    for (std::size_t i = 0; i < sizes.size(); ++i) {
        const auto& piece = layout.pieces[i];
        Task task{u64(sizes[i]) * 2, piece.label, {}};
        const auto f = discFiles.find(piece.entry);
        task.twin = f != discFiles.end() && sizes[i] && lengths[sizes[i]] > 1; // one of its length may be the same
        std::string file;
        unsigned part;
        if (!piece.blocks) {
            task.stream = f->second;
            task.cost = 0;
            task.make = [&disc, &piece, file = f->second, twin = task.twin, size = sizes[i]] {
                Made out;
                out.rows.push_back({piece.entry, size, false, {}, {}, {}});
                if (twin) { forge::Sha256 sum; discParts(disc, file->offset, size, [&](auto bytes) { sum.add(bytes); }); out.sha = sum.finish(); }
                return out;
            };
        } else if (f == discFiles.end() && forge::partName(files.at(piece.entry), file, part)) {
            // Both parts of a model, which stand one after the other.
            if (part || i + 1 == sizes.size() || layout.pieces[i + 1].entry != piece.entry + 1) stop("the parts of a model lie apart");
            task.cost = u64(sizes[i]) + sizes[i + 1];
            task.make = [file, entry = piece.entry] {
                auto model = forge::readPacked(file);
                Made out;
                for (unsigned n = 0; n < 2; ++n) out.rows.push_back({entry + n, model.part[n].raw, true, std::move(model.part[n].rows), std::move(model.part[n].stored), {}});
                return out;
            };
            ++i;
        } else task.make = [&piece, twin = task.twin, size = sizes[i]] {
            const auto bytes = piece.load();
            if (bytes.size() != size) stop("a source changed while it was read");
            Made out;
            out.rows.push_back({piece.entry, size, true, {}, {}, {}});
            if (twin) out.sha = forge::sha256(bytes);
            forge::packBlocks(bytes, out.rows[0].rows, out.rows[0].stored);
            return out;
        };
        tasks.push_back(std::move(task));
    }

    std::vector<data::Entry> entries(layout.entries, data::Entry{0, 0, 0, data::none});
    std::vector<data::Block> blocks;
    blocks.reserve(rows);
    std::vector<std::vector<u32>> sums(layout.entries); // of what is stored as it is
    std::FILE* out = std::fopen(path.c_str(), "wb");
    if (!out) stop("cannot write " + path);
    const auto put = [&](const void* bytes, std::size_t count) { if (count && std::fwrite(bytes, 1, count, out) != count) stop("cannot write " + path); };
    put(gap.data(), gap.size());
    struct Total { u64 raw{}, stored{}; u32 count{}; };
    std::map<std::string, Total> totals;
    std::map<std::array<std::uint8_t, 32>, data::Entry> written; // disc files: some repeat another
    u64 through = 0;
    unsigned told = ~0u;
    inOrder(tasks, room, [&](std::size_t i, Made made) {
        const auto& task = tasks[i];
        auto* same = task.twin ? &written[made.sha] : nullptr;
        for (auto& row : made.rows) {
            auto& entry = entries[row.entry];
            auto& total = totals[task.label];
            ++total.count; total.raw += row.raw; through += row.raw;
            const bool again = same && same->raw;
            if (again && (same->blocks == data::none) == row.blocks) stop("a file is stored in two ways: entry " + std::to_string(row.entry));
            if (row.blocks) {
                if (again) { entry = *same; continue; }
                entry = {u32(at), row.raw, u32(row.stored.size()), u32(blocks.size())}; // an empty one has its place and no blocks
                blocks.insert(blocks.end(), row.rows.begin(), row.rows.end());
                put(row.stored.data(), row.stored.size());
            } else {
                // Read as it is, in requests that should start on a sector.
                if (!again) {
                    if (row.raw) { const auto lead = std::size_t(-at % data::sectorBytes); put(gap.data(), lead); at += lead; }
                    entry = {u32(row.raw ? at : 0), row.raw, row.raw, data::none};
                } else entry = *same;
                discParts(disc, task.stream->offset, row.raw, [&](auto bytes) {
                    for (std::size_t b = 0; b < bytes.size(); b += data::blockBytes) sums[row.entry].push_back(data::sumOf(&bytes[b], std::min<std::size_t>(data::blockBytes, bytes.size() - b)));
                    if (!again) put(bytes.data(), bytes.size());
                });
                if (again) continue;
            }
            if (same) *same = entry;
            at += entry.stored; total.stored += entry.stored;
            if (at >= (1ull << 32) - (1u << 20)) stop("the file would pass 4 GB");
        }
        if (const auto percent = unsigned(through * 100 / std::max<u64>(all, 1)); percent != told) std::cout << "progress " << (told = percent) << '\n' << std::flush;
    });
    for (const auto& f : disc.files) {
        putBe32(table.data() + f.row * 12 + 4, f.row);
        putBe32(table.data() + f.row * 12 + 8, entries[f.row].raw);
    }
    data::Header header{};
    Bytes index;
    append(index, header.entries, entries);
    append(index, header.blocks, blocks);
    append(index, header.disc, table);
    append(index, header.models, known.table.models);
    append(index, header.variants, known.table.variants);
    append(index, header.names, layout.names);
    std::vector<u32> every;
    for (const auto& own : sums) every.insert(every.end(), own.begin(), own.end());
    append(index, header.sums, every);
    if (index.size() > gap.size() - data::sectorBytes) stop("the index outgrew its room");
    header.magic = data::magic; header.version = data::fileVersion; header.modelVersion = plan.modelVersion;
    header.fileBytes = u32(at); header.indexOffset = data::sectorBytes; header.indexBytes = u32(index.size());
    header.indexSum = data::sumOf(index.data(), index.size()); header.blockSize = data::blockBytes;
    header.discHeader = disc.header;
    header.sum = data::sumOf(&header, sizeof header - 4);
    std::fseek(out, 0, SEEK_SET);
    put(&header, sizeof header);
    put(index.data(), index.size());
    if (std::fclose(out)) stop("cannot write " + path);
    for (const auto& [label, t] : totals)
        std::printf("%-22s %5u files %9.2f MB -> %8.2f MB\n", label.c_str(), t.count, double(t.raw) / 1e6, double(t.stored) / 1e6);
    std::printf("index %zu bytes (%zu entries, %zu blocks, %zu sums of files stored as they are), file %llu bytes\n", index.size(), entries.size(), blocks.size(),
                every.size(), static_cast<unsigned long long>(at));
}

// All of the file against its own sums, and the SHA-256 of what holds them.
void verify(const std::string& path) {
    std::ifstream in(path, std::ios::binary | std::ios::ate);
    if (!in) stop("cannot open " + path);
    const auto size = u64(in.tellg());
    data::Header head;
    if (!in.seekg(0).read(reinterpret_cast<char*>(&head), sizeof head) || head.magic != data::magic || head.version != data::fileVersion ||
        head.sum != data::sumOf(&head, sizeof head - 4) || head.fileBytes != size || head.blockSize != data::blockBytes || head.indexOffset != sizeof head ||
        head.indexBytes > size - sizeof head) stop("the head of the file is damaged");
    Bytes index(head.indexBytes);
    if (!in.read(reinterpret_cast<char*>(index.data()), std::streamsize(index.size())) || head.indexSum != data::sumOf(index.data(), index.size())) stop("the index of the file is damaged");
    const auto rows = [&]<class T>(const data::Header::Table& at, T) {
        std::vector<T> out(at.count);
        if (at.offset > index.size() || out.size() * sizeof(T) > index.size() - at.offset) stop("the index of the file is damaged");
        std::memcpy(out.data(), index.data() + at.offset, out.size() * sizeof(T));
        return out;
    };
    const auto entries = rows(head.entries, data::Entry{});
    const auto blocks = rows(head.blocks, data::Block{});
    const auto sums = rows(head.sums, u32{});
    Bytes stored(data::blockBytes);
    std::size_t sum = 0;
    u64 done = 0;
    unsigned told = ~0u;
    const auto same = [&](u32 bytes, u32 wanted, std::size_t entry) {
        if (bytes > stored.size() || !in.read(reinterpret_cast<char*>(stored.data()), std::streamsize(bytes)) || data::sumOf(stored.data(), bytes) != wanted)
            stop("entry " + std::to_string(entry) + " of the file is damaged");
        done += bytes;
        if (const auto percent = unsigned(done * 100 / size); percent != told) std::cout << "progress " << (told = percent) << '\n' << std::flush;
    };
    for (std::size_t n = 0; n < entries.size(); ++n) {
        const auto& e = entries[n];
        in.seekg(std::streamoff(e.offset));
        if (e.blocks == data::none) {
            for (u32 left = e.raw; left; ) { const u32 count = std::min(left, data::blockBytes); if (sum == sums.size()) stop("the sums of the file"); same(count, sums[sum++], n); left -= count; }
            continue;
        }
        if (u64(e.blocks) + blockCount(e.raw) > blocks.size()) stop("the blocks of the file");
        for (u32 b = 0; b < blockCount(e.raw); ++b) {
            const auto& block = blocks[e.blocks + b];
            same(block.stored(), block.sum, n);
            in.seekg(words(block.stored()) - block.stored(), std::ios::cur);
        }
    }
    if (sum != sums.size()) stop("the sums of the file");
    forge::Sha256 name;
    name.add({reinterpret_cast<const std::uint8_t*>(&head), sizeof head});
    name.add(index);
    std::cout << "verified " << hex(name.finish()) << ' ' << size << '\n';
}
}

int main(int argc, char** argv) {
    try {
        const std::string mode = argc > 1 ? argv[1] : "";
        if (mode == "build" && argc == 6) { threadLimit = unsigned(std::max(1, std::atoi(argv[4]))); write(planFrom(argv[2]), argv[3], u64(std::max(1, std::atoi(argv[5]))) << 20); }
        else if (mode == "check" && argc == 5) { threadLimit = unsigned(std::max(1, std::atoi(argv[4]))); check(planFrom(argv[2]), argv[3]); }
        else if (mode == "verify" && argc == 3) verify(argv[2]);
        else { std::cerr << "usage: data_twilight build PLAN FILE THREADS MEMORY | check PLAN FILE THREADS | verify FILE\n"; return 2; }
    } catch (const std::exception& error) {
        std::cerr << "data_twilight: " << error.what() << '\n';
        return 1;
    }
}
