#pragma once
// The game's loader reads a bank by the name of its file, and looks for a dozen files
// of tests beside it. Here the bank is in memory and there is no other file: this comes
// before every source of the loader (-include) and takes the place of the C files there.
// The library's own headers come first: theirs stay the real ones.
#include <algorithm>
#include <array>
#include <atomic>
#include <bit>
#include <cerrno>
#include <cmath>
#include <condition_variable>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <functional>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <span>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <unordered_map>
#include <vector>

namespace forge {
struct MemoryFile { const unsigned char* data; std::size_t size, at; };
// The bank whose turn it is; anything else is not there.
inline MemoryFile bankFile{};
}
namespace std {
inline FILE* forgeOpen(const char* path, const char* mode) {
    const auto length = strlen(path);
    if (!forge::bankFile.data || mode[0] != 'r' || length < 4 || strcmp(path + length - 4, ".dna")) { errno = ENOENT; return nullptr; }
    forge::bankFile.at = 0;
    return reinterpret_cast<FILE*>(&forge::bankFile);
}
inline forge::MemoryFile& forgeFile(FILE* f) { return *reinterpret_cast<forge::MemoryFile*>(f); }
inline size_t forgeRead(void* to, size_t size, size_t count, FILE* f) {
    auto& m = forgeFile(f);
    const auto n = min(size * count, m.size - m.at);
    if (n) memcpy(to, m.data + m.at, n);
    m.at += n;
    return size ? n / size : 0;
}
inline int forgeByte(FILE* f) { auto& m = forgeFile(f); return m.at < m.size ? m.data[m.at++] : EOF; }
inline int forgeSeek(FILE* f, long to, int from) {
    auto& m = forgeFile(f);
    const long at = (from == SEEK_SET ? 0 : from == SEEK_CUR ? long(m.at) : long(m.size)) + to;
    if (at < 0 || size_t(at) > m.size) return -1;
    m.at = size_t(at);
    return 0;
}
inline long forgeTell(FILE* f) { return long(forgeFile(f).at); }
inline int forgeError(FILE*) { return 0; }
inline int forgeClose(FILE*) { return 0; }
class forgeStream { // as much of an ifstream as model_cook.hpp takes
    bool good;
public:
    template <class Mode> forgeStream(const string&, Mode) : good(forge::bankFile.data) {}
    explicit operator bool() const { return good; }
    size_t tellg() const { return forge::bankFile.size; }
    forgeStream& seekg(size_t at) { forge::bankFile.at = at; return *this; }
    forgeStream& read(char* to, streamsize count) { good = good && forgeRead(to, 1, size_t(count), reinterpret_cast<FILE*>(&forge::bankFile)) == size_t(count); return *this; }
};
}
#define fopen forgeOpen
#define fread forgeRead
#define fgetc forgeByte
#define fseek forgeSeek
#define ftell forgeTell
#define ferror forgeError
#define fclose forgeClose
