import os
import shlex
import subprocess

from . import LLMTransport, LLMUnavailable


class CLITransport(LLMTransport):
    """Runs TESTARENA_LLM_CMD WITHOUT a shell.

    The prompt goes in as ONE argument where {prompt} appears, or on stdin if
    there is no {prompt}. Page text can therefore never turn into a command.
    """
    name = "cli"

    def ask(self, system: str, user: str) -> str:
        cmd = os.getenv("TESTARENA_LLM_CMD", "").strip()
        if not cmd:
            raise LLMUnavailable("TESTARENA_LLM_CMD is not set.")
        prompt = f"{system}\n\n{user}"
        args = [a.strip('"') for a in shlex.split(cmd, posix=(os.name != "nt"))]
        use_stdin = not any("{prompt}" in a for a in args)
        if not use_stdin and args[0].lower().endswith((".bat", ".cmd")):
            # cmd.exe re-parses its arguments, which would undo the protection above
            raise LLMUnavailable("For .bat/.cmd tools, drop {prompt} and read the prompt from stdin.")
        args = [a.replace("{prompt}", prompt) for a in args]
        try:
            p = subprocess.run(args, input=prompt if use_stdin else None, capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=180, shell=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise LLMUnavailable(f"LLM command failed: {e}")
        if p.returncode != 0:
            raise LLMUnavailable(f"LLM command exited with {p.returncode}: {p.stderr[:200]}")
        return p.stdout
