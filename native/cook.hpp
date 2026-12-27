#pragma once
// A finished bank into the ready model the game reads, in memory (cook_models.cpp of
// Twilight Princess 3D): what the game's own loader leaves of it.
#include <cstdint>
#include <span>
#include <string>
#include <vector>

namespace forge {
struct Ready {
    std::uint32_t version{}, sourceBytes{}; // the layout of the models, the length of the disc's file
    std::vector<std::uint8_t> cpu, gpu;
};
// `key`: the bank's, 32 bytes. `original`: the model's file of the disc; empty for one
// with images of its stage or of another model. False: `why`, of the loader.
bool cook(const std::uint8_t* key, std::span<const std::uint8_t> original, std::span<const std::uint8_t> bank, Ready& out, std::string& why);
}
