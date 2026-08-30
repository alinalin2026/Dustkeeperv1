"""Generate framework-native specimens by actually running LangGraph and
dumping its checkpointer, rather than hand-writing an imitation.

The graph nodes are deterministic rather than model-backed. That is legitimate
for this stratum: a LangGraph checkpoint serialises whatever state the
application wrote into its channels, and the property under test is the
serialisation - opaque channel versions, node bookkeeping, writes keyed by
internal identifiers - not the quality of any extraction step. Nothing about the
artifact's structure would differ if a model had written the same state.

This is why there is no equivalent offline generator for mem0 or Letta: in those
systems the artifact's CONTENT is produced by an LLM extraction pass, so a
stubbed run would yield a hand-written imitation wearing the framework's schema.
See tools/gen_mem0_exports.py, which requires real credentials.

Run with:  pip install langgraph && python tools/gen_langgraph_exports.py
"""

from __future__ import annotations

import json
import operator
from pathlib import Path
from typing import Annotated, TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

OUT = Path(__file__).resolve().parent.parent / "specimens" / "framework"


class State(TypedDict):
    messages: Annotated[list, operator.add]
    profile: Annotated[dict, lambda a, b: {**a, **b}]
    open_items: Annotated[list, operator.add]


SCENARIOS = [
    {
        "id": "fw-langgraph-01",
        "thread": "thr_greenhouse",
        "turns": [
            ("user", "The polytunnel lost two panels in the storm on the 14th."),
            ("assistant", "Noted. Do you want to repair or replace the frame?"),
            ("user", "Repair for now. Replacement is a spring decision."),
            ("assistant", "I will hold the frame replacement as an open question."),
            ("user", "Also the tomatoes went in three weeks late this year."),
            ("assistant", "Recorded. That is the second late year in a row."),
        ],
        "profile": {"site": "Cwm Farm polytunnel", "owner_pref": "repair before replace",
                    "season": "2026 spring"},
        "open_items": ["frame replacement deferred to spring",
                       "no decision on late tomato schedule"],
    },
    {
        "id": "fw-langgraph-02",
        "thread": "thr_bookkeeping",
        "turns": [
            ("user", "Invoice 2291 is still unpaid after 60 days."),
            ("assistant", "Do you want a second reminder or escalation?"),
            ("user", "Reminder now, escalate at 90 days, never before."),
            ("assistant", "Understood. I will not escalate early."),
            ("user", "The client is Halloway Print. They always pay, just slowly."),
        ],
        "profile": {"client": "Halloway Print", "escalation_rule": "90 days, not before",
                    "invoice": "2291"},
        "open_items": ["invoice 2291 unpaid at 60 days",
                       "escalation date not yet reached"],
    },
    {
        "id": "fw-langgraph-03",
        "thread": "thr_thesis",
        "turns": [
            ("user", "Chapter 3 needs the coercivity data before I can finish it."),
            ("assistant", "Is the data collected?"),
            ("user", "Half. The 4 K runs are done, the 77 K runs are not."),
            ("assistant", "I will treat chapter 3 as blocked on the 77 K runs."),
            ("user", "My supervisor wants a draft by 12 March regardless."),
        ],
        "profile": {"work": "doctoral thesis", "blocked_chapter": "3",
                    "deadline": "12 March", "supervisor_pref": "draft over completeness"},
        "open_items": ["77 K coercivity runs not collected",
                       "chapter 3 draft owed 12 March"],
    },
    {
        "id": "fw-langgraph-04",
        "thread": "thr_relocation",
        "turns": [
            ("user", "We are moving the workshop out of Unit 6 by the end of the quarter."),
            ("assistant", "Is a destination chosen?"),
            ("user", "Two candidates. Unit 12 is cheaper, the Bridge Road site has three phase."),
            ("assistant", "Three phase matters for the lathe, correct?"),
            ("user", "Yes. Without it we lose the lathe entirely."),
            ("assistant", "Then the decision hinges on the lathe."),
        ],
        "profile": {"current_site": "Unit 6", "constraint": "three phase power for the lathe",
                    "deadline": "end of quarter"},
        "open_items": ["site not chosen between Unit 12 and Bridge Road",
                       "lathe viability unresolved"],
    },
    {
        "id": "fw-langgraph-05",
        "thread": "thr_care",
        "turns": [
            ("user", "Dad's carers changed shift pattern again, third time since June."),
            ("assistant", "Do you want me to track the pattern?"),
            ("user", "Track it. If it changes a fourth time I am complaining formally."),
            ("assistant", "Recorded as a trigger condition."),
            ("user", "He gets confused when the morning carer is someone new."),
        ],
        "profile": {"subject": "father's home care", "trigger": "fourth change = formal complaint",
                    "known_effect": "confusion with unfamiliar morning carers"},
        "open_items": ["shift pattern changed three times since June",
                       "formal complaint not yet triggered"],
    },
]


def build_app(saver):
    def ingest(state: State) -> dict:
        return {}
    g = StateGraph(State)
    g.add_node("ingest", ingest)
    g.add_edge(START, "ingest")
    g.add_edge("ingest", END)
    return g.compile(checkpointer=saver)


def export(scenario: dict) -> str:
    saver = InMemorySaver()
    app = build_app(saver)
    config = {"configurable": {"thread_id": scenario["thread"]}}
    for role, content in scenario["turns"]:
        app.invoke({"messages": [{"role": role, "content": content}],
                    "profile": {}, "open_items": []}, config=config)
    app.invoke({"messages": [], "profile": scenario["profile"],
                "open_items": scenario["open_items"]}, config=config)

    tuples = list(saver.list(config))
    payload = {
        "checkpointer": "langgraph.checkpoint.memory.InMemorySaver",
        "thread_id": scenario["thread"],
        "checkpoints": [
            {"config": t.config, "checkpoint": t.checkpoint,
             "metadata": t.metadata, "parent_config": t.parent_config,
             "pending_writes": t.pending_writes}
            for t in tuples
        ],
    }
    return json.dumps(payload, indent=2, default=str) + "\n"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for scenario in SCENARIOS:
        path = OUT / f"{scenario['id']}.json"
        path.write_text(export(scenario))
        print(f"wrote {path} ({path.stat().st_size} bytes)")


if __name__ == "__main__":
    main()
