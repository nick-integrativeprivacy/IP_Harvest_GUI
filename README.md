# IP Harvest Entry

A local timesheet editor for one person per checkout. Codex prepares dated suggestions, you review them alongside Harvest, and you decide what to submit.

## First run (macOS or Linux)

1. Install Git and Python 3.11+ with time zone data. No pip packages or sibling repositories are needed. Clone the repo using an account with GitHub access:

   ```sh
   git clone git@github.com:nick-integrativeprivacy/IP_Harvest_GUI.git
   cd IP_Harvest_GUI
   ```

2. Sign in to [Harvest Developers](https://id.getharvest.com/developers). Under Personal Access Tokens, create a token named IP Harvest Entry. Find the numeric account ID for the right organization. Use your own account and keep the token in your password manager.
3. Run `python3 server.py` in **your own Terminal**. Enter the account ID and paste the token into the hidden prompt. Never paste it into chat, code, command arguments or a file. The app verifies your profile with Harvest before starting. Leave Terminal open.
4. Open this repo in Codex and say “Open IP Harvest Entry in the Codex browser and link me to today's calendar.” Or visit http://127.0.0.1:8741/ directly. Check your name, company and time zone before editing.
5. Optional: in ChatGPT Settings → Apps, connect your work Calendar, Slack, Drive/Docs and Gmail as permitted by your organization. Prefer read-only permissions. These are separate from Harvest. Tell Codex which work repos to include. Example: “Prepare yesterday in IP Harvest Entry. Show me the link and any questions. Do not submit.”

## Next time

Stop with Ctrl+C. Restart with `python3 server.py`; only the token is prompted again. An already configured private HARVEST_PAT environment variable is also supported, with HARVEST_ACCOUNT_ID for first setup. Do not run setup in a shared shell. For a new account stop the server, clear old environment overrides and run `python3 server.py setup`. Revoke lost tokens in Harvest. If authentication fails check the account/token pair. Unsupported Harvest zone labels require an explicit mapping in server.py; never guess or shift clocks.

Ignored .local/profile.json points at private data under ~/.ip-harvest-entry/<account>/<user>/ (existing installations can retain their original data directory). Share only the Git repository. The server binds to loopback and trusts local processes. Never expose or proxy it. Each user needs their own OS session.

## Reviewing a day

Ask Codex to prepare a date or use Copy Codex request. Codex gathers evidence in chat; the app does not independently read messages. Reload after Codex saves. Use Edit, Apply changes, then Save draft before switching to chat. Select text with the Codex annotation tool to request revisions. Week totals combine pulled rows and pending changes, counting each edited ID once. Drag the left arrow vertically for start or the right arrow for end in 15-minute steps. Pull refreshes live data without importing it as new work.

Review & push previews the saved day. Confirm push creates drafts and updates edited Harvest IDs after a before/after preview. It does not approve a weekly timesheet. Incomplete receipts lock the date. If interrupted, pull and compare against the dated receipt before any manual recovery. No automatic retry. Discard local edit restores the posted version. Locked, billed, approved and running entries stay read only.

## Codex handoff
Use the connected profile time zone. Read Calendar, Slack, accessible transcripts, work chats and relevant Git only within requested dates. Exclude personal/side projects, retain gaps and flag uncertainties. Do not save raw messages. Use these commands from this repository:

- `python3 server.py week YYYY-MM-DD` returns local days, revision and receipt status. Preserve user edits and row keys. Stop on unresolved submissions. Keep id and base on posted corrections.
- `python3 server.py pull YYYY-MM-DD` requires the token in that process or an interactive prompt and returns the active catalog and live week. Never duplicate logged time.
- `python3 server.py save YYYY-MM-DD` reads JSON from stdin with revision, unresolved (array of question strings), entries (array of project, task, project_id, task_id from catalog, start and end HH:MM, notes, evidence). Read back and link the date with ?date=YYYY-MM-DD. Never push on a preparation request. Do not automate the confirmation button.
- `python3 -m unittest` uses isolated data and simulated Harvest responses.
