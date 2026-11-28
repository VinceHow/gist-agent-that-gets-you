# Baseline: the messy brief handed straight to the agent

Run 10:54–10:59, 28 Nov 2026. `h/web-surfer-pro`, one session, the brief exactly as a person would type it
(see `house-raw-events.json` for the prompt). 45 steps, 5 min 10 s, $0.21 of model cost. Answer: `house-raw-answer.md`.

What it did with an intent it couldn't ask about:
- **Asked 0 questions.** It picked the area (Sale / Timperley) itself.
- **All three homes are over budget** (£435k, "offers over" £450k, "offers over" £425k against "around £400k").
- **School quality came from the estate agent's own blurb** ("highly regarded schools"), not from Ofsted.
- **Commute was assumed** ("~15 min" station to station), not checked door to desk at rush hour.
- **One site only.** Nothing checked green space, the feel of the area, crime, or deal-breakers it was never told.
