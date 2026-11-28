# Gist

![Gist: the agent that gets you](docs/images/cover.png)

**Agents can now do almost anything on the web. The hard part is explaining to them what you actually want.**

Gist is an agent with a new intent layer. You say a goal in your own words; Gist helps you draw out what really
matters to you, sends a team of agents across the web to do the job, and comes back with choices you can trust.

### ▶ Watch the demo
[![Watch the Gist demo on YouTube](https://img.youtube.com/vi/0nS6BJTzMlw/hqdefault.jpg)](https://www.youtube.com/watch?v=0nS6BJTzMlw)

## The bigger idea
The things we want are personal, and personal desires are messy. They're full of trade-offs we've never put into
words: cheap but not *that* cheap, close to work unless the place is perfect, quality first except when it's a gift.
They conflict with each other, they depend on what turns out to be possible, and we often only discover our own
preferences when we are confronted with a choice.

A chat interface can't carry that. Chat agents make you write an essay and then guess the rest; the result is
technically right and still wrong for you. As agents get more capable, this communication gap becomes a big issue: a
powerful agent pointed at a half-understood goal just gets the wrong thing done faster.

We think the fix is a new kind of user interface between people and agents, built around helping computers
understand your true intent. In Gist, that means:
- **The agent asks, so you don't have to explain.** It looks at what's out there first, then asks the few questions
  that matter for this goal, in forms that make trade-offs easy: a budget with a comfortable limit and a stretch,
  points to share between things that compete, must / nice / no.
- **You see your intent before anything runs.** Gist plays your goal back in plain words: your priorities, your
  deal-breakers, the trade-offs you'd make. You fix any line, then go.
- **The agent stays on your side while it works.** When the world doesn't fit what you asked for, it comes back with
  one sharp question instead of guessing. Every pick is tied to evidence from a named site.
- **Nothing irreversible without you.** Agents research freely, but sending, booking or paying only happens after
  you approve that one action and press its Send.
- **It learns you.** Your preferences carry over to your next goal, so each journey starts closer to what you mean.

Gist is general on purpose. Nothing in it is written for one kind of job: for every goal, the agent plans the
questions, the sites, the ranking, the key facts and the possible actions on the fly. Renting a flat, choosing a
family car and finding padel shoes for wide feet all run on the same engine.

## How it works

```mermaid
flowchart LR
    A["🗣️ <b>You say it</b><br/>a goal in your own words,<br/>typed or spoken"]
    B["❓ <b>Gist asks</b><br/>a few questions built for<br/>this goal, grounded in<br/>what it found first"]
    C["🪞 <b>You see yourself</b><br/>your intent in plain words:<br/>priorities, trade-offs,<br/>deal-breakers. Fix any line"]
    D["🌐 <b>Agents do the legwork</b><br/>a team works real websites<br/>live, and checks back<br/>only when it must"]
    E["✅ <b>You choose</b><br/>a shortlist with photos,<br/>your key facts and the<br/>evidence for every pick"]
    F["✋ <b>It acts with your OK</b><br/>calendar checked, forms filled;<br/>nothing sent or paid<br/>until you press Send"]
    G["🧠 <b>It remembers you</b><br/>the next goal starts closer<br/>to what you mean"]
    A --> B --> C --> D --> E --> F
    F -.-> G -.-> B
```

| Step | What you experience | The idea behind it |
|---|---|---|
| You say it | Speak or type a messy, half-formed goal. | Start where people are, not with a form or a prompt-writing lesson. |
| Gist asks | A short survey made for your goal: a budget with a comfortable limit and a stretch, a pin on a map, points to share between things that compete, must / nice / no. | Messy intent is easier to *show* than to *write*. The agent draws it out of you. |
| You see yourself | One screen that says what you want back to you. You fix a line, then go. | You and the agent agree on the goal before any work starts. |
| Agents do the legwork | Agents working real sites side by side, live. A rare, sharp question if the world doesn't fit. | The agent checks with you instead of guessing. |
| You choose | Three options, each reason tied to a finding from a named site. | Trust comes from evidence you can check. |
| It acts with your OK | Free times from your calendar, viewing requests or a basket filled in, each waiting for your Send. | Nothing irreversible happens in your name without you. |
| It remembers you | Next time, the questions you've answered before are already filled in. | Each journey brings the agent closer to what you mean. |

### See it in action
Every screen below is from a real run: a couple moving to Manchester, looking for a family home.

**1. You say it.** One box, in your own words. Type it or say it.

![Start screen](docs/images/1-home.png)

**2. Gist asks.** A few questions built for this goal, each saying why it asks. Trade-offs become choices you can
tap, not paragraphs you have to write.

![If you can only have one, which wins?](docs/images/2-ask.png)

A budget has a comfortable limit and a stretch, because that's how people actually think about money. The strip at
the bottom builds your intent as you go.

![Where does the budget really top out?](docs/images/3-budget.png)

**3. You see yourself.** Before anything runs, Gist plays your goal back in plain words: your priorities, your
deal-breakers, the trade-offs you'd make. You fix any line, then go.

![Your goal, played back](docs/images/2b-brief.png)

**4. Agents do the legwork.** A team of agents works real sites side by side: Ofsted reports, Google Maps, Rightmove.
When the world doesn't fit what you asked for, Gist comes back with one sharp question instead of guessing.

![Agents at work, and Gist needs you](docs/images/4-agents.png)

**5. You choose.** The three that fit you best, with the facts you said matter, each backed by what the agents found.

![The 3 that fit you best](docs/images/5-shortlist.png)

**6. It acts with your OK.** Gist checks your calendar for free times and fills in each viewing request, then stops.
Nothing goes out until you press Send on that card.

![Request a viewing](docs/images/6-act.png)

Under the hood: H Company's computer-use agents do the browsing, Claude plans each journey and writes the questions,
Cognee holds the memory, ElevenLabs handles voice, and incident.io pages a person if Gist gets stuck.

## From real runs
| Goal | Agents | Sites | Time | Result |
|---|---|---|---|---|
| Family home near Manchester, about £400k | 5 | 3 (Ofsted, Google Maps, Rightmove) | 6 min | 3 houses with Ofsted-rated schools nearby |
| First family car, about £15k, near Manchester | 6 | 3 (What Car?, Parkers, Autotrader) | 8 min | Real Autotrader listings with price, mileage and year |
| Padel shoes for wide feet | 6 | 3 | 6 min | Wide-fit models with fit reviews and prices |

## Run it
You need Python 3.10 or newer, the `claude` command (logged in), and an H Company key. On a Mac, see
`docs/DEMO-SETUP.md`.

```bash
cp .env.example .env.local   # add HAI_API_KEY; optional: ELEVENLABS_API_KEY, COGNEE_*, GIST_INCIDENT_*
bash scripts/smoke.sh        # the whole journey on fakes, PASS or FAIL, no spend
bash scripts/demo.sh         # real mode on :8000, prints READY or what is missing
```

- `/?replay&speed=8` with the first example goal replays a recorded real run, sped up; any other goal is planned and
  run live.
- Tests run offline on fakes, with no spend: `GIST_FAKE=1 pytest -q`.
- `GET /api/health` shows which parts are on. It never shows a key.

## Built with
| What | Licence |
|---|---|
| [H Company](https://hcompany.ai) computer-use agents (Holo), via `hai-agents` | MIT |
| [Cognee](https://www.cognee.ai) memory, via its REST API (`app/memory.py`): your preferences and past journey recipes | Apache-2.0 |
| [ElevenLabs](https://elevenlabs.io) speech to text (Scribe) and text to speech, through its HTTP API: speak your goal, hear the brief | commercial service, used under its terms |
| [incident.io](https://incident.io) alerts (HTTP alert source API): on-call alerts when Gist needs a person | service, used through its public API |
| [FastAPI](https://fastapi.tiangolo.com) | MIT |
| [Uvicorn](https://www.uvicorn.org) | BSD-3-Clause |
| [Pydantic](https://docs.pydantic.dev) | MIT |
| [PyYAML](https://pyyaml.org) | MIT |
| [icalendar](https://github.com/collective/icalendar) | BSD-2-Clause |
| [recurring-ical-events](https://github.com/niccokunzmann/python-recurring-ical-events) | LGPL-3.0-or-later |
| [Pillow](https://python-pillow.org) | MIT-CMU (HPND) |
| [Leaflet](https://leafletjs.com/) 1.9.4, for the map question | BSD-2-Clause |
| [Three.js](https://threejs.org/) 0.160.0, for the furry mascot (`web/furball.js`) | MIT |
| Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors; tiles and place lookups (Nominatim) under the OSMF usage policies | ODbL |

H Company's Workstation (a preview cloud computer whose Chrome keeps its sign-ins) was tried for reading the calendar,
but Google blocks sign-in from cloud machines, so Gist reads the calendar's private iCal link instead.

Gist itself is MIT licensed (see `LICENSE`).
