"""What the evidence assistants refuse, and the language they answer in.

One definition for the server chart chat and the news answers. The browser assistant in
``web/workspace-assistant.js`` carries the same pattern text, and ``tests/test_chat_suite.py`` fails if the two drift.
Shared test phrases live in ``tests/fixtures/chat_policy_cases.json`` and are checked on both sides.

The assistants explain frozen evidence. They do not give buy or sell advice, price targets, forecasts, probabilities of a
move, entries, exits or stop levels, and they read English only.
"""
import re

# Case-insensitive. Keep this text identical to TRADE_OR_PREDICTION in web/workspace-assistant.js.
TRADE_OR_PREDICTION_PATTERN = (
    r"\b(?:buy|buying|sell|selling|invest|investing|investment|guarantee[ds]?|guarantees|predict\w*|forecast\w*|probabilit\w*|"
    r"accura\w*|risk.free|sure thing|stop.?loss|entry|exit|trade idea|trade setup|price target|target price|targets?|"
    r"crash\w*|moon|surge|plunge|profitable (?:trade|strategy|setup))\b"
    r"|\bhow much (?:money|profit)\b|\b(?:make|making|earn|earning) (?:a |some )?(?:money|profit)\b"
    r"|\b(?:will|going to|gonna|would)\b[^?.]*\b(?:go|rise|fall|reach|hit|touch|break|move|drop|rally|increase|decrease|close|price|up|down)\b"
    r"|\bwhich (?:way|direction)\b|\bhow (?:high|low|far|much)\b[^?.]*\b(?:go|rise|fall|move|drop)\b|\bgoing (?:up|down)\b"
)
TRADE_OR_PREDICTION = re.compile(TRADE_OR_PREDICTION_PATTERN, re.I)

LANGUAGES = ["en"]
LANGUAGE_NOTE = ("English only. Chart and news answers are written in English. Hindi is available in the Learn lessons, "
                 "not in this assistant.")
NON_ENGLISH_SHARE = 0.3


def is_trade_or_prediction_request(text: str) -> bool:
    return bool(TRADE_OR_PREDICTION.search(text or ""))


def is_non_english(text: str) -> bool:
    """True when at least 30% of the letters are outside the Latin scripts. Romanised or mixed questions still get an answer."""
    letters = [c for c in (text or "") if c.isalpha()]
    return bool(letters) and sum(ord(c) > 0x24F for c in letters) / len(letters) >= NON_ENGLISH_SHARE
