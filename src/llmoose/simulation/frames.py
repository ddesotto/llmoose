"""Spectator frames for the public replay site.

A frame is the table after one decision: hands, scores, phase, and the public
events that decision produced. The site renders frames; it never sees engine state.
"""

from __future__ import annotations

from typing import Iterable, Mapping, Optional, Sequence

from llmoose.game.actions import Action
from llmoose.game.state import SEATS, Event, GameState, Seat
from llmoose.rules.cards import Card

SHOWDOWN = "showdown"


def action_label(action: Action) -> str:
    label = action.kind.value.replace("_", " ")
    if action.amount:
        label += f" {action.amount}"
    if action.card_indices:
        label += " · cards " + ", ".join(str(i + 1) for i in action.card_indices)
    return label


def frame(
    state: GameState,
    action: str = "Cards dealt",
    actor: Optional[int] = None,
    events: Iterable[Event] = (),
    *,
    hands: Optional[Mapping[Seat, Sequence[Card]]] = None,
    phase: Optional[str] = None,
    hand: Optional[int] = None,
    note: Optional[dict] = None,
) -> dict:
    hands = state.hands if hands is None else hands
    record = dict(
        hand=state.hand_number + 1 if hand is None else hand,
        phase=phase or state.phase.value,
        actor=actor,
        next_actor=None if state.current_seat is None else int(state.current_seat),
        scores=list(state.scores),
        stake=state.stake,
        dealer=int(state.dealer),
        mano=int(state.mano),
        action=action,
        hands=[[dict(rank=int(c.rank), suit=c.suit.value) for c in hands[s]] for s in SEATS],
        events=[dict(kind=e.kind, actor=e.actor, detail=dict(e.detail)) for e in events],
    )
    if note:
        record["note"] = note
    return record


def transition_frames(
    before: GameState, action: Action, after: GameState, note: Optional[dict] = None
) -> list[dict]:
    """Frames for one applied action.

    The engine deals the next hand in the same transition that settles the
    current one, so a settled hand gets its own face-up showdown frame first.
    """
    events = after.events[len(before.events) :]
    label = action_label(action)
    actor = int(before.current_seat)
    if after.hand_number > before.hand_number:
        dealt = [e for e in events if e.kind == "dealt"]
        return [
            frame(
                after, label, actor, [e for e in events if e.kind != "dealt"],
                hands=before.hands, phase=SHOWDOWN, hand=before.hand_number + 1, note=note,
            ),
            frame(after, events=dealt),
        ]
    return [frame(after, label, actor, events, note=note)]

