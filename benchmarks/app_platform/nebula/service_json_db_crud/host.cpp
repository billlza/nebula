#include "../../database_fixture.hpp"

std::string bench_db_path() { return app_platform::database_path().string(); }

void cleanup_db_files() { app_platform::remove_closed_database(); }
