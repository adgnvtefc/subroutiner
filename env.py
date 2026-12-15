"""Private files outside the repo: reading KEY=VALUE lines (keys and tokens), and writing a file only this account can read."""
import os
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


def write(path, text):
    """Replace a private file whole. Only this account can read it."""
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as f:
        f.write(text)
    os.replace(tmp, path)
