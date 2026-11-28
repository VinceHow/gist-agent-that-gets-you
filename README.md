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

## What it does
1. **You say the goal**, typed or spoken: "I'm moving to London and want to rent a flat."
2. **Gist looks around first.** Two quick agents scout the real world (prices, areas, models) so the questions are
   grounded in facts, not guesses.
3. **The agent plans the whole journey on the spot**: the questions to ask you, the sites to research, how to rank,
   which key facts to show, and the actions it could take afterwards. Nothing in the code knows about houses, cars or
   shoes. The same engine plans a London rental, a family car or padel shoes for wide feet.
4. **A short survey, not an essay**: budget bands, a pin on a map, chips for "when", points to share out, must / nice /
   no. Then your intent is played back on one screen in plain words. Change any line, then Go.
5. **A team of agents works the web live**, site by site: commute times, school ratings, reviews, listings. You can
   watch each one. If the world doesn't match what you asked for, Gist comes back with one sharp question.
6. **A shortlist that explains itself**: photos, the key facts *you* care about, and every reason backed by a finding
   from a named site.
7. **Then it acts, only with your OK.** It checks your calendar for free times, fills each viewing request or basket
   for you, and stops. Nothing is sent or paid until you press that item's own Send or Pay.

## How it works

```mermaid
flowchart TB
    U([You: a goal, typed or spoken]) --> V[Voice<br/>ElevenLabs speech to text]
    V --> S
    U --> S

    subgraph server["Gist server · FastAPI"]
        S[Scout<br/>2 quick agents look around] --> P
        M[(Memory · Cognee<br/>your preferences +<br/>past journey recipes)] -. recall .-> P
        P[Planner · Claude<br/>writes the journey: questions, sites,<br/>ranking, key facts, actions] --> Q[Survey<br/>widgets chosen by the agent]
        Q --> B[Brief<br/>your intent in plain words, editable]
        B --> E[Executor<br/>stages run in order,<br/>agents in parallel, time-boxed]
        E --> C{Check-in<br/>does the world fit<br/>the brief?}
        C -- no --> AskU[One sharp question to you] --> E
        C -- yes --> R[Rank + evidence<br/>shortlist that explains itself]
        R --> A[Act stage<br/>calendar read, then per-item<br/>Approve → fill → Send / Pay]
        B -. remember .-> M
        E -. recipe .-> M
        G[[Guardrails + privacy filter<br/>on every agent step and every event]]
    end

    E <==> H[(H Company Holo agents<br/>real browsers on real sites:<br/>Rightmove, Google Maps, Ofsted,<br/>Autotrader, What Car?, shops…)]
    A <==> H
    A --> Cal[(Your calendar<br/>read only)]
    E -. alerts .-> I[incident.io<br/>when Gist needs a person]
    R --> UI([Live UI: agent cards, shortlist, next steps])
```

- **Planner** (`app/core/planner.py`): Claude turns the goal plus the scout's findings into a complete journey (a
  *pack*) at runtime, validated before it runs: every question has a default, a travel-time check exists for places
  you go to regularly, a listing search always runs for anything you'd buy or rent.
- **Executor** (`app/core/executor.py`): runs the plan's stages in order (research, then listings, then checks), fans
  agents out per candidate, keeps the run inside a time and agent budget, and always leaves time for the listing search.
- **Guardrails** (`app/core/guardrails.py`): research agents can never send, book, pay or type personal details. Only
  the act stage can, and only after you approve that one action and press its Send.
- **Privacy**: your contact details, card and calendar never appear in logs, events or the browser. Booking and
  checkout screenshots are blurred on the server.
- **Memory** (`app/memory.py`, Cognee): Gist remembers your preferences between journeys (you can remove any line),
  and the shape of past journeys, so a similar goal starts from what worked.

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
