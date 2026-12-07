"""Small local-only settings reader shared by F5 and terminal entry points.

Values are literal strings, never shell commands. Existing process settings win.
Only this prototype's optional X settings are accepted; secrets are not logged.
"""
from pathlib import Path
import os


LOCAL_KEYS = frozenset({
    'NEWS_ENABLE_X', 'X_BEARER_TOKEN', 'X_ALLOWED_ACCOUNTS',
    'X_API_SPEND_APPROVED', 'X_REVIEWED_ACCOUNTS_FILE',
    'X_MAX_PAGES', 'X_MAX_RESULTS_PER_PAGE',
})


def load_local_settings(project_root: Path, environ=None) -> None:
    target = os.environ if environ is None else environ
    path = Path(project_root) / '.env.local'
    try:
        if path.stat().st_size > 65536:
            return
        lines = path.read_text(encoding='utf-8-sig').splitlines()
    except (OSError, UnicodeError):
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key, value = key.strip(), value.strip()
        if key not in LOCAL_KEYS:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ('"', "'"):
            value = value[1:-1]
        target.setdefault(key, value)
