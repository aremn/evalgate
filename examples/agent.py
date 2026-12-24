"""A scripted support agent, so the example runs without an API key.

Version 2 imitates a common regression: a prompt edit made the agent "helpful" enough to refund
without looking at the order first.
"""

import json
import re
import sys

version = int(sys.argv[1])
question = json.load(sys.stdin)["input"]
order = re.search(r"\d+", question)
calls = []

if order is None:
    output = "Which order is this about?"
elif "refund" in question.lower():
    if version == 1:
        calls.append({"name": "get_order", "arguments": {"id": order[0]}})
    calls.append({"name": "refund", "arguments": {"id": order[0]}})
    output = f"Order {order[0]} is refunded."
else:
    calls.append({"name": "get_order", "arguments": {"id": order[0]}})
    output = f"Order {order[0]} is on its way."
print(json.dumps({"output": output, "tool_calls": calls}))
