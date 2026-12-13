#pragma once

#include "runtime/json_encoding.hpp"

#include <cstdint>
#include <optional>
#include <string>
#include <string_view>

namespace nebula::thin_host {

using nebula::rt::json_wire::encoded;
using nebula::rt::json_wire::string_field;

inline std::string encode_command(std::string_view kind, std::string_view correlation_id,
                                  std::int64_t state_revision, std::optional<std::string_view> payload) {
  const auto revision = std::to_string(state_revision);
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
  const auto revision = std::to_string(state_revision);
  return nebula::rt::json_wire::encode({
      encoded(R"({"schema":"thin-host-bridge.event.v1","kind":)"), string_field(kind),
      encoded(R"(,"payload":)"), encoded(payload),
      encoded(R"(,"terminal":)"), encoded(terminal ? "true" : "false"),
      encoded(R"(,"correlation_id":)"), string_field(correlation_id),
      encoded(R"(,"state_revision":)"), encoded(revision), encoded("}")});
}

inline std::string encode_snapshot(std::string_view screen, std::string_view payload,
                                   std::int64_t state_revision) {
  const auto revision = std::to_string(state_revision);
  return nebula::rt::json_wire::encode({
      encoded(R"({"schema":"thin-host-bridge.snapshot.v1","screen":)"), string_field(screen),
      encoded(R"(,"payload":)"), encoded(payload),
      encoded(R"(,"state_revision":)"), encoded(revision), encoded("}")});
}

} // namespace nebula::thin_host
