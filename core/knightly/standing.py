"""What stands out in the statistics: where you do better than your opponents, as well, and worse.

Your opponents are the measure, as the sites pair players of about the same strength: 25 % errors in the middlegame says
nothing by itself. A difference counts when it is at least `LEAST` points and unlikely to be chance (`SURE` standard
errors). When the numbers are too few to tell, that is what is said (None)."""

from __future__ import annotations

import math
from collections.abc import Sequence
from typing import Any

BETTER, SAME, WORSE = 1, 0, -1
LEAST = 2.0  # points of a percentage
SURE = 2.5
CLOSE = 5.0  # points: two numbers known better than this, and less than `LEAST` apart, are the same
FEWEST = 30  # moves or positions of each side
LOST_LEAST = 0.05  # of the win chance the others lose in a phase
LOST_CLOSE = 0.10
LOST_GAMES = 20
OPENING_GAMES = 10
OPENING_LEAST = 10.0  # points of the score
MISS = 5.0  # win chance that a good move not found costs, about; only to put what stands out in order
SHOWN = 4  # of each kind

UP = {"errors": -1, "trouble": -1}  # what is better: more, for the others
TACTICS = ("brilliant", "only", "punish", "conversion")

Share = Sequence[float]  # [percent, so many, out of]


def verdict(yours: Share | None, theirs: Share | None, better: int = 1) -> int | None:
    if not yours or not theirs or min(yours[2], theirs[2]) < FEWEST:
        return None
    (_, a, n), (_, b, m) = yours, theirs
    whole = (a + b + 2) / (n + m + 4)  # so that 0 of 30 is not taken for a sure 0 %
    error = 100 * math.sqrt(whole * (1 - whole) * (1 / n + 1 / m))
    apart = 100 * (a / n - b / m)
    if abs(apart) >= LEAST and abs(apart) >= SURE * error:
        return BETTER if apart * better > 0 else WORSE
    return SAME if abs(apart) < LEAST and SURE * error <= CLOSE else None


def lost(apart: Sequence[float]) -> int | None:
    """Of the win chance lost in a phase, game by game. `apart`: the games, the sum of what you lost more than the other
    side, the sum of its squares, and all that the other side lost."""
    games, more, squares, theirs = apart
    if games < LOST_GAMES or not theirs:
        return None
    mean, usual = more / games, theirs / games
    error = math.sqrt(max(0.0, squares - games * mean**2) / (games - 1) / games)
    if abs(mean) >= LOST_LEAST * usual and abs(mean) >= SURE * error:
        return WORSE if mean > 0 else BETTER
    return SAME if abs(mean) < LOST_LEAST * usual and SURE * error <= LOST_CLOSE * usual else None


def verdicts(
    you: dict[str, dict], them: dict[str, dict], apart: dict[str, Sequence[float]]
) -> dict[str, dict[str, int | None]]:
    """Of every measure that has a better and a worse, by key and measure. `apart`: what `lost` takes, by phase."""
    out: dict[str, dict[str, int | None]] = {key: {"lost": lost(x)} for key, x in apart.items()}
    for key in you.keys() & them.keys():
        for measure in ("errors", "good", "trouble", *TACTICS):
            if measure in you[key] and measure in them[key]:
                found = verdict(you[key][measure], them[key][measure], UP.get(measure, 1))
                out.setdefault(key, {})[measure] = found
    return out


def _score(wdl: Sequence[int]) -> float:
    return 100 * (wdl[0] + wdl[1] / 2) / sum(wdl)


def opening(wdl: Sequence[int], usual: Sequence[int]) -> int | None:
    """`wdl`: won, drawn and lost with an opening; `usual`: with all of the same colour."""
    games = sum(wdl)
    if games < OPENING_GAMES:
        return None
    mean = _score(usual) / 100
    spread = (usual[0] * (1 - mean) ** 2 + usual[1] * (0.5 - mean) ** 2 + usual[2] * mean**2) / sum(usual)
    apart = _score(wdl) - _score(usual)
    if not spread or abs(apart) < max(OPENING_LEAST, SURE * 100 * math.sqrt(spread / games)):
        return None
    return BETTER if apart > 0 else WORSE


def stands_out(group: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    """`{"better": […], "same": […], "worse": […]}` of a time class of the statistics, the most costly first. Each is
    `{"what", "key", "you", "them"}`, with the measure's numbers; an opening has its colour and `wdl` instead."""
    you, them, found = group["you"], group["them"], group["verdicts"]
    games = group["games"]
    out: dict[int, list[tuple[float, dict[str, Any]]]] = {BETTER: [], SAME: [], WORSE: []}

    def add(said: int | None, cost: float, what: str, key: str, measure: str) -> None:
        """`cost`: the win chance per game that you lose by it more than the others, less than 0 when you win some."""
        if said is None or cost * said > 0:  # more errors that cost no more are no problem, nor fewer a strength
            return
        item = {"what": what, "key": key, "you": you[key][measure], "them": them[key][measure]}
        if what == "phase":
            item["lost"] = [you[key]["lost"], them[key]["lost"]]
        out[said].append((abs(cost), item))

    def missed(key: str, measure: str) -> float:
        a, b = you[key][measure], them[key][measure]
        return (b[1] / b[2] - a[1] / a[2]) * a[2] / games * MISS

    for key, measures in found.items():
        kind = key.split(":")[0]
        if kind == "phase" and key in you and key in them:
            add(measures.get("lost"), you[key]["lost"] - them[key]["lost"], "phase", key, "errors")
        elif kind == "piece" and measures.get("good"):  # that the others are the same says little
            add(measures["good"], missed(key, "good"), "piece", key, "good")
        elif key == "think:0" and measures.get("errors"):
            each = you[key]["lost"] - them[key]["lost"] * you[key]["errors"][2] / them[key]["errors"][2]
            add(measures["errors"], each, "fast", key, "errors")
        elif key == "trouble" and measures.get("errors"):
            each = you[key]["lost"] - them[key]["lost"] * you[key]["errors"][2] / them[key]["errors"][2]
            add(measures["errors"], each, "hurried", key, "errors")
        elif key == "all":
            for measure in TACTICS:
                if measure == "conversion" and measure in measures:
                    a, b = you[key][measure], them[key][measure]
                    cost = 100 * (b[1] / b[2] - a[1] / a[2]) * a[2] / games
                    add(measures[measure], cost, measure, key, measure)
                elif measure in measures:
                    add(measures[measure], missed(key, measure), measure, key, measure)
            if measures.get("trouble"):
                a, b = you[key]["trouble"], them[key]["trouble"]
                cost = MISS * (a[1] / a[2] - b[1] / b[2]) * a[2] / games
                add(measures["trouble"], cost, "trouble", key, "trouble")
    for color, played in group["openings"].items():
        usual = group["results"][color]
        for name, wdl in played.items():
            said = opening(wdl, usual) if name != "Other" else None
            if said is not None:
                item = {"what": "opening", "key": name, "color": color, "wdl": wdl, "score": round(_score(wdl))}
                item["usual"] = round(_score(usual))
                out[said].append((abs(_score(wdl) - _score(usual)) * sum(wdl) / games, item))
    names = {BETTER: "better", SAME: "same", WORSE: "worse"}
    return {
        names[k]: [item for _, item in sorted(v, key=lambda x: (-x[0], x[1]["key"], x[1]["what"]))[:SHOWN]]
        for k, v in out.items()
    }
