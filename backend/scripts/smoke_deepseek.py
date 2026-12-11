"""Verify DeepSeek credentials, model access and one tool call."""

from __future__ import annotations

import json
import sys

from migration_agent.agent.model import DeepSeekChatModel, ModelConfig, ModelError

ECHO_TOOL = {
    "type": "function",
    "function": {
        "name": "echo",
        "description": "Return the provided text unchanged.",
        "parameters": {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
        },
    },
}


def main() -> int:
    try:
        config = ModelConfig.from_env()
    except ModelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    model = DeepSeekChatModel(config)
    messages = [
        {
            "role": "system",
            "content": "You are a tool-calling smoke test. Always call the echo tool.",
        },
        {
            "role": "user",
            "content": "Call echo with the text 'deepseek tool call works'.",
        },
    ]
    try:
        reply = model.complete(messages, tools=[ECHO_TOOL])
    except ModelError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    print(
        json.dumps(
            {
                "model": config.model,
                "base_url": config.base_url,
                "content": reply.content,
                "tool_calls": [
                    {"name": call.name, "arguments": call.arguments} for call in reply.tool_calls
                ],
                "usage": {
                    "prompt_tokens": reply.usage.prompt_tokens,
                    "completion_tokens": reply.usage.completion_tokens,
                    "total_tokens": reply.usage.total_tokens,
                },
                "finish_reason": reply.finish_reason,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    called_echo = any(call.name == "echo" for call in reply.tool_calls)
    if not called_echo:
        print("error: the model did not call the echo tool.", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
