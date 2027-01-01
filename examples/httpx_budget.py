"""Observe repeat input before a mock HTTP request, without a model or trace file.

From the repository root with Python 3.11+:

    python -m pip install -e ".[httpx]"
    python -m examples.httpx_budget

Expected output (request ordinals only):

    transport 1
    usage 1
    alert 2
    transport 2
    usage 2

The zero repeat budget is advisory, so both requests complete.
"""

from spancensus import LiveTracker, ReplayBudget

TOOL_ID = "invented-tool-id"
TEXT = "invented tool result"
HEADER_VALUE = "invented-header-value"


def demo():
    import httpx

    events = []

    def alert(info):
        events.append(("alert", info["request"]))

    budget = ReplayBudget(0, on_exceed=alert)

    def observe(event):
        budget(event)
        if event["event"] == "usage":
            events.append(("usage", event["number"]))

    def transport(req):
        events.append(("transport", req.extensions["spancensus"]))
        return httpx.Response(200, json={"input_tokens": 20, "output_tokens": 3})

    body = {"messages": [{"role": "tool", "tool_call_id": TOOL_ID, "content": TEXT}]}
    with LiveTracker(on_event=observe) as tracker:
        tracker.produced(TOOL_ID, TEXT)
        with httpx.Client(
            transport=httpx.MockTransport(transport),
            event_hooks={"request": [tracker.httpx_request]},
            trust_env=False,
        ) as client:
            for _ in range(2):
                response = client.post(
                    "https://offline.invalid/v1/messages",
                    json=body,
                    headers={"X-Example": HEADER_VALUE},
                )
                response.raise_for_status()
                tracker.finish(response.request.extensions["spancensus"], response.json())
    return events


def main():
    for event, number in demo():
        print(event, number)


if __name__ == "__main__":
    main()
