"""Wording policy: nothing the user reads may imply a forecast, calibrated probability, verified live data or accuracy.

The project requires precise language: rule fit, historical frequency, provider research data, closure unverified.
This test scans the text a person can actually see: HTML text and labels, the string literals in the web scripts
(template expressions and tags removed), chat and answer templates in the Python modules, English lesson text
(quizzes excluded: their wrong answers are deliberately false claims) and the current-state docs.

A sentence that states a limit is allowed to use a banned word ("not a forecast", "no price target is invented").
Anything else is a failure. Fix the wording rather than extending the allow-list. Every allow-list entry needs a reason.
"""
import ast
import html
import json
import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

BANNED = [
    r"\bsignals?\b", r"\bconfident\b", r"\bconfidence\b", r"\bpredict\w*", r"\bforecasts?\b", r"\baccura\w+",
    r"\bprobabilit\w+", r"\blikely\b", r"\bguarantee\w*", r"\bprice targets?\b", r"\brecommend\w*",
    r"\bbuy\b", r"\bsell\b", r"\bwill (?:rise|fall|go up|go down|reach|break|rally)\b", r"\bexpected to\b", r"\breal-time\b",
    r"\blive (?:data|feed|price|prices|quote|quotes|market|chart|charts|update|updates|analysis|news|tick|ticks|stream|trading|test|delivery|connection|formation|formations)\b",
]
BANNED_RE = re.compile("|".join(BANNED), re.I)
# A sentence that states a limit, an absence or a warning is not a claim.
NEGATION = re.compile(
    r"\b(not|no|nor|never|without|cannot|can't|isn't|doesn't|don't|neither|unavailable|none|nothing|rather than|instead of|"
    r"withheld|refus\w+|abstain\w*|invent\w*|unvalidated|unverified|unmeasured|unestablished|unmeasurable|warning|requires?|"
    r"remain\w*|avoids?|withhold\w*|hold-?out|held-out|needed|required|before promotion)\b", re.I)
# MACD terminology: "signal line" is an indicator, not a trading signal.
INDICATOR_TERM = re.compile(r"\b(?:macd )?signal (?:line|lines|average|period)\b|\band its signal\b|\bits signal\b|\bsignal\)", re.I)
CODE_LIKE = re.compile(r"=>|\)\s*;|\)\s*\{|\.\w+\(|\{\s*\w+\s*:|\$\(|addEventListener|innerHTML|\\[bsdwn]|\(\?[:=!<]|\^\\|\|\s*\\")

# (file suffix, exact text) -> reason. Keep this short.
ALLOWED = {
    ("news-charts.js", "EAF-HAT confidence"): "The name of the second dial. It shows the model's own class score, and its caption says it is not accuracy or a forecast.",
    ("news-charts.js", "its own output probability"): "The fixed caption of that dial. The next sentence of the same caption states the limits.",
    ("news-charts.js", "Its accuracy results are reported in the paper"): "The fixed About-the-model text. It states no figure and points to the paper.",
    ("docs/EAF_HAT_TRAINING.md", "In the paper it reached 93.99% accuracy"): "The published figure with its setting named. The next paragraph states that it is not live-news accuracy.",
}


def sentences(text):
    return [s for s in re.split(r"(?<=[.!?;:\n])\s+", text) if s.strip()]


def violations(text, scope=""):
    found = []
    for sentence in sentences(text):
        if NEGATION.search(sentence):
            continue
        scrubbed = INDICATOR_TERM.sub("", sentence)
        for match in BANNED_RE.finditer(scrubbed):
            if any(scope.endswith(suffix) and phrase in sentence for (suffix, phrase) in ALLOWED):
                continue
            found.append((match.group(0), sentence.strip()[:150]))
    return found


# ---------------------------------------------------------------- extraction

def strip_template(text):
    out, i, depth = [], 0, 0
    while i < len(text):
        if text.startswith("${", i):
            depth += 1
            i += 2
            continue
        if depth:
            depth += (text[i] == "{") - (text[i] == "}")
            i += 1
            continue
        out.append(text[i])
        i += 1
    return "".join(out)


STRING = re.compile(r"""'((?:[^'\\\n]|\\.)+)'|"((?:[^"\\\n]|\\.)+)"|`((?:[^`\\]|\\.)+)`""", re.S)


def js_strings(path):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"(?m)^\s*//.*$", "", text)
    for match in STRING.finditer(text):
        raw = next(group for group in match.groups() if group is not None)
        if CODE_LIKE.search(raw):
            continue
        cleaned = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", strip_template(raw)))).strip()
        if " " in cleaned and re.search(r"[A-Za-z]{3}", cleaned):
            yield cleaned


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__()
        self.items, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.skip += 1
        self.items += [value for key, value in attrs if key in ("title", "aria-label", "placeholder", "alt") and value]

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self.skip:
            self.skip -= 1

    def handle_data(self, data):
        if not self.skip and data.strip():
            self.items.append(re.sub(r"\s+", " ", data.strip()))


def html_strings(path):
    parser = VisibleText()
    parser.feed(path.read_text(encoding="utf-8"))
    return parser.items


def python_strings(path):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)) and n.body
                  and isinstance(n.body[0], ast.Expr) and isinstance(getattr(n.body[0], "value", None), ast.Constant)}
    for node in ast.walk(tree):
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings:
            cleaned = re.sub(r"\s+", " ", node.value.strip())
            if " " in cleaned and not CODE_LIKE.search(cleaned) and "|" not in cleaned:
                yield cleaned


def markdown_paragraphs(path):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = re.sub(r"`[^`]*`", "", text)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    for paragraph in re.split(r"\n\s*\n", text):
        paragraph = re.sub(r"\s+", " ", paragraph).strip()
        if paragraph:
            yield paragraph


def english_lesson_text():
    text = (ROOT / "web/investor-learning-data.js").read_text(encoding="utf-8")
    data = json.loads(text[text.index("return {") + 7:text.rindex("};") + 1])

    def walk(node):
        if isinstance(node, str):
            yield node
        elif isinstance(node, list):
            for item in node:
                yield from walk(item)
        elif isinstance(node, dict):
            for value in node.values():
                yield from walk(value)
    for lesson in data["lessons"]:
        body = {k: v for k, v in lesson["translations"]["en"].items() if k != "quiz"}  # quiz distractors are false on purpose
        for item in walk(body):
            yield lesson["id"], item


# ---------------------------------------------------------------- the scanner itself must not be vacuous

@pytest.mark.parametrize("text", [
    "Strong buy signal: the price will rise tomorrow.",
    "Our model predicts a reversal with high confidence.",
    "Live data from the exchange.",
    "A calibrated probability of success.",
    "Forecast: 72% likely to go up.",
    "Real-time prices for every stock.",
    "Accuracy of this pattern is 80%.",
    "Price target 1,500.",
])
def test_scanner_flags_claims(text):
    assert violations(text), text


@pytest.mark.parametrize("text", [
    "This is not a forecast.",
    "Offline archive — not a live feed.",
    "No price target is invented.",
    "Recognition accuracy remains unvalidated.",
    "Rule fit is not recognition accuracy or a forecast.",
    "MACD histogram compares the MACD line with its signal line.",
    "Rule fit, historical frequency, provider research data, closure unverified.",
])
def test_scanner_allows_limits_and_precise_wording(text):
    assert not violations(text), text


# ---------------------------------------------------------------- what people read

def web_files():
    return [ROOT / "web/index.html"] + sorted(p for p in (ROOT / "web").glob("*.js") if p.name != "investor-learning-data.js")


def test_ui_text_makes_no_forecast_accuracy_or_live_claims():
    problems = []
    for path in web_files():
        strings = html_strings(path) if path.suffix == ".html" else js_strings(path)
        for text in strings:
            problems += [f"{path.name}: {word!r} in: {sentence}" for word, sentence in violations(text, path.name)]
    assert not problems, "\n".join(sorted(set(problems)))


# Modules whose strings reach the screen: chat and evidence templates, API error details and feed status text.
# Research harnesses (forward_protocol, news_benchmark, research, modeling ...) discuss signals and probabilities as
# their subject and are covered by their own documents, not by this UI wording policy.
USER_FACING_MODULES = ["chart_chat.py", "workspace_snapshot.py", "explanations.py", "chart_evidence.py", "candlestick_review.py",
                       "technical_context.py", "window_analysis.py", "formations.py", "sequences.py", "support_resistance.py",
                       "feed_health.py", "assurance.py", "pattern_names.py", "market_data.py", "market_board.py",
                       "bitcoin_feed.py", "chart_stream.py", "service.py", "api.py", "request_limits.py", "analysis_work.py"]


def test_chat_answer_and_news_templates_make_no_forecast_accuracy_or_live_claims():
    modules = [ROOT / "src/pattern_intelligence" / name for name in USER_FACING_MODULES] + sorted((ROOT / "src/pattern_intelligence/news").glob("*.py"))
    problems = []
    for path in modules:
        for text in python_strings(path):
            problems += [f"{path.name}: {word!r} in: {sentence}" for word, sentence in violations(text, path.name)]
    assert not problems, "\n".join(sorted(set(problems)))


def test_english_lessons_make_no_forecast_accuracy_or_live_claims_outside_quizzes():
    problems = []
    for lesson, text in english_lesson_text():
        problems += [f"{lesson}: {word!r} in: {sentence}" for word, sentence in violations(text, "lesson")]
    assert not problems, "\n".join(sorted(set(problems)))


CURRENT_DOCS = ["docs/ARCHITECTURE.md", "docs/EAF_HAT_TRAINING.md", "docs/LIVE_DEMO.md"]
# Documents describe limits all the time ("separate from accuracy"), so the nouns accuracy, forecast, probability and
# signal are not banned there ("signal" means a recorded input, defined in the forward outcome protocol). What is banned
# is a claim of capability or a call to act. The strict list above still governs everything shown in the app.
DOC_BANNED_RE = re.compile("|".join([
    r"\blive (?:data|feed|price|prices|quote|quotes|market|chart|charts|update|updates|analysis|news|tick|ticks|stream|trading|test|delivery|connection|formation|formations)\b",
    r"\breal-time\b", r"\bwill (?:rise|fall|go up|go down|reach|break|rally)\b", r"\bprice targets?\b", r"\bbuy\b", r"\bsell\b",
    r"\bguarantee\w*", r"\brecommend\w*", r"\bconfident\b", r"\blikely\b", r"\bexpected to\b", r"\bpredicts?\b",
    r"\baccurate\b", r"\b(?:high|strong|proven|good|improved|\d+(?:\.\d+)?%) accuracy\b",
]), re.I)


def test_current_docs_make_no_capability_claims():
    problems = []
    for name in CURRENT_DOCS:
        for paragraph in markdown_paragraphs(ROOT / name):
            for sentence in sentences(paragraph):
                if NEGATION.search(sentence) or any(name.endswith(s) and p in sentence for s, p in ALLOWED):
                    continue
                problems += [f"{name}: {m.group(0)!r} in: {sentence.strip()[:150]}" for m in DOC_BANNED_RE.finditer(sentence)]
    assert not problems, "\n".join(sorted(set(problems)))


def test_doc_scanner_flags_capability_claims_and_allows_limits():
    for claim in ("The app gives live prices.", "We recommend this stock.", "It predicts reversals.", "The detector is accurate.", "Buy on this pattern."):
        assert DOC_BANNED_RE.search(claim) and not NEGATION.search(claim), claim
    for limit in ("Recognition accuracy remains unvalidated.", "It never predicts a price.", "No live data is claimed."):
        assert NEGATION.search(limit), limit


def test_prototype_strip_and_disclosures_are_always_present():
    page = (ROOT / "web/index.html").read_text(encoding="utf-8")
    assert 'class="prototype-strip"' in page and "research aid, not investment advice" in page
    # The strip sits outside <main>, so it shows in Stocks, Research and Learn alike.
    assert page.index('class="prototype-strip"') < page.index('<main id="workspace">')
    assert "Informational analysis, not investment advice" in page


HINDI_CLAIM_WORDS = re.compile("भविष्यवाणी|गारंटी|गारण्टी|लाइव|पक्का मुनाफ|निश्चित मुनाफ|सिग्नल")
HINDI_NEGATION = re.compile("नहीं|न ही|बिना|सावधान|चेतावनी|वादा|न (?:समझें|मानें|करें|लें)")
HINDI_INDICATOR_TERM = re.compile("सिग्नल लाइन|उसका सिग्नल|MACD और उसका सिग्नल|सिग्नल से")


def test_hindi_lessons_make_no_forecast_guarantee_or_live_claims_outside_quizzes():
    text = (ROOT / "web/investor-learning-data.js").read_text(encoding="utf-8")
    data = json.loads(text[text.index("return {") + 7:text.rindex("};") + 1])

    def walk(node):
        if isinstance(node, str):
            yield node
        elif isinstance(node, list):
            for item in node:
                yield from walk(item)
        elif isinstance(node, dict):
            for value in node.values():
                yield from walk(value)
    problems = []
    for lesson in data["lessons"]:
        body = {k: v for k, v in lesson["translations"]["hi"].items() if k != "quiz"}
        for item in walk(body):
            for sentence in re.split(r"(?<=[।.!?])\s+", item):
                if HINDI_NEGATION.search(sentence):
                    continue
                scrubbed = HINDI_INDICATOR_TERM.sub("", sentence)
                problems += [f"{lesson['id']}: {m.group(0)!r} in: {sentence[:120]}" for m in HINDI_CLAIM_WORDS.finditer(scrubbed)]
    assert not problems, "\n".join(sorted(set(problems)))
