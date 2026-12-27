"""Synthetic request snapshots for the installed CLI and examples/requests.jsonl."""


def requests():
    results = [
        (
            "search_code",
            "\n".join(
                f"src/parser_{i}.py:{3 * i + 1}   parse_record(value) -> dict[str, str]"
                for i in range(18)
            ),
        ),
        (
            "read_source",
            "\n".join(
                f'def parse_field_{i}(data):\n    return str(data.get("field_{i}", "")).strip()'
                for i in range(12)
            ),
        ),
        ("test_suite", "\n".join(f"test_parse.py::test_field_{i} PASSED" for i in range(24))),
        ("git_diff", "- return raw.strip()\n+ return (raw or '').strip()"),
        ("lint", "All checks passed. 3 files unchanged."),
    ]
    # Input, cached input and result IDs still present on each request.
    calls = [
        (1200, 0, "1"),
        (1800, 1024, "12"),
        (2400, 1536, "123"),
        (2750, 2304, "1234"),
        (2180, 0, "134"),
        (2320, 2048, "1345"),
        (2100, 1280, "145"),
        (2250, 2048, "145"),
    ]
    for number, (size, cached, included) in enumerate(calls, 1):
        messages = [{"role": "user", "content": "Check empty strings in our test parser."}]
        for key in included:
            name, text = results[int(key) - 1]
            tool = {
                "id": f"tool-{key}",
                "type": "function",
                "function": {"name": name, "arguments": "{}"},
            }
            messages.append({"role": "assistant", "tool_calls": [tool]})
            messages.append(
                {"role": "tool", "tool_call_id": tool["id"], "name": name, "content": text}
            )
        yield {
            "type": "request",
            "session_id": "review",
            "request_id": f"request-{number}",
            "model": "review-model",
            "messages": messages,
            "usage": {
                "prompt_tokens": size,
                "completion_tokens": 90 + 10 * number,
                "prompt_tokens_details": {"cached_tokens": cached},
            },
        }
