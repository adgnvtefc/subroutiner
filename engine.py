"""The subroutine engine: takes events from inputs and runs every pipeline whose trigger matches.

    input (clock, cli, ...) -> Event -> pipeline: trigger -> process -> output (print, ...)

Pipelines are defined in a JSON file (see pipelines.example.json).
Run: python3 engine.py pipelines.example.json   (PORT sets the /health port; default 8796)
"""
import json
import os
import queue
import sys
import threading

import health
import inputs
import outputs


# Triggers: does this event start the pipeline?

def daily(config, event):
    """{"type": "daily", "at": "08:00"}: the clock reaches that minute."""
    return event.source == "clock" and event.at.strftime("%H:%M") == config["at"]


def message(config, event):
    """{"type": "message", "source": "cli", "contains": "hi"}: a message from that input.
    "contains" is optional and ignores case."""
    return event.source == config["source"] and config.get("contains", "").lower() in event.text.lower()


TRIGGERS = {"daily": daily, "message": message}


# Processes: turn the event into the text to send.

def template(config, event):
    """{"type": "template", "text": "You said: {text}"}: fixed text; {time}, {text}, {source} are filled in."""
    return config["text"].format(time=event.at.strftime("%H:%M"), text=event.text, source=event.source)


PROCESSES = {"template": template}


class Pipeline:
    def __init__(self, name, trigger, process, output):
        self.name = name
        self.trigger = trigger    # its config, e.g. {"type": "daily", "at": "08:00"}
        self.process = process
        self.output = output      # an output object with send(text)

    def matches(self, event):
        return TRIGGERS[self.trigger["type"]](self.trigger, event)

    def run(self, event):
        self.output.send(PROCESSES[self.process["type"]](self.process, event))


def load(config, output_types=outputs.OUTPUTS):
    """Build the pipelines from the file's contents. Fails on anything unknown, naming the pipeline."""
    pipelines = []
    for p in config["pipelines"]:
        name = p["name"]
        for part, known in (("trigger", TRIGGERS), ("process", PROCESSES), ("output", output_types)):
            if p[part]["type"] not in known:
                raise ValueError(f"pipeline {name!r}: unknown {part} type {p[part]['type']!r}")
        pipelines.append(Pipeline(name, p["trigger"], p["process"], output_types[p["output"]["type"]](p["output"])))
    for name in config["inputs"]:
        if name not in inputs.INPUTS:
            raise ValueError(f"unknown input {name!r}")
    return pipelines


def handle(pipelines, event, status):
    """Run every pipeline that matches. One failing pipeline doesn't stop the others."""
    status.saw(event)
    for p in pipelines:
        if p.matches(event):
            try:
                p.run(event)
                status.ran(p.name, ok=True)
            except Exception as e:
                status.ran(p.name, ok=False)
                print(f"pipeline {p.name!r} failed: {e!r}", file=sys.stderr)


def main(path):
    with open(path) as f:
        config = json.load(f)
    pipelines = load(config)
    status = health.Status(uses_clock="clock" in config["inputs"])
    port = int(os.environ.get("PORT", "8796"))
    health.serve(status, port)
    events = queue.Queue()
    for name in config["inputs"]:
        threading.Thread(target=inputs.INPUTS[name]().run, args=(events.put,), daemon=True).start()
    print(f"running {len(pipelines)} pipelines; inputs: {', '.join(config['inputs'])}; "
          f"health: http://127.0.0.1:{port}/health", file=sys.stderr, flush=True)
    while True:
        handle(pipelines, events.get(), status)


if __name__ == "__main__":
    try:
        main(sys.argv[1])
    except KeyboardInterrupt:
        pass
