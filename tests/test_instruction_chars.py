import json
import os
import subprocess
import sys
from pathlib import Path

from cimble.cli import main
from cimble.codex_hook import warnings


def write_instructions(tmp_path):
    prefix = 'rule\n' * 85
    text = prefix + '🪴' * (28000 - len(prefix) - 1) + '\n'
    path = tmp_path / 'AGENTS.md'
    path.write_text(text, encoding='utf-8')
    return path


def test_audit_and_brief_count_unicode_instructions(tmp_path, monkeypatch, capsys):
    write_instructions(tmp_path)
    monkeypatch.delenv('CIMBLE_INSTRUCTION_CHARS', raising=False)
    audit = ['audit', str(tmp_path), '--strict']
    assert main(audit) == 0
    assert 'OVER file:' not in capsys.readouterr().out
    brief = [*audit, '--brief', '--format', 'json']
    assert main(brief) == 0
    assert 'characters' not in json.loads(capsys.readouterr().out)['findings'][0]

    monkeypatch.setenv('CIMBLE_INSTRUCTION_CHARS', '28000')
    assert main(audit) == 0  # Equal, even though the UTF-8 byte size is much larger.
    capsys.readouterr()
    monkeypatch.setenv('CIMBLE_INSTRUCTION_CHARS', '12000')
    assert main(audit) == 1
    assert '28000 / 12000 characters' in capsys.readouterr().out
    assert main(brief) == 1
    [finding] = json.loads(capsys.readouterr().out)['findings']
    assert (finding['lines'], finding['threshold']) == (86, 120)
    assert (finding['characters'], finding['character_threshold'], finding['status']) == (28000, 12000, 'over')

    assert main([*audit, '--file-threshold', '85']) == 1
    output = capsys.readouterr().out
    assert output.count('OVER file:') == 1
    assert '86 / 85 lines' in output and 'characters' not in output


def test_growth_hook_warns_once_per_fingerprint(tmp_path, monkeypatch):
    instructions = write_instructions(tmp_path)
    now = instructions.stat().st_mtime
    monkeypatch.setenv('CIMBLE_LEGACY_CLAUDE_MEMORY', '0')
    monkeypatch.setattr('cimble.codex_hook.project_scopes', lambda cwd: {cwd})
    for explicit in (False, True):
        if explicit:
            instructions.rename(tmp_path / 'CLAUDE.md')
            payload = {'cwd': str(tmp_path), 'explicit_only': True, 'tool_input': {'file_path': 'CLAUDE.md'}}
        else:
            payload = {'cwd': str(tmp_path), 'tool_input': {'command': 'opaque'}}
        state = tmp_path / f'state-{explicit}.json'
        monkeypatch.delenv('CIMBLE_INSTRUCTION_CHARS', raising=False)
        assert warnings(payload, state, now=now) == []
        monkeypatch.setenv('CIMBLE_INSTRUCTION_CHARS', '12000')
        [message] = warnings(payload, state, now=now)
        assert '28000 characters (threshold 12000)' in message
        assert warnings(payload, state, now=now) == []


def test_compat_hook_limits_instructions_not_topics(tmp_path, monkeypatch):
    instructions = write_instructions(tmp_path)
    monkeypatch.setenv('CIMBLE_INSTRUCTION_CHARS', '12000')
    wrapper = instructions.with_name('CLAUDE.md')
    wrapper.write_text('@AGENTS.md\n')
    topic = instructions.parent / 'memory/topic.md'
    topic.parent.mkdir()
    topic.write_bytes(instructions.read_bytes())
    hook = Path(__file__).parents[1] / 'hooks/check_memory_hook.py'
    for path in (wrapper, topic):
        result = subprocess.run([sys.executable, str(hook)], input=json.dumps({'tool_input': {'file_path': str(path)}}),
                                capture_output=True, text=True, check=True)
        if path == wrapper:
            assert f'{instructions} is now 28000 characters' in json.loads(result.stdout)['systemMessage']
        else:
            assert result.stdout == ''


def test_audit_rejects_invalid_character_limit(tmp_path):
    write_instructions(tmp_path)
    for value in ('', '0', '-1', '12.5', 'not-a-number'):
        result = subprocess.run([sys.executable, '-m', 'cimble.cli', 'audit', str(tmp_path)],
                                capture_output=True, text=True, env=dict(os.environ, CIMBLE_INSTRUCTION_CHARS=value))
        assert result.returncode == 2
        assert 'CIMBLE_INSTRUCTION_CHARS must be a positive integer' in result.stderr


def test_invalid_character_limit_is_nonblocking_in_codex_protocol(tmp_path):
    instructions = write_instructions(tmp_path)
    env = dict(os.environ, CIMBLE_INSTRUCTION_CHARS='0', CIMBLE_CODEX_CACHE=str(instructions.parent / 'cache'))
    payload = {'cwd': str(instructions.parent), 'explicit_only': True, 'tool_input': {'file_path': str(instructions)}}
    result = subprocess.run([sys.executable, '-m', 'cimble.codex_hook'], input=json.dumps(payload),
                            capture_output=True, text=True, check=True, env=env)
    context = json.loads(result.stdout)['hookSpecificOutput']['additionalContext']
    assert 'CIMBLE_INSTRUCTION_CHARS must be a positive integer' in context
