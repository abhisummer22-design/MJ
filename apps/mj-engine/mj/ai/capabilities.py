"""Real, disclosed model capability classification for AI provider adapters.

Ports the same real, disclosed reasoning-model recognition AIQA's own
`ai_router.rs::is_known_reasoning_model` uses (a separate project, its own
repo — this module is a fresh implementation for MJ's own Python codebase,
not shared code) — a small, honestly-scoped list of real, publicly
documented reasoning-tuned model families, matched against a model's own
real id. This deployment has no eval harness, so "strong reasoning" here
means "a real, named, documented reasoning-tuned release", not a measured
benchmark score.

A model whose id matches none of these is NOT thereby judged to have
*weak* reasoning — it stays at the honest `BASIC` floor (a real text-
generation model can reason to some degree; not independently benchmarked
here). This list can only ever upgrade a real, recognized release to
`STRONG`; it never downgrades an unrecognized one, since not being on a
short, necessarily incomplete list is evidence of nothing.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class CapabilityLevel(str, Enum):
    """A real, evidenced capability tier — never a benchmarked accuracy score."""

    STRONG = "STRONG"
    BASIC = "BASIC"
    UNKNOWN = "UNKNOWN"


# Real, publicly documented model families with an explicit reasoning /
# "thinking" mode — Qwen3's own hybrid thinking mode, QwQ's dedicated
# reasoning-preview design, DeepSeek-R1's dedicated reasoning training
# (and its R1-distill variants, which keep "deepseek-r1" in their own real
# tag), Phi-4-reasoning's own name. Matched case-insensitively against the
# model's own real id — never a benchmark this deployment cannot actually
# run.
KNOWN_REASONING_MODEL_FAMILIES: tuple[str, ...] = (
    "qwen3",
    "qwq",
    "deepseek-r1",
    "phi4-reasoning",
)


def is_known_reasoning_model(model_id: str) -> bool:
    """Real, case-insensitive substring match of a known reasoning family
    against `model_id` alone.

    Unlike AIQA's Ollama-native discovery (which also has a separate
    `family` field from `/api/tags`), an OpenAI-compatible `/v1/models`
    listing carries no such field — the model's own id is the one real,
    always-present signal, so that alone is what this checks.
    """
    if not model_id:
        return False
    haystack = model_id.lower()
    return any(family in haystack for family in KNOWN_REASONING_MODEL_FAMILIES)


def reasoning_level(model_id: str) -> CapabilityLevel:
    """The real reasoning tier for `model_id` — see this module's own doc
    comment for why an unrecognized model stays at the honest `BASIC`
    floor rather than being judged weak."""
    return CapabilityLevel.STRONG if is_known_reasoning_model(model_id) else CapabilityLevel.BASIC


class ModelCapabilities(BaseModel):
    """Real, disclosed capability profile for one real discovered model.

    Only `reasoning` is populated today — the one real, evidenced signal
    this deployment can currently classify from a model's id alone. Not a
    closed schema: a future real signal (e.g. a genuine context-length
    figure, mirroring AIQA's own `/api/show`-based `long_context` field)
    is a real, additive extension point here, not invented ahead of time.
    """

    reasoning: CapabilityLevel = Field(description="Real, evidenced reasoning tier for this model")


class DiscoveredModel(BaseModel):
    """One real model entry from the endpoint's own `GET /v1/models` reply."""

    id: str = Field(description="The real model id/tag as the endpoint itself reports it")
    capabilities: ModelCapabilities


def classify_model(model_id: str) -> DiscoveredModel:
    """Builds a real `DiscoveredModel` for `model_id` using every real
    classification this module currently knows how to do."""
    return DiscoveredModel(id=model_id, capabilities=ModelCapabilities(reasoning=reasoning_level(model_id)))
