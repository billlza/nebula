#pragma once

#include <string>
#include <utility>
#include <variant>

namespace nebula::rt {

template <typename T, typename E>
struct Result {
  struct Ok {
    T value;
  };
  struct Err {
    E value;
  };

  std::variant<Ok, Err> data;
  bool ok = true;

  Result() = default;
  Result(Ok value) : data(std::move(value)), ok(true) {}
  Result(Err value) : data(std::move(value)), ok(false) {}
};

template <typename E>
struct Result<void, E> {
  struct Ok {};
  struct Err {
    E value;
  };

  std::variant<Ok, Err> data;
  bool ok = true;

  Result() = default;
  Result(Ok value) : data(std::move(value)), ok(true) {}
  Result(Err value) : data(std::move(value)), ok(false) {}
};

template <typename T, typename E>
inline bool result_is_ok(const Result<T, E>& result) {
  return result.ok;
}

template <typename T, typename E>
inline bool result_is_err(const Result<T, E>& result) {
  return !result.ok;
}

template <typename T, typename E>
inline typename Result<T, E>::Ok* result_ok_variant_ptr(Result<T, E>& result) {
  if (!result.ok) return nullptr;
  return std::get_if<typename Result<T, E>::Ok>(&result.data);
}

template <typename T, typename E>
inline const typename Result<T, E>::Ok* result_ok_variant_ptr(const Result<T, E>& result) {
  if (!result.ok) return nullptr;
  return std::get_if<typename Result<T, E>::Ok>(&result.data);
}

template <typename T, typename E>
inline typename Result<T, E>::Err* result_err_variant_ptr(Result<T, E>& result) {
  if (result.ok) return nullptr;
  return std::get_if<typename Result<T, E>::Err>(&result.data);
}

template <typename T, typename E>
inline const typename Result<T, E>::Err* result_err_variant_ptr(const Result<T, E>& result) {
  if (result.ok) return nullptr;
  return std::get_if<typename Result<T, E>::Err>(&result.data);
}

template <typename T, typename E>
inline T* result_ok_ptr(Result<T, E>& result) {
  auto* ok = result_ok_variant_ptr(result);
  return ok == nullptr ? nullptr : &ok->value;
}

template <typename T, typename E>
inline const T* result_ok_ptr(const Result<T, E>& result) {
  auto* ok = result_ok_variant_ptr(result);
  return ok == nullptr ? nullptr : &ok->value;
}

template <typename T, typename E>
inline E* result_err_ptr(Result<T, E>& result) {
  auto* err = result_err_variant_ptr(result);
  return err == nullptr ? nullptr : &err->value;
}

template <typename T, typename E>
inline const E* result_err_ptr(const Result<T, E>& result) {
  auto* err = result_err_variant_ptr(result);
  return err == nullptr ? nullptr : &err->value;
}

template <typename T, typename E>
inline decltype(auto) result_ok_ref(Result<T, E>& result) {
  return (std::get<typename Result<T, E>::Ok>(result.data).value);
}

template <typename T, typename E>
inline decltype(auto) result_ok_ref(const Result<T, E>& result) {
  return (std::get<typename Result<T, E>::Ok>(result.data).value);
}

template <typename T, typename E>
inline decltype(auto) result_ok_move(Result<T, E>& result) {
  return std::move(result_ok_ref(result));
}

template <typename T, typename E>
inline typename Result<T, E>::Ok result_ok_variant_move(Result<T, E>& result) {
  return std::get<typename Result<T, E>::Ok>(std::move(result.data));
}

template <typename E> inline void validate_void_result_ok_variant(const Result<void, E> &result) {
  if (!std::holds_alternative<typename Result<void, E>::Ok>(result.data)) {
    throw std::bad_variant_access{};
  }
}

template <typename E>
inline void result_ok_move(Result<void, E>& result) {
  validate_void_result_ok_variant(result);
}

template <typename E>
inline typename Result<void, E>::Ok result_ok_variant_move(Result<void, E>& result) {
  return std::get<typename Result<void, E>::Ok>(std::move(result.data));
}

template <typename E>
inline void result_ok_ref(Result<void, E>& result) {
  validate_void_result_ok_variant(result);
}

template <typename E>
inline void result_ok_ref(const Result<void, E>& result) {
  validate_void_result_ok_variant(result);
}

template <typename T, typename E>
inline decltype(auto) result_err_ref(Result<T, E>& result) {
  return (std::get<typename Result<T, E>::Err>(result.data).value);
}

template <typename T, typename E>
inline decltype(auto) result_err_ref(const Result<T, E>& result) {
  return (std::get<typename Result<T, E>::Err>(result.data).value);
}

template <typename T, typename E>
inline decltype(auto) result_err_move(Result<T, E>& result) {
  return std::move(result_err_ref(result));
}

template <typename T, typename E>
inline typename Result<T, E>::Err result_err_variant_move(Result<T, E>& result) {
  return std::get<typename Result<T, E>::Err>(std::move(result.data));
}

template <typename E>
inline decltype(auto) result_err_move(Result<void, E>& result) {
  return std::move(std::get<typename Result<void, E>::Err>(result.data).value);
}

template <typename E>
inline typename Result<void, E>::Err result_err_variant_move(Result<void, E>& result) {
  return std::get<typename Result<void, E>::Err>(std::move(result.data));
}

inline Result<void, std::string> ok_void_result() {
  return typename Result<void, std::string>::Ok{};
}

inline Result<void, std::string> err_void_result(std::string message) {
  return typename Result<void, std::string>::Err{std::move(message)};
}

template <typename T>
inline Result<T, std::string> ok_result(T value) {
  return typename Result<T, std::string>::Ok{std::move(value)};
}

template <typename T>
inline Result<T, std::string> err_result(std::string message) {
  return typename Result<T, std::string>::Err{std::move(message)};
}

} // namespace nebula::rt
