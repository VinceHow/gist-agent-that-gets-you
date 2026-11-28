"""Domain packs. Everything domain-specific lives in packs/<name>/pack.yaml; the core only reads this structure."""
from __future__ import annotations
from dataclasses import dataclass, field
from pathlib import Path
import yaml

PACKS_DIR = Path(__file__).resolve().parents[2] / "packs"
WIDGETS = {"this_or_that", "slider", "rank", "toggle_set", "map_pin", "text", "choice",
           "dial", "range", "budget_band", "scale", "tristate", "points", "swipe", "stepper", "map_radius", "when",
           "tradeoff", "flex"}


@dataclass
class Dimension:
    id: str
    label: str
    kind: str            # number | choice | rank | bool | place | text
    hint: str = ""       # widget hint for the intent engine
    options: list = field(default_factory=list)
    unit: str = ""
    min: float | None = None
    max: float | None = None
    from_scout: bool = False  # options come from the scout's candidates when it found any


@dataclass
class Pack:
    name: str
    title: str
    goal: str                       # one line: what the user is trying to do
    persona: dict                   # demo persona (name, situation) for the stage and fakes
    dimensions: list[Dimension]
    scripted: list[dict]            # fallback invitations, in order (same shape as the engine's output)
    sources: list[dict]             # the old-world sites, one agent each: {id, name, url, lens, stage, task}
                                    #   stage "area": judge places against the intent (each lens the pack defines)
                                    #   stage "listing": find candidates in the best places; "check": verify shortlist
    task_template: str              # wraps every source task; {intent} {task} {guardrails} {result_schema}
    synthesis: str                  # how to rank candidates across all lenses against the intent
    guardrails: list[str]           # domain words for irreversible actions, added to the core ones
    result_schema: dict             # JSON schema of the agent's final answer
    act: dict = field(default_factory=dict)         # optional: actions after the proposal (CONTRACT.md, Act stage)
    candidates: dict = field(default_factory=dict)  # {label, seed}: what the area stage compares
    glance: list = field(default_factory=list)      # optional: key facts per pick, read from findings (glance.py)
    agent: str = "h/web-surfer-pro"

    def dimension(self, dim_id: str) -> Dimension | None:
        return next((d for d in self.dimensions if d.id == dim_id), None)


def load_pack(name: str) -> Pack:
    raw = yaml.safe_load((PACKS_DIR / name / "pack.yaml").read_text())
    raw["dimensions"] = [Dimension(**d) for d in raw["dimensions"]]
    for inv in raw.get("scripted", []):
        assert inv["widget"] in WIDGETS, f"unknown widget {inv['widget']}"
    return Pack(**raw)


def list_packs() -> list[str]:
    return sorted(p.name for p in PACKS_DIR.iterdir() if (p / "pack.yaml").exists())
