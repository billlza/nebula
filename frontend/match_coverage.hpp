#pragma once

#include "frontend/match_test.hpp"

#include <algorithm>
#include <compare>
#include <cstddef>
#include <map>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

namespace nebula::frontend {

// A finite pattern can still expand an unbounded number of type nodes.
// For example, every Next in Grow<T> = Next(Grow<Pair<T,T>>) doubles T.
// Count substituted occurrences before the ordinary type builder copies
// them. A substituted argument already belongs to the enclosing context.
class PatternTypeBudget {
public:
  bool exhausted() const { return exhausted_; }

  bool charge(const Ty& type, const std::vector<std::string>& parameters,
              const std::vector<Ty>& arguments) {
    if (exhausted_) return false;
    struct Pending {
      const Ty* type;
      std::size_t depth;
      bool substitute;
    };
    std::vector<Pending> pending{{&type, 0, true}};
    while (!pending.empty()) {
      auto [current, depth, substitute] = pending.back();
      pending.pop_back();
      if (remaining_ == 0 || depth >= 512) {
        exhausted_ = true;
        return false;
      }
      --remaining_;
      if (substitute && current->kind == Ty::Kind::TypeParam) {
        for (std::size_t i = 0; i < parameters.size() && i < arguments.size(); ++i) {
          if (parameters[i] != current->name) continue;
          current = &arguments[i];
          substitute = false;
          break;
        }
      }
      for (const auto& arg : current->type_args) pending.push_back({&arg, depth + 1, substitute});
      for (const auto& arg : current->callable_params) pending.push_back({&arg, depth + 1, substitute});
      if (current->callable_ret) pending.push_back({current->callable_ret.get(), depth + 1, substitute});
    }
    return true;
  }

private:
  std::size_t remaining_ = 1U << 16;
  bool exhausted_ = false;
};

// Each arm is a conjunction of tag/Bool choices. The covered set is an
// ordered decision diagram over the paths actually tested, never the product
// of the fields' types. Different field orders share the same path numbers.
// An omitted test takes every branch. Unmentioned alternatives share a
// default edge, and equal suffixes are interned once for the whole match.
class MatchCoverage {
public:
  MatchCoverage() = default;
  MatchCoverage(const MatchCoverage&) = delete;
  MatchCoverage& operator=(const MatchCoverage&) = delete;

  enum class Result { Useful, Covered, TooComplex };

  Result check(const MatchTest& arm, bool guarded, const auto& alternatives) {
    if (exhausted_) return Result::TooComplex;
    if (complete()) return Result::Covered;
    choices_.clear();
    std::vector<std::size_t> paths(arm.steps.size() + 1);
    for (std::size_t i = 0; i < arm.steps.size(); ++i) {
      const auto& step = arm.steps[i];
      const auto input = paths.at(step.source);
      if (step.kind != MatchTest::Kind::Field) {
        paths_[input].width = step.kind == MatchTest::Kind::Bool ? 2 : alternatives(step.source);
        choices_.emplace_back(input, step.choice);
      }
      if (step.kind != MatchTest::Kind::Bool) {
        const auto [it, added] = index_.emplace(std::pair{input, step.name}, paths_.size());
        if (added) {
          // A payload edge has no field label. Its parent tag is always
          // tested first, including single-variant constructors.
          const bool field = step.kind == MatchTest::Kind::Field;
          paths_.push_back({input, field ? step.name : std::string{}, 0});
        }
        paths[i + 1] = it->second;
      }
    }
    std::sort(choices_.begin(), choices_.end());
    memo_.clear();
    const auto updated = extend(root_, 0, 0);
    if (exhausted_) return Result::TooComplex;
    if (updated == root_) return Result::Covered;
    if (!guarded) root_ = updated;
    return Result::Useful;
  }

  bool complete() const { return root_ == full; }
  bool exhausted() const { return exhausted_; }

  struct Witness {
    std::optional<std::size_t> choice;
    std::map<std::string, Witness> children;
  };

  // Preserve the complete list of missing unary constructors. At a
  // product type one concrete witness suffices: enumerating all uncovered
  // combinations could make the diagnostic itself exponentially large.
  void visit_missing(const auto& visit) const {
    Witness root;
    const auto walk = [&](const auto& self, Id id, Witness& current) -> void {
      if (id == full) return;
      if (id == empty) {
        visit(root);
        return;
      }
      const auto& node = *nodes_.at(id);
      if (!paths_[node.path].field.empty()) {
        while (id != empty) {
          const auto& test = *nodes_.at(id);
          std::size_t choice = 0;
          const auto width = paths_[test.path].width;
          while (choice < width && test.child(choice) == full) ++choice;
          if (choice == width) throw std::logic_error("unreduced complete match decision");
          locate(root, test.path).choice = choice;
          id = test.child(choice);
        }
        visit(root);
        return;
      }
      for (std::size_t i = 0; i < paths_[node.path].width; ++i) {
        const auto branch = node.child(i);
        if (branch == full) continue;
        current.choice = i;
        if (branch == empty) visit(root);
        else self(self, branch, current.children[""]);
        current.children.clear();
      }
    };
    walk(walk, root_, root);
  }

private:
  using Id = std::size_t;
  static constexpr Id empty = 0;
  static constexpr Id full = 1;
  struct Path {
    std::size_t parent;
    std::string field;
    std::size_t width;
  };
  struct Node {
    std::size_t path;
    Id other;
    std::map<std::size_t, Id> edges;
    auto operator<=>(const Node&) const = default;

    Id child(std::size_t index) const {
      const auto it = edges.find(index);
      return it == edges.end() ? other : it->second;
    }
  };

  Id root_ = empty;
  std::vector<Path> paths_{{0, {}, 0}};
  std::map<std::pair<std::size_t, std::string>, std::size_t> index_;
  std::map<Node, Id> interned_;
  std::vector<const Node*> nodes_{nullptr, nullptr};
  std::vector<std::pair<std::size_t, std::size_t>> choices_;
  std::map<std::pair<Id, std::size_t>, Id> memo_;

  // Even a reduced decision diagram can be exponential for adversarial
  // inputs. Bound recursion and total visited/copied edges per match. A
  // budget error rejects the match, never guessing usefulness or coverage.
  std::size_t remaining_ = 1U << 19;
  bool exhausted_ = false;

  Witness& locate(Witness& root, std::size_t path) const {
    if (path == 0) return root;
    const auto& segment = paths_.at(path);
    return locate(root, segment.parent).children[segment.field];
  }

  Id intern(Node node) {
    const auto width = paths_.at(node.path).width;
    if (node.edges.size() == width) node.other = empty;
    std::erase_if(node.edges, [&](const auto& edge) { return edge.second == node.other; });
    if (node.edges.empty()) return node.other;
    if (node.edges.size() == width &&
        std::all_of(node.edges.begin(), node.edges.end(),
                    [](const auto& edge) { return edge.second == full; })) {
      return full;
    }
    const auto [it, added] = interned_.emplace(std::move(node), nodes_.size());
    if (added) nodes_.push_back(&it->first);
    return it->second;
  }

  // Union one arm with an existing suffix. When this arm skips a path,
  // apply the same suffix to each distinct edge only once.
  Id extend(Id old, std::size_t offset, std::size_t depth) {
    if (old == full || offset == choices_.size()) return full;
    const auto key = std::pair{old, offset};
    if (const auto it = memo_.find(key); it != memo_.end()) return it->second;
    const auto [path, choice] = choices_[offset];
    const auto* prior = nodes_.at(old);
    const bool reuse = prior && prior->path <= path;
    const auto cost = 2 + (reuse ? prior->edges.size() : 0);
    if (depth >= 512 || cost > remaining_) {
      exhausted_ = true;
      return old;
    }
    remaining_ -= cost;
    Node node = reuse ? *prior : Node{path, old, {}};
    if (node.path == path) {
      const auto before = node.child(choice);
      const auto after = extend(before, offset + 1, depth + 1);
      if (after == before) {
        memo_.emplace(key, old);
        return old;
      }
      node.edges[choice] = after;
    } else {
      if (node.edges.size() < paths_[node.path].width) {
        node.other = extend(node.other, offset, depth + 1);
      }
      for (auto& edge : node.edges) {
        if (exhausted_) return old;
        edge.second = extend(edge.second, offset, depth + 1);
      }
    }
    if (exhausted_) return old;
    const auto result = intern(std::move(node));
    memo_.emplace(key, result);
    return result;
  }
};

} // namespace nebula::frontend
