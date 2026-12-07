"""Version the running interpretation rules separately from saved ML models."""
from functools import lru_cache
import hashlib
from pathlib import Path

POLICY_ID = 'candlestick-context-20261102'
RULE_FILES = ('patterns.py','features.py','candlestick_review.py','chart_evidence.py',
              'formations.py','support_resistance.py','momentum.py','sequences.py',
              'workspace_snapshot.py')


@lru_cache(maxsize=1)
def _identity():
    digest=hashlib.sha256()
    try:
        for name in RULE_FILES:
            digest.update(name.encode('utf-8')+b'\0')
            # A Windows checkout and an LF checkout share the same rule identity.
            source=(Path(__file__).parent/name).read_text(encoding='utf-8')
            digest.update(source.encode('utf-8'))
            digest.update(b'\0')
    except OSError:
        return POLICY_ID,None
    return POLICY_ID,digest.hexdigest()


def recognition_policy():
    policy_id,digest=_identity()
    return {'id':policy_id,'source_sha256':digest,
            'shadow_name_context':'Five preceding closes and prior ATR20; sideways/unavailable retains a neutral shadow name.',
            'validation':'Rule policy identity, not an accuracy or forecast claim.'}
