"""
Regression tests for https://github.com/BerriAI/litellm/issues/29441

When a provider (e.g. Bedrock Converse with extended thinking) emits a
``thinking`` block as the *first* content block, the AnthropicStreamWrapper
used to hard-code the initial ``content_block_start`` to ``{"type": "text"}``.
The subsequent ``thinking_delta`` then arrived on a block the client believed
was text, which strict clients (Claude Code) reject with
"Content block is not a text block".

These tests assert the initial ``content_block_start`` reflects the actual
first block type, for both the sync and async wrappers, and that no spurious
empty text block precedes it.
"""

import os
import sys
from typing import List
from unittest.mock import MagicMock

import pytest

sys.path.insert(0, os.path.abspath("../../../../.."))

from litellm.llms.anthropic.experimental_pass_through.adapters.streaming_iterator import (
    AnthropicStreamWrapper,
)
from litellm.types.utils import Delta, StreamingChoices


def _make_chunk(delta: Delta, finish_reason: str = None) -> MagicMock:
    chunk = MagicMock()
    chunk.choices = [
        StreamingChoices(
            finish_reason=finish_reason,
            index=0,
            delta=delta,
            logprobs=None,
        )
    ]
    chunk.usage = None
    chunk._hidden_params = {}
    return chunk


def _thinking_delta(thinking: str = "", signature: str = "") -> Delta:
    delta = Delta(content=None, role="assistant", tool_calls=None)
    # thinking_blocks is the OpenAI-shaped carrier the adapter reads.
    delta.thinking_blocks = [
        {"type": "thinking", "thinking": thinking, "signature": signature}
    ]
    return delta


def _thinking_first_chunks() -> List[MagicMock]:
    """A stream whose first content block is a thinking block, then text."""
    return [
        _make_chunk(_thinking_delta(thinking="Let me reason about this. ")),
        _make_chunk(_thinking_delta(thinking="Still thinking. ")),
        _make_chunk(_thinking_delta(signature="sig-abc-123")),
        _make_chunk(
            Delta(content="Here is the answer.", role="assistant", tool_calls=None)
        ),
        _make_chunk(
            Delta(content=None, role="assistant", tool_calls=None),
            finish_reason="stop",
        ),
    ]


def _first_content_block_start(events: List[dict]) -> dict:
    for event in events:
        if isinstance(event, dict) and event.get("type") == "content_block_start":
            return event
    raise AssertionError(f"no content_block_start in events: {events}")


def _assert_thinking_first(events: List[dict]) -> None:
    # The very first content_block_start must announce a thinking block at index 0.
    first_start = _first_content_block_start(events)
    assert (
        first_start["content_block"]["type"] == "thinking"
    ), f"first content block should be thinking, got {first_start}"
    assert first_start["index"] == 0

    # No content_block_delta may target a block that was announced as text but
    # actually carries a thinking_delta (the original "Content block is not a
    # text block" failure mode).
    block_types: dict = {}
    for event in events:
        if not isinstance(event, dict):
            continue
        if event.get("type") == "content_block_start":
            block_types[event["index"]] = event["content_block"]["type"]
        elif event.get("type") == "content_block_delta":
            delta_type = event["delta"]["type"]
            idx = event["index"]
            if delta_type in ("thinking_delta", "signature_delta"):
                assert block_types.get(idx) == "thinking", (
                    f"{delta_type} on index {idx} which is "
                    f"{block_types.get(idx)}, not thinking"
                )

    # The thinking text from the first chunk must be preserved (it used to be
    # dropped as the block-transition trigger chunk).
    thinking_text = "".join(
        e["delta"].get("thinking", "")
        for e in events
        if isinstance(e, dict)
        and e.get("type") == "content_block_delta"
        and e["delta"].get("type") == "thinking_delta"
    )
    assert "Let me reason about this. " in thinking_text


def test_sync_thinking_first_block_is_thinking_not_text():
    wrapper = AnthropicStreamWrapper(
        completion_stream=iter(_thinking_first_chunks()),
        model="bedrock/converse/claude-sonnet-4-6",
    )
    events = [e for e in wrapper]
    _assert_thinking_first(events)


@pytest.mark.asyncio
async def test_async_thinking_first_block_is_thinking_not_text():
    chunks = _thinking_first_chunks()

    async def mock_stream():
        for c in chunks:
            yield c

    wrapper = AnthropicStreamWrapper(
        completion_stream=mock_stream(),
        model="bedrock/converse/claude-sonnet-4-6",
    )
    events = [e async for e in wrapper]
    _assert_thinking_first(events)


def test_sync_text_first_block_unchanged():
    """A text-first stream still starts with a text block (no regression)."""
    chunks = [
        _make_chunk(Delta(content="Hello", role="assistant", tool_calls=None)),
        _make_chunk(Delta(content=" world", role="assistant", tool_calls=None)),
        _make_chunk(
            Delta(content=None, role="assistant", tool_calls=None),
            finish_reason="stop",
        ),
    ]
    wrapper = AnthropicStreamWrapper(completion_stream=iter(chunks), model="test-model")
    events = [e for e in wrapper]
    first_start = _first_content_block_start(events)
    assert first_start["content_block"]["type"] == "text"
    assert first_start["index"] == 0

    # The first text token must be preserved.
    text = "".join(
        e["delta"].get("text", "")
        for e in events
        if isinstance(e, dict)
        and e.get("type") == "content_block_delta"
        and e["delta"].get("type") == "text_delta"
    )
    assert text == "Hello world"


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
