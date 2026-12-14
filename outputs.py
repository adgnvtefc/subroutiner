"""Outputs: where a pipeline's text goes.

To add one: write a class that takes its config (the pipeline's "output" object) and has
send(self, text), and add it to OUTPUTS.
"""


class Print:
    """{"type": "print"}: prints the text. For trying pipelines out."""

    def __init__(self, config):
        pass

    def send(self, text):
        print(text, flush=True)


OUTPUTS = {"print": Print}
