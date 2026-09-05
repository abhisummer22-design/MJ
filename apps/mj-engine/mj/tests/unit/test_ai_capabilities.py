"""Unit tests for mj.ai.capabilities — real, disclosed model capability classification."""

from mj.ai.capabilities import (
    KNOWN_REASONING_MODEL_FAMILIES,
    CapabilityLevel,
    classify_model,
    is_known_reasoning_model,
    reasoning_level,
)


def test_recognizes_the_real_model_this_deployment_actually_defaults_to():
    """qwen3:14b is SelfHostedAIAdapter's own real hardcoded default model
    (self_hosted.py) — the concrete regression this module closes: it must
    no longer be judged only "BASIC" reasoning like every other model."""
    assert is_known_reasoning_model("qwen3:14b") is True
    assert reasoning_level("qwen3:14b") == CapabilityLevel.STRONG


def test_recognizes_other_real_named_reasoning_releases():
    assert is_known_reasoning_model("qwq:32b") is True
    assert is_known_reasoning_model("deepseek-r1:32b") is True
    assert is_known_reasoning_model("deepseek-r1-distill-qwen-14b") is True
    assert is_known_reasoning_model("phi4-reasoning:14b") is True


def test_matching_is_case_insensitive_since_a_real_tag_could_be_cased_either_way():
    assert is_known_reasoning_model("Qwen3:14B") is True


def test_an_unrecognized_model_is_not_flagged_strong_but_is_not_judged_weak_either():
    """Absence from a real but necessarily incomplete list is evidence of
    nothing — this only ever asserts what is_known_reasoning_model itself
    returns (False), never a claim that the model reasons poorly."""
    assert is_known_reasoning_model("gemma3:12b") is False
    assert is_known_reasoning_model("llama3:8b") is False
    assert reasoning_level("gemma3:12b") == CapabilityLevel.BASIC


def test_an_empty_or_missing_id_is_handled_honestly_not_a_crash():
    assert is_known_reasoning_model("") is False
    assert reasoning_level("") == CapabilityLevel.BASIC


def test_classify_model_builds_a_real_discovered_model_end_to_end():
    entry = classify_model("qwen3:14b")
    assert entry.id == "qwen3:14b"
    assert entry.capabilities.reasoning == CapabilityLevel.STRONG

    entry = classify_model("gemma3:12b")
    assert entry.id == "gemma3:12b"
    assert entry.capabilities.reasoning == CapabilityLevel.BASIC


def test_the_known_family_list_is_real_and_non_empty():
    """A guard against an accidental empty-list regression silently making
    every model look unclassified."""
    assert len(KNOWN_REASONING_MODEL_FAMILIES) > 0
    assert "qwen3" in KNOWN_REASONING_MODEL_FAMILIES
