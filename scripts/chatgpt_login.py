"""One-time setup: sign in to ChatGPT in the bot's own browser profile.

    python scripts/chatgpt_login.py          # sign in, then press Enter here
    python scripts/chatgpt_login.py --test   # also send one test question
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from playwright.sync_api import sync_playwright  # noqa: E402

from testarena import config  # noqa: E402
from testarena.llm.chatgpt_web import ChatGPTWebTransport, open_profile  # noqa: E402


def main():
    print(f"Bot profile: {config.CHATGPT_PROFILE_DIR}")
    with sync_playwright() as pw:
        ctx = open_profile(pw, headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(config.CHATGPT_URL)
        input("Sign in in the browser window (finish any checks yourself).\n"
              "When you can see the message box, press Enter here to save and close... ")
        ctx.close()
        print("Saved.")
        if "--test" in sys.argv:
            t = ChatGPTWebTransport(playwright=pw)
            try:
                print("Answer:", t.ask("Reply with exactly this JSON and nothing else:", '[{"name": "ok"}]')[:200])
            finally:
                t.close()


if __name__ == "__main__":
    main()
