import sys

from testarena.llm.cli_cmd import CLITransport


def test_prompt_is_one_argument_never_a_command(monkeypatch):
    cmd = f'"{sys.executable}" -c "import sys;print(sys.argv[1][-30:])" {{prompt}}'
    monkeypatch.setenv("TESTARENA_LLM_CMD", cmd)
    out = CLITransport().ask("sys", 'x"; rm -rf / & echo pwned')
    assert "rm -rf" in out           # passed through literally, not executed


def test_stdin_mode(monkeypatch):
    monkeypatch.setenv("TESTARENA_LLM_CMD", f'"{sys.executable}" -c "import sys;print(len(sys.stdin.read()))"')
    assert int(CLITransport().ask("a", "b").strip()) > 0
