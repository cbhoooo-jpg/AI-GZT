# -*- coding: utf-8 -*-
"""chat_with 真实 usage 透传单测（不调用真实模型）。"""
import contextlib
import os
import sys
from types import SimpleNamespace
from unittest.mock import patch

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, _ROOT)
import llm_client

ok = fail = 0


def check(name, cond, extra=""):
    global ok, fail
    if cond:
        ok += 1
        print(f"  PASS {name}")
    else:
        fail += 1
        print(f"  FAIL {name} {extra}")


def _usage():
    return SimpleNamespace(
        prompt_tokens=100,
        completion_tokens=20,
        prompt_cache_hit_tokens=60,
        prompt_cache_miss_tokens=40,
    )


def _patch_registry(client):
    return [
        patch("model_registry.get_client", return_value=client),
        patch("model_registry.get_slot_config", return_value={"model_name": "test-model", "timeout": 30}),
        patch("model_registry.get_runtime", return_value={"retry": 0}),
        patch("model_registry.get_semaphore", return_value=contextlib.nullcontext()),
    ]


def _client(response):
    return SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=lambda **kw: response)))


def test_non_stream():
    response = SimpleNamespace(
        usage=_usage(),
        choices=[SimpleNamespace(message=SimpleNamespace(content="hello", reasoning_content=""))],
    )
    out = {}
    patches = _patch_registry(_client(response))
    for p in patches:
        p.start()
    try:
        result = llm_client.chat_with(1, [{"role": "user", "content": "hi"}], usage_out=out)
    finally:
        for p in reversed(patches):
            p.stop()
    check("非流式透传 usage", getattr(out.get("usage"), "prompt_tokens", None) == 100, out)
    check("非流式返回带 usage 字段", getattr(result.get("usage"), "completion_tokens", None) == 20, result)


def test_stream():
    class Chunk:
        def __init__(self, content="", finish=None, usage=None):
            delta = SimpleNamespace(content=content, reasoning_content="")
            choice = SimpleNamespace(delta=delta, finish_reason=finish)
            self.choices = [choice] if (content or finish) else []
            self.usage = usage

    class FakeResponse:
        def __iter__(self):
            yield Chunk("he")
            yield Chunk("llo", finish="stop")
            # OpenAI 兼容接口可能在 finish 之后单独发一个 usage-only chunk
            yield Chunk(usage=_usage())

    out = {}
    patches = _patch_registry(_client(FakeResponse()))
    for p in patches:
        p.start()
    try:
        gen = llm_client.chat_with(1, [{"role": "user", "content": "hi"}],
                                   stream=True, usage_out=out)
        chunks = list(gen)
    finally:
        for p in reversed(patches):
            p.stop()
    check("流式透传 usage-only chunk", getattr(out.get("usage"), "prompt_tokens", None) == 100, out)
    check("流式结束标记保留", any(
        (c.get("choices") or [{}])[0].get("finish_reason") == "stop" for c in chunks
    ), chunks)


def main():
    test_non_stream()
    test_stream()
    print(f"\n合计 PASS={ok} FAIL={fail}")
    return 0 if fail == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
