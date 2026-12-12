#pragma once

#include <iostream>
#include <string_view>

namespace nebula::experimental::input_hosted::test {

class Context {
public:
  void check(bool condition, std::string_view expression, std::string_view file, int line) {
    if (condition) {
      return;
    }
    ++failures_;
    std::cerr << file << ':' << line << ": check failed: " << expression << '\n';
  }

  [[nodiscard]] int result() const noexcept { return failures_ == 0 ? 0 : 1; }

private:
  int failures_{0};
};

} // namespace nebula::experimental::input_hosted::test

#define UOS_CHECK(context, expression)                                                             \
  (context).check(static_cast<bool>(expression), #expression, __FILE__, __LINE__)
