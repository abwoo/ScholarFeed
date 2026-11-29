"""Shared test helpers: load sample .eml files as ParsedEmail."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from EmailWorker.mime import parse_email_file  # noqa: E402

SAMPLES = pathlib.Path(__file__).resolve().parents[1] / "samples"


def load_sample(name: str):
    return parse_email_file(str(SAMPLES / name))
