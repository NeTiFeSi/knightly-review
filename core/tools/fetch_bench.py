"""Fetch the benchmark fixtures (#91): the 30 most recent rated rapid/blitz games of each account, anonymised.

The accounts (real names → labels) come from a JSON file that is NOT part of the repository
(default ~/.config/knightly-review/bench-accounts.json): the committed PGN must not identify anyone.

Only the headers the PGN source reads are written, rebuilt from scratch (an allow-list, never a deny-list):
Event (normalised), Site ("?"), Date (synthetic, keeping the order), Round (sequence), White/Black (label or
"opponent"), Result, WhiteElo/BlackElo (rounded to 10), TimeControl. Move comments keep only [%clk].
Residual risk: the moves themselves are public, so a game can still be found by searching for them.
"""

import argparse
import datetime
import io
import json
import re
import time
import urllib.request
from pathlib import Path

import chess.pgn

UA = {"User-Agent": "knightly-review-bench"}
N = 30


def get(url: str, accept: str | None = None) -> str:
    h = dict(UA, **({"Accept": accept} if accept else {}))
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=h), timeout=60) as r:
                return r.read().decode()
        except Exception:
            if i == 2:
                raise
            time.sleep(5)
    raise AssertionError


def lichess(user: str) -> str:
    return get(
        f"https://lichess.org/api/games/user/{user}?max={N}&perfType=blitz,rapid&clocks=true&rated=true",
        "application/x-chess-pgn",
    )


def chesscom(user: str) -> str:
    archives = json.loads(get(f"https://api.chess.com/pub/player/{user.lower()}/games/archives"))["archives"]
    pgns: list[str] = []
    for url in reversed(archives):
        for g in sorted(json.loads(get(url))["games"], key=lambda g: g.get("end_time", 0), reverse=True):
            if (
                g.get("rules") == "chess"
                and g.get("time_class") in ("rapid", "blitz")
                and g.get("rated")
                and g.get("pgn")
            ):
                pgns.append(g["pgn"])
                if len(pgns) == N:
                    return "\n\n".join(pgns)
    return "\n\n".join(pgns)


CLK = re.compile(r"\[%clk [0-9:.]+\]")


def anonymise(g: chess.pgn.Game, user: str, label: str, kind: str, day: datetime.date, seq: int) -> chess.pgn.Game:
    src = g.headers
    out = chess.pgn.Game()
    out.headers.clear()
    white_is_user = src.get("White", "").lower() == user.lower()
    if not white_is_user and src.get("Black", "").lower() != user.lower():
        raise ValueError(f"{label}: a game without the account")
    elo = lambda v: str(round(int(v), -1)) if v and v.isdigit() else "?"
    out.headers.update(
        {
            "Event": f"Rated {kind} game",
            "Site": "?",
            "Date": day.strftime("%Y.%m.%d"),
            "Round": str(seq),
            "White": label if white_is_user else "opponent",
            "Black": "opponent" if white_is_user else label,
            "Result": src.get("Result", "*"),
            "WhiteElo": elo(src.get("WhiteElo")),
            "BlackElo": elo(src.get("BlackElo")),
            "TimeControl": src.get("TimeControl", "-"),
        }
    )
    node = out
    for n in g.mainline():
        node = node.add_variation(n.move)
        clk = CLK.findall(n.comment)
        node.comment = " ".join(clk[:1])
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--accounts", default=str(Path("~/.config/knightly-review/bench-accounts.json").expanduser()))
    ap.add_argument("only", nargs="*")
    a = ap.parse_args()
    for acc in json.loads(Path(a.accounts).read_text()):
        site, user, label = acc["site"], acc["user"], acc["label"]
        if a.only and label not in a.only:
            continue
        f, games = io.StringIO(lichess(user) if site == "lichess" else chesscom(user)), []
        while (g := chess.pgn.read_game(f)) is not None and len(games) < N:
            tc = g.headers.get("TimeControl", "")
            base, _, inc = tc.partition("+")
            secs = int(base) + 40 * int(inc or 0) if base.isdigit() else 0
            games.append((g, "rapid" if secs >= 480 else "blitz"))
        games.reverse()  # oldest first: synthetic dates keep the order
        start = datetime.date(2000, 1, 1)
        anon = [
            anonymise(g, user, label, kind, start + datetime.timedelta(days=i), i + 1)
            for i, (g, kind) in enumerate(games)
        ]
        text = "\n\n".join(str(g) for g in anon) + "\n"
        for acc2 in json.loads(Path(a.accounts).read_text()):  # no real name may survive
            assert acc2["user"].lower() not in text.lower(), (label, "leaks a name")
        Path(a.out, f"{label}.pgn").write_text(text)
        print(label, len(anon), "games", flush=True)
        time.sleep(2)


if __name__ == "__main__":
    main()
