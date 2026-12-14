import json
import random
from pathlib import Path

import pytest

from llmoose.training.tinker_sft import (
    action_kind,
    answer,
    balanced,
    grade,
    menu_label,
    summarize,
)

DEMOS = Path(__file__).parents[1] / "runs" / "teacher" / "demos-gpt-v1.jsonl"


def record(chosen: int, rid: str = "r") -> dict:
    menu = ("Legal actions (ID: meaning):\n"
            "  2: pass — decline to open a bet; remain eligible to win this lance\n"
            "  5: órdago — propose a match deciding showdown\n"
            "  29: bet to 4 total — next eligible opponent answers\n")
    return dict(id=rid, messages=[{"role": "system", "content": "rules"}, {"role": "user", "content": menu}],
                target=json.dumps({"action_id": chosen}), chosen_id=chosen, legal_ids=[2, 5, 29], prompt_version=5)


def test_labelled_answer_names_the_menu_entry_and_still_parses():
    r = record(29)
    assert menu_label(r, 29) == "bet to 4 total"
    assert answer(r, labelled=True) == 'bet to 4 total\n{"action_id": 29}'
    assert answer(r, labelled=False) == '{"action_id": 29}'
    assert grade(answer(r, labelled=True), r) == dict(parsed=True, legal=True, agrees=True, chosen=29)


def test_rationale_comes_first_and_still_parses():
    r = record(29) | {"rationale": "Hand: grande 12-12-7-4 (strong); now grande: strong"}
    assert answer(r, labelled=True).startswith("Hand: grande 12-12-7-4")
    assert grade(answer(r, labelled=True), r) == dict(parsed=True, legal=True, agrees=True, chosen=29)


def test_unknown_action_is_rejected():
    with pytest.raises(ValueError):
        menu_label(record(2), 31)


def test_action_kinds():
    assert action_kind("no mus") == "no mus"
    assert action_kind("raise to 6 total") == "raise"
    assert action_kind("discard indices 0, 2") == "discard"


def test_balance_oversamples_rare_kinds_up_to_cap():
    rows = [record(2, f"p{i}") for i in range(9)] + [record(29, "b")]
    out = balanced(rows, 3, random.Random(0))
    assert sum(r["chosen_id"] == 29 for r in out) == 3 and sum(r["chosen_id"] == 2 for r in out) == 9
    assert len(balanced(rows, 0.5, random.Random(0))) == 10


def vote(chosen: int, rid: str) -> dict:
    menu = "Legal actions (ID: meaning):\n  0: mus — ask for a redeal\n  1: no mus — play this hand\n"
    return dict(id=rid, messages=[{"role": "user", "content": menu}], target=json.dumps({"action_id": chosen}),
                chosen_id=chosen, legal_ids=[0, 1], prompt_version=5)


def test_balance_is_relative_to_the_commonest_kind_of_the_same_decision():
    rows = ([record(2, f"p{i}") for i in range(30)]
            + [vote(0, f"m{i}") for i in range(6)] + [vote(1, f"n{i}") for i in range(4)])
    out = balanced(rows, 3, random.Random(0))
    assert sum(r["chosen_id"] == 0 for r in out) == 6 and sum(r["chosen_id"] == 1 for r in out) == 4


def test_summary_exposes_a_collapsed_policy():
    rows = [record(2), record(29)]
    grades = [grade('{"action_id": 2}', r) for r in rows]
    s = summarize(grades, rows)
    assert s["agrees_by_kind"] == {"bet": "0/1", "pass": "1/1"} and s["student_kinds"] == {"pass": 2}


@pytest.mark.skipif(not DEMOS.exists(), reason="no local demos")
def test_every_real_demo_has_a_menu_label():
    for line in DEMOS.read_text().splitlines():
        r = json.loads(line)
        assert action_kind(menu_label(r, r["chosen_id"]))


def test_label_comes_from_the_menu_not_earlier_numbered_lines():
    r = record(2)
    r["messages"][1]["content"] = "History:\n  2: WEST bet to 6 total\n" + r["messages"][1]["content"]
    assert menu_label(r, 2) == "pass"
