#pragma once

#include "runtime/json_encoding.hpp"

#include <array>
#include <charconv>
#include <cstddef>
#include <cstdint>
#include <limits>
#include <optional>
#include <stdexcept>
#include <string>
#include <string_view>
#include <system_error>

namespace nebula::thin_host {

using nebula::rt::json_wire::encoded;
using nebula::rt::json_wire::string_field;

// One extra decimal digit and a possible minus sign.
using RevisionBuffer = std::array<char, std::numeric_limits<std::int64_t>::digits10 + 2>;

inline std::string_view revision_text(RevisionBuffer& buffer, std::int64_t value) {
  const auto [end, error] = std::to_chars(buffer.data(), buffer.data() + buffer.size(), value);
  if (error != std::errc{}) throw std::length_error("thin-host revision exceeds buffer");
  return {buffer.data(), static_cast<std::size_t>(end - buffer.data())};
}

inline std::string encode_command(std::string_view kind, std::string_view correlation_id,
                                  std::int64_t state_revision, std::optional<std::string_view> payload) {
  RevisionBuffer buffer;
  const auto revision = revision_text(buffer, state_revision);
  return nebula::rt::json_wire::encode({
      encoded(R"({"schema":"thin-host-bridge.command.v1","kind":)"), string_field(kind),
      encoded(R"(,"correlation_id":)"), string_field(correlation_id),
      encoded(R"(,"state_revision":)"), encoded(revision),
      encoded(payload ? R"(,"payload":)" : ""), encoded(payload.value_or("")), encoded("}")});
}

// Both compiler generations use these owning encoders. No borrowed input
// survives the synchronous call, including the serialized text of a Json.
inline std::string encode_event(std::string_view kind, std::string_view payload,
                                bool terminal, std::string_view correlation_id,
                                std::int64_t state_revision) {
  RevisionBuffer buffer;
  const auto revision = revision_text(buffer, state_revision);
  return nebula::rt::json_wire::encode({
      encoded(R"({"schema":"thin-host-bridge.event.v1","kind":)"), string_field(kind),
      encoded(R"(,"payload":)"), encoded(payload),
      encoded(R"(,"terminal":)"), encoded(terminal ? "true" : "false"),
      encoded(R"(,"correlation_id":)"), string_field(correlation_id),
      encoded(R"(,"state_revision":)"), encoded(revision), encoded("}")});
}

inline std::string encode_snapshot(std::string_view screen, std::string_view payload,
                                   std::int64_t state_revision) {
  RevisionBuffer buffer;
  const auto revision = revision_text(buffer, state_revision);
  return nebula::rt::json_wire::encode({
      encoded(R"({"schema":"thin-host-bridge.snapshot.v1","screen":)"), string_field(screen),
      encoded(R"(,"payload":)"), encoded(payload),
      encoded(R"(,"state_revision":)"), encoded(revision), encoded("}")});
}

} // namespace nebula::thin_host
