"""Internal evidence-layer match accumulator for declarative evaluators."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping

from .evaluator_schema import EvidenceLayer
from .identifiers import ReferenceId


@dataclass(slots=True)
class MatchedLayers:
    by_layer: dict[EvidenceLayer, list[ReferenceId]] = field(default_factory=dict)
    contextual_ids: list[ReferenceId] = field(default_factory=list)

    def add(self, layer: EvidenceLayer, record_id: ReferenceId) -> None:
        self.by_layer.setdefault(layer, [])
        if record_id not in self.by_layer[layer]:
            self.by_layer[layer].append(record_id)

    def add_contextual(self, record_id: ReferenceId) -> None:
        if record_id not in self.contextual_ids:
            self.contextual_ids.append(record_id)

    def layer_ids(self, layer: EvidenceLayer) -> tuple[ReferenceId, ...]:
        return tuple(sorted(self.by_layer.get(layer, []), key=str))

    def frozen(self) -> Mapping[EvidenceLayer, tuple[ReferenceId, ...]]:
        return {
            layer: self.layer_ids(layer)
            for layer in EvidenceLayer
            if layer in self.by_layer
        }

    @property
    def admitted_ids(self) -> tuple[ReferenceId, ...]:
        seen = {str(ref): ref for ids in self.by_layer.values() for ref in ids}
        return tuple(seen[key] for key in sorted(seen))

    @property
    def all_ids(self) -> tuple[ReferenceId, ...]:
        seen = {
            str(ref): ref for ref in (*self.admitted_ids, *self.contextual_ids)
        }
        return tuple(seen[key] for key in sorted(seen))


__all__ = ["MatchedLayers"]
