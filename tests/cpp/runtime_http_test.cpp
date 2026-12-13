#include "runtime/nebula_runtime.hpp"

#include <functional>
#include <iostream>
#include <locale>
#include <optional>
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

bool response_case(const std::string& wire, const std::string& expected, std::int64_t status,
                   bool requires_eof, std::optional<HttpMethod> method = std::nullopt) {
  for (std::size_t split = 0; split <= wire.size(); ++split) {
    HttpClientResponseReader reader(1024, expected.size(), method);
    std::optional<HttpClientResponse> result;
    std::size_t offset = 0;
    while (offset < wire.size()) {
      // The first iteration splits every byte, other iterations split at one position.
      const auto end = split == 0 ? offset + 1 : (offset == 0 ? split : wire.size());
      auto fragment = wire.substr(offset, end - offset);
      auto parsed = reader.consume(fragment, false);
      fragment.assign(fragment.size(), '!');
      if (!parsed.ok) return false;
      result = result_ok_move(parsed);
      if (result.has_value() != (end == wire.size() && !requires_eof)) return false;
      offset = end;
    }
    if (requires_eof) {
      auto final = reader.consume({}, true);
      if (!final.ok) return false;
      result = result_ok_move(final);
    }
    if (!result || result->status != status || result->body.data != expected ||
        reader.consume({}, true).ok) return false;
  }
  return true;
}

bool response_error(const std::string& wire, std::string_view expected, bool eof = false,
                    std::size_t header_limit = 256) {
  for (std::size_t batch : {std::size_t{1}, std::size_t{7}, wire.size()}) {
    HttpClientResponseReader reader(header_limit, 4, std::nullopt);
    bool failed = false;
    for (std::size_t start = 0; start < wire.size(); start += batch) {
      const auto part = std::string_view(wire).substr(start, batch);
      auto result = reader.consume(part, eof && start + part.size() == wire.size());
      if (!result.ok) {
        if (result_err_ref(result) != expected || reader.consume({}, true).ok) return false;
        failed = true;
        break;
      }
      if (result_ok_ref(result)) return false;
    }
    if (!failed) return false;
  }
  return true;
}

bool check_responses() {
  const std::string header = "HTTP/1.1 200 OK\r\n";
  const std::string fixed = header + "Content-Length: 4\r\n\r\n";
  const std::string close = header + "Connection: close\r\n\r\n";
  const std::string chunked = header + "Transfer-Encoding: chunked\r\n\r\n";
  const std::string interim = "HTTP/1.1 100 Continue\r\n\r\nHTTP/1.1 103 Early Hints\r\n\r\n";
  const std::string body("a\0bc", 4);
  const std::string pieces = "2;meta=test\r\n" + body.substr(0, 2) + "\r\n2\r\nbc\r\n0\r\nX-End: yes\r\n\r\n";
  if (!response_case(fixed + body, body, 200, false) ||
      !response_case(close + body, body, 200, true) ||
      !response_case(interim + chunked + pieces, body, 200, false) ||
      !response_case("HTTP/1.1 204 No Content\r\n\r\n", "", 204, false) ||
      !response_case(fixed, "", 200, false, HttpMethod{HttpMethod::Head{}})) return false;

  const std::string size_error = "HTTP response body exceeds configured limit";
  const std::string early = "unexpected EOF while reading HTTP response";
  if (!response_error(close + "12345", size_error) ||
      !response_error(chunked + "3\r\n123\r\n2\r\n", size_error) ||
      !response_error(chunked + "4\r\n1234!!", "malformed chunked HTTP body") ||
      !response_error(chunked + "4\r\n123", early, true) ||
      !response_error(fixed + "123", early, true) ||
      !response_error(header, early, true) ||
      !response_error("HTTP/1.1 101 Switching Protocols\r\n\r\n", "HTTP upgrade responses are unsupported") ||
      !response_error(header + std::string(64, 'x'), "HTTP headers exceed configured limit", false, 64) ||
      !response_error(chunked + "1;" + std::string(64, 'x') + "\r\n", "HTTP chunk header exceeds configured limit", false, 64) ||
      !response_error(chunked + "0\r\nX: " + std::string(32, 'x') + "\r\nY: " + std::string(32, 'y') + "\r\n\r\n",
                      "HTTP trailers exceed configured limit", false, 64)) return false;

  const auto incomplete = try_read_http_client_response_from_buffer(fixed + "a", false, 1024, 4, std::nullopt);
  if (!incomplete.ok || !result_ok_ref(incomplete).head ||
      result_ok_ref(incomplete).body_offset != fixed.size() ||
      result_ok_ref(incomplete).action != HttpClientResponseReadAction::NeedMoreData) return false;
  const auto complete = try_read_http_client_response_from_buffer(chunked + pieces, false, 1024, 4, std::nullopt);
  return complete.ok && result_ok_ref(complete).action == HttpClientResponseReadAction::ReturnResponse &&
         result_ok_ref(complete).response.body.data == body;
}

class GroupedNumbers : public std::numpunct<char> {
  char do_thousands_sep() const override { return ','; }
  std::string do_grouping() const override { return "\3"; }
};

bool check_serialization() {
  std::string body(1234, 'x');
  body.at(3) = '\0';
  const std::string headers = "X-Note: first\r\nX-Other: last\r\n";
  const HttpClientRequest request{HttpMethod{HttpMethod::Post{}}, "example.test", "/hello",
                                  "application/octet-stream", Bytes{body}, headers};
  const HttpResponse response{404, "", Bytes{body}, headers};
  const std::locale prior = std::locale::global(std::locale(std::locale::classic(), new GroupedNumbers));
  const auto encoded = build_http_request_message(request);
  const auto reply = build_http_response_message(response, false);
  std::locale::global(prior);
  if (!encoded.ok ||
      result_ok_ref(encoded) != "POST /hello HTTP/1.1\r\nHost: example.test\r\nContent-Length: 1234\r\n"
                                "Content-Type: application/octet-stream\r\n" +
                                    headers + "Connection: close\r\n\r\n" + body) return false;
  if (reply != "HTTP/1.1 404 Not Found\r\nContent-Length: 1234\r\n" + headers +
                   "Connection: keep-alive\r\n\r\n" + body) return false;
  const HttpResponse empty{200, "text/plain", Bytes{}};
  if (build_http_response_message(empty, true) !=
      "HTTP/1.1 200 OK\r\nContent-Length: 0\r\nContent-Type: text/plain\r\nConnection: close\r\n\r\n") {
    return false;
  }
  const HttpClientRequest get{HttpMethod{HttpMethod::Get{}}, "example.test", "/", "", Bytes{}};
  const auto minimal = build_http_request_message(get);
  return minimal.ok && result_ok_ref(minimal) ==
      "GET / HTTP/1.1\r\nHost: example.test\r\nContent-Length: 0\r\nConnection: close\r\n\r\n";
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
  const auto single = analyze_http_single_param_pattern(pattern);
  if (single.valid) {
    const auto literal = single.suffix.empty()
                             ? http_literal_param1(single.prefix, path)
                             : http_literal_param1(single.prefix, single.suffix, path);
    if (!equivalent(one, literal, std::equal_to<>{})) return false;
    const auto view = http_single_param_view(single.prefix, single.suffix, path);
    if (view.has_value() != matched) return false;
    if (view && (view->empty() || view->data() != path.data() + single.prefix.size() ||
                 *view != result_ok_ref(literal))) return false;
  }
  if (!equivalent(two, http_route_params2(pattern, path), [](const auto& a, const auto& b) {
        return a.first == b.first && a.second == b.second;
      })) return false;
  return equivalent(three, http_route_params3(pattern, path), [](const auto& a, const auto& b) {
    return a.first == b.first && a.second == b.second && a.third == b.third;
  });
}

} // namespace

int main() {
  if (!check_serialization()) {
    std::cerr << "HTTP serialization changed header order, body bytes or decimal framing\n";
    return 7;
  }
  if (!check_responses()) {
    std::cerr << "HTTP response decoding changed at a read boundary\n";
    return 4;
  }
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
  const std::string binary_id = std::string(4096, 'x') + std::string("\0y", 2);
  std::string path = "/a/" + binary_id + "/end";
  const auto capture = http_literal_param1("/a/", "/end", path);
  if (!check_pattern("/a/:id/end", path)) return 5;
  path.assign(path.size(), 'X');
  if (!capture.ok || result_ok_ref(capture) != binary_id) return 6;
  // Exercise cache replacement, including the first key after it has been evicted.
  for (int i = 0; i <= 80; ++i) {
    const auto prefix = "/resources/" + std::to_string(i % 80);
    if (!check_pattern(prefix + "/:a/:b", prefix + "/one/two")) return 2;
  }
  return 0;
}
