"""Public object-query shapes shared by the executable and inert tool registrations."""
from typing import Annotated, Literal

from pydantic import ConfigDict, Field, SkipValidation, TypeAdapter, with_config
from typing_extensions import TypedDict


NonemptyName = Annotated[str, Field(min_length=1)]
Names = Annotated[list[NonemptyName], Field(min_length=1, max_length=64)]


@with_config(ConfigDict(extra="forbid", strict=True, json_schema_extra={"minProperties": 1}))
class NamedCondition(TypedDict, total=False):
    include: Names
    exclude: Names


@with_config(ConfigDict(extra="forbid", strict=True))
class TextCondition(TypedDict):
    key: NonemptyName
    any_of: Annotated[list[str], Field(min_length=1, max_length=64)]


@with_config(ConfigDict(extra="forbid", strict=True))
class TextState(TypedDict):
    key: NonemptyName
    value_state: Literal["missing", "blank", "populated"]


@with_config(ConfigDict(extra="forbid", strict=True))
class DictionaryCondition(TypedDict):
    source: Literal["attributes", "geometry"]
    key: NonemptyName
    any_of: Annotated[list[str | bool | int | float], Field(min_length=1, max_length=64)]


# Group membership and metadata key presence use the same side cardinality rule.
SIDE_MODES_SCHEMA = {
    "minProperties": 1,
    "allOf": [
        {"if": {"required": [side], "properties": {side: {"minItems": 2}}},
         "then": {"required": [side + "_mode"]},
         "else": {"not": {"required": [side + "_mode"]}}}
        for side in ("include", "exclude")
    ],
}


@with_config(ConfigDict(extra="forbid", strict=True, json_schema_extra=SIDE_MODES_SCHEMA))
class GroupCondition(TypedDict, total=False):
    include: Names
    exclude: Names
    include_mode: Literal["any", "all"]
    exclude_mode: Literal["any", "all"]


@with_config(ConfigDict(extra="forbid", strict=True))
class TextKey(TypedDict):
    key: NonemptyName


@with_config(ConfigDict(extra="forbid", strict=True))
class DictionaryKey(TypedDict):
    source: Literal["attributes", "geometry"]
    key: NonemptyName


TextSide = (Annotated[list[TextKey], Field(min_length=1, max_length=64)]
            | Annotated[list[TextCondition | TextState], Field(min_length=1, max_length=1)])
DictionarySide = (Annotated[list[DictionaryKey], Field(min_length=1, max_length=64)]
                  | Annotated[list[DictionaryCondition], Field(min_length=1, max_length=1)])


@with_config(ConfigDict(extra="forbid", strict=True, json_schema_extra=SIDE_MODES_SCHEMA))
class TextSides(TypedDict, total=False):
    include: TextSide
    exclude: TextSide
    include_mode: Literal["any", "all"]
    exclude_mode: Literal["any", "all"]


@with_config(ConfigDict(extra="forbid", strict=True, json_schema_extra=SIDE_MODES_SCHEMA))
class DictionarySides(TypedDict, total=False):
    include: DictionarySide
    exclude: DictionarySide
    include_mode: Literal["any", "all"]
    exclude_mode: Literal["any", "all"]


@with_config(ConfigDict(extra="forbid", strict=True, json_schema_extra={"minProperties": 1}))
class DictionaryValueSides(TypedDict, total=False):
    include: Annotated[list[DictionaryCondition], Field(min_length=1, max_length=1)]
    exclude: Annotated[list[DictionaryCondition], Field(min_length=1, max_length=1)]


DictionaryValues = Annotated[list[DictionaryCondition], Field(max_length=16)]
# Intersection review keeps its existing value-only contract.
DictionaryFilter = DictionaryValues | DictionaryValueSides


@with_config(ConfigDict(extra="forbid", strict=True))
class FilterFields(TypedDict, total=False):
    layer: NamedCondition | NonemptyName | Names
    name: NamedCondition | NonemptyName | Names
    object_type: NamedCondition | NonemptyName | Names
    block: NamedCondition | NonemptyName | Names
    group: GroupCondition
    material: NamedCondition | NonemptyName | Names
    name_contains: Annotated[str, Field(max_length=256)]
    user_text: Annotated[list[TextCondition | TextState], Field(max_length=16)] | TextSides
    user_dictionary: DictionaryValues | DictionarySides


# Validate inside the handler so invalid calls retain the public JSON error envelope.
ObjectFilters = SkipValidation[FilterFields]
ObjectScope = SkipValidation[Literal["current", "document", "inside_viewport"]]
ObjectResultMode = SkipValidation[Literal["objects", "hierarchy", "summary"]]
FILTERS = TypeAdapter(FilterFields)
