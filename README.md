# Gist

**Tell an agent what you really want. It asks the right questions, then does the whole job across the web.**

## Why
The big, personal jobs in life don't fit in a search box. "Near a good school, but not a long commute, and a garden
matters more than a fourth bedroom, unless the price is right." That kind of want is full of trade-offs, and the sites
you need to check (listings, ratings, maps, calculators) don't talk to each other and have no API.

Chat agents make you write an essay, then guess. They come back with something that's technically right and still wrong for you.

## The story
Maya and Tom are moving from London to Manchester for a new job, with a baby on the way. They need a house in a city
they don't know. That's the biggest purchase of their lives, spread over a dozen websites.

Gist doesn't start with a blank chat box. It invites them in with a few quick questions built for this kind of job:
this-or-that cards, sliders for the trade-offs, a list to put in order, deal-breaker or nice-to-have. A few minutes,
no essay.

Then it plays their intent back on one screen, in plain words: what matters most, what they'd trade, the deal-breakers,
what the agent may do alone and what it must ask first. They change one line and say go.

A team of computer-use agents then works many ordinary websites at once, the way a person would. First they judge the
areas, then they search the listings in the places that fit, then they check the shortlist. Gist ties it all together
into a shortlist that explains itself. If the world doesn't match what they asked for, it comes back with one sharp
question, not a wall of options.

## How it feels
- Being asked instead of having to explain.
- Seeing your own priorities written back to you, and being able to fix them.
- Watching the work happen live, site by site.
- Being asked only when it really needs you, and never having anything paid, signed or sent in your name.

## Not just houses
The core knows nothing about houses. Each job is a *pack* (`packs/<name>/pack.yaml`): its questions, the sites to
use, the safety rules and the shape of the answer. The same engine runs a second pack for buying a family car.

## Run it
You need Python 3.10 or newer (on a Mac, see docs/DEMO-SETUP.md).

```bash
cp .env.example .env.local   # add your H Company key (HAI_API_KEY); GIST_DEFAULT_PACK=house is set there
scripts/dev.sh               # installs dependencies, serves http://localhost:8000
scripts/smoke.sh             # the whole journey on fakes, PASS or FAIL, no spend
scripts/demo.sh              # real mode on :8000, prints READY or what is missing
```

- `GET /api/health` shows whether the key and the model CLI are available. It never shows the key itself.
- Tests run offline on fakes, with no spend: `GIST_FAKE=1 pytest -q`.

The agents never do anything you can't undo. They don't pay, book, sign, create accounts or submit personal details.
They stop before any of that and ask you.

## Built with
| What | Licence |
|---|---|
| [H Company](https://hcompany.ai) computer-use agents, via `hai-agents` | MIT |
| [Cognee](https://www.cognee.ai) memory, via its REST API (`app/memory.py`): Gist remembers your preferences between journeys | Apache-2.0 |
| [FastAPI](https://fastapi.tiangolo.com) | MIT |
| [Uvicorn](https://www.uvicorn.org) | BSD-3-Clause |
| [Pydantic](https://docs.pydantic.dev) | MIT |
| [PyYAML](https://pyyaml.org) | MIT |
| [icalendar](https://github.com/collective/icalendar) | BSD-2-Clause |
| [Pillow](https://python-pillow.org) | MIT-CMU (HPND) |
| [incident.io](https://incident.io) alerts (HTTP alert source API, optional: on-call alerts when Gist needs a person) | service, used through its public API |
| [recurring-ical-events](https://github.com/niccokunzmann/python-recurring-ical-events) | LGPL-3.0-or-later |

Gist itself is MIT licensed (see `LICENSE`).
- [Leaflet](https://leafletjs.com/) 1.9.4, BSD-2-Clause, for the map question.
- [Three.js](https://threejs.org/) 0.160.0, MIT, for the furry mascot (shell-textured fur, `web/furball.js`).
- [ElevenLabs](https://elevenlabs.io) speech to text (Scribe) and text to speech, through its HTTP API, for speaking your goal and hearing the brief read back. A commercial service, used under its terms; optional (needs `ELEVENLABS_API_KEY`).
- H Company's Workstation (a preview cloud computer whose Chrome keeps its sign-ins) was tried for reading the
  calendar, but Google blocks sign-in from cloud machines, so the demo reads the calendar's private iCal link instead.
- Map data © [OpenStreetMap](https://www.openstreetmap.org/copyright) contributors (ODbL); tiles and place lookups (Nominatim) used under the OSMF usage policies.
