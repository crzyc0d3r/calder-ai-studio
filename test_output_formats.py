"""Offline contracts for structured output across Chat Completions gateways."""
from copy import deepcopy
import json
import unittest

from calder import local
from calder.output_formats import prepare


class OutputFormatTests(unittest.TestCase):
    def setUp(self):
        tools = [dict(id=key, type="function", function=dict(name=key, arguments="{}"))
                 for key in ("search", "record")]
        self.messages = [
            dict(role="system", content="Only cite the records.", name="writer"),
            dict(role="user", content="Which terms apply?"),
            dict(role="assistant", content="", tool_calls=tools),
            dict(role="tool", tool_call_id="search", content="A policy."),
            dict(role="tool", tool_call_id="record", content="An order."),
            dict(role="user", content="Answer now."),
        ]

    def test_unstructured_calls_and_native_schemas_pass_through(self):
        schema = local.claims_format(2)
        for mode, fmt in (("schema", schema), ("schema", None), ("json", None), ("prompt", None)):
            messages, wire = prepare(mode, self.messages, fmt)
            self.assertIs(messages, self.messages)
            self.assertIs(wire, fmt)

    def test_gateway_modes_preserve_history_and_all_schema_constraints(self):
        schemas = [
            local.claims_format(2),
            local.claims_format(1, quote="One sentence."),
            local._format("claim_review", local._object(
                supported=dict(type="boolean"), unsupported=local._indices(3))),
            local._format("investigation", local._object(
                method=dict(type="string", enum=["dense", "hybrid"]))),
            local._format("critique", local._object(feedback=dict(type="string"))),
            local._format("extraction", local._object(
                complete=dict(type="boolean"), facts=dict(type="array", items=local._object(
                    quote=dict(type="string"), document=dict(type="integer"))))),
        ]
        original = deepcopy(self.messages)
        for fmt in schemas:
            before = deepcopy(fmt)
            for mode in ("json", "prompt"):
                with self.subTest(mode=mode, name=fmt["json_schema"]["name"]):
                    messages, wire = prepare(mode, self.messages, fmt)
                    self.assertEqual(wire, {"type": "json_object"} if mode == "json" else None)
                    self.assertEqual(messages[1:], original[1:])
                    self.assertEqual(messages[0]["role"], "system")
                    self.assertEqual(messages[0]["name"], "writer")
                    text = messages[0]["content"]
                    self.assertTrue(text.startswith(original[0]["content"]))
                    self.assertIn("JSON object", text)
                    self.assertEqual(json.loads(text.splitlines()[-1]), before["json_schema"]["schema"])
                    self.assertEqual(self.messages, original)
                    self.assertEqual(fmt, before)

    def test_missing_system_message_is_added_before_the_conversation(self):
        turns = self.messages[1:]
        messages, wire = prepare("prompt", turns, local.claims_format(2))
        self.assertIsNone(wire)
        self.assertEqual(messages[0]["role"], "system")
        self.assertEqual(messages[1:], turns)
        self.assertEqual(turns, self.messages[1:])

    def test_existing_text_parts_are_kept_without_modifying_the_original(self):
        original = [dict(role="system", content=[dict(type="text", text="Use evidence.")])]
        messages, wire = prepare("json", original, {"type": "json_object"})
        self.assertEqual(wire, {"type": "json_object"})
        self.assertEqual(messages[0]["content"][:-1], original[0]["content"])
        self.assertIn("JSON object", messages[0]["content"][-1]["text"])

    def test_invalid_mode_or_incomplete_schema_cannot_drop_constraints(self):
        for mode, fmt in (("unknown", local.claims_format(1)), ("prompt", {"type": "json_schema"}),
                          ("json", {"type": "json_schema", "json_schema": {"schema": {"type": "array"}}})):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                prepare(mode, self.messages, fmt)
