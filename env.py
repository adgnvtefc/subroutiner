"""Reads a file of KEY=VALUE lines: where keys and tokens are kept, outside the repo."""
from pathlib import Path


def load(path):
    """{key: value} from the file, or {} if there's no file. Read as plain text: never run, never printed."""
    path = Path(path)
    values = {}
    if path.exists():
        for line in path.read_text(errors="replace").splitlines():
            key, sep, value = line.partition("=")
            if sep and not key.strip().startswith("#"):
                values[key.strip()] = value.strip().strip("'\"")
    return values
