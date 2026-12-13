#include "ui_model.hpp"

#include <iostream>
#include <string>

namespace {
using namespace app_platform_cpp::ui;

// Only the editable value (bit 2) can be patched in place. Enumerating
// subsets checks interactions as well as single-field changes.
constexpr int expected_kind(unsigned mask) {
  return mask == 0 ? 0 : mask == 4 ? 1 : 2;
}

constexpr int expected_code(unsigned mask) {
  return mask == 0 ? 0 : mask == 4 ? 111 : 200;
}

void change_slot(TypedActionSlot& slot, unsigned mask) {
  if (mask & 1) slot.action_id += "2";
  if (mask & 2) slot.action_code += 10;
  if (mask & 4) slot.role = "other";
  if (mask & 8) slot.accessibility_label += "!";
}

int typed_failures(const TypedUiViewModel& before) {
  int failures = 0;
  for (unsigned mask = 0; mask < 4096; ++mask) {
    auto after = before;
    if (mask & 1) after.title += "!";
    if (mask & 2) after.text.clear();
    if (mask & 4) after.editable_value.clear();
    if (mask & 8) ++after.spacing;
    change_slot(after.primary_action, mask >> 4);
    change_slot(after.secondary_action, mask >> 8);
    if (typed_patch_kind_code(before, after) != expected_kind(mask) ||
        typed_patch_code(before, after) != expected_code(mask))
      ++failures;
  }
  return failures;
}

int fast_failures(const FastPreviewTree& before) {
  int failures = 0;
  for (unsigned mask = 0; mask < 256; ++mask) {
    auto after = before;
    if (mask & 1) after.title += "!";
    if (mask & 2) after.text.clear();
    if (mask & 4) after.input_value = "new";
    if (mask & 8) ++after.spacing;
    if (mask & 16) after.input_action += "2";
    if (mask & 32) after.input_accessibility_label += "!";
    if (mask & 64) after.button_text += "!";
    if (mask & 128) after.button_action += "2";
    const auto op = fast_patch(before, after);
    const auto plan = fast_patch_plan(before, after);
    const int prop = mask == 4 ? 1 : 0;
    if (op.kind != (mask == 0 ? "noop" : prop ? "props" : "replace-root") ||
        op.node_id != (mask == 0 ? "" : prop ? "0.0.1" : "0") ||
        op.prop != (prop ? "value" : "") || op.value != (prop ? "new" : "") ||
        plan.kind_code != expected_kind(mask) || plan.node_code != prop ||
        plan.prop_code != prop || plan.value != op.value ||
        fast_patch_code(before, after) != expected_code(mask))
      ++failures;
  }
  return failures;
}

bool check_nodes() {
  const Node first{"Input", {{"action", "filter"}, {"value", "old"}}, {}};
  const Node before{"Column", {{"spacing", "12", false}}, {first, first}};
  auto edited = before;
  edited.children[0].props[1].value.clear();
  if (patch_kind(before, before) != "noop" ||
      patch_kind(before, edited) != "replace-prop:0.0:value=")
    return false;
  auto mixed = edited;
  mixed.props[0].value = "24";
  if (patch_kind(before, mixed) != "replace-root") return false;
  mixed = edited;
  mixed.children[1].props[1].value.clear();
  if (patch_kind(before, mixed) != "replace-root") return false;
  mixed = edited;
  mixed.children[0].props[0].value = "search";
  if (patch_kind(before, mixed) != "replace-root") return false;
  mixed = edited;
  mixed.children.push_back(first);
  if (patch_kind(before, mixed) != "replace-root") return false;
  mixed = edited;
  mixed.children[0].props[1] = {"value", "42", false};
  if (patch_kind(before, mixed) != "replace-root") return false;
  auto duplicate = first;
  duplicate.props.push_back(first.props[1]);
  auto changed = duplicate;
  changed.props[1].value.clear();
  if (patch_kind(duplicate, changed) != "replace-root") return false;
  mixed = edited;
  mixed.children[0].props.pop_back();
  return patch_kind(before, mixed) == "replace-root" &&
         patch_kind(mixed, before) == "replace-root";
}
} // namespace

int main() {
  const FastPreviewTree tree{"Ops", "Title", "targets", "filter", "Find", "Refresh", "update", 12};
  const int typed = typed_failures(typed_view_model_from_fast(tree));
  const int fast = fast_failures(tree);
  const bool nodes = check_nodes();
  std::cout << "typed failures=" << typed << "/4096, fast failures=" << fast
            << "/256, tree checks=" << (nodes ? "passed" : "failed") << '\n';
  return typed == 0 && fast == 0 && nodes ? 0 : 1;
}
