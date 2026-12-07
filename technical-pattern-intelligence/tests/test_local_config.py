from pattern_intelligence.local_config import load_local_settings


def test_local_settings_literal_allowlist_and_process_priority(tmp_path):
    (tmp_path / '.env.local').write_text(
        '# private local settings\nNEWS_ENABLE_X=0\nX_API_SPEND_APPROVED=0\n'
        'X_BEARER_TOKEN="literal-$()=`never execute`"\n'
        'X_REVIEWED_ACCOUNTS_FILE=config/accounts.json\n'
        'PYTHONPATH=untrusted\nunknown=value\ninvalid line\n', encoding='utf-8')
    env = {'NEWS_ENABLE_X': 'operator-setting'}
    load_local_settings(tmp_path, env)
    assert env == {
        'NEWS_ENABLE_X': 'operator-setting', 'X_API_SPEND_APPROVED': '0',
        'X_BEARER_TOKEN': 'literal-$()=`never execute`',
        'X_REVIEWED_ACCOUNTS_FILE': 'config/accounts.json',
    }


def test_missing_invalid_or_oversized_file_is_ignored(tmp_path):
    env = {}
    load_local_settings(tmp_path, env)
    assert env == {}
    path = tmp_path / '.env.local'
    path.write_bytes(b'\xff\xfe')
    load_local_settings(tmp_path, env)
    assert env == {}
    path.write_text('X_BEARER_TOKEN=' + 'a' * 65536, encoding='utf-8')
    load_local_settings(tmp_path, env)
    assert env == {}
