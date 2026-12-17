"""Describe tools and enforce their input and permission contracts."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from types import MappingProxyType

from tools import evaluate_athlete, valid_age, valid_pb


@dataclass(frozen=True)
class Field:
    description: str
    validator: Callable[[object], bool]
    required: bool = True


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    handler: Callable
    input_schema: Mapping[str, Field]
    permissions: frozenset[str] = frozenset()
    side_effects: tuple[str, ...] = ()
    cost: int = 0


class InvalidArguments(ValueError):
    def __init__(self, missing_fields=(), invalid_fields=()):
        self.missing_fields = list(missing_fields)
        self.invalid_fields = list(invalid_fields)
        super().__init__(
            f"Missing fields: {self.missing_fields}. Invalid fields: {self.invalid_fields}."
        )


class ToolRegistry:
    def __init__(self):
        self._tools = {}

    def register(self, tool):
        if tool.name in self._tools:
            raise ValueError(f"Tool already registered: {tool.name}")
        if type(tool.cost) is not int or tool.cost < 0:
            raise ValueError("Tool cost must be a nonnegative integer.")
        self._tools[tool.name] = replace(
            tool,
            input_schema=MappingProxyType(dict(tool.input_schema)),
            permissions=frozenset(tool.permissions),
            side_effects=tuple(tool.side_effects),
        )

    def get(self, name):
        if name not in self._tools:
            raise KeyError(f"Unregistered tool: {name}")
        return self._tools[name]

    def describe(self):
        return [
            {
                "name": tool.name,
                "description": tool.description,
                "input_schema": {
                    name: {"description": field.description, "required": field.required}
                    for name, field in tool.input_schema.items()
                },
                "permissions": sorted(tool.permissions),
                "side_effects": list(tool.side_effects),
                "cost": tool.cost,
            }
            for tool in self._tools.values()
        ]

    def prepare(self, name, arguments, permissions=()):
        tool = self.get(name)
        if not tool.permissions.issubset(permissions):
            raise PermissionError(f"Missing permissions for tool: {name}")
        if not isinstance(arguments, Mapping):
            raise InvalidArguments(invalid_fields=["arguments"])
        kwargs = dict(arguments)
        missing = []
        invalid = [str(key) for key in kwargs if key not in tool.input_schema]
        for name, field in tool.input_schema.items():
            value = kwargs.get(name)
            if value is None and field.required:
                missing.append(name)
            elif name in kwargs and not field.validator(value):
                invalid.append(name)
        if missing or invalid:
            raise InvalidArguments(missing, invalid)
        return tool, kwargs

    def execute(self, name, arguments, permissions=(), *, before_execute=None):
        tool, kwargs = self.prepare(name, arguments, permissions)
        if before_execute is not None:
            before_execute(tool)
        return tool.handler(**kwargs)


def default_registry():
    registry = ToolRegistry()
    registry.register(Tool(
        name="evaluate_athlete",
        description="Apply illustrative cutoffs to fictional 800 m athlete data.",
        handler=evaluate_athlete,
        input_schema={
            "age": Field("Positive whole years", valid_age),
            "pb_seconds": Field("Positive finite time in seconds", valid_pb),
        },
    ))
    return registry
