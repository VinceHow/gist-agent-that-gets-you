import asyncio, os

os.environ.setdefault("GIST_FAKE", "1")

from app.core.intent import Answer, Intent
from app.core.scoreboard import scoreboard


def _events():
    plan = [{"source": "a", "url": "https://one.example/x", "stage": "area"},
            {"source": "b", "url": "https://two.example/", "stage": "area"},
            {"source": "c", "url": "https://one.example/y", "stage": "listing"}]
    ev = [{"t": 100.0, "type": "run.started", "data": {"plan": plan}}]
    ev += [{"t": 101.0, "type": "agent.started", "data": {"source": s}} for s in "abc"]
    ev += [{"t": 102.0, "type": "agent.step", "data": {"source": "a", "text": "x"}}] * 5
    ev += [{"t": 130.0, "type": "agent.ask", "data": {"source": "checkin", "question": "q", "options": []}}]
    ev += [{"t": 150.0, "type": "synthesis", "data": {"top": [{"title": "One", "price": "£390,000", "facts": {}},
                                                              {"title": "Two", "price": "£450,000", "facts": {}}]}}]
    ev += [{"t": 160.0, "type": "run.done", "data": {"stats": {"seconds": 300}}}]
    return ev


def test_scoreboard_from_events():
    i = Intent(pack="house")
    for d, v in [("budget", 400000), ("priorities", ["A garden", "Short commute"]),
                 ("garden_vs_bedroom", "A real garden"), ("deal_breakers", ["Leasehold"])]:
        i.apply(Answer(invitation_id="x", dimension=d, value=v))
    s = scoreboard(_events(), i)
    g = s["gist"]
    assert g["questions_asked"] == 5 and g["sites"] == 2 and g["agents"] == 3 and g["steps"] == 5
    assert g["minutes"] == 5.0 and g["picks"] == 2 and g["over_limit_picks"] == 1
    assert g["constraints_given"] == 5          # 2 priorities + budget limit + leasehold + 1 trade-off
    b = s["baseline"]
    assert b["questions_asked"] == 0 and b["steps"] == 45 and b["over_limit_picks"] == 3 and b["sites"] == 1


def test_empty_run_on_car():
    s = scoreboard([], Intent(pack="car"))
    assert s["gist"]["agents"] == 0 and s["gist"]["minutes"] == 0 and s["baseline"]
