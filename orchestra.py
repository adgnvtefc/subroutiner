"""Model calls. Every one goes through orchestra's gateway, which records it under the app
"subroutiner" (see ~/projects/harness/docs/for-apps.md). Nothing else here talks to a model.
"""
import json
import os
import urllib.request
from pathlib import Path

import env

GATEWAY = os.environ.get("ORCHESTRA_URL", "http://127.0.0.1:8001/subroutiner/v1")
KEY_FILE = Path(os.environ.get("ORCHESTRA_ENV", Path.home() / "projects" / "harness" / ".env"))
MODEL = "Qwen3.8-27B-MLX-8bit"
TIMEOUT = 90     # seconds. textbot waits 120 for the engine, so the engine gives up first.


def chat(messages, tools=None, note=None):
    """One model call. Returns the model's message: {"content": text, "tool_calls": [...]}.

    `note` is kept with orchestra's record of the call (which pipeline it was for).
    Raises if the call fails, or if the reply was cut off: a cut-off reply can be the model's
    unfinished thinking, so it's never used.
    """
    key = os.environ.get("OMLX_API_KEY") or env.load(KEY_FILE).get("OMLX_API_KEY", "")
    body = {"model": MODEL, "messages": messages}
    if tools:
        body["tools"] = tools
    if note:
        body["metadata"] = note
    request = urllib.request.Request(f"{GATEWAY}/chat/completions", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {key}"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        choice = json.load(response)["choices"][0]
    if choice.get("finish_reason") == "length":
        raise ValueError("the model's reply was cut off")
    return choice["message"]


def calls(message):
    """The tools a model's message asks for: [(call id, tool name, arguments)].
    Arguments are a dict, or None when the model wrote something that isn't a JSON object."""
    found = []
    for call in message.get("tool_calls") or []:
        try:
            arguments = json.loads(call["function"].get("arguments") or "{}")
        except ValueError:
            arguments = None
        found.append((call.get("id", ""), call["function"]["name"], arguments if isinstance(arguments, dict) else None))
    return found
