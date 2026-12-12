#include "runtime/nebula_runtime.hpp"

#include <functional>
#include <iostream>
#include <string>
#include <string_view>
#include <vector>

namespace {
using namespace nebula::rt;

template <class T, class Compare>
bool equivalent(const Result<T, std::string>& a, const Result<T, std::string>& b, Compare compare) {
  if (a.ok != b.ok) return false;
  if (!a.ok) return result_err_ref(a) == result_err_ref(b);
  return compare(result_ok_ref(a), result_ok_ref(b));
}

bool check_headers() {
  HttpRequest request;
  HttpClientResponse response;
  const std::string content(4096, 'v');
  request.headers = "X-First:\t\r\nContent-Type:\t" + content + "  \r\nX-Last: final";
  response.headers = request.headers;
  const auto first = http_unique_header(request, "x-first");
  const auto last = http_header(request, "X-LAST");
  const auto type = http_content_type(request);
  const auto reply = http_response_header(response, "content-type");
  if (http_header(request, "absent").ok || http_unique_header(request, "  ").ok) return false;
  request.headers += "\r\nx-fIrSt: next\r\nCoNtEnT-TyPe: different\r\n";
  const auto duplicate = http_unique_header(request, "X-First");
  const auto preserved = http_header(request, "content-type");
  if (duplicate.ok || result_err_ref(duplicate) != "duplicate HTTP header values found: x-first" ||
      http_unique_header(request, "content-type").ok) return false;
  request.headers.clear();
  response.headers.clear();
  return first.ok && result_ok_ref(first).empty() && last.ok && result_ok_ref(last) == "final" &&
         type.ok && result_ok_ref(type) == content && reply.ok && result_ok_ref(reply) == content &&
         preserved.ok && result_ok_ref(preserved) == content;
}

bool check_pattern(const std::string& pattern, std::string_view path) {
  const auto compiled = http_compile_route(pattern);
  const bool matched = http_path_matches(pattern, path);
  if (!compiled.ok) return !matched && !http_route_param1(pattern, path).ok;
  const auto& route = result_ok_ref(compiled);
  if (matched != http_compiled_path_matches(route, path)) return false;
  const auto one = http_compiled_route_param1(route, path);
  const auto two = http_compiled_route_params2(route, path);
  const auto three = http_compiled_route_params3(route, path);
  if (one.ok != (matched && route.param_count == 1) ||
      two.ok != (matched && route.param_count == 2) ||
      three.ok != (matched && route.param_count == 3)) return false;
  if (!equivalent(one, http_route_param1(pattern, path), std::equal_to<>{})) return false;
  if (!equivalent(two, http_route_params2(pattern, path), [](const auto& a, const auto& b) {
        return a.first == b.first && a.second == b.second;
      })) return false;
  return equivalent(three, http_route_params3(pattern, path), [](const auto& a, const auto& b) {
    return a.first == b.first && a.second == b.second && a.third == b.third;
  });
}

} // namespace

int main() {
  if (!check_headers()) {
    std::cerr << "HTTP header value, ownership or duplicate handling changed\n";
    return 3;
  }
  const std::vector<std::string> patterns = {
      "", "/", "bad/:id", "/:", "/a/:", "/:a/:", "/:/tail", "/x:y",
      "/a", "/:first", "/:first/b", "/a/:x/end", "/a/:x/", "/:x/:y", "/:x/:y/:z",
      "/a/:x/:y/end", "/:x/:y/:z/:w", "/a/:x/port:80"};
  auto paths = patterns;
  paths.insert(paths.end(), {"a", "//", "/a/", "/a/b", "/a//b", "/a/b/", "/a/b/c",
                             "/a/b/end", "/a/b/c/end", "/a/b/port:80", "/a/" + std::string(4096, 'x')});
  for (const auto& pattern : patterns) {
    for (const auto& path : paths) {
      if (!check_pattern(pattern, path)) {
        std::cerr << "Route mismatch for " << pattern << " and path of length " << path.size() << '\n';
        return 1;
      }
    }
  }
  // Exercise cache replacement, including the first key after it has been evicted.
  for (int i = 0; i <= 80; ++i) {
    const auto prefix = "/resources/" + std::to_string(i % 80);
    if (!check_pattern(prefix + "/:a/:b", prefix + "/one/two")) return 2;
  }
  return 0;
}
