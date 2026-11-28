# Demo laptop setup (Mac)

About 10 minutes. Run each block in Terminal, in order. Nothing here needs the cloud.

## 1. Get the code and Python
macOS's own `python3` is 3.9, which is too old: the H Company package needs 3.10 or newer, and pip just says it
can't find it. Install a newer Python and build the project's environment from it **by name**:
```bash
brew install python@3.13
git clone https://github.com/VinceHow/Computer-Use-Agent.git
cd Computer-Use-Agent
python3.13 -m venv .venv                     # not plain python3: that may still be macOS's 3.9
.venv/bin/python -m pip install -U pip
.venv/bin/python -m pip install -r requirements.txt
source .venv/bin/activate                    # optional; the scripts below find .venv by themselves
```
Inside the venv, run Python scripts with `python` (e.g. `python scripts/upload_profile.py ...`). Settings come from
`.env.local`, which the app reads itself; nothing else needs installing for that.
The `scripts/*.sh` scripts use `.venv/bin/python` automatically and stop with a clear line if Python is too old.

## 2. The H Company key
Put it in a local file. Never paste it into a chat, a slide or a commit.
```bash
cp .env.example .env.local
open -e .env.local                 # paste the key after HAI_API_KEY=, save, close
```
`.env.local` is ignored by git. The app reads it at startup and never prints the key.

## 3. Your details and your calendar (for real viewing requests)
In the same `.env.local`, fill in `GIST_CONTACT_NAME`, `GIST_CONTACT_EMAIL` and `GIST_CONTACT_PHONE`. They go only
into forms you approve, and they are hidden in every log.

Holo reads your Google Calendar on the day (it only ever reads it). Put your Google email in `GIST_GOOGLE_EMAIL`
and keep your phone at hand: when you approve "Check your calendar", Holo opens a fresh browser, enters that email
(never a password) and asks Google for the phone prompt. The card then says **"Tap Yes on your phone"**; tap Yes,
and it reads your week. If nothing happens within about 2½ minutes, it uses your saved free times instead.
Make sure your Google account offers "Tap Yes on your phone" (Google Account > Security > 2-Step Verification).

**Steadier option: the calendar computer.** Set `GIST_CALENDAR=workstation`. Once, before the demo:
```bash
python scripts/workstation_login.py   # opens a cloud computer's Chrome, enters your email; tap Yes on your phone
bash scripts/ws_warm.sh               # leave running in its own Terminal: keeps that computer awake and signed in
```
Its Chrome keeps the sign-in, so on stage it reads your week without asking you again. Only one session can use that
computer at a time: if it says "busy", wait or keep using the warm one. If it's signed out or slow, your saved free
times are used.
Set `GIST_FALLBACK_SLOTS` to three times you're free, used if the calendar can't be read on the day:
`GIST_FALLBACK_SLOTS=Tue 1 Dec 18:00; Thu 3 Dec 18:30; Sat 5 Dec 11:00`. Check each date's weekday: the date wins.

Afterwards, cancel every request you sent:
```bash
python scripts/cancel_bookings.py          # lists them
python scripts/cancel_bookings.py --go     # sends a polite cancellation for each
```

### Shopping (only if your plan buys something)
Fill in `GIST_DELIVERY_NAME`, `GIST_DELIVERY_ADDRESS`, `GIST_DELIVERY_POSTCODE` and set `GIST_MAX_SPEND` (in £) in
`.env.local`. The agent fills the basket and delivery as a guest, picks the cheapest standard delivery and **stops at
the payment page**, showing the total, delivery date and returns. Over `GIST_MAX_SPEND` it stops before that.
- Without a card set you tap **Pay on <shop>** and finish on the shop's own site.
- To let Holo pay after your **Pay** tap, **use a single-use virtual card with a spend limit** and put it in
  `.env.local`: `GIST_CARD_NAME`, `GIST_CARD_NUMBER`, `GIST_CARD_EXPIRY` (MM/YY), `GIST_CARD_CVC`. The agent never
  sees the card before you tap Pay; then it gets it once, for that one payment, and presses the pay button once.
  The card is hidden in every log and never saved. If your bank asks, the card says **"Approve the payment in your
  banking app"**. Cancel the virtual card afterwards.
- Alternatively, store the card in an H Company vault (`python scripts/card_vault.py --shop-url <shop>`, hidden
  prompts) and set `GIST_PAYMENT_VAULT`: then the agent fills the card from the vault and never sees the digits.

## 4. Claude, logged in
The app calls the `claude` command for the questions and the brief.
```bash
claude --version                   # missing? npm install -g @anthropic-ai/claude-code
claude                             # if it asks you to log in, do it, then type /exit
claude -p "say ok"                 # should print ok
```

## 5. Check it works, without spending anything
```bash
bash scripts/smoke.sh              # must end with PASS
```

## 6. Start for the stage
```bash
bash scripts/demo.sh
```
Wait for `READY`. If it says `NOT READY`, the line tells you what's missing (key, Claude, your contact details, or
a recorded run).

Open **http://127.0.0.1:8000/?replay&speed=8** in the browser and pick the **first example goal** (Manchester). This
is the stage path: the scout and research recorded earlier play back 8× faster (change `speed=`), then everything
after the shortlist is live. Your calendar is read for real, and each viewing request is filled for real and sent
only when you press its Send.
- Any goal you type or say that isn't one of the examples is planned by the agent and runs live, even with
  `?replay` (a recording only stands in for its own example). Live research takes about 8 minutes.
- `http://127.0.0.1:8000/` runs everything live.
- Press **R** to watch the recorded run alone, with no actions afterwards.

## Reset
Press `Ctrl-C` in the Terminal, run `bash scripts/demo.sh` again, and reload the page.
Everything is in memory, so every start is clean.

## If something goes wrong
- **"Something is already serving on port 8000"**: an old copy is still running. Close that Terminal window, or run
  `lsof -ti :8000 | xargs kill`.
- **"Needs Python 3.10 or newer"** or **"Dependencies missing"**: redo step 1, making the venv with `python3.13`.
- **Screenshots show grey boxes**: those screenshots couldn't be fetched (no network). The recorded run shows real
  ones only if they were saved while recording: record with `GIST_RECORD_SHOTS=1 bash scripts/demo.sh`.
