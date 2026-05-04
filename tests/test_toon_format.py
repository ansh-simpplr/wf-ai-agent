"""
Tests for the TOON (Token-Oriented Object Notation) utility module.

The pure TOON encode/decode tests only require the ``toons`` library.
The utility-wrapper tests require ``utils.toon_format``.
The integration tests require the full SDK stack and are skipped if
the SDK is not installed.
"""

from __future__ import annotations

import json

import pytest
import toons

# ---------------------------------------------------------------------------
# Direct toons library tests (no project imports needed)
# ---------------------------------------------------------------------------


class TestToonsDirect:
    """Tests that exercise the toons library directly, verifying it works
    correctly in this Python environment."""

    def test_simple_object_roundtrip(self):
        data = {"name": "Alice", "age": 30}
        encoded = toons.dumps(data)
        assert isinstance(encoded, str)
        assert len(encoded) > 0
        decoded = toons.loads(encoded)
        assert decoded == data

    def test_nested_object_roundtrip(self):
        data = {"context": {"task": "summarize", "lang": "en"}, "count": 5}
        assert toons.loads(toons.dumps(data)) == data

    def test_uniform_array_of_objects(self):
        data = {
            "users": [
                {"id": 1, "name": "Alice", "role": "admin"},
                {"id": 2, "name": "Bob", "role": "user"},
            ]
        }
        assert toons.loads(toons.dumps(data)) == data

    def test_primitive_array(self):
        data = {"tags": ["python", "rust", "toon"]}
        assert toons.loads(toons.dumps(data)) == data

    def test_empty_object(self):
        assert toons.loads(toons.dumps({})) == {}

    def test_boolean_and_null(self):
        data = {"active": True, "deleted": False, "middle_name": None}
        assert toons.loads(toons.dumps(data)) == data

    def test_token_efficiency_for_uniform_arrays(self):
        """TOON should produce shorter output than JSON for uniform arrays."""
        data = {
            "employees": [
                {
                    "id": i,
                    "name": f"Employee_{i}",
                    "dept": "Engineering",
                    "salary": 80000 + i * 1000,
                }
                for i in range(10)
            ]
        }
        toon_str = toons.dumps(data)
        json_str = json.dumps(data, separators=(",", ":"), ensure_ascii=False)
        assert len(toon_str) < len(json_str), (
            f"TOON ({len(toon_str)} chars) should be shorter than JSON ({len(json_str)} chars) "
            "for uniform arrays"
        )


# ---------------------------------------------------------------------------
# Utility module tests (require utils.toon_format)
# ---------------------------------------------------------------------------

try:
    from utils.toon_format import (
        encode_for_llm,
        from_toon,
        json_to_toon,
        to_toon,
        toon_to_json,
        toon_wrap,
    )

    _TOON_UTILS_AVAILABLE = True
except ModuleNotFoundError as e:
    if e.name and e.name.startswith("agent"):
        _TOON_UTILS_AVAILABLE = False
    else:
        raise

_skip_if_no_utils = pytest.mark.skipif(
    not _TOON_UTILS_AVAILABLE,
    reason="utils.toon_format not importable",
)


@_skip_if_no_utils
class TestToToonFromToon:
    def test_roundtrip(self):
        data = {"name": "Alice", "age": 30}
        assert from_toon(to_toon(data)) == data

    def test_nested(self):
        data = {"context": {"task": "summarize"}, "count": 5}
        assert from_toon(to_toon(data)) == data


@_skip_if_no_utils
class TestJsonConversion:
    def test_json_to_toon(self):
        toon_str = json_to_toon('{"name": "Alice", "age": 30}')
        assert isinstance(toon_str, str)
        assert "Alice" in toon_str

    def test_toon_to_json_roundtrip(self):
        original = {"items": [1, 2, 3]}
        json_str = toon_to_json(to_toon(original))
        assert json.loads(json_str) == original

    def test_toon_to_json_with_indent(self):
        json_str = toon_to_json(to_toon({"key": "value"}), indent=2)
        assert "\n" in json_str


@_skip_if_no_utils
class TestEncodeForLlm:
    def test_toon_mode(self):
        result = encode_for_llm({"name": "Alice"}, use_toon=True)
        assert "Alice" in result

    def test_json_mode(self):
        result = encode_for_llm({"name": "Alice"}, use_toon=False)
        assert json.loads(result) == {"name": "Alice"}

    def test_default_is_json(self):
        """Default use_toon=False keeps backwards-compatible JSON output."""
        result = encode_for_llm({"name": "Alice"})
        assert json.loads(result) == {"name": "Alice"}

    def test_toon_fallback_to_json(self):
        from unittest.mock import patch

        with patch("utils.toon_format.toons") as mock_toons:
            mock_toons.dumps.side_effect = RuntimeError("encoding failed")
            result = encode_for_llm(
                {"name": "Alice"}, use_toon=True, fallback_to_json=True
            )
        assert json.loads(result) == {"name": "Alice"}

    def test_toon_no_fallback_raises(self):
        from unittest.mock import patch

        with patch("utils.toon_format.toons") as mock_toons:
            mock_toons.dumps.side_effect = RuntimeError("encoding failed")
            with pytest.raises(RuntimeError, match="encoding failed"):
                encode_for_llm({"name": "Alice"}, use_toon=True, fallback_to_json=False)


@_skip_if_no_utils
class TestToonWrap:
    def test_code_block_format(self):
        result = toon_wrap({"key": "value"})
        assert result.startswith("```toon\n")
        assert result.endswith("\n```")

    def test_with_label(self):
        result = toon_wrap({"key": "value"}, label="My Data")
        assert result.startswith("## My Data\n```toon\n")


# ---------------------------------------------------------------------------
# Integration with build_agent_inputs
# ---------------------------------------------------------------------------

try:
    from api.agent_service import build_agent_inputs

    _AGENT_SERVICE_AVAILABLE = True
except ImportError:
    _AGENT_SERVICE_AVAILABLE = False

_skip_if_no_agent = pytest.mark.skipif(
    not _AGENT_SERVICE_AVAILABLE,
    reason="api.agent_service not importable (SDK not installed)",
)


@_skip_if_no_agent
class TestBuildAgentInputsIntegration:
    def test_data_field_with_toon(self):
        payload = {
            "survey_id": "s1",
            "responses": [{"q": "How?", "a": "Good"}],
        }
        inputs = build_agent_inputs(
            smtip_tid="tid",
            smtip_feature="feat",
            use_toon=True,
            survey_data=payload,
        )
        assert isinstance(inputs["survey_data"], str)
        assert toons.loads(inputs["survey_data"]) == payload
        assert inputs["survey_data"] != json.dumps(payload)

    def test_data_field_default_uses_json(self):
        """Omitting use_toon should keep the historical JSON behavior."""
        payload = {"survey_id": "s1", "responses": []}
        inputs = build_agent_inputs(
            smtip_tid="tid",
            smtip_feature="feat",
            survey_data=payload,
        )
        assert isinstance(inputs["survey_data"], str)
        assert json.loads(inputs["survey_data"]) == payload

    def test_data_field_without_toon(self):
        inputs = build_agent_inputs(
            smtip_tid="tid",
            smtip_feature="feat",
            use_toon=False,
            survey_data={"survey_id": "s1", "responses": []},
        )
        parsed = json.loads(inputs["survey_data"])
        assert parsed["survey_id"] == "s1"

    def test_non_data_dict_field_unchanged(self):
        """Dict fields without _data suffix should pass through as-is."""
        meta = {"key": "value"}
        inputs = build_agent_inputs(
            smtip_tid="tid",
            smtip_feature="feat",
            config=meta,
        )
        assert inputs["config"] is meta
