"""Structured preferences. No model call, inference or scoring."""
from typing import Literal, Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .registry import REGISTRY


class Contract(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False,
                              str_strip_whitespace=True)


class Criterion(Contract):
    feature: str
    unit: str

    @model_validator(mode="after")
    def check_definition(self) -> Self:
        if self.feature not in REGISTRY or REGISTRY[self.feature]["unit"] != self.unit:
            raise ValueError("Unknown feature or incompatible unit")
        return self


class Constraint(Criterion):
    op: Literal["lte", "gte"]
    value: float = Field(ge=0)

    @model_validator(mode="after")
    def check_range(self) -> Self:
        if self.unit=="%" and self.value>100 or self.unit=="шт." and not self.value.is_integer():
            raise ValueError("Outside feature domain")
        return self


class Preference(Criterion):
    direction: Literal["minimize","maximize"]
    weight: float = Field(gt=0)


class Preferences(Contract):
    schema_version: Literal[1] = 1
    city_id: Literal["ru-spb"] = "ru-spb"
    areas: list[Literal["spb","murino","kudrovo"]] = Field(min_length=1)
    mode: Literal["walking"] = "walking"
    constraints: list[Constraint] = []
    preferences: list[Preference] = []
    clarifications: list[str] = []
    unsupported: list[str] = []

    @model_validator(mode="after")
    def check_consistency(self) -> Self:
        if not any((self.constraints,self.preferences,self.clarifications,self.unsupported)):
            raise ValueError("No actionable instruction or clarification")
        if not all(self.unsupported+self.clarifications):
            raise ValueError("Empty message")
        if len(set(self.areas))!=len(self.areas):
            raise ValueError("Duplicate area")
        seen=set()
        for item in self.preferences:
            if item.feature in seen:
                raise ValueError("Duplicate soft criterion")
            seen.add(item.feature)
        bounds={}
        for item in self.constraints:
            low,high=bounds.get(item.feature,(0,float("inf")))
            if item.op=="lte":
                high=min(high,item.value)
            else:
                low=max(low,item.value)
            if low>high:
                raise ValueError("Contradiction requires clarification")
            bounds[item.feature]=(low,high)
        return self


class AIProvider[Request, Response](Protocol):
    def interpret(self, text: Request) -> Response: ...


def strict_preferences_schema() -> dict:
    """Transport schema only. Validate returned data again with Preferences."""
    schema=Preferences.model_json_schema()
    for model in [schema,*schema.get("$defs",{}).values()]:
        fields=model["properties"]
        model["required"]=list(fields)
        for field in fields.values():
            field.pop("default",None)
            if "const" in field:
                field["enum"]=[field.pop("const")]
        if "feature" in fields:
            fields["feature"]["enum"]=sorted(REGISTRY)
            fields["unit"]["enum"]=sorted({v["unit"] for v in REGISTRY.values()})
    return schema


class FixtureProvider:
    """Replay exact, explicitly supplied examples only. Unknown input is a test error."""
    def __init__(self, examples: dict[str,dict]):
        self.examples=examples

    def interpret(self, text: str) -> Preferences:
        return Preferences.model_validate(self.examples[text])
