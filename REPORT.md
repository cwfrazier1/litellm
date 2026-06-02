# Overnight Maintainer Report — LiteLLM

Run date: 2026-06-02. Base: `upstream/main` (`BerriAI/litellm`, commit `5be0797d24`).
Fork: `cwfrazier1/litellm`. All work pushed as branches; PRs left for you to open
(see "PR status" below).

## Environment / baseline

- `make install-dev` (`uv sync --frozen`) succeeds.
- `make install-test-deps` (which runs `uv sync --frozen --all-groups --all-extras`)
  **fails** on this box: the `extra_proxy` extra pulls `redisvl` -> `ml-dtypes`,
  whose C extension needs the Python dev headers (`Python.h`), which aren't present.
  Worked around by installing the groups/extras actually needed for the unit tests:
  `uv sync --frozen --group dev --group proxy-dev --group ci --group healthcheck
  --extra proxy --extra google --extra utils --extra caching` plus
  `uv run --no-sync prisma generate --schema litellm/proxy/schema.prisma`.
- Tests run with `uv run --no-sync pytest tests/test_litellm -q -n 4`.

**Baseline on clean `upstream/main`:** 18941 passed, **15 failed, 3 errors**, 112
skipped. The failures/errors are pre-existing and unrelated to the target issues —
timezone/DST (`test_duration_parser`), `prisma_self_heal`, `s3_cache`,
`mcp_server/test_semantic_tool_filter`, `health_endpoints`, etc. Per the brief these
are recorded and ignored; only my own changes must be green.

A subsequent full run under heavy parallel load (694s vs the 125s baseline) reported
16 failures with a *different* set (load/timing-sensitive tests such as
`test_load_test_token_counter`, `test_sync_streaming_overhead_not_regressed`,
anthropic-beta header reload, price-map reload). Every one of those passes when run in
isolation — they are flaky under contention, not caused by my changes.

---

## Issue #29498 — gemini veo: image field in wrong place in the API request

- Issue: https://github.com/BerriAI/litellm/issues/29498
- Branch: `fix/29498-veo-image-instance` (commit `76014a3`)
- Compare / open PR: https://github.com/BerriAI/litellm/compare/main...cwfrazier1:fix/29498-veo-image-instance?expand=1

**Root cause.** In `GeminiVideoConfig.transform_video_create_request`, the
image-to-video reference image was left inside `params_copy` and then expanded into
`GeminiVideoGenerationParameters`, so it was serialized under the request's
`parameters` object. Veo expects the image inside `instances[].image` (the Vertex path
already builds it there). A pre-formatted dict image additionally crashed, because the
old code unconditionally called `_convert_image_to_gemini_format(...)` (which does
`.read()`) on it.

**Fix.** `litellm/llms/gemini/videos/transformation.py`: pop `image` out of
`params_copy` and attach it to the instance dict; pass already-formatted dicts through
unchanged and base64-encode file-like objects via the existing helper. Types:
`litellm/types/llms/gemini.py` — add optional `image` to
`GeminiVideoGenerationInstance`, remove the misplaced `image` field from
`GeminiVideoGenerationParameters`.

**Tests.** Added two offline regression tests in
`tests/test_litellm/llms/gemini/videos/test_gemini_video_transformation.py`:
a pre-formatted dict image lands in `instances[].image` and not in `parameters`; a
file-like image is base64-encoded into `instances[].image`. Both fail on `main` and
pass with the fix. The full gemini/vertex/video suites (250 tests) are green; black,
ruff, and mypy are clean on the changed files.

---

## Issue #29441 — "Content block is not a text block" on Bedrock Converse + thinking

- Issue: https://github.com/BerriAI/litellm/issues/29441
- Branch: `fix/29441-converse-thinking-first-block` (commit `d5abe91`)
- Compare / open PR: https://github.com/BerriAI/litellm/compare/main...cwfrazier1:fix/29441-converse-thinking-first-block?expand=1

**Root cause.** The Anthropic `/v1/messages` streaming adapter
(`AnthropicStreamWrapper`) hard-coded the very first `content_block_start` to
`{"type": "text", "text": ""}`. When a provider emits a *thinking* block first
(Bedrock Converse with extended thinking, common on multi-turn where prior turns
already contain thinking), the following `thinking_delta` arrived on a block the
client believed was text — which strict clients (Claude Code) reject with
"Content block is not a text block". The same hard-coding also dropped the first
block's content from the trigger chunk (e.g. the first thinking/text token).

**Fix.** `litellm/llms/anthropic/experimental_pass_through/adapters/streaming_iterator.py`:
peek the first chunk and emit the initial `content_block_start` with its real type
(`text` / `thinking` / `tool_use`), then feed the chunk back into the consumption loop
so its delta is emitted on the correctly-typed block. Done for both the sync
(`__next__`) and async (`__anext__`) paths. This removes the spurious leading empty
text block and preserves the first token. An empty `input_json_delta` produced by a
tool-only first chunk (name/id, no args) is suppressed to match prior behavior.

**Tests.** New offline regression file
`tests/test_litellm/llms/anthropic/experimental_pass_through/adapters/test_streaming_iterator_thinking_first.py`
(sync + async thinking-first assertions, plus a text-first no-regression guard); the
thinking-first cases fail on `main` and pass with the fix. Updated
`tests/.../messages/test_parallel_tool_calls.py` expectations to drop the leading empty
text block — this is exactly the change its own in-code TODO asked future contributors
to make once the initial block respects the upstream's first chunk. The full anthropic
+ bedrock suites (1586 tests) are green; black, ruff, and mypy are clean on the changed
files.

---

## Issue #29451 — googleMaps tool + response_format 400 on gemini/ (TRIAGED, not worked)

- Issue: https://github.com/BerriAI/litellm/issues/29451

Skipped intentionally. The issue's own comment links an **open, non-draft** PR
(`BerriAI/litellm#29275`, "Feat/gemini google maps response format") from another
contributor that already addresses this exact problem. Opening a competing PR would be
duplicative, so per the brief's "quality over volume / skip already-being-fixed" intent
I moved on rather than racing it.

---

## PR status (action needed from you)

Both fix branches are pushed to `cwfrazier1/litellm`, fully tested and lint-clean. I
could **not** open the draft PRs automatically: the `cwfrazier1` fine-grained PAT used
on the worker can push to the fork but is not authorized to create pull requests
(GitHub returns `403 Resource not accessible by personal access token`). Per your
instruction I left the branches in place for you to open the PRs via the compare links
above. The CLA still needs your signature regardless, so these would have stayed drafts
either way.

To grant PR creation later: give the fine-grained PAT "Pull requests: Read and write",
or open the two compare links and click "Create draft pull request".

## Attempted but not finished

- Automatic draft-PR creation — blocked by token PR-create permission (above).
- #29451 — deliberately not worked (existing open PR #29275).

## Summary

**2 fix branches pushed (PRs ready to open), 3 issues triaged.**
