// Maia-3's input and output, as core/knightly/engine/maia.py has them.
import { Chess } from 'chessops/chess';
import { makeFen, parseFen } from 'chessops/fen';
import { makeUci, parseSquare } from 'chessops/util';
import type { Policy } from './judge';

const HISTORY = 8;
const ROLES = ['pawn', 'knight', 'bishop', 'rook', 'queen', 'king'];

/** The (64, 96) input of a position, from the FENs of the positions up to it (oldest first, the current one last). */
export function encode(fens: string[]): Float32Array {
  const last = fens.slice(-HISTORY);
  const slots = [...Array(HISTORY - last.length).fill(last[0]), ...last];
  const out = new Float32Array(64 * HISTORY * 12);
  slots.forEach((fen, k) => {
    const setup = parseFen(fen).unwrap();
    const black = setup.turn === 'black';
    for (const [sq, piece] of setup.board) {
      // The board is seen from the side to move.
      const square = black ? sq ^ 56 : sq;
      const own = (piece.color === 'white') !== black;
      out[square * HISTORY * 12 + k * 12 + ROLES.indexOf(piece.role) + (own ? 0 : 6)] = 1;
    }
  });
  return out;
}

/** The index of a standard UCI move in the policy, for a position with `black` to move or not. */
export function moveIndex(uci: string, black: boolean): number {
  let from = parseSquare(uci.slice(0, 2))!;
  let to = parseSquare(uci.slice(2, 4))!;
  if (black) {
    from ^= 56;
    to ^= 56;
  }
  if (uci.length > 4) return 4096 + ((from & 7) * 8 + (to & 7)) * 4 + 'qrbn'.indexOf(uci[4]);
  return from * 64 + to;
}

/** `fen` as if the side to move had passed, for the threats of the other side; undefined in check or without moves. */
export function passed(fen: string): string | undefined {
  const setup = parseFen(fen).unwrap();
  if (Chess.fromSetup(setup).unwrap().isCheck()) return undefined;
  setup.turn = setup.turn === 'white' ? 'black' : 'white';
  setup.epSquare = undefined;
  const other = makeFen(setup);
  return legalMoves(other).length ? other : undefined;
}

/** The legal moves of `fen`, each as the card writes it (castling: king takes rook) and in standard UCI. */
export function legalMoves(fen: string): { uci: string; standard: string }[] {
  const pos = Chess.fromSetup(parseFen(fen).unwrap()).unwrap();
  const out: { uci: string; standard: string }[] = [];
  for (const [from, dests] of pos.allDests()) {
    const piece = pos.board.get(from)!;
    for (const to of dests) {
      const castles = piece.role === 'king' && pos.board.get(to)?.color === piece.color;
      // chessops offers castling both as e1g1 and as e1h1.
      if (piece.role === 'king' && !castles && Math.abs(to - from) === 2) continue;
      if (piece.role === 'pawn' && (to >> 3 === 0 || to >> 3 === 7)) {
        for (const promotion of ['queen', 'rook', 'bishop', 'knight'] as const) {
          const uci = makeUci({ from, to, promotion });
          out.push({ uci, standard: uci });
        }
      } else {
        const uci = makeUci({ from, to });
        out.push({ uci, standard: castles ? makeUci({ from, to: to > from ? from + 2 : from - 2 }) : uci });
      }
    }
  }
  return out;
}

export function policyOf(logits: ArrayLike<number>, fen: string): Policy {
  const moves = legalMoves(fen);
  const black = fen.split(' ')[1] === 'b';
  const z = moves.map(m => logits[moveIndex(m.standard, black)]);
  const top = Math.max(...z);
  const e = z.map(x => Math.exp(x - top));
  const sum = e.reduce((a, b) => a + b, 0);
  return moves.map((m, i): [string, number] => [m.uci, e[i] / sum]).sort((a, b) => b[1] - a[1]);
}

/** White's expected score from the value head's [loss, draw, win] for the side to move. */
export function outcomeOf(logits: ArrayLike<number>, fen: string): number {
  const top = Math.max(logits[0], logits[1], logits[2]);
  const e = [0, 1, 2].map(i => Math.exp(logits[i] - top));
  const score = (e[2] + e[1] / 2) / (e[0] + e[1] + e[2]);
  return fen.split(' ')[1] === 'b' ? 1 - score : score;
}
