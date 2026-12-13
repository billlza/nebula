#include <cstdint>
#include <string>
#include <utility>

using NumberCallback = std::int64_t (*)(std::int64_t);
using TextCallback = std::string (*)(std::string);

NumberCallback native_selector(std::int64_t id) {
  if (id == 1) return [](std::int64_t x) { return x + 1; };
  return [](std::int64_t x) { return x * 2; };
}

std::string native_apply(TextCallback cb, std::string text) {
  return cb(std::move(text));
}

std::string native_identity(std::string text) {
  return text;
}
