"""A tiny stand-in for the torch scorer. Used only by tests of the serving logic; it is not a model."""
from pattern_intelligence.news.sentiment import SentimentEngine


class FakeScorer:
    def __init__(self, probs=None, sha='ab' * 32):
        self.model_sha256 = sha
        self.calls = []
        self._probs = probs or (lambda entity, aspect, text: (.1, .2, .7))

    def input_length(self, text):
        """One token per word, plus the two special tokens."""
        return len(text.split()) + 2

    def score(self, rows):
        self.calls.append(list(rows))
        return [tuple(self._probs(*row)) for row in rows]


def engine(tmp_path, probs=None, sha='ab' * 32):
    scorer = FakeScorer(probs, sha)
    return SentimentEngine(cache_db=tmp_path / 'scores.sqlite3', scorer=scorer), scorer


def scored(engine_, headline, mention, span=None, name=None, wait=5.0):
    """Analyse after letting the background thread score the row."""
    engine_.prime([(headline, mention, span, name or mention)], wait_seconds=wait)
    return engine_.analyse(headline, mention, span=span, entity_name=name or mention)
