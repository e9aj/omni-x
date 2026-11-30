import pytest
import warnings
import getpass

from omnix import cli


def test_connect_fails_closed_when_terminal_echo_cannot_be_disabled(monkeypatch):
    monkeypatch.setattr(cli.sys.stdin, 'isatty', lambda: True)
    def unsafe_prompt(_prompt):
        warnings.warn('echo unavailable', getpass.GetPassWarning)
        return 'synthetic-credential'
    monkeypatch.setattr(cli.getpass, 'getpass', unsafe_prompt)
    monkeypatch.setattr(cli, 'set_secret', lambda *_: pytest.fail('credential stored'))
    with pytest.raises(SystemExit):
        cli.main(['provider-auth', 'connect', 'openai'])


def test_connect_uses_provider_scoped_key_and_hidden_prompt(monkeypatch, capsys):
    stored = []
    monkeypatch.setattr(cli.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(cli.getpass, 'getpass', lambda _: 'synthetic-credential')
    monkeypatch.setattr(cli, 'set_secret', lambda name, value: stored.append((name, value)))
    assert cli.main(['provider-auth', 'connect', 'anthropic']) == 0
    assert stored == [('ANTHROPIC_API_KEY', 'synthetic-credential')]
    output = capsys.readouterr().out
    assert 'synthetic-credential' not in output
    assert 'billed separately' in output and 'not been verified' in output


def test_status_never_displays_credential(monkeypatch, capsys):
    monkeypatch.setattr(cli, 'get_secret', lambda _: pytest.fail('status decrypted credential'))
    monkeypatch.setattr(cli, 'has_secret', lambda _: True)
    assert cli.main(['provider-auth', 'status', 'openai']) == 0
    output = capsys.readouterr().out
    assert 'credential record present' in output and 'not been decrypted or verified' in output
    assert 'synthetic-credential' not in output


def test_status_explains_local_precedence_when_both_sources_exist(monkeypatch, capsys):
    monkeypatch.setattr(cli, 'get_secret', lambda _: pytest.fail('status decrypted credential'))
    monkeypatch.setattr(cli, 'has_secret', lambda _: True)
    monkeypatch.setenv('OPENAI_API_KEY', 'synthetic-credential')
    assert cli.main(['provider-auth', 'status', 'openai']) == 0
    output = capsys.readouterr().out
    assert 'local record takes precedence' in output
    assert 'synthetic-credential' not in output


def test_provider_connect_rejects_multiline_or_empty_keys(monkeypatch):
    monkeypatch.setattr(cli.sys.stdin, 'isatty', lambda: True)
    monkeypatch.setattr(cli.getpass, 'getpass', lambda _: 'invalid\ncredential')
    monkeypatch.setattr(cli, 'set_secret', lambda *_: pytest.fail('invalid credential stored'))
    with pytest.raises(SystemExit):
        cli.main(['provider-auth', 'connect', 'openai'])


def test_connect_rejects_noninteractive_entry(monkeypatch):
    monkeypatch.setattr(cli.sys.stdin, 'isatty', lambda: False)
    monkeypatch.setattr(cli.getpass, 'getpass', lambda _: pytest.fail('prompt opened'))
    with pytest.raises(SystemExit):
        cli.main(['provider-auth', 'connect', 'openai'])


def test_legacy_set_key_rejects_secret_argument(monkeypatch):
    monkeypatch.setattr(cli, 'load_settings', lambda: cli.Settings())
    monkeypatch.setattr(cli.getpass, 'getpass', lambda _: pytest.fail('prompt opened'))
    with pytest.raises(SystemExit):
        cli.main(['config', 'set-key', 'OPENAI_API_KEY', 'synthetic-credential'])


def test_disconnect_is_provider_scoped_and_reports_environment_fallback(monkeypatch, capsys):
    removed = []
    monkeypatch.setattr(cli, 'delete_secret', lambda name: removed.append(name) or True)
    monkeypatch.setenv('OPENAI_API_KEY', 'synthetic-credential')
    assert cli.main(['provider-auth', 'disconnect', 'openai']) == 0
    assert removed == ['OPENAI_API_KEY']
    output = capsys.readouterr().out
    assert 'environment credential is still available' in output
    assert 'revoke the key with the provider separately' in output
    assert 'synthetic-credential' not in output
