// See cook.hpp. ModelCook is the converter's own (model_cook.hpp), and reads the bank
// twice, through the loader and by itself: from memory both times (memory_file.hpp).
#include "cook.hpp"
#define ifstream forgeStream
#include "model_cook.hpp"
#undef ifstream

// The stubs read a program's first byte only.
#define BLOB(name, type) \
    alignas(4) extern const unsigned char name[] = {type}; \
    extern const unsigned int name##_size = 1;
BLOB(native_scene_shader, 0)
BLOB(native_short_rigid_shader, 1)
BLOB(native_scene_uv_shader, 2)
BLOB(native_short_rigid_uv_shader, 3)
BLOB(native_points_projective_shader, 4)
BLOB(native_fast_rigid_projective_shader, 5)
BLOB(native_billboard_shader, 6)

namespace {
using namespace dusk::pica;
std::vector<std::uint8_t> bytesOf(const std::vector<std::byte>& from) {
    const auto* p = reinterpret_cast<const std::uint8_t*>(from.data());
    return {p, p + from.size()};
}
}

bool forge::cook(const std::uint8_t* key, std::span<const std::uint8_t> original, std::span<const std::uint8_t> bank, Ready& out, std::string& why) {
    why.clear();
    if (bank.size() < 128) { why = "not a pack"; return false; }
    if (!cooked::flagsInPlace()) { why = "bit-fields in another order than the console's"; return false; }
    SourceIdentity source;
    if (original.empty()) {
        std::memcpy(source.sha256.data(), key, 32);
        std::memcpy(&source.bytes, bank.data() + 16, 4); // the original file's length
    } else if (!identifySource(std::as_bytes(original), source) || std::memcmp(source.sha256.data(), key, 32)) { why = "another model"; return false; }
    bankFile = {bank.data(), bank.size(), 0};
    bool good = false;
    try {
        ModelCook model;
        model.load("banks", source);
        const auto parts = model.parts();
        out.version = cooked::version; out.sourceBytes = std::uint32_t(source.bytes);
        out.cpu = bytesOf(parts.cpu); out.gpu = bytesOf(parts.gpu);
        good = true;
    } catch (const ModelCook::Refused& refusal) { why = refusal.what(); }
    bankFile = {};
    return good;
}
