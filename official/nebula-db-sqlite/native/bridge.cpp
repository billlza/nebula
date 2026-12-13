#include "runtime/nebula_runtime.hpp"

#include <algorithm>
#include <cctype>
#include <cstdint>
#include <filesystem>
#include <limits>
#include <memory>
#include <mutex>
#include <optional>
#include <string>
#include <string_view>
#include <unordered_map>
#include <utility>
#include <vector>

#if defined(_WIN32)
#include <windows.h>
#else
#include <dlfcn.h>
#endif

namespace {

struct sqlite3;
struct sqlite3_stmt;

constexpr int kSqliteOk = 0;
constexpr int kSqliteNoMem = 7;
constexpr int kSqliteRow = 100;
constexpr int kSqliteDone = 101;
constexpr int kSqliteInteger = 1;
constexpr int kSqliteFloat = 2;
constexpr int kSqliteText = 3;
constexpr int kSqliteBlob = 4;
constexpr int kSqliteNull = 5;

constexpr int kSqliteOpenReadWrite = 0x00000002;
constexpr int kSqliteOpenCreate = 0x00000004;
constexpr int kSqliteOpenFullMutex = 0x00010000;
constexpr std::size_t kMaxCachedStatements = 64;

struct SqliteApi {
  bool loaded = false;
  std::string error;

#if defined(_WIN32)
  HMODULE handle = nullptr;
#else
  void* handle = nullptr;
#endif

  int (*open_v2)(const char*, sqlite3**, int, const char*) = nullptr;
  int (*close_v2)(sqlite3*) = nullptr;
  int (*get_autocommit)(sqlite3*) = nullptr;
  int (*errcode)(sqlite3*) = nullptr;
  int (*exec)(sqlite3*, const char*, int (*)(void*, int, char**, char**), void*, char**) = nullptr;
  const char* (*errmsg)(sqlite3*) = nullptr;
  int (*prepare_v2)(sqlite3*, const char*, int, sqlite3_stmt**, const char**) = nullptr;
  int (*finalize)(sqlite3_stmt*) = nullptr;
  int (*step)(sqlite3_stmt*) = nullptr;
  int (*reset)(sqlite3_stmt*) = nullptr;
  int (*bind_text)(sqlite3_stmt*, int, const char*, int, void (*)(void*)) = nullptr;
  int (*bind_int64)(sqlite3_stmt*, int, std::int64_t) = nullptr;
  int (*bind_null)(sqlite3_stmt*, int) = nullptr;
  int (*bind_blob)(sqlite3_stmt*, int, const void*, int, void (*)(void*)) = nullptr;
  int (*clear_bindings)(sqlite3_stmt*) = nullptr;
  int (*bind_parameter_count)(sqlite3_stmt*) = nullptr;
  int (*column_count)(sqlite3_stmt*) = nullptr;
  const char* (*column_name)(sqlite3_stmt*, int) = nullptr;
  int (*column_type)(sqlite3_stmt*, int) = nullptr;
  const unsigned char* (*column_text)(sqlite3_stmt*, int) = nullptr;
  std::int64_t (*column_int64)(sqlite3_stmt*, int) = nullptr;
  const void* (*column_blob)(sqlite3_stmt*, int) = nullptr;
  int (*column_bytes)(sqlite3_stmt*, int) = nullptr;
  int (*busy_timeout)(sqlite3*, int) = nullptr;
  std::int64_t (*changes64)(sqlite3*) = nullptr;
};

template <typename T>
nebula::rt::Result<T, std::string> err_result(std::string message) {
  return nebula::rt::err_result<T>(std::move(message));
}

nebula::rt::Result<void, std::string> err_void_result(std::string message) {
  return nebula::rt::err_void_result(std::move(message));
}

nebula::rt::Result<void, std::string> ok_void_result() {
  return nebula::rt::ok_void_result();
}

SqliteApi& sqlite_api() {
  static SqliteApi api;
  static std::once_flag once;
  std::call_once(once, [&] {
#if defined(_WIN32)
    const char* candidates[] = {"sqlite3.dll"};
    for (const char* candidate : candidates) {
      api.handle = LoadLibraryA(candidate);
      if (api.handle != nullptr) break;
    }
    if (api.handle == nullptr) {
      api.error = "sqlite3 dynamic library is unavailable";
      return;
    }
    auto load = [&](auto& target, const char* symbol) {
      target = reinterpret_cast<std::decay_t<decltype(target)>>(GetProcAddress(api.handle, symbol));
      return target != nullptr;
    };
#else
    const char* candidates[] = {"libsqlite3.dylib", "/usr/lib/libsqlite3.dylib", "libsqlite3.so.0", "libsqlite3.so"};
    for (const char* candidate : candidates) {
      api.handle = dlopen(candidate, RTLD_NOW | RTLD_LOCAL);
      if (api.handle != nullptr) break;
    }
    if (api.handle == nullptr) {
      api.error = "sqlite3 dynamic library is unavailable";
      return;
    }
    auto load = [&](auto& target, const char* symbol) {
      target = reinterpret_cast<std::decay_t<decltype(target)>>(dlsym(api.handle, symbol));
      return target != nullptr;
    };
#endif

    if (!load(api.open_v2, "sqlite3_open_v2") || !load(api.close_v2, "sqlite3_close_v2") ||
        !load(api.errcode, "sqlite3_errcode") || !load(api.get_autocommit, "sqlite3_get_autocommit") ||
        !load(api.exec, "sqlite3_exec") || !load(api.errmsg, "sqlite3_errmsg") ||
        !load(api.prepare_v2, "sqlite3_prepare_v2") || !load(api.finalize, "sqlite3_finalize") ||
        !load(api.step, "sqlite3_step") || !load(api.reset, "sqlite3_reset") ||
        !load(api.bind_text, "sqlite3_bind_text") || !load(api.bind_int64, "sqlite3_bind_int64") ||
        !load(api.bind_null, "sqlite3_bind_null") || !load(api.bind_blob, "sqlite3_bind_blob") ||
        !load(api.clear_bindings, "sqlite3_clear_bindings") ||
        !load(api.bind_parameter_count, "sqlite3_bind_parameter_count") ||
        !load(api.column_count, "sqlite3_column_count") || !load(api.column_name, "sqlite3_column_name") ||
        !load(api.column_type, "sqlite3_column_type") || !load(api.column_text, "sqlite3_column_text") ||
        !load(api.column_int64, "sqlite3_column_int64") || !load(api.column_blob, "sqlite3_column_blob") ||
        !load(api.column_bytes, "sqlite3_column_bytes") || !load(api.busy_timeout, "sqlite3_busy_timeout") ||
        !load(api.changes64, "sqlite3_changes64")) {
      api.error = "sqlite3 dynamic library is missing required symbols";
      return;
    }
    api.loaded = true;
  });
  return api;
}

void (*sqlite_transient_destructor())(void*) {
  return reinterpret_cast<void (*)(void*)>(-1);
}

nebula::rt::Result<bool, std::string> ensure_sqlite_loaded() {
  const auto& api = sqlite_api();
  if (!api.loaded) {
    return err_result<bool>(api.error.empty() ? "sqlite3 dynamic library is unavailable" : api.error);
  }
  return nebula::rt::ok_result<bool>(true);
}

std::string sqlite_error_message(sqlite3* db, std::string_view action) {
  std::string message(action);
  message += ": ";
  if (db == nullptr || sqlite_api().errmsg == nullptr) {
    message += "sqlite error";
    return message;
  }
  message += sqlite_api().errmsg(db);
  return message;
}

nebula::rt::Result<void, std::string> exec_sql(sqlite3* db, const std::string& sql) {
  if (db == nullptr) return err_void_result("sqlite connection is closed");
  const int rc = sqlite_api().exec(db, sql.c_str(), nullptr, nullptr, nullptr);
  if (rc != kSqliteOk) {
    return err_void_result(sqlite_error_message(db, "execute sqlite statement"));
  }
  return ok_void_result();
}

struct FinalizeStatement {
  void operator()(sqlite3_stmt* stmt) const noexcept {
    sqlite_api().finalize(stmt);
  }
};

using Statement = std::unique_ptr<sqlite3_stmt, FinalizeStatement>;

bool is_cacheable_sql(std::string_view sql) {
  while (!sql.empty() && std::isspace(static_cast<unsigned char>(sql.front()))) sql.remove_prefix(1);
  const auto matches = [sql](std::string_view verb) {
    if (sql.size() < verb.size()) return false;
    for (std::size_t i = 0; i < verb.size(); ++i) {
      if (std::tolower(static_cast<unsigned char>(sql[i])) != verb[i]) return false;
    }
    return sql.size() == verb.size() || !std::isalpha(static_cast<unsigned char>(sql[verb.size()]));
  };
  return matches("select") || matches("insert") || matches("update") || matches("delete") ||
         matches("replace") || matches("with");
}

bool fits_sqlite_length(std::size_t length) {
  return length <= static_cast<std::size_t>((std::numeric_limits<int>::max)());
}

nebula::rt::Result<Statement, std::string> prepare_statement(sqlite3* db, const std::string& sql) {
  if (db == nullptr) return err_result<Statement>("sqlite connection is closed");
  if (sql.find('\0') != std::string::npos) return err_result<Statement>("sqlite SQL contains a null byte");
  if (!fits_sqlite_length(sql.size())) return err_result<Statement>("sqlite statement is too long");
  sqlite3_stmt* stmt = nullptr;
  const int rc = sqlite_api().prepare_v2(db, sql.c_str(), static_cast<int>(sql.size()), &stmt, nullptr);
  Statement prepared(stmt);
  if (rc != kSqliteOk) return err_result<Statement>(sqlite_error_message(db, "prepare statement"));
  if (!prepared) return err_result<Statement>("sqlite statement contains no SQL");
  return nebula::rt::ok_result(std::move(prepared));
}

nebula::rt::Result<void, std::string> bind_text(sqlite3_stmt* stmt, int index, std::string_view text) {
  if (!fits_sqlite_length(text.size())) return err_void_result("sqlite text parameter is too long");
  if (sqlite_api().bind_text(stmt, index, text.empty() ? "" : text.data(), static_cast<int>(text.size()),
                             sqlite_transient_destructor()) != kSqliteOk) {
    return err_void_result("failed to bind sqlite text parameter");
  }
  return ok_void_result();
}

nebula::rt::Result<void, std::string> bind_single_param(sqlite3_stmt* stmt,
                                                        int index,
                                                        const nebula::rt::JsonIndexedSlice& value) {
  const auto& api = sqlite_api();
  using nebula::rt::JsonValueKind;
  switch (value.view.kind) {
  case JsonValueKind::String: {
    nebula::rt::JsonCursor cursor(value.raw);
    std::size_t start = 0, end = 0;
    bool escaped = false;
    if (!nebula::rt::scan_json_string_literal(cursor, start, end, escaped) || !cursor.eof()) {
      return err_void_result("invalid sqlite string parameter");
    }
    const auto content = cursor.slice(start, end);
    if (!escaped) return bind_text(stmt, index, content);
    std::string decoded;
    if (!nebula::rt::decode_json_string_content(content, decoded)) {
      return err_void_result("invalid sqlite string escape");
    }
    return bind_text(stmt, index, decoded);
  }
  case JsonValueKind::Int:
    if (api.bind_int64(stmt, index, value.view.int_value) != kSqliteOk) {
      return err_void_result("failed to bind sqlite int parameter");
    }
    return ok_void_result();
  case JsonValueKind::Bool:
    if (api.bind_int64(stmt, index, value.view.bool_value ? 1 : 0) != kSqliteOk) {
      return err_void_result("failed to bind sqlite bool parameter");
    }
    return ok_void_result();
  case JsonValueKind::Null:
    if (api.bind_null(stmt, index) != kSqliteOk) {
      return err_void_result("failed to bind sqlite null parameter");
    }
    return ok_void_result();
  case JsonValueKind::Object:
  case JsonValueKind::Array: {
    auto nested = nebula::rt::json_indexed_subvalue(value.raw, value.view);
    if (nebula::rt::result_is_err(nested)) return err_void_result(nebula::rt::result_err_ref(nested));
    return bind_text(stmt, index, nebula::rt::result_ok_ref(nested).text);
  }
  default:
    return err_void_result("unsupported sqlite parameter kind");
  }
}

nebula::rt::Result<void, std::string> bind_params(sqlite3_stmt* stmt, const nebula::rt::JsonValue& params) {
  auto length = nebula::rt::json_array_len(params);
  if (nebula::rt::result_is_err(length)) return err_void_result("sqlite params must be a JSON array");
  const int expected = sqlite_api().bind_parameter_count(stmt);
  if (expected != nebula::rt::result_ok_ref(length)) return err_void_result("sqlite parameter count mismatch");
  for (int i = 0; i < expected; ++i) {
    const auto item = nebula::rt::json_lookup_array_item_indexed(params, i);
    if (!item) return err_void_result("sqlite parameter is missing");
    auto bound = bind_single_param(stmt, i + 1, *item);
    if (nebula::rt::result_is_err(bound)) return bound;
  }
  return ok_void_result();
}

} // namespace

namespace nebula::rt {

struct SqliteCell {
  enum class Kind : std::uint8_t { Null, Int, Text, Blob };
  Kind kind = Kind::Null;
  std::int64_t int_value = 0;
  std::string data;
};

struct SqliteResultRowData {
  std::vector<SqliteCell> cells;
};

struct SqliteConnectionState {
  sqlite3* db = nullptr;
  std::unordered_map<std::string, Statement> statement_cache;
  std::mutex mutex;
  // Identity only. The transaction owns a reference to this connection.
  const SqliteTransactionState* owner = nullptr;
  bool rollback_failed = false;

  ~SqliteConnectionState() {
    statement_cache.clear();
    if (db != nullptr) sqlite_api().close_v2(db);
  }
};

struct SqliteTransactionState {
  std::shared_ptr<SqliteConnectionState> connection;

  ~SqliteTransactionState() {
    if (!connection) return;
    std::lock_guard<std::mutex> lock(connection->mutex);
    if (connection->owner != this) return;
    connection->owner = nullptr;
    auto* db = connection->db;
    if (db != nullptr && !sqlite_api().get_autocommit(db) &&
        sqlite_api().exec(db, "ROLLBACK;", nullptr, nullptr, nullptr) != kSqliteOk) {
      connection->rollback_failed = true;
    }
  }
};

struct SqliteResultSetState {
  std::unordered_map<std::string, std::size_t> column_index;
  std::vector<SqliteResultRowData> rows;
};

} // namespace nebula::rt

namespace {

using ConnectionState = nebula::rt::SqliteConnectionState;
using TransactionState = nebula::rt::SqliteTransactionState;
using ResultSet = nebula::rt::SqliteResultSet;

template <class T, class Operation>
nebula::rt::Result<T, std::string> run_locked(ConnectionState& state,
                                              const TransactionState* owner,
                                              Operation operation) {
  std::lock_guard<std::mutex> lock(state.mutex);
  if (!state.db) {
    return err_result<T>(owner ? "sqlite transaction connection is closed" : "sqlite connection is closed");
  }
  if (state.rollback_failed) return err_result<T>("sqlite rollback failed, close the connection");
  if (owner && state.owner != owner) return err_result<T>("sqlite transaction is inactive");
  auto result = operation(state);
  // A statement error can cause SQLite to roll back the entire transaction.
  if (state.owner && sqlite_api().get_autocommit(state.db)) state.owner = nullptr;
  return result;
}

template <class T, class Operation>
nebula::rt::Result<T, std::string> with_connection(const nebula::rt::SqliteConnection& self,
                                                   Operation operation) {
  if (!self.state) return err_result<T>("sqlite connection is uninitialized");
  return run_locked<T>(*self.state, nullptr, operation);
}

template <class T, class Operation>
nebula::rt::Result<T, std::string> with_connection(const nebula::rt::SqliteTransaction& self,
                                                   Operation operation) {
  if (!self.state || !self.state->connection) return err_result<T>("sqlite transaction is uninitialized");
  return run_locked<T>(*self.state->connection, self.state.get(), operation);
}

template <class T, class Operation>
nebula::rt::Result<T, std::string> with_statement(ConnectionState& state,
                                                  std::string& sql,
                                                  const nebula::rt::JsonValue& params,
                                                  Operation operation) {
  // A checked-out statement is owned by this scope. Errors finalize it and
  // release all cursors and bindings, including on early returns.
  auto& cache = state.statement_cache;
  auto entry = cache.extract(sql);
  const bool reusable = !entry.empty() || is_cacheable_sql(sql);
  if (!reusable) cache.clear();
  Statement fresh;
  if (entry.empty()) {
    auto prepared = prepare_statement(state.db, sql);
    if (nebula::rt::result_is_err(prepared)) return err_result<T>(nebula::rt::result_err_ref(prepared));
    fresh = nebula::rt::result_ok_move(prepared);
  }
  auto* stmt = entry.empty() ? fresh.get() : entry.mapped().get();
  auto bound = bind_params(stmt, params);
  if (nebula::rt::result_is_err(bound)) return err_result<T>(nebula::rt::result_err_ref(bound));
  auto result = operation(state.db, stmt);
  if (!reusable || nebula::rt::result_is_err(result)) return result;
  if (sqlite_api().reset(stmt) != kSqliteOk || sqlite_api().clear_bindings(stmt) != kSqliteOk) {
    return err_result<T>(sqlite_error_message(state.db, "reset statement"));
  }
  if (!entry.empty()) {
    cache.insert(std::move(entry));
  } else {
    if (cache.size() >= kMaxCachedStatements) cache.erase(cache.begin());
    cache.emplace(std::move(sql), std::move(fresh));
  }
  return result;
}

nebula::rt::Result<std::int64_t, std::string> execute_bound(sqlite3* db, sqlite3_stmt* stmt) {
  // RETURNING performs the mutation on the first step, even if the caller
  // supplied an execute-only handle. Reject result columns before stepping.
  if (sqlite_api().column_count(stmt) != 0) {
    return err_result<std::int64_t>("sqlite execute returned rows; use query(...)");
  }
  const int rc = sqlite_api().step(stmt);
  if (rc != kSqliteDone) {
    return err_result<std::int64_t>(sqlite_error_message(db, "step statement"));
  }
  return nebula::rt::ok_result<std::int64_t>(sqlite_api().changes64(db));
}

nebula::rt::Result<nebula::rt::SqliteCell, std::string> read_cell(sqlite3* db, sqlite3_stmt* stmt, int index) {
  using Cell = nebula::rt::SqliteCell;
  Cell cell;
  const auto& api = sqlite_api();
  const int kind = api.column_type(stmt, index);
  if (kind == kSqliteInteger) {
    cell.kind = Cell::Kind::Int;
    cell.int_value = api.column_int64(stmt, index);
  } else if (kind == kSqliteText || kind == kSqliteFloat) {
    cell.kind = Cell::Kind::Text;
    const auto* text = api.column_text(stmt, index);
    if (!text) return err_result<Cell>(sqlite_error_message(db, "read text column"));
    const auto size = api.column_bytes(stmt, index);
    cell.data.assign(reinterpret_cast<const char*>(text), static_cast<std::size_t>(size));
  } else if (kind == kSqliteBlob) {
    cell.kind = Cell::Kind::Blob;
    const void* blob = api.column_blob(stmt, index);
    if (!blob && api.errcode(db) == kSqliteNoMem) {
      return err_result<Cell>(sqlite_error_message(db, "read blob column"));
    }
    const auto size = api.column_bytes(stmt, index);
    if (size > 0) {
      if (!blob) return err_result<Cell>("sqlite blob column data unavailable");
      cell.data.assign(static_cast<const char*>(blob), static_cast<std::size_t>(size));
    }
  } else if (kind != kSqliteNull) {
    return err_result<Cell>("unsupported sqlite column type");
  }
  return nebula::rt::ok_result(std::move(cell));
}

nebula::rt::Result<ResultSet, std::string> collect_query_rows(sqlite3* db, sqlite3_stmt* stmt) {
  const auto& api = sqlite_api();
  // The first step can recompile a cached query after another connection
  // changes the schema. Only the resulting statement describes these rows.
  int rc = api.step(stmt);
  if (rc != kSqliteRow && rc != kSqliteDone) {
    return err_result<ResultSet>(sqlite_error_message(db, "step query"));
  }
  auto state = std::make_shared<nebula::rt::SqliteResultSetState>();
  if (rc == kSqliteDone) return nebula::rt::ok_result(ResultSet{std::move(state)});
  const int count = api.column_count(stmt);
  state->column_index.reserve(static_cast<std::size_t>(count));
  for (int i = 0; i < count; ++i) {
    const auto* name = api.column_name(stmt, i);
    if (!name) return err_result<ResultSet>(sqlite_error_message(db, "read column name"));
    state->column_index.try_emplace(name, static_cast<std::size_t>(i));
  }
  do {
    auto& row = state->rows.emplace_back();
    row.cells.reserve(static_cast<std::size_t>(count));
    for (int i = 0; i < count; ++i) {
      auto cell = read_cell(db, stmt, i);
      if (nebula::rt::result_is_err(cell)) return err_result<ResultSet>(nebula::rt::result_err_ref(cell));
      row.cells.push_back(nebula::rt::result_ok_move(cell));
    }
    rc = api.step(stmt);
  } while (rc == kSqliteRow);
  if (rc != kSqliteDone) return err_result<ResultSet>(sqlite_error_message(db, "step query"));
  return nebula::rt::ok_result(ResultSet{std::move(state)});
}

const nebula::rt::SqliteResultRowData* require_row(const nebula::rt::SqliteRow& row, std::string& error) {
  if (row.state == nullptr) {
    error = "sqlite row is uninitialized";
    return nullptr;
  }
  if (row.index < 0 || static_cast<std::size_t>(row.index) >= row.state->rows.size()) {
    error = "sqlite row index is out of range";
    return nullptr;
  }
  return &row.state->rows[static_cast<std::size_t>(row.index)];
}

const nebula::rt::SqliteCell* find_cell(const nebula::rt::SqliteRow& row,
                                        const std::string& column,
                                        std::string& error) {
  const auto* row_data = require_row(row, error);
  if (row_data == nullptr) return nullptr;
  auto index = row.state->column_index.find(column);
  if (index != row.state->column_index.end() && index->second < row_data->cells.size()) {
    return &row_data->cells[index->second];
  }
  error = "sqlite column not found: " + column;
  return nullptr;
}

const nebula::rt::SqliteCell* cell_at(const nebula::rt::SqliteRow& row,
                                      std::int64_t index,
                                      std::string& error) {
  const auto* row_data = require_row(row, error);
  if (row_data == nullptr) return nullptr;
  if (index < 0 || static_cast<std::size_t>(index) >= row_data->cells.size()) {
    error = "sqlite column index is out of range";
    return nullptr;
  }
  return &row_data->cells[static_cast<std::size_t>(index)];
}

nebula::rt::Result<std::int64_t, std::string> current_schema_version(sqlite3* db) {
  auto ensure_table = exec_sql(db,
                               "CREATE TABLE IF NOT EXISTS __nebula_schema_migrations ("
                               "version INTEGER PRIMARY KEY,"
                               "name TEXT NOT NULL,"
                               "applied_unix_ms INTEGER NOT NULL"
                               ");");
  if (nebula::rt::result_is_err(ensure_table)) {
    return err_result<std::int64_t>(nebula::rt::result_err_ref(ensure_table));
  }
  auto stmt = prepare_statement(db, "SELECT COALESCE(MAX(version), 0) FROM __nebula_schema_migrations;");
  if (nebula::rt::result_is_err(stmt)) {
    return err_result<std::int64_t>(nebula::rt::result_err_ref(stmt));
  }
  const int rc = sqlite_api().step(nebula::rt::result_ok_ref(stmt).get());
  if (rc != kSqliteRow) {
    return err_result<std::int64_t>(sqlite_error_message(db, "read schema version"));
  }
  return nebula::rt::ok_result<std::int64_t>(sqlite_api().column_int64(nebula::rt::result_ok_ref(stmt).get(), 0));
}

struct MigrationSpec {
  std::int64_t version = 0;
  std::string name;
  std::string sql;
};

nebula::rt::Result<std::vector<MigrationSpec>, std::string> decode_migrations(const nebula::rt::JsonValue& migrations) {
  auto count = nebula::rt::json_array_len(migrations);
  if (nebula::rt::result_is_err(count)) {
    return err_result<std::vector<MigrationSpec>>("sqlite migrations must be a JSON array");
  }
  std::vector<MigrationSpec> out;
  out.reserve(static_cast<std::size_t>(nebula::rt::result_ok_ref(count)));
  for (std::int64_t i = 0; i < nebula::rt::result_ok_ref(count); ++i) {
    auto item = nebula::rt::json_array_get(migrations, i);
    if (nebula::rt::result_is_err(item)) {
      return err_result<std::vector<MigrationSpec>>(nebula::rt::result_err_ref(item));
    }
    auto version = nebula::rt::json_get_int(nebula::rt::result_ok_ref(item), "version");
    auto name = nebula::rt::json_get_string(nebula::rt::result_ok_ref(item), "name");
    auto sql = nebula::rt::json_get_string(nebula::rt::result_ok_ref(item), "sql");
    if (nebula::rt::result_is_err(version) || nebula::rt::result_is_err(name) || nebula::rt::result_is_err(sql)) {
      return err_result<std::vector<MigrationSpec>>("sqlite migration entries require version/name/sql");
    }
    if (nebula::rt::result_ok_ref(version) <= 0) {
      return err_result<std::vector<MigrationSpec>>("sqlite migration version must be positive");
    }
    if (!fits_sqlite_length(nebula::rt::result_ok_ref(name).size())) {
      return err_result<std::vector<MigrationSpec>>("sqlite migration name is too long");
    }
    if (nebula::rt::result_ok_ref(sql).find('\0') != std::string::npos) {
      return err_result<std::vector<MigrationSpec>>("sqlite migration SQL contains a null byte");
    }
    out.push_back(MigrationSpec{nebula::rt::result_ok_ref(version),
                                nebula::rt::result_ok_move(name),
                                nebula::rt::result_ok_move(sql)});
  }
  std::sort(out.begin(), out.end(), [](const auto& lhs, const auto& rhs) {
    return lhs.version < rhs.version;
  });
  for (std::size_t i = 1; i < out.size(); ++i) {
    if (out[i - 1].version == out[i].version) {
      return err_result<std::vector<MigrationSpec>>("sqlite migration versions must be unique");
    }
  }
  return nebula::rt::ok_result(std::move(out));
}

nebula::rt::Result<std::optional<std::string>, std::string> applied_migration_name(sqlite3* db,
                                                                                   std::int64_t version) {
  auto stmt = prepare_statement(db, "SELECT name FROM __nebula_schema_migrations WHERE version = ?;");
  if (nebula::rt::result_is_err(stmt)) {
    return err_result<std::optional<std::string>>(nebula::rt::result_err_ref(stmt));
  }
  if (sqlite_api().bind_int64(nebula::rt::result_ok_ref(stmt).get(), 1, version) != kSqliteOk) {
    return err_result<std::optional<std::string>>("failed to bind sqlite migration version");
  }
  const int rc = sqlite_api().step(nebula::rt::result_ok_ref(stmt).get());
  if (rc == kSqliteDone) {
    return nebula::rt::ok_result<std::optional<std::string>>(std::nullopt);
  }
  if (rc != kSqliteRow) {
    return err_result<std::optional<std::string>>(sqlite_error_message(db, "read migration metadata"));
  }
  const unsigned char* raw = sqlite_api().column_text(nebula::rt::result_ok_ref(stmt).get(), 0);
  if (raw == nullptr) {
    return err_result<std::optional<std::string>>("sqlite migration name was not returned");
  }
  const int size = sqlite_api().column_bytes(nebula::rt::result_ok_ref(stmt).get(), 0);
  return nebula::rt::ok_result<std::optional<std::string>>(
      std::string(reinterpret_cast<const char*>(raw), static_cast<std::size_t>(size)));
}

nebula::rt::Result<bool, std::string> verify_applied_migration(sqlite3* db,
                                                               const MigrationSpec& migration) {
  auto applied = applied_migration_name(db, migration.version);
  if (nebula::rt::result_is_err(applied)) {
    return err_result<bool>(nebula::rt::result_err_ref(applied));
  }
  if (!nebula::rt::result_ok_ref(applied).has_value()) {
    return err_result<bool>("sqlite migration history missing version " +
                            std::to_string(migration.version));
  }
  if (*nebula::rt::result_ok_ref(applied) != migration.name) {
    return err_result<bool>("sqlite migration history mismatch for version " +
                            std::to_string(migration.version));
  }
  return nebula::rt::ok_result<bool>(true);
}

nebula::rt::Result<void, std::string> record_migration(sqlite3* db, const MigrationSpec& migration) {
  auto stmt = prepare_statement(db,
                                "INSERT INTO __nebula_schema_migrations(version, name, applied_unix_ms) "
                                "VALUES (?, ?, ?);");
  if (nebula::rt::result_is_err(stmt)) {
    return err_void_result(nebula::rt::result_err_ref(stmt));
  }
  if (sqlite_api().bind_int64(nebula::rt::result_ok_ref(stmt).get(), 1, migration.version) != kSqliteOk ||
      sqlite_api().bind_text(nebula::rt::result_ok_ref(stmt).get(),
                             2,
                             migration.name.c_str(),
                             static_cast<int>(migration.name.size()),
                             sqlite_transient_destructor()) != kSqliteOk ||
      sqlite_api().bind_int64(nebula::rt::result_ok_ref(stmt).get(), 3, nebula::rt::unix_millis()) != kSqliteOk) {
    return err_void_result("failed to bind sqlite migration metadata");
  }
  const int rc = sqlite_api().step(nebula::rt::result_ok_ref(stmt).get());
  if (rc != kSqliteDone) {
    return err_void_result(sqlite_error_message(db, "record migration"));
  }
  return ok_void_result();
}

nebula::rt::Result<std::shared_ptr<nebula::rt::SqliteConnectionState>, std::string> open_connection_state(
    std::string path) {
  if (path.find('\0') != std::string::npos) {
    return err_result<std::shared_ptr<ConnectionState>>("sqlite path contains a null byte");
  }
  auto loaded = ensure_sqlite_loaded();
  if (nebula::rt::result_is_err(loaded)) {
    return err_result<std::shared_ptr<nebula::rt::SqliteConnectionState>>(nebula::rt::result_err_ref(loaded));
  }
  std::error_code ec;
  const auto db_path = std::filesystem::path(path);
  if (db_path.has_parent_path()) {
    std::filesystem::create_directories(db_path.parent_path(), ec);
    if (ec) {
      return err_result<std::shared_ptr<nebula::rt::SqliteConnectionState>>(
          "failed to create sqlite parent directories: " + db_path.parent_path().string() + " (" + ec.message() + ")");
    }
  }

  auto state = std::make_shared<ConnectionState>();
  const int flags = kSqliteOpenReadWrite | kSqliteOpenCreate | kSqliteOpenFullMutex;
  const int rc = sqlite_api().open_v2(path.c_str(), &state->db, flags, nullptr);
  auto* db = state->db;
  if (rc != kSqliteOk || db == nullptr) {
    return err_result<std::shared_ptr<ConnectionState>>(sqlite_error_message(db, "open sqlite database"));
  }
  if (sqlite_api().busy_timeout(db, 5000) != kSqliteOk) {
    return err_result<std::shared_ptr<ConnectionState>>(sqlite_error_message(db, "set sqlite busy timeout"));
  }

  auto wal = exec_sql(db, "PRAGMA journal_mode=WAL;");
  if (nebula::rt::result_is_err(wal)) {
    return err_result<std::shared_ptr<nebula::rt::SqliteConnectionState>>(nebula::rt::result_err_ref(wal));
  }
  auto sync = exec_sql(db, "PRAGMA synchronous=NORMAL;");
  if (nebula::rt::result_is_err(sync)) {
    return err_result<std::shared_ptr<nebula::rt::SqliteConnectionState>>(nebula::rt::result_err_ref(sync));
  }

  return nebula::rt::ok_result(std::move(state));
}

template <class Handle>
nebula::rt::Result<std::int64_t, std::string> execute(const Handle& handle,
                                                       std::string& sql,
                                                       const nebula::rt::JsonValue& params) {
  return with_connection<std::int64_t>(handle, [&](ConnectionState& state) {
    return with_statement<std::int64_t>(state, sql, params, execute_bound);
  });
}

template <class Handle>
nebula::rt::Result<ResultSet, std::string> query(const Handle& handle,
                                                  std::string& sql,
                                                  const nebula::rt::JsonValue& params) {
  return with_connection<ResultSet>(handle, [&](ConnectionState& state) {
    return with_statement<ResultSet>(state, sql, params, collect_query_rows);
  });
}

nebula::rt::Result<std::int64_t, std::string> migrate(ConnectionState& state,
                                                      const nebula::rt::JsonValue& migrations) {
  auto decoded = decode_migrations(migrations);
  if (nebula::rt::result_is_err(decoded)) {
    return err_result<std::int64_t>(nebula::rt::result_err_ref(decoded));
  }
  const auto& items = nebula::rt::result_ok_ref(decoded);
  if (items.empty()) return nebula::rt::ok_result<std::int64_t>(0);
  auto* db = state.db;
  if (!sqlite_api().get_autocommit(db)) {
    return err_result<std::int64_t>("sqlite migrations require a connection outside a transaction");
  }
  state.statement_cache.clear();
  auto current = current_schema_version(db);
  if (nebula::rt::result_is_err(current)) {
    return err_result<std::int64_t>(nebula::rt::result_err_ref(current));
  }
  const auto current_version = nebula::rt::result_ok_ref(current);
  const auto abort_migration = [&](std::string message) {
    if (!sqlite_api().get_autocommit(db)) {
      auto rollback = exec_sql(db, "ROLLBACK;");
      if (nebula::rt::result_is_err(rollback)) {
        state.rollback_failed = true;
        message += ", rollback failed: " + nebula::rt::result_err_ref(rollback);
      }
    }
    return err_result<std::int64_t>(std::move(message));
  };
  std::int64_t applied = 0;
  for (const auto& migration : items) {
    if (migration.version <= current_version) {
      auto verified = verify_applied_migration(db, migration);
      if (nebula::rt::result_is_err(verified)) {
        return err_result<std::int64_t>(nebula::rt::result_err_ref(verified));
      }
      continue;
    }
    auto begin = exec_sql(db, "BEGIN IMMEDIATE;");
    if (nebula::rt::result_is_err(begin)) {
      return err_result<std::int64_t>(nebula::rt::result_err_ref(begin));
    }
    auto applied_sql = exec_sql(db, migration.sql);
    if (nebula::rt::result_is_err(applied_sql)) return abort_migration(nebula::rt::result_err_ref(applied_sql));
    auto recorded = record_migration(db, migration);
    if (nebula::rt::result_is_err(recorded)) return abort_migration(nebula::rt::result_err_ref(recorded));
    auto committed = exec_sql(db, "COMMIT;");
    if (nebula::rt::result_is_err(committed)) return abort_migration(nebula::rt::result_err_ref(committed));
    ++applied;
  }
  return nebula::rt::ok_result<std::int64_t>(applied);
}

} // namespace

nebula::rt::Result<nebula::rt::SqliteConnection, std::string> __nebula_sqlite_open(std::string path) {
  auto state = open_connection_state(std::move(path));
  if (nebula::rt::result_is_err(state)) {
    return err_result<nebula::rt::SqliteConnection>(nebula::rt::result_err_ref(state));
  }
  return nebula::rt::ok_result(nebula::rt::SqliteConnection{std::move(nebula::rt::result_ok_ref(state))});
}

nebula::rt::Result<void, std::string> __nebula_sqlite_connection_close(nebula::rt::SqliteConnection self) {
  if (!self.state) return err_void_result("sqlite connection is uninitialized");
  std::lock_guard<std::mutex> lock(self.state->mutex);
  if (self.state->db) {
    self.state->statement_cache.clear();
    if (sqlite_api().close_v2(self.state->db) != kSqliteOk) {
      return err_void_result(sqlite_error_message(self.state->db, "close sqlite database"));
    }
    self.state->db = nullptr;
    self.state->owner = nullptr;
  }
  return ok_void_result();
}

nebula::rt::Result<nebula::rt::SqliteTransaction, std::string>
__nebula_sqlite_connection_begin_transaction(nebula::rt::SqliteConnection self) {
  auto transaction = std::make_shared<TransactionState>();
  return with_connection<nebula::rt::SqliteTransaction>(self, [&](ConnectionState& state) {
    auto begin = exec_sql(state.db, "BEGIN IMMEDIATE;");
    if (nebula::rt::result_is_err(begin)) {
      return err_result<nebula::rt::SqliteTransaction>(nebula::rt::result_err_ref(begin));
    }
    transaction->connection = self.state;
    state.owner = transaction.get();
    return nebula::rt::ok_result(nebula::rt::SqliteTransaction{std::move(transaction)});
  });
}

nebula::rt::Result<std::int64_t, std::string>
__nebula_sqlite_connection_execute(nebula::rt::SqliteConnection self,
                                   std::string sql,
                                   nebula::rt::JsonValue params) {
  return execute(self, sql, params);
}

nebula::rt::Result<nebula::rt::SqliteResultSet, std::string>
__nebula_sqlite_connection_query(nebula::rt::SqliteConnection self,
                                 std::string sql,
                                 nebula::rt::JsonValue params) {
  return query(self, sql, params);
}

nebula::rt::Result<std::int64_t, std::string>
__nebula_sqlite_connection_run_migrations(nebula::rt::SqliteConnection self,
                                          nebula::rt::JsonValue migrations) {
  return with_connection<std::int64_t>(self, [&](ConnectionState& state) {
    return migrate(state, migrations);
  });
}

nebula::rt::Result<std::int64_t, std::string>
__nebula_sqlite_transaction_execute(nebula::rt::SqliteTransaction self,
                                    std::string sql,
                                    nebula::rt::JsonValue params) {
  return execute(self, sql, params);
}

nebula::rt::Result<nebula::rt::SqliteResultSet, std::string>
__nebula_sqlite_transaction_query(nebula::rt::SqliteTransaction self,
                                  std::string sql,
                                  nebula::rt::JsonValue params) {
  return query(self, sql, params);
}

nebula::rt::Result<void, std::string> __nebula_sqlite_transaction_commit(nebula::rt::SqliteTransaction self) {
  return with_connection<void>(self, [](ConnectionState& state) { return exec_sql(state.db, "COMMIT;"); });
}

nebula::rt::Result<void, std::string> __nebula_sqlite_transaction_rollback(nebula::rt::SqliteTransaction self) {
  return with_connection<void>(self, [](ConnectionState& state) { return exec_sql(state.db, "ROLLBACK;"); });
}

nebula::rt::Result<std::int64_t, std::string> __nebula_sqlite_result_set_len(nebula::rt::SqliteResultSet self) {
  if (self.state == nullptr) return err_result<std::int64_t>("sqlite result set is uninitialized");
  return nebula::rt::ok_result<std::int64_t>(static_cast<std::int64_t>(self.state->rows.size()));
}

nebula::rt::Result<nebula::rt::SqliteRow, std::string>
__nebula_sqlite_result_set_row(nebula::rt::SqliteResultSet self, std::int64_t index) {
  if (self.state == nullptr) return err_result<nebula::rt::SqliteRow>("sqlite result set is uninitialized");
  if (index < 0 || static_cast<std::size_t>(index) >= self.state->rows.size()) {
    return err_result<nebula::rt::SqliteRow>("sqlite row index is out of range");
  }
  return nebula::rt::ok_result(nebula::rt::SqliteRow{self.state, index});
}

nebula::rt::Result<std::string, std::string> __nebula_sqlite_row_get_string(nebula::rt::SqliteRow self,
                                                                             std::string column) {
  std::string error;
  const auto* cell = find_cell(self, column, error);
  if (cell == nullptr) return err_result<std::string>(std::move(error));
  if (cell->kind != nebula::rt::SqliteCell::Kind::Text) {
    return err_result<std::string>("sqlite column is not a string/text value");
  }
  return nebula::rt::ok_result(cell->data);
}

nebula::rt::Result<std::int64_t, std::string> __nebula_sqlite_row_get_int(nebula::rt::SqliteRow self,
                                                                           std::string column) {
  std::string error;
  const auto* cell = find_cell(self, column, error);
  if (cell == nullptr) return err_result<std::int64_t>(std::move(error));
  if (cell->kind != nebula::rt::SqliteCell::Kind::Int) {
    return err_result<std::int64_t>("sqlite column is not an int value");
  }
  return nebula::rt::ok_result<std::int64_t>(cell->int_value);
}

nebula::rt::Result<bool, std::string> __nebula_sqlite_row_get_bool(nebula::rt::SqliteRow self,
                                                                    std::string column) {
  std::string error;
  const auto* cell = find_cell(self, column, error);
  if (cell == nullptr) return err_result<bool>(std::move(error));
  if (cell->kind == nebula::rt::SqliteCell::Kind::Int) {
    if (cell->int_value == 0) return nebula::rt::ok_result(false);
    if (cell->int_value == 1) return nebula::rt::ok_result(true);
  }
  if (cell->kind == nebula::rt::SqliteCell::Kind::Text) {
    if (cell->data == "false") return nebula::rt::ok_result(false);
    if (cell->data == "true") return nebula::rt::ok_result(true);
  }
  return err_result<bool>("sqlite column is not a bool-compatible value");
}

nebula::rt::Result<nebula::rt::JsonValue, std::string> __nebula_sqlite_row_get_json(nebula::rt::SqliteRow self,
                                                                                      std::string column) {
  std::string error;
  const auto* cell = find_cell(self, column, error);
  if (cell == nullptr) return err_result<nebula::rt::JsonValue>(std::move(error));
  if (cell->kind == nebula::rt::SqliteCell::Kind::Text) {
    return nebula::rt::json_parse(cell->data);
  }
  if (cell->kind == nebula::rt::SqliteCell::Kind::Int) {
    return nebula::rt::ok_result(nebula::rt::json_int_value(cell->int_value));
  }
  if (cell->kind == nebula::rt::SqliteCell::Kind::Null) {
    return nebula::rt::ok_result(nebula::rt::json_null_value());
  }
  return err_result<nebula::rt::JsonValue>("sqlite column is not a json-compatible value");
}

nebula::rt::Result<nebula::rt::Bytes, std::string> __nebula_sqlite_row_get_bytes(nebula::rt::SqliteRow self,
                                                                                   std::string column) {
  std::string error;
  const auto* cell = find_cell(self, column, error);
  if (cell == nullptr) return err_result<nebula::rt::Bytes>(std::move(error));
  if (cell->kind != nebula::rt::SqliteCell::Kind::Blob) {
    return err_result<nebula::rt::Bytes>("sqlite column is not a blob value");
  }
  return nebula::rt::ok_result(nebula::rt::Bytes{cell->data});
}

nebula::rt::Result<std::string, std::string> __nebula_sqlite_row_get_string_at(nebula::rt::SqliteRow self,
                                                                                std::int64_t index) {
  std::string error;
  const auto* cell = cell_at(self, index, error);
  if (cell == nullptr) return err_result<std::string>(std::move(error));
  if (cell->kind != nebula::rt::SqliteCell::Kind::Text) {
    return err_result<std::string>("sqlite column is not a string/text value");
  }
  return nebula::rt::ok_result(cell->data);
}

nebula::rt::Result<std::int64_t, std::string> __nebula_sqlite_row_get_int_at(nebula::rt::SqliteRow self,
                                                                              std::int64_t index) {
  std::string error;
  const auto* cell = cell_at(self, index, error);
  if (cell == nullptr) return err_result<std::int64_t>(std::move(error));
  if (cell->kind != nebula::rt::SqliteCell::Kind::Int) {
    return err_result<std::int64_t>("sqlite column is not an int value");
  }
  return nebula::rt::ok_result<std::int64_t>(cell->int_value);
}

nebula::rt::Result<bool, std::string> __nebula_sqlite_row_get_bool_at(nebula::rt::SqliteRow self,
                                                                       std::int64_t index) {
  std::string error;
  const auto* cell = cell_at(self, index, error);
  if (cell == nullptr) return err_result<bool>(std::move(error));
  if (cell->kind == nebula::rt::SqliteCell::Kind::Int) {
    if (cell->int_value == 0) return nebula::rt::ok_result(false);
    if (cell->int_value == 1) return nebula::rt::ok_result(true);
  }
  if (cell->kind == nebula::rt::SqliteCell::Kind::Text) {
    if (cell->data == "false") return nebula::rt::ok_result(false);
    if (cell->data == "true") return nebula::rt::ok_result(true);
  }
  return err_result<bool>("sqlite column is not a bool-compatible value");
}

nebula::rt::Result<nebula::rt::JsonValue, std::string> __nebula_sqlite_row_get_json_at(
    nebula::rt::SqliteRow self,
    std::int64_t index) {
  std::string error;
  const auto* cell = cell_at(self, index, error);
  if (cell == nullptr) return err_result<nebula::rt::JsonValue>(std::move(error));
  if (cell->kind == nebula::rt::SqliteCell::Kind::Text) {
    return nebula::rt::json_parse(cell->data);
  }
  if (cell->kind == nebula::rt::SqliteCell::Kind::Int) {
    return nebula::rt::ok_result(nebula::rt::json_int_value(cell->int_value));
  }
  if (cell->kind == nebula::rt::SqliteCell::Kind::Null) {
    return nebula::rt::ok_result(nebula::rt::json_null_value());
  }
  return err_result<nebula::rt::JsonValue>("sqlite column is not a json-compatible value");
}

nebula::rt::Result<nebula::rt::Bytes, std::string> __nebula_sqlite_row_get_bytes_at(nebula::rt::SqliteRow self,
                                                                                     std::int64_t index) {
  std::string error;
  const auto* cell = cell_at(self, index, error);
  if (cell == nullptr) return err_result<nebula::rt::Bytes>(std::move(error));
  if (cell->kind != nebula::rt::SqliteCell::Kind::Blob) {
    return err_result<nebula::rt::Bytes>("sqlite column is not a blob value");
  }
  return nebula::rt::ok_result(nebula::rt::Bytes{cell->data});
}
