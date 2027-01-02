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

inline constexpr char vec_bounds_error[] = "vector index out of bounds";

inline bool valid_vec_index(std::int64_t index, std::size_t size) {
  return index >= 0 && std::cmp_less(index, size);
}

template <class T>
inline T vec_get_or(const Vec<T>& v, std::int64_t index, std::type_identity_t<T> fallback) {
  if (!valid_vec_index(index, v.data.size())) return fallback;
  return v.data[static_cast<std::size_t>(index)];
}

// Copy a half-open interval. Check the original signed inputs before
// narrowing to iterator offsets or allocating an output buffer.
template <class T>
inline Result<Vec<T>, std::string> vec_slice(const Vec<T>& v, std::int64_t start, std::int64_t end) {
  if (start < 0 || start > end || std::cmp_greater(end, v.data.size()))
    return err_result<Vec<T>>("invalid vector range");
  using Offset = typename std::vector<T>::difference_type;
  const auto first = v.data.cbegin() + static_cast<Offset>(start);
  const auto last = v.data.cbegin() + static_cast<Offset>(end);
  return ok_result(Vec<T>{std::vector<T>(first, last)});
}

template <class T, class Error = std::string>
inline Result<T, Error> vec_at(const Vec<T>& v, std::int64_t index) {
  using R = Result<T, Error>;
  if (!valid_vec_index(index, v.data.size())) return typename R::Err{vec_bounds_error};
  return typename R::Ok{v.data[static_cast<std::size_t>(index)]};
}

// For at(...)? the error has static storage until the enclosing Err
// constructs its owned String. Successful scalar reads have no String
// destructor, so the optimizer can vectorize a loop bounded by len(v).
template <class T>
inline Result<T, const char*> vec_try_at(const Vec<T>& v, std::int64_t index) {
  return vec_at<T, const char*>(v, index);
}

template <class T>
inline Result<void, std::string> vec_set_at(Vec<T>& v, std::int64_t index,
                                            std::type_identity_t<T> value) {
  if (!valid_vec_index(index, v.data.size())) return err_void_result(vec_bounds_error);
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
