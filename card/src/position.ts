// Positions and the moves made in them. No DOM.
import { Chess } from 'chessops/chess';
import { makeFen, parseFen } from 'chessops/fen';
import { makeSanAndPlay } from 'chessops/san';
import type { Color, Move } from 'chessops/types';
import { makeUci } from 'chessops/util';

export const positionOf = (fen: string): Chess => Chess.fromSetup(parseFen(fen).unwrap()).unwrap();

/** A move and the position after it. */
export interface Made {
  fen: string;
  turn: Color;
  check: boolean;
  move: Move;
  san: string;
  uci: string;
}

/** Makes `move` in `pos`, which is changed. */
export function make(pos: Chess, move: Move): Made {
  const san = makeSanAndPlay(pos, move);
  return { fen: makeFen(pos.toSetup()), turn: pos.turn, check: pos.isCheck(), move, san, uci: makeUci(move) };
}
