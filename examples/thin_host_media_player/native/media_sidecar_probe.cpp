#include <mpv/client.h>

#include <libtorrent/alert_types.hpp>
#include <libtorrent/session.hpp>
#include <libtorrent/settings_pack.hpp>
#include <libtorrent/version.hpp>

#include <chrono>
#include <cstdint>
#include <exception>
#include <iostream>
#include <string>
#include <vector>

namespace {

std::string json_escape(const std::string& value) {
  std::string out;
  out.reserve(value.size());
  for (const char ch : value) {
    switch (ch) {
      case '\\':
        out += "\\\\";
        break;
      case '"':
        out += "\\\"";
        break;
      case '\n':
        out += "\\n";
        break;
      case '\r':
        out += "\\r";
        break;
      case '\t':
        out += "\\t";
        break;
      default:
        out += ch;
        break;
    }
  }
  return out;
}

std::string quoted(const std::string& value) {
  return std::string("\"") + json_escape(value) + "\"";
}

std::string mpv_error_text(int code) {
  const char* text = mpv_error_string(code);
  if (text == nullptr) return "unknown mpv error";
  return text;
}

int probe_mpv(std::string* error) {
  mpv_handle* handle = mpv_create();
  if (handle == nullptr) {
    *error = "mpv_create returned null";
    return 1;
  }

  int rc = mpv_set_option_string(handle, "terminal", "no");
  if (rc < 0) {
    *error = mpv_error_text(rc);
    mpv_destroy(handle);
    return 1;
  }
  rc = mpv_set_option_string(handle, "idle", "yes");
  if (rc < 0) {
    *error = mpv_error_text(rc);
    mpv_destroy(handle);
    return 1;
  }
  rc = mpv_set_option_string(handle, "vo", "null");
  if (rc < 0) {
    *error = mpv_error_text(rc);
    mpv_destroy(handle);
    return 1;
  }
  rc = mpv_set_option_string(handle, "ao", "null");
  if (rc < 0) {
    *error = mpv_error_text(rc);
    mpv_destroy(handle);
    return 1;
  }
  rc = mpv_initialize(handle);
  if (rc < 0) {
    *error = mpv_error_text(rc);
    mpv_terminate_destroy(handle);
    return 1;
  }
  mpv_terminate_destroy(handle);
  return 0;
}

int probe_libtorrent(std::string* error) {
  try {
    lt::settings_pack settings;
    settings.set_str(lt::settings_pack::listen_interfaces, "127.0.0.1:0");
    settings.set_bool(lt::settings_pack::enable_dht, false);
    settings.set_bool(lt::settings_pack::enable_lsd, false);
    settings.set_bool(lt::settings_pack::enable_upnp, false);
    settings.set_bool(lt::settings_pack::enable_natpmp, false);
    const auto alerts = lt::alert_category::error | lt::alert_category::status;
    settings.set_int(lt::settings_pack::alert_mask,
                     static_cast<int>(static_cast<std::uint32_t>(alerts)));
    lt::session session(settings);
    // Opening the sockets is asynchronous. Require the actual loopback bind.
    using Clock = std::chrono::steady_clock;
    const auto deadline = Clock::now() + std::chrono::seconds(5);
    std::vector<lt::alert*> events;
    for (;;) {
      const auto remaining = deadline - Clock::now();
      if (remaining <= Clock::duration::zero()) {
        *error = "timed out waiting for a loopback TCP listener";
        return 1;
      }
      session.wait_for_alert(std::chrono::duration_cast<lt::time_duration>(remaining));
      session.pop_alerts(&events);
      for (const auto* event : events) {
        if (const auto* failed = lt::alert_cast<lt::listen_failed_alert>(event)) {
          *error = failed->message();
          return 1;
        }
        const auto* bound = lt::alert_cast<lt::listen_succeeded_alert>(event);
        if (!bound || bound->socket_type != lt::socket_type_t::tcp) continue;
        if (!bound->address.is_loopback() || bound->port <= 0) {
          *error = "unexpected libtorrent TCP endpoint";
          return 1;
        }
        return 0;
      }
    }
  } catch (const std::exception& ex) {
    *error = ex.what();
    return 1;
  } catch (...) {
    *error = "unknown libtorrent exception";
    return 1;
  }
}

}  // namespace

int main() {
  std::string mpv_error;
  std::string torrent_error;
  const int mpv_rc = probe_mpv(&mpv_error);
  const int torrent_rc = probe_libtorrent(&torrent_error);
  const bool ok = mpv_rc == 0 && torrent_rc == 0;

  std::cout << "{"
            << "\"schema\":\"media-player.native-sidecar-proof.v1\","
            << "\"status\":" << quoted(ok ? "ok" : "failed") << ","
            << "\"mpv\":{\"api\":\"libmpv-c-api\",\"status\":"
            << quoted(mpv_rc == 0 ? "ready" : "failed")
            << ",\"error\":" << quoted(mpv_error) << "},"
            << "\"torrent\":{\"api\":\"libtorrent-rasterbar\",\"status\":"
            << quoted(torrent_rc == 0 ? "ready" : "failed")
            << ",\"version\":" << quoted(LIBTORRENT_VERSION)
            << ",\"loopback\":" << quoted(torrent_rc == 0 ? "session-created" : "failed") << ","
            << "\"error\":" << quoted(torrent_error) << "}"
            << "}\n";
  return ok ? 0 : 1;
}
