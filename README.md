# TestArena Dec_O_15_A

TestArena is an autonomous web-testing agent. You give it a URL and, optionally, a valid username and password. It opens the site in a real browser, walks it like a visitor, runs built-in checks on each page, asks an AI for extra tests on page kinds it has never seen, and writes a plain-English report with screenshots.

## Quick start (Windows, VS Code)

```powershell
pip install -r requirements.txt
playwright install chromium
python app.py
```

If `playwright install chromium` fails (for example a company proxy blocks the download), skip it: the app falls back to your installed Chrome, then Edge. To force one, set `$env:TESTARENA_BROWSER_CHANNEL="chrome"` (or `"msedge"`) before `python app.py`. The ChatGPT window does the same.

Open http://127.0.0.1:8899, paste the URL, tick "I own this site or have permission", and start. Reports are saved under `data/runs/<run_id>/` as `report.html`, `report.json` and `shots/`.

## Choosing what to test

Tick any of the boxes under **What to test**:

| Box | What runs |
|---|---|
| Basic checks | Page opens without a server error, has a title, no JavaScript errors |
| Main functional testing | Login with correct and wrong details, empty fields, search box, dropdowns, forms, forgot password link and reset page |
| Security checks | Password hidden while typing, script/SQL injection text in login and search, login page uses HTTPS |
| Links and images | Every link on the page opens, no broken images |
| Edge cases | Spaces only, very long text, Enter key submits the form |

Tests are picked by what is on each page, so a page with a search box and a contact form gets both. The correct-login test always runs when you give a username and password, because it unlocks the signed-in pages. Pages with login, forgot password, register, search or contact links are visited first.

If a site's bot protection (for example a Vercel or Cloudflare checkpoint) answers instead of the real page, the page is reported as BLOCKED and nothing on it is tested. The screen then shows what the test browser actually received. This happens before the website sends anything, so showing the browser or waiting does not help. Ask the site team to allow your computer: for Vercel, a firewall bypass rule for your IP address, or the challenge switched off on the QA site.

## Testing your own test cases or a Confluence page (tab 2)

Tab **2. My test cases / Confluence page** follows test cases step by step on the website URL at the top, and checks each expected result.

- **BDD / Gherkin**: paste scenarios or upload a `.feature` file. The reader handles:
  - `Feature`, `Background` (its steps run before every scenario) and `Scenario`
  - `Scenario Outline` with `Examples`: each example row becomes its own test case, e.g. `SC02.1`, `SC02.2`
  - tags such as `@TC01`, used as the test case ID
  - `Given / When / Then / And / But`, written as "I ...", "the user ..." or with the subject left out
  - Excel or CSV with *Scenario / Given / When / Then* columns, a whole scenario in one cell, and Gherkin in a Confluence code block

  How the lines are used:
  - The `Then` lines at the end are the expected result.
  - A `Then` in the middle (When... Then... When... Then...) is checked at that point.
  - `Given I am logged in` signs in, and `Given I am on the login page` opens that page.
  - Plain context such as `Given I am a registered user` is skipped.
  ```gherkin
  Feature: Login
    Background:
      Given I am on the login page

    @TC01
    Scenario: Login with valid details
      When I enter valid username and password
      And I click "Login"
      Then I should be logged in
      And I should see "Dashboard"

    Scenario Outline: Wrong details show an error
      When I enter username "<user>" and password "<pass>"
      And I click "Login"
      Then I should see an error message
      And I should not be logged in
      Examples:
        | user         | pass   |
        | nobody@x.com | abc123 |
  ```
- **My test cases (classic format)**: paste them, or upload an Excel (.xlsx), .csv or .txt file. Columns such as *Test Case ID, Title, Precondition, Steps, Expected Result* are recognised. Pasted text looks like this:
  ```
  TC01: Login with valid details
  Steps:
  1. Open the login page
  2. Enter valid username
  3. Enter valid password
  4. Click "Login"
  Expected: User is logged in and "Dashboard" is displayed
  ```
- **Confluence page**: paste the page link. For Confluence Cloud, add your Atlassian e-mail and an API token (id.atlassian.com, then Security, then API tokens). For Server or Data Center, add a personal access token. If the page has a test-case table, it is used as it is. Otherwise the AI you pick under "Ask an AI" writes test cases from the requirements. Those are kept in the brain (`data/brain/testcase_ai/`), so the same page is never sent to the AI twice. You can also paste the page text instead.

How steps are read:
- Steps like *Open the login page*, *Click "Sign in"*, *Enter "abc" in "Email"*, *Enter valid username / password*, *Select "India" from "Country"*, *Check "Remember me"*, *Press Enter*, *Wait 2 seconds* and *Login with valid credentials* are understood.
- Expected results like *"Welcome" is displayed*, *Dashboard page is displayed*, *URL contains "/home"*, *User is (not) logged in*, *An error message is displayed* and *"Save" is disabled* are checked automatically.
- **Check how the bot reads them** shows this for every line before you run anything.
- A step the bot does not understand is never guessed. That test case is reported as not run, unless an AI is chosen, in which case the AI rewrites the step. An expected result too vague to check (for example "the system behaves correctly") is marked for a human to look at.
- "Valid username / password" means the username and password typed at the top of the form. A precondition such as "User is logged in" signs in first.
- Risky steps you wrote (delete, pay, log out, cancel...) are only clicked when **Allow risky steps** is ticked.

Results show in the same tab: each test case's result, every step with a tick or a cross, and for a failure the exact step and reason. A missing button or field is reported together with what the page has instead, for example *What the page has: 'Home', 'About', 'Sign in'*. Every screenshot carries a green or red bar saying what happened.

**Run again – watch live** re-runs that one test case on a large live screen. The bot goes slowly and outlines each button or field in red before it touches it. The list of steps ticks along beside the video, so you can see where it goes wrong.

## BDD test cases and automation scripts

When a run finishes, the results area gets two more tabs (from either tab 1 or tab 2). Nothing is built while the run is testing: open either tab and click **Generate BDD test cases** or **Generate code** (one click builds both).

- **BDD test cases**: every test the run did, written as Gherkin scenarios. There is one feature for each kind of testing (Basic checks, Main functional testing, Security checks, Links and images, Edge cases, AI-suggested tests, My test cases). Each scenario carries its test ID as a tag and its last result as a comment. Use **Copy**, **Download .feature** or **Download all features**.
- **Automation scripts**: the same tests as a script you can run. Pick a language from the dropdown, then copy or download it:

| Language | File | How to run it |
|---|---|---|
| Python (Playwright + pytest) | `test_testarena.py` | `pip install pytest pytest-playwright`, `playwright install chromium`, `pytest test_testarena.py --headed` |
| Java (Playwright + JUnit 5) | `TestArenaTest.java` | Maven dependencies `com.microsoft.playwright:playwright` and `junit-jupiter`, then `mvn test` |
| JavaScript / TypeScript (Playwright Test) | `testarena.spec.js` / `.ts` | `npm init playwright@latest`, put the file in `tests/`, then `npx playwright test` |
| C# (Playwright + NUnit) | `TestArenaTests.cs` | `dotnet add package Microsoft.Playwright.NUnit`, then `dotnet test` |

The login tests read the username and password from the `TEST_USERNAME` and `TEST_PASSWORD` environment variables, so no password is ever written into a script. Fields are found by label, placeholder or name, the same way the bot finds them. If a test can't find an element on your site, give it a precise selector in the helper it calls (the helpers are at the top of the file). A step the bot could not read becomes a skipped test with a note, never a test that passes without checking anything. Both tabs are built from the run's saved `report.json`, also available at `/api/run/<run_id>/export`.

## AI tests through the ChatGPT website

For each new kind of page, the bot does this:

1. Opens ChatGPT in its own browser window.
2. Pastes a short page summary. Raw HTML, passwords and typed values are never sent.
3. Waits for the answer and copies it.
4. Refreshes to a brand-new chat.

The answer is saved in `data/brain/consultants/`, and the brain learns from every run:

- **Asks once per kind of page.** Pages are grouped by what they offer (login, search, dropdowns, forms, forgot link...), not by small layout details, so a site's 20 similar screens cost one question, not 20.
- **Reuses what fits.** On each page it runs only the remembered tests whose button, link or field is actually there. It asks the AI again only when fewer than 3 fit, and the new answer is added to what it knows, never replacing it.
- **Shares across sites.** A new site's login page first borrows tests learned on other login pages.
- **Keeps what works.** Each test's pass/fail/skip history is stored; tests that work move to the top, tests whose element is never found are dropped after 3 tries.
- **Rechecks its own failures.** When a test the brain remembered fails, the bot asks the AI (ChatGPT, if chosen) whether the site is really wrong or the remembered test doesn't fit this page.
  - **Real bug:** the failure stays and is marked "Rechecked by the AI: this looks like a REAL site problem". The verdict is remembered for 7 days, so the same failure is not asked about again.
  - **Wrong test:** the AI's corrected test runs straight away and replaces the old one in the brain. If the AI has no fix, the old test is dropped.
  - **Tab 2:** test cases the AI wrote (from a Confluence page, or rewritten) are rechecked the same way. Test cases you wrote yourself are never changed.
  - **No AI chosen:** the log says so once, and the failure is reported as it is.

Open **What the brain has learned** (top right of the app, or http://127.0.0.1:8899/brain) to see every learned test and its results. To make it forget, delete files in `data/brain/consultants/`.

No sign-in is needed: choose **ChatGPT website** in the UI and the bot uses https://chatgpt.com/ as a logged-out visitor, closing the "Stay logged out" pop-up if it appears. The prompt asks for the answer in a code block, because the site shows a bare JSON list as a math formula.

Optional: to use your ChatGPT account instead, run `python scripts/chatgpt_login.py --test` once and sign in in the window that opens.

- Signed in, temporary chats are used by default, so your chat history stays clean. To turn this off, set `CHATGPT_TEMPORARY=0`. Logged-out chats keep no history anyway.
- If Google sign-in refuses the bot browser, set `$env:CHATGPT_CHANNEL="chrome"` to use your installed Chrome.
- If ChatGPT changes its layout, put new selectors in a JSON file and set `CHATGPT_SELECTORS_FILE`. The keys are `prompt`, `send`, `stop`, `assistant` and `logged_out`. Debug screenshots go to `data/brain/llm_debug/`.
- If a verification page appears, the bot stops using ChatGPT for that run and carries on with the built-in tests.
- Automating the ChatGPT website may conflict with OpenAI's terms and breaks when the page changes. The API option below is the supported route.

### Other AI options

| Option | Set before `python app.py` |
|---|---|
| OpenAI-compatible API (OpenAI, Azure, LM Studio, Ollama) | `OPENAI_BASE_URL`, `OPENAI_API_KEY`, `OPENAI_MODEL` |
| Command-line tool | `TESTARENA_LLM_CMD="tool --prompt {prompt}"` (no shell is used; without `{prompt}` the prompt goes to stdin) |
| Off | Nothing. Built-in tests run, and saved AI plans are still reused. |

## What the results mean

| Status | Meaning |
|---|---|
| PASS | Ran and verified the expected outcome |
| FAIL | Ran and the outcome was wrong. The report says why and whose problem it likely is. |
| SKIPPED | Not run: the element is missing, there are no credentials, or a safety rule applied |
| SMOKE | AI suggestion ran and the page kept working, but nothing specific could be verified. **Not counted as a pass.** |
| INCONCLUSIVE | The signals disagreed, so a person should look |
| ERROR | The bot itself failed |

## Safety rules

- The bot never clicks or opens anything that looks like delete, pay, buy, book, checkout, cancel, unsubscribe or log out. This applies to links, form buttons and AI suggestions.
- With **Protect the account** on (the default), the real username gets at most one wrong-password try. Logins are spaced 3 seconds apart, and login tests stop if the site reports a lock-out.
- Password-reset tests never submit a real email address.
- Credentials and session cookies stay in memory only. They are never written to the report or the brain.
- The LLM prompt tells the model that page text is data, not instructions. Emails, long numbers and tokens are redacted. Signed-in pages send even less.
- Verification and CAPTCHA pages are logged and skipped.

## What changed from V0.6.0

| Review finding | Fix |
|---|---|
| AI tests passed without checking anything | AI items now include an action and a check. Only verified checks can PASS; the rest are reported as SMOKE. |
| No guard against destructive clicks | Safety deny-list applied to clicks, crawling and AI output |
| Shell injection through `TESTARENA_LLM_CMD` | No shell. The prompt is passed as one argument or on stdin. |
| Prompt injection and personal data sent to the LLM | Hardened prompt, redaction, smaller summaries on signed-in pages |
| Login detector failed on single-page-app logins and accepted any one signal for negatives | Success needs the form gone, no error, and either leaving the sign-in path or a logged-in marker. A negative that logs in is reported as a security FAIL. |
| Session keeper didn't match isolated cases | Saved login state is shared with every case. Pages are refreshed with GET, cookies are re-captured, and the bot signs in again automatically if the session expires. |
| Account lockout risk | Correct login runs first, plus safe mode, throttling and lock-out detection |
| Retries could double-submit | Only element lookups are retried, never submits |
| Wrong elements could be cached | Locators are cached only after a verified PASS |
| Blame was too blunt | New categories: config/credentials and needs review; expected refusals carry no blame |
| Plans cached across all sites, and empty answers cached | Cache is per site by default, empty answers are never stored, and confidence decays when plans don't fit |
| Version string | `Dec_O_15_A`, defined only in `testarena/version.py` |

## Tests

```powershell
python -m pytest -q
```

## Known limits

- Multi-factor and CAPTCHA logins can't be automated. Use a test account without them.
- The live view updates after each test, not every 2 seconds.
- Only one run at a time, because the ChatGPT profile can't be shared.
Running it
Create the folders and files above.
In the project folder, run pip install -r requirements.txt and then playwright install chromium.
Run python scripts/chatgpt_login.py --test once to sign in to ChatGPT.
Run python app.py.
