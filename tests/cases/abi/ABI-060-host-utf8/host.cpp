#include "provider.h"

#include <cstdio>
#include <string>
#include <string_view>

using View = nbl_host_utf8_view_v1;
using Result = nbl_host_utf8_result_v1;
#define CHECK(expr)                                                                                \
  do {                                                                                             \
    if (!(expr)) {                                                                                 \
      std::fprintf(stderr, "line %d failed: %s\n", __LINE__, #expr);                               \
      return 1;                                                                                    \
    }                                                                                              \
  } while (false)

static bool empty(const Result &value) {
  return !value.owner && !value.release && !value.view.data && !value.view.size;
}

static std::string_view read(const Result &value) {
  return {value.view.data, static_cast<std::size_t>(value.view.size)};
}

int main() {
  Probe state{};
  const auto provider = labels(&state);
  const auto format = nbl_dispatch_text_text_format_v1;
  const auto check = nbl_dispatch_text_text_check_v1;
  const auto known = nbl_dispatch_text_text_known_v1;
  const auto pick = nbl_dispatch_text_text_pick_v1;
  const auto binary = nbl_dispatch_text_text_binary_v1;

  Result first{}, next{};
  bool accepted = true;
  const View none{};
  const View bad[] = {{"\x80", 1},         {"\xc0\x80", 2},         {"\xe2\x82", 2},
                      {"\xed\xa0\x80", 3}, {"\xf4\x90\x80\x80", 4}, {"A\0\xff", 3}};
  for (const auto input : bad) {
    CHECK(check(&provider, input, &accepted) == NBL_HOST_INVALID_UTF8);
    CHECK(format(&provider, none, 0, input, &first) == NBL_HOST_INVALID_UTF8);
  }
  CHECK(check(&provider, {nullptr, 1}, &accepted) == NBL_HOST_INVALID_ARGUMENT);
  CHECK(check(&provider, {"x", UINT64_MAX}, &accepted) == NBL_HOST_UTF8_TOO_LONG);
  CHECK(check(&provider, {"x", NBL_HOST_UTF8_LIMIT + 1}, &accepted) == NBL_HOST_UTF8_TOO_LONG);
  CHECK(format(&provider, none, 0, none, nullptr) == NBL_HOST_INVALID_ARGUMENT);
  CHECK(accepted && empty(first) && !state.retained && !state.released);

  state.refuse = true;
  CHECK(format(&provider, none, 0, none, &first) == NBL_HOST_RETAIN_FAILED);
  CHECK(state.retained == 1 && !state.released && !state.transforms && empty(first));
  state.refuse = false;

  char input[] = "alpha\0\xe9\x9b\xaa";
  constexpr char suffix[] = "\xf0\x9f\x8c\x8c-0123456789abcdef0123456789abcdef";
  const auto expected = std::string(input, sizeof(input) - 1) + suffix;
  state.change = input;
  CHECK(format(&provider, {input, sizeof(input) - 1}, 0, {suffix, sizeof(suffix) - 1}, &first) ==
        NBL_HOST_OK);
  CHECK(input[0] == '!' && state.transforms == 1 && state.saves == 1 && state.released == 1);
  CHECK(first.owner && first.release && read(first) == expected);
  CHECK(std::string_view(state.saved, state.saved_size) == expected);
  state.change = nullptr;
  CHECK(format(&provider, none, 0, none, &first) == NBL_HOST_INVALID_ARGUMENT);
  CHECK(read(first) == expected && state.retained == 2);

  CHECK(format(&provider, none, 7, none, &next) == NBL_HOST_OK);
  CHECK(next.owner && next.release && read(next).empty() && state.saves == 2);
  nbl_host_utf8_drop_v1(&next);
  nbl_host_utf8_drop_v1(&next);
  CHECK(empty(next) && read(first) == expected);

  struct Failure {
    int64_t mode;
    int32_t status;
  };
  const Failure failures[] = {
    {1, NBL_HOST_INVALID_UTF8},    {2, NBL_HOST_INVALID_ARGUMENT},
    {3, NBL_HOST_UTF8_TOO_LONG},   {4, NBL_HOST_PROVIDER_FAILED},
    {5, NBL_HOST_PROVIDER_FAILED}, {6, NBL_HOST_PROVIDER_FAILED},
    {8, NBL_HOST_INVALID_UTF8},    {9, NBL_HOST_PANIC},
  };
  for (const auto &[mode, status] : failures) {
    const auto before = state.retained;
    CHECK(format(&provider, first.view, mode, none, &next) == status);
    CHECK(state.retained == before + 1 && state.released == before);
    CHECK(empty(next) && state.saves == 2 && read(first) == expected);
  }
  CHECK(known(&provider, &accepted) == NBL_HOST_OK && accepted);
  state.invalid_title = true;
  CHECK(known(&provider, &accepted) == NBL_HOST_INVALID_UTF8 && accepted);
  CHECK(state.accepts == 1);
  const std::string boundary(NBL_HOST_UTF8_LIMIT, 'X');
  CHECK(check(&provider, {boundary.data(), boundary.size()}, &accepted) == NBL_HOST_OK && accepted);
  CHECK(state.accepts == 2);

  constexpr char path[] = "work/input.bin";
  for (const bool send : {true, false}) {
    CHECK(binary(&provider, {path, sizeof(path) - 1}, send, &next) == NBL_HOST_INVALID_UTF8);
    CHECK(state.saves == 2 && empty(next));
  }

  const auto other = scalar(&state);
  CHECK(pick(&other, first.view, none, &next) == NBL_HOST_OK && read(next) == expected);
  nbl_host_utf8_drop_v1(&first);
  CHECK(empty(first) && read(next) == expected);
  nbl_host_utf8_drop_v1(&next);
  CHECK(empty(next) && !state.invalid && !state.alive && state.retained == state.released + 1);
  std::puts("UTF-8 snapshots, failures and independent releases verified");
}
