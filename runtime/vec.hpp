#pragma once

#include "runtime/result.hpp"

#include <cstddef>
#include <cstdint>
#include <type_traits>
#include <utility>
#include <vector>

namespace nebula::rt {

// Contiguous, growable vector backing std::vec::Vec<T>. The Nebula-level type
// `Vec<T>` is mapped to this template; its operations lower to the free
// functions below.
template <class T>
struct Vec {
  std::vector<T> data;
};

// `value`/`fallback` are in a non-deduced context (std::type_identity_t) so the
// element type T is fixed by the vector alone; a literal argument (e.g. a string
// literal) is then implicitly converted to T instead of forcing a conflicting
// deduction.
template <class T>
inline void vec_push(Vec<T>& v, std::type_identity_t<T> value) {
  v.data.push_back(std::move(value));
}

template <class T>
inline std::int64_t vec_len(const Vec<T>& v) {
  return static_cast<std::int64_t>(v.data.size());
}

template <class T>
inline bool vec_is_empty(const Vec<T>& v) {
  return v.data.empty();
}

inline bool valid_vec_index(std::int64_t index, std::size_t size) {
  return index >= 0 && std::cmp_less(index, size);
}

template <class T>
inline T vec_get_or(const Vec<T>& v, std::int64_t index, std::type_identity_t<T> fallback) {
  if (!valid_vec_index(index, v.data.size())) return fallback;
  return v.data[static_cast<std::size_t>(index)];
}

template <class T>
inline Result<T, std::string> vec_at(const Vec<T>& v, std::int64_t index) {
  if (!valid_vec_index(index, v.data.size())) return err_result<T>("vector index out of bounds");
  return ok_result<T>(v.data[static_cast<std::size_t>(index)]);
}

template <class T>
inline Result<void, std::string> vec_set_at(Vec<T>& v, std::int64_t index,
                                            std::type_identity_t<T> value) {
  if (!valid_vec_index(index, v.data.size())) return err_void_result("vector index out of bounds");
  v.data[static_cast<std::size_t>(index)] = std::move(value);
  return ok_void_result();
}

template <class T>
inline Result<T, std::string> vec_pop(Vec<T>& v) {
  if (v.data.empty()) return err_result<T>("cannot pop an empty vector");
  // Materialize T before removal, even for a packed vector<bool> proxy.
  auto result = ok_result<T>(std::move(v.data.back()));
  v.data.pop_back();
  return result;
}

} // namespace nebula::rt
