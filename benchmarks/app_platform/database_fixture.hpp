#pragma once

#include "../../tests/cpp/private_fixture_directory.hpp"

#include <cstdlib>
#include <filesystem>
#include <iostream>
#include <string>

namespace app_platform {

// A benchmark process owns one private directory. Each iteration starts with a
// fresh on-disk database, including when both runners execute concurrently.
inline const std::filesystem::path &database_path() {
  try {
    static const nebula::test::PrivateFixtureDirectory workspace("app-platform-crud");
    static const auto database = workspace.path() / "catalog.sqlite";
    return database;
  } catch (const std::filesystem::filesystem_error &error) {
    std::cerr << "cannot create database fixture: " << error.what() << '\n';
    std::exit(EXIT_FAILURE);
  }
}

inline void remove_closed_database() {
  for (const auto *suffix : {"", "-wal", "-shm", "-journal"}) {
    auto file = database_path();
    file += suffix;
    std::error_code error;
    const bool removed = std::filesystem::remove(file, error);
    if (error || (!removed && !*suffix)) {
      std::cerr << "cannot remove database fixture " << file << ": "
                << (error ? error.message() : "database is missing") << '\n';
      std::exit(EXIT_FAILURE);
    }
  }
}

} // namespace app_platform
