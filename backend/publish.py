"""Publish a completed file without overwriting an existing program."""
import os
from pathlib import Path
import re
import tempfile


def program_name(path):
    name = path.stem.upper()
    if path.suffix.upper() != ".C1M" or not re.fullmatch(r"[A-Z0-9]{1,8}", name):
        raise ValueError("Use a 1-8 character alphanumeric .C1M filename.")
    return name


def existing_program(path):
    return FileExistsError(f"A file already exists at {path}. Choose a new filename.")


def check_new_program(path):
    program_name(path)
    try:
        path.lstat()
    except FileNotFoundError:
        return
    raise existing_program(path)


def publish(path, data):
    # Publish only complete files. Hard linking also refuses an existing name.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
    try:
        name.write_bytes(data)
        try:
            os.link(name, path)
        except FileExistsError as exc:
            raise existing_program(path) from exc
    finally:
        name.unlink(missing_ok=True)
