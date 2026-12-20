#pragma once

#include "frontend/ast.hpp"
#include "frontend/types.hpp"

#include <algorithm>
#include <memory>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <vector>

namespace nebula::frontend {

// Resolve nested record slots in declaration order, independent of the
// order in which source modules were supplied.
class RecordLayouts {
  struct Record {
    const Struct *syntax;
    std::shared_ptr<BorrowedRecord> layout;
    std::vector<const BorrowedRecord *> children;
    std::vector<Record *> users;
    std::size_t waiting = 0;
  };
  std::unordered_map<const BorrowedRecord *, Record> records_;
  std::vector<Record *> order_;

  static void build(Record &entry, const auto &error) {
    const auto &st = *entry.syntax;
    auto &layout = *entry.layout;
    std::unordered_map<std::string, std::size_t> indices;
    for (const auto &name : st.lifetimes) {
      if (!indices.emplace(name, indices.size()).second)
        error("NBL-T161", "duplicate lifetime: '" + name, st.span);
    }
    if (indices.size() != st.lifetimes.size())
      return;
    std::vector<bool> used(indices.size());
    bool valid = true;
    std::unordered_set<std::string> labels;
    for (std::size_t i = 0; i < st.fields.size(); ++i) {
      const auto &field = st.fields[i];
      if (!labels.insert(field.name).second)
        error("NBL-T173", "duplicate borrowed record field: " + field.name, field.span);
      layout.by_ref.push_back(!field.lifetime.empty());
      layout.shared.push_back(field.shared);
      const auto append = [&](std::string path, const std::string &name, bool shared) {
        const auto pos = indices.find(name);
        if (pos == indices.end()) {
          valid = false;
          error("NBL-T162", "undeclared field lifetime: '" + name, field.span);
          return;
        }
        used[pos->second] = true;
        layout.slots.push_back({std::move(path), pos->second, shared});
      };
      const auto *child = entry.children[i];
      // Type resolution reports a missing or ill-formed child at its
      // declaration. It cannot supply a valid layout to this record.
      if (!field.type.lifetimes.empty() &&
          (!child || child->arity != field.type.lifetimes.size() || child->slots.empty()))
        return;
      if (child) {
        layout.depth = std::max(layout.depth, child->depth + 1);
        layout.reference_count += child->reference_count;
      }
      layout.reference_count += !field.lifetime.empty();
      if (layout.reference_count > 4096 || layout.depth > 128) {
        error("NBL-T184", "record exceeds 4096 reference fields or 128 nested levels", field.span);
        layout.slots.clear();
        return;
      }
      if (field.shared) {
        layout.readonly_paths.push_back(field.name);
      } else if (child) {
        for (const auto &path : child->readonly_paths)
          layout.readonly_paths.push_back(field.name + "." + path);
      }
      if (!field.lifetime.empty()) {
        // A loan of the wrapper can shorten every child to its own
        // lifetime. Only by-value nesting keeps independent channels.
        if (child && std::ranges::any_of(field.type.lifetimes, [&](const auto &name) {
              return name != field.lifetime;
            })) {
          error("NBL-T183", "a reference to a record must use its own lifetime throughout",
                field.span);
          return;
        }
        append(field.name, field.lifetime, field.shared);
      } else if (child) {
        for (const auto &leaf : child->slots)
          append(field.name + "." + leaf.path, field.type.lifetimes.at(leaf.lifetime), leaf.shared);
      }
    }
    if (valid && (layout.slots.empty() || std::ranges::find(used, false) != used.end()))
      error("NBL-T173", "each record lifetime must name a reference field", st.span);
  }

public:
  std::shared_ptr<const BorrowedRecord> declare(const Struct &st, const auto &error) {
    if (st.lifetimes.empty()) {
      for (const auto &field : st.fields) {
        if (!field.lifetime.empty())
          error("NBL-T173", "a ref field needs a record lifetime", field.span);
      }
      return {};
    }
    if (!st.annotations.empty())
      error("NBL-T173", "borrowed records do not accept annotations", st.span);
    auto layout = std::make_shared<BorrowedRecord>();
    layout->arity = st.lifetimes.size();
    records_.emplace(
      layout.get(), Record{&st, layout, std::vector<const BorrowedRecord *>(st.fields.size()), {}});
    order_.push_back(&records_.at(layout.get()));
    return layout;
  }

  void link(const Struct &st, const BorrowedRecord &layout, const auto &resolve) {
    auto &entry = records_.at(&layout);
    if (&st != entry.syntax)
      return; // Duplicate declarations have already been diagnosed.
    const auto &fields = st.fields;
    for (std::size_t i = 0; i < fields.size(); ++i) {
      const auto &field = fields[i];
      if (field.type.lifetimes.empty() ||
          std::ranges::find(st.type_params, field.type.name) != st.type_params.end())
        continue;
      const auto *child = resolve(field.type);
      if (!child)
        continue;
      entry.children[i] = child;
      records_.at(child).users.push_back(&entry);
      ++entry.waiting;
    }
  }

  bool empty() const { return records_.empty(); }

  void finish(const auto &error) {
    std::vector<Record *> ready;
    for (auto *entry : order_) {
      if (!entry->waiting)
        ready.push_back(entry);
    }
    for (std::size_t i = 0; i < ready.size(); ++i) {
      auto *record = ready[i];
      build(*record, error);
      for (auto *parent : record->users) {
        if (--parent->waiting == 0)
          ready.push_back(parent);
      }
    }
    for (const auto *entry : order_) {
      if (entry->waiting)
        error("NBL-T184", "nested borrow layout depends on a cycle", entry->syntax->span);
    }
  }
};

} // namespace nebula::frontend
