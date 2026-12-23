"""How the consultant talks to an LLM. Three interchangeable transports."""


class LLMUnavailable(RuntimeError):
    """The LLM could not be reached or gave no usable answer. The run continues without it."""


class LLMTransport:
    name = "base"

    def ask(self, system: str, user: str) -> str:
        raise NotImplementedError

    def close(self):
        pass


def make_transport(kind: str, playwright=None):
    kind = (kind or "none").lower()
    if kind == "chatgpt_web":
        from .chatgpt_web import ChatGPTWebTransport
        return ChatGPTWebTransport(playwright=playwright)
    if kind == "openai_api":
        from .openai_api import OpenAIAPITransport
        return OpenAIAPITransport()
    if kind == "cli":
        from .cli_cmd import CLITransport
        return CLITransport()
    return None
