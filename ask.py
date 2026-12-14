"""The "ask" process: the model writes the text fresh on every run.

    {"type": "ask", "prompt": "the weather forecast for New York City"}

The model can use the engine's tools (tools.py) for what it can't know, like today's weather.
It loops: each time the model asks for tools, they're run and it's asked again, up to MAX_STEPS.
"""
import orchestra
import tools

MAX_STEPS = 4

SYSTEM = """You write one text message that is sent to a person's phone right now.
They asked to be sent this: {prompt}

Rules:
- Write only the message itself: plain text, no markdown, at most 280 characters.
- Use a tool for anything you can't know, such as the weather. Never guess facts.
- If a tool fails, write a short message that says so.
It is {now}."""


def ask(config, event, engine):
    messages = [{"role": "system", "content": SYSTEM.format(prompt=config["prompt"], now=event.at.strftime("%A %Y-%m-%d %H:%M"))},
                {"role": "user", "content": "Write the message now."}]
    for _ in range(MAX_STEPS):
        message = engine.chat(messages, tools=tools.schemas(), note={"for": "ask"})
        calls = orchestra.calls(message)
        if not calls:
            text = (message.get("content") or "").strip()
            if not text:
                raise ValueError("the model wrote nothing")
            return text
        messages.append({"role": "assistant", "content": message.get("content") or "", "tool_calls": message["tool_calls"]})
        for call_id, name, arguments in calls:
            messages.append({"role": "tool", "tool_call_id": call_id, "content": engine.use_tool(name, arguments)})
    raise ValueError(f"the model was still using tools after {MAX_STEPS} steps")

