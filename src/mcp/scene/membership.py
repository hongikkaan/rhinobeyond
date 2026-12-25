"""One explicit Scene link transition, independent of SQLite and native transport."""
from dataclasses import dataclass
from functools import cached_property


@dataclass(frozen=True)
class MembershipChange:
    component_id: str
    scene_id: str
    operation: str
    before: tuple[str, ...]

    @cached_property
    def after(self) -> tuple[str, ...]:
        updated = set(self.before)
        if self.operation == "add":
            updated.add(self.scene_id)
        elif self.operation == "remove":
            updated.discard(self.scene_id)
        else:
            raise ValueError("Scene membership operation must be add or remove.")
        return tuple(sorted(updated))

    @property
    def changed(self) -> bool:
        return self.before != self.after

    def acknowledged(self, reply) -> bool:
        return (reply.get("component_id") == self.component_id
                and reply.get("scene_id") == self.scene_id
                and reply.get("operation") == self.operation
                and reply.get("changed") is self.changed
                and reply.get("mutation_applied") is self.changed)
