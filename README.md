# Gist

**Agents can now do almost anything on the web. The hard part is telling them what you actually want.**

Gist is an intent layer for computer-use agents. You say a goal in your own words; Gist draws out what really matters
to you, writes it back so you can correct it, sends a team of agents across the web to do the job, and comes back
with choices you can trust, each with the evidence behind it. It only acts in your name with your OK.

## The bigger idea
The things we most want help with are personal, and personal wants are messy. They're full of trade-offs we've never
put into words: cheap but not *that* cheap, close to work unless the place is perfect, quality first except when it's
a gift. They conflict with each other, they depend on what turns out to be possible, and we often only discover them
when we see an option that's wrong.

A prompt box can't carry that. Chat agents make you write an essay and then guess; the result is technically right and
still wrong for you. As agents get more capable, this gap becomes the bottleneck: **a powerful agent pointed at a
half-understood goal just gets the wrong thing done faster.**

We think the fix is a new kind of conversation between people and agents, built around intent rather than
instructions:
- **The agent asks, you don't have to explain.** It looks at the real world first, then invites you in with the few
  questions that matter for *this* goal, in forms that make trade-offs easy to express: budgets with a comfort zone and
  a stretch, points to share out between things that compete, must / nice / no.
- **Your intent is made visible and editable.** Before anything runs, Gist plays your goal back in plain words: your
  priorities, your deal-breakers, the trade-offs you'd make, what it may do alone and what it must ask first.
- **The agent stays aligned while it works.** When the world doesn't fit what you asked for, it comes back with one
  sharp question instead of guessing. Every recommendation is tied to evidence from a named source.
- **Nothing irreversible without you.** Agents research freely, but sending, booking or paying happens only after you
  approve that one action and press its Send.
- **It learns you.** Your preferences carry over between goals, so each journey starts closer to what you mean.

Gist is general on purpose. Nothing in it knows about any particular kind of job: for every goal, the agent plans the
questions, the sources, the ranking, the key facts and the possible actions at runtime. Finding a flat to rent,
choosing a family car or buying the right pair of shoes for wide feet all run on the same engine.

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
| Gist asks | A short, tailored survey: a budget with a comfort zone and a stretch, a pin on a map, points to share between things that compete, must / nice / no. | Complex intent is easier to *show* than to *write*. The agent invites it out of you. |
| You see yourself | One screen that says what you want back to you. You edit a line, then Go. | Alignment starts with a shared, visible understanding of the goal. |
| Agents do the legwork | Agent cards working real sites side by side. A rare, sharp question if the world doesn't fit. | The agent stays aligned while it works, instead of guessing. |
| You choose | Three options, each reason tied to a finding from a named site. | Trust comes from evidence you can check. |
| It acts with your OK | Free times from your calendar, viewing requests or a basket filled in, each waiting for your Send. | Nothing irreversible happens in your name without you. |
| It remembers you | Next time, the questions you've answered before are already filled in. | Each journey makes the next one more aligned. |

Under the hood: H Company's computer-use agents do the browsing, Claude plans each journey and writes the questions,
Cognee holds the memory, ElevenLabs handles voice, and incident.io pages a person if Gist gets stuck. Nothing in the
code is specific to one kind of job: the agent plans every journey at runtime.

## From real runs today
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

- `/?replay&speed=8` with the first example goal replays a recorded real run (fast and safe on stage); any other
  goal is planned and run live.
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
but Google blocks sign-in from cloud machines, so the demo reads the calendar's private iCal link instead.

Gist itself is MIT licensed (see `LICENSE`).
