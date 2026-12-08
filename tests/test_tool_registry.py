import unittest
from unittest.mock import Mock

from tool_registry import Field, InvalidArguments, Tool, ToolRegistry, default_registry


class RegistryTests(unittest.TestCase):
    def setUp(self):
        self.registry = ToolRegistry()
        self.handler = Mock(return_value="checked")
        self.schema = {
            "value": Field("Integer", lambda value: type(value) is int),
            "label": Field("Optional text", lambda value: isinstance(value, str), False),
        }
        self.tool = Tool("sample", "Synthetic example", self.handler, self.schema,
                         frozenset({"research"}), ("records a local event",), 2)
        self.registry.register(self.tool)

    def test_metadata_and_schema_snapshot(self):
        self.schema.clear()
        metadata, = self.registry.describe()
        self.assertEqual(metadata["permissions"], ["research"])
        self.assertEqual(metadata["side_effects"], ["records a local event"])
        self.assertEqual(metadata["cost"], 2)
        self.assertEqual(metadata["description"], "Synthetic example")
        self.assertFalse(metadata["input_schema"]["label"]["required"])
        metadata["input_schema"].clear()
        self.assertEqual(self.registry.execute("sample", {"value": 2}, {"research"}), "checked")
        self.handler.assert_called_once_with(value=2)

    def test_invalid_arguments_never_execute(self):
        hook = Mock()
        with self.assertRaises(InvalidArguments) as raised:
            self.registry.execute("sample", {"label": 4, "extra": 0}, {"research"},
                                  before_execute=hook)
        self.assertEqual(raised.exception.missing_fields, ["value"])
        self.assertCountEqual(raised.exception.invalid_fields, ["extra", "label"])
        for arguments in (None, [], {"value": True}):
            with self.subTest(arguments=arguments), self.assertRaises(InvalidArguments):
                self.registry.execute("sample", arguments, {"research"})
        self.handler.assert_not_called()
        hook.assert_not_called()

    def test_rejects_unregistered_and_unpermitted_tools(self):
        with self.assertRaises(KeyError):
            self.registry.execute("unknown", {})
        with self.assertRaises(PermissionError):
            self.registry.execute("sample", {"value": 1})
        self.handler.assert_not_called()

    def test_rejects_duplicate_and_invalid_cost(self):
        with self.assertRaises(ValueError):
            self.registry.register(self.tool)
        for cost in (-1, True, 1.5):
            with self.subTest(cost=cost), self.assertRaises(ValueError):
                self.registry.register(Tool("other", "Other", self.handler, {}, cost=cost))

    def test_default_screening_tool(self):
        result = default_registry().execute("evaluate_athlete", {"age": 20, "pb_seconds": 109})
        self.assertEqual(result["status"], "does_not_meet_illustrative_thresholds")
