"""`python -m knightly mcp`: the engine checks of checks.py as an MCP server over stdio (`pip install knightly[mcp]`).

Thin: each tool calls the `Checker`, on one worker thread (one warm Stockfish, searches one at a time), so the
server keeps answering the protocol while a search runs.
"""

from __future__ import annotations

import asyncio
import sqlite3
from typing import Any

import chess.engine

from .checks import Busy, Checker, Unusable
from .engine.broker import EngineError
from .http import Cancelled
from .model import NoWdl

# Failures said to the client as they are: the caller's to fix (a bad FEN), or to retry (a busy engine or cache).
EXPECTED = (ValueError, Busy, EngineError, chess.engine.EngineError, NoWdl, sqlite3.Error, Unusable, RuntimeError)

INSTRUCTIONS = """\
Chess engine checks with Knightly Review's own definitions, not centipawns: a move's loss is the win rate (Stockfish's
WDL, wins + draws / 2, in points of 100) it gives up against the best move; NAGs follow select.py (a good move loses
at most `good_move` points; ?! from `inaccuracy`, ? from 10, ?? from 20; in a forced mate only moves that keep a
mate are good). Positions are FENs. `grade` and `card` with a depth run full searches (every legal move), which can
take a minute; `analyse` is the quick look. Searches go through the add-on's cache when the server was started with
it, read-only unless started with --write-cache."""


def build(checker: Checker):
    """The MCP server over `checker` (needs the `mcp` package)."""
    from mcp.server.mcpserver import MCPServer
    from mcp.server.mcpserver.exceptions import ToolError
    from mcp_types import ToolAnnotations

    server = MCPServer("knightly", instructions=INSTRUCTIONS)
    # Read-only unless the searches go into the add-on's cache (--write-cache); the checks' own cache is a memo.
    reads = ToolAnnotations(readOnlyHint=not checker.writes_shared, idempotentHint=True, openWorldHint=False)

    async def run(fn, *args) -> Any:
        fut = checker.submit(fn, *args)
        try:
            return await asyncio.wrap_future(fut)
        except asyncio.CancelledError:
            checker.interrupt(fut)  # the client gave up: stop its search, so the next call (and the add-on) go on
            raise
        except Cancelled as e:
            raise ToolError("cancelled: the call was interrupted or the server is shutting down") from e
        except EXPECTED as e:
            raise ToolError(f"{type(e).__name__}: {e}" if isinstance(e, sqlite3.Error) else str(e)) from e

    @server.tool(annotations=reads)
    async def analyse(fen: str, depth: int | None = None, nodes: int | None = None, multipv: int = 1) -> dict:
        """The best lines of a position: for each, the move, the win rate and WDL it keeps for the side to move,
        the eval as a PGN writes it (White's view), the PV in SAN and the depth reached. `depth` defaults to the
        settings' full-search depth; give `nodes` instead (or as well) for a node-limited search like the card's
        lite judge. `multipv`: how many lines (1 = the best move only)."""
        return await run(checker.analyse, fen, depth, nodes, multipv)

    @server.tool(annotations=reads)
    async def grade(fen: str, depth: int | None = None) -> dict:
        """Every legal move of a position graded by the project's rules, best first: win-rate loss against the
        best move, NAG ($1 ! / $3 !! / $5 !? / $8 □ are accepted answers; $6 ?!, $2 ?, $4 ??), material kept
        (for sacrifices), forced mate, PV. One full search at `depth` (default: the settings' depth)."""
        return await run(checker.grade, fen, depth)

    @server.tool(annotations=reads)
    async def card(ref: str, depth: int | None = None) -> dict:
        """The cards of a note as the collection has them, found by note key (puzzle:<ply>:<hash>, guess:…) or by
        the FEN of a card's position: position, candidate moves with their NAGs, accepted moves, solution-tree
        size. With `depth`, each position is graded again at that depth and the differences are listed."""
        return await run(checker.card, ref, depth)

    return server


def serve(checker: Checker) -> None:
    try:
        server = build(checker)
    except ImportError as e:
        checker.close()
        raise SystemExit(f"the MCP server needs the mcp package: pip install 'knightly[mcp]' ({e})") from None
    try:
        server.run("stdio")
    finally:
        checker.close()
