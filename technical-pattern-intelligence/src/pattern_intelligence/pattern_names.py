"""Readable labels for recogniser identifiers; raw codes remain in reports."""

from functools import lru_cache
import re


@lru_cache(maxsize=256)
def display_pattern_name(name: str) -> str:
    if name.startswith("TA-Lib CDL"):
        code = name.removeprefix("TA-Lib ")
        try:
            from talib import abstract
            return str(abstract.Function(code).info["display_name"])
        except (ImportError, KeyError, ValueError):
            name = code.removeprefix("CDL")
    words = re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=[0-9])|(?<=[0-9])(?=[A-Za-z])", " ", name)
    return words.replace("And", "and")
