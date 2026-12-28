#pragma once

#include <cerrno>
#include <cstring>
#include <string>
#include <string_view>
#include <unistd.h>

namespace nebula::cli::lease_detail {

class UniqueFd final {
public:
  UniqueFd() = default;
  explicit UniqueFd(int descriptor) : descriptor_(descriptor) {}
  UniqueFd(const UniqueFd &) = delete;
  UniqueFd &operator=(const UniqueFd &) = delete;
  UniqueFd(UniqueFd &&other) noexcept : descriptor_(other.release()) {}
  UniqueFd &operator=(UniqueFd &&other) noexcept {
    if (this != &other)
      reset(other.release());
    return *this;
  }
  ~UniqueFd() { reset(); }

  [[nodiscard]] bool valid() const noexcept { return descriptor_ >= 0; }
  [[nodiscard]] int get() const noexcept { return descriptor_; }
  int release() noexcept {
    const int value = descriptor_;
    descriptor_ = -1;
    return value;
  }
  [[nodiscard]] bool close(std::string &detail, std::string_view operation) {
    if (!valid())
      return true;
    const int descriptor = release();
    if (::close(descriptor) == 0)
      return true;
    if (!detail.empty())
      detail += "; ";
    detail += std::string(operation) + ": " + std::strerror(errno);
    return false;
  }
  void reset(int replacement = -1) noexcept {
    if (valid())
      (void)::close(descriptor_);
    descriptor_ = replacement;
  }

private:
  int descriptor_ = -1;
};

} // namespace nebula::cli::lease_detail
