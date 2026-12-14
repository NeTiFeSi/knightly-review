// End-to-end scenarios. Each one opens the sample deck on the front of a card, does
// one thing the way a person would, and checks what the card shows.
// t: target (desktop | android), ctx: { shot(name), solution(page), errors }
import * as card from './lib/card.mjs';
import { spawn } from 'node:child_process';
import { readFileSync } from 'node:fs';
import { CARD_DIR, expect, until, wait } from './lib/common.mjs';

/** The play-out engines (#87), put in the test collection's media by the play-out scenario. */
const ENGINE_MEDIA = ['_kr_playout.js', '_kr_sf_lite.js', '_kr_sf_lite.wasm', '_kr_maia3_5m.onnx', '_kr_ort.wasm'];

async function putEngines(t) {
  for (const f of ENGINE_MEDIA) {
    if (t.name === 'desktop') await t.ac('storeMediaFile', { filename: f, data: readFileSync(CARD_DIR + 'dist/' + f).toString('base64') });
    else t.pushMedia(CARD_DIR + 'dist/' + f, f);
  }
}

/** The move Stockfish likes least at `fen` (at a low depth): a slip to play on purpose. */
function worstMove(fen) {
  return new Promise((ok, bad) => {
    const sf = spawn('stockfish');
    let out = '';
    const t = setTimeout(() => (sf.kill('SIGKILL'), bad(new Error('Stockfish did not answer'))), 30000);
    sf.on('error', e => (clearTimeout(t), bad(e)));
    sf.stdin.on('error', () => undefined);
    let done = false;
    sf.stdout.on('data', d => {
      out += d;
      if (done || !/bestmove/.test(out)) return;
      done = true;
      clearTimeout(t);
      sf.stdin.end('quit\n');
      const last = new Map(); // multipv → [score, move], the deepest line of each
      for (const m of out.matchAll(/multipv (\d+) score (cp|mate) (-?\d+)\b(?! (?:lower|upper)bound).* pv (\S+)/g))
        last.set(m[1], [m[2] === 'mate' ? (+m[3] > 0 ? 1e5 : -1e5) - +m[3] : +m[3], m[4]]);
      const worst = [...last.values()].sort((a, b) => a[0] - b[0])[0];
      if (worst) ok(worst[1]);
      else bad(new Error('Stockfish gave no move at ' + fen));
    });
    sf.stdin.write(`setoption name MultiPV value 256\nposition fen ${fen}\ngo depth 8\n`);
  });
}

/** A good move at `fen` from this machine's Stockfish (to play the play-out the way a decent player would). */
function goodMove(fen) {
  // stdin stays open until the search is done: at end of input Stockfish quits with whatever it has so far
  return new Promise((ok, bad) => {
    const sf = spawn('stockfish');
    let out = '';
    const t = setTimeout(() => (sf.kill('SIGKILL'), bad(new Error('Stockfish did not answer'))), 30000);
    // no stockfish on PATH: this scenario fails, not the whole run
    sf.on('error', e => (clearTimeout(t), bad(e)));
    sf.stdin.on('error', () => undefined); // EPIPE when it never started; the 'error' above says why
    sf.stdout.on('data', d => {
      out += d;
      const m = /bestmove (\S+)/.exec(out);
      if (!m) return;
      clearTimeout(t);
      sf.stdin.end('quit\n');
      ok(m[1]);
    });
    sf.stdin.write(`position fen ${fen}\ngo depth 12\n`);
  });
}

/** Per-device settings used unless a scenario sets its own. */
const BASE = { intro: 'lastMove', afterAnswer: 'stay', autoReplyDelay: 300, hints: true, showEval: true, playOut: false };

async function fresh(t, ctx, overrides = BASE) {
  const page = await t.openDeck();
  ctx.attach(page);
  await card.waitMounted(page, 'front');
  await card.setOverrides(page, overrides);
  await card.waitMounted(page, 'front');
  return page;
}

/** Wait until the study screen shows the back of a card (re-acquiring the page). */
async function waitBack(t, timeout = 10000) {
  return until(async () => {
    const page = await t.page();
    const s = await card.read(page);
    return s.mounted && s.side === 'back' ? page : null;
  }, 'the back of the card', timeout);
}

/** The front clock: text, whether it is paused, low or over, and the bar width in %. */
function clockState(page) {
  return page.evaluate(() => {
    const c = document.querySelector('.kr-clock');
    if (!c) return null;
    const bar = c.querySelector('.kr-clock-bar');
    return {
      text: c.querySelector('.kr-clock-text').textContent,
      paused: c.classList.contains('kr-clock-paused'),
      low: c.classList.contains('kr-clock-low'),
      over: c.classList.contains('kr-clock-over'),
      width: parseFloat(bar.style.width),
    };
  });
}

/** Switch the mounted front to a card whose answer has more than one of your moves; its solution, or null. */
async function multiMoveCard(page, ctx) {
  for (let n = 1; n <= 6; n++) {
    const ok = await page.evaluate(n => {
      const el = document.querySelector('#kr-cloze .cloze');
      if (!el) return false;
      el.setAttribute('data-ordinal', String(n));
      el.textContent = '[' + n + ']';
      window.KnightlyReview.mount();
      return !document.querySelector('.kr-error');
    }, n);
    if (!ok) continue;
    await wait(500);
    const sol = await ctx.solution(page).catch(() => null);
    if (sol && sol.line.length > 1) return sol;
  }
  return null;
}

const TIMED = { ...BASE, timed: true, timeLimit: 60, timeAffects: 'nothing', showClock: true };

/** Decode a note field's HTML (`<br>` is a newline, entities are characters). */
function decodeField(v) {
  return v.replace(/<br\s*\/?>/gi, '\n').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/&quot;/g, '"').replace(/&#39;/g, "'").replace(/&amp;/g, '&');
}

/** The card's key: FNV-1a of the PGN, a NUL and the card number, as card/src/state.ts computes it. */
function cardKeyOf(pgn, n) {
  let h = 0x811c9dc5;
  const str = pgn + '\u0000' + n;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 0x01000193) >>> 0;
  }
  return h.toString(36) + ':' + n;
}

/**
 * The review note's card (#138) on the front, with the play-out engines loaded. Its sample deck has other cards: on
 * desktop they are suspended in this run's test profile; on AnkiDroid the scenario skips when another card comes first.
 * Returns the page, or a skip reason.
 */
async function reviewFront(t, ctx) {
  await putEngines(t);
  if (t.name === 'desktop') {
    // Earlier scenarios may have answered this card: make it new and due again, and unsuspend it.
    const review = await t.ac('findCards', { query: 'deck:"Knightly Review (sample)" "PGN:*KRReview*"' });
    await t.ac('forgetCards', { cards: review });
    await t.ac('unsuspend', { cards: review });
    const others = await t.ac('findCards', { query: 'deck:"Knightly Review (sample)" -"PGN:*KRReview*"' });
    if (others.length) await t.ac('suspend', { cards: others });
  }
  const page = await fresh(t, ctx, { ...BASE, playOut: true, afterAnswer: 'stay' });
  const fen = await page.evaluate(() => document.getElementById('kr-root').getAttribute('data-fen'));
  if (!/^rnbqkbnr\/pppp1ppp\/8\/4p3\/4P3\/8\/PPPP1PPP\/RNBQKBNR w/.test(fen))
    return { skip: 'the review card is not the first card on this target (' + fen + ')' };
  return { page };
}

export const scenarios = [
  {
    name: 'play-out',
    about: 'After a correct first move the position is played out against Maia-3, judged by Stockfish lite (#87)',
    async run(t, ctx) {
      await putEngines(t);
      // timed with a limit it never reaches: the back must still say how long the first move took
      const settings = { ...BASE, playOut: true, playOutMoves: 4, afterAnswer: 'flip', flipDelay: 1500, timed: true, timeLimit: 300, timeAffects: 'nothing' };
      const page = await fresh(t, ctx, settings);
      const sol = await ctx.solution(page);
      await card.play(page, sol.line[0].uci, t.pointer);
      const final = /^[✓✗] (?!Good)/;
      let moves = 1;
      for (;;) {
        const s = await until(async () => {
          const r = await card.read(page);
          if (r.side === 'back') return r;
          return /thinking|Loading/.test(r.status) ? null : r;
        }, 'the opponent', 60000, 300);
        if (s.side === 'back' || final.test(s.status)) break;
        expect(moves < 12, 'the play-out should have ended: ' + s.status);
        const fen = await page.evaluate(() => document.getElementById('kr-root').getAttribute('data-fen'));
        await card.play(page, await goodMove(fen), t.pointer);
        moves++;
        await wait(200);
      }
      await ctx.shot('front-end');
      const back = await waitBack(t, 20000);
      const r = await card.read(back);
      expect(/played it out/.test(r.status), 'the back should tell how the play-out went: ' + r.status);
      expect(/First move in [\d.]+ s of 300 s/.test(r.status), 'the back should give the first move\'s time: ' + r.status);
      await ctx.shot('back');
      return 'moves ' + moves + ': ' + r.status.split(' | ').slice(0, 2).join(' — ');
    },
  },
  {
    name: 'play-out-slip',
    about: 'A slip in the play-out shows the move that kept the advantage, and the card counts it as a hint (#87)',
    async run(t, ctx) {
      await putEngines(t);
      // the smallest range: a bad move slips even where the game stays won
      // 'stay': the switched card is only in the page, so Anki's back would be the deck's own card
      const settings = { ...BASE, playOut: true, playOutMoves: 8, playOutRange: 2 };
      const page = await fresh(t, ctx, settings);
      const settle = () =>
        until(async () => {
          const r = await card.read(page);
          return r.side === 'back' || !/thinking|Loading/.test(r.status) ? r : null;
        }, 'the opponent', 60000, 300);
      const best = async () => {
        const m = / best ([\d.]+)/.exec((await page.evaluate(() => document.getElementById('kr-root').getAttribute('data-playout'))) || '');
        return m ? +m[1] : 0;
      };
      // a card whose first move leaves an advantage to lose (lite's best win% for the user), among the sample's
      let s;
      for (let n = 1; ; n++) {
        if (n > 6) return 'skipped: no card in the sample deck leaves an advantage to lose';
        const ok = await page.evaluate(n => {
          const el = document.querySelector('#kr-cloze .cloze');
          if (!el) return false;
          el.setAttribute('data-ordinal', String(n));
          el.textContent = '[' + n + ']';
          window.KnightlyReview.mount();
          return !document.querySelector('.kr-error');
        }, n);
        if (!ok) continue;
        await wait(500);
        const sol = await ctx.solution(page).catch(() => null);
        if (!sol) continue;
        await card.play(page, sol.line[0].uci, t.pointer);
        s = await settle();
        if (s.side !== 'back' && !/^[✓✗] (?!Good)/.test(s.status) && (await best()) >= 0.6) break;
      }
      // the worst move, until one is a slip (a good move between, so a miss never makes two in a row)
      const fenNow = () => page.evaluate(() => document.getElementById('kr-root').getAttribute('data-fen'));
      for (let tries = 0; ; tries++) {
        await card.play(page, await worstMove(await fenNow()), t.pointer);
        s = await settle();
        if (/slip/.test(s.status)) break;
        if (tries >= 2 || s.side === 'back' || /^[✓✗] (?!Good)/.test(s.status))
          return 'skipped: no slip after ' + (tries + 1) + ' bad moves (' + (await page.evaluate(() => document.getElementById('kr-root').getAttribute('data-playout'))) + '): ' + s.status;
        await card.play(page, await goodMove(await fenNow()), t.pointer);
        s = await settle();
        if (s.side === 'back' || /^[✓✗] (?!Good)/.test(s.status)) return 'skipped: the play-out ended: ' + s.status;
      }
      expect(/Better was \S+/.test(s.status), 'the slip should name the better move: ' + s.status);
      await ctx.shot('slip');
      // one move back (the slip, then where it was played): the green arrow of the better move
      await card.click(page, '.kr-prev');
      await card.click(page, '.kr-prev');
      await wait(300);
      // chessground's green brush
      const arrows = await page.evaluate(() => document.querySelectorAll('.cg-shapes [stroke="#15781B"]').length);
      expect(arrows > 0, 'the board should show the better move one move back');
      await ctx.shot('slip-arrow');
      await card.click(page, '.kr-back-to-puzzle'); // back to the position to answer
      for (let moves = 0; ; moves++) {
        s = await settle();
        if (s.side === 'back' || /^[✓✗] (?!Good)/.test(s.status)) break;
        expect(moves < 12, 'the play-out should have ended: ' + s.status);
        const at = await page.evaluate(() => document.getElementById('kr-root').getAttribute('data-fen'));
        await card.play(page, await goodMove(at), t.pointer);
        await wait(200);
      }
      // the worst move may lose too much to win back: solved or failed, the end counts the hint
      expect(s.side === 'front', 'the card should stay on the front: ' + s.side);
      expect(/Used \d+ hints?/.test(s.status), 'the end should count the slip as a hint: ' + s.status);
      await ctx.shot('end');
      return s.status;
    },
  },
  {
    name: 'play-out-timed',
    about: 'Timed with timeAffects "fail": the clock times only the first move, and stands still while the position is played out (#87)',
    async run(t, ctx) {
      await putEngines(t);
      // 'stay': the switched card is only in the page, so Anki's back would be the deck's own card
      const settings = { ...BASE, playOut: true, playOutMoves: 3, timed: true, timeLimit: 6, timeAffects: 'fail' };
      const page = await fresh(t, ctx, settings);
      // a multi-move answer: the tree's run is still on after the first move, as the play-out starts
      const sol = await multiMoveCard(page, ctx);
      if (!sol) return 'skipped: no card in the sample deck has a multi-move answer';
      await until(async () => (await clockState(page)) && !(await clockState(page)).paused, 'the clock to run');
      await card.play(page, sol.line[0].uci, t.pointer);
      // the user's turn in the play-out: wait past the limit without moving
      const s = await until(async () => {
        const r = await card.read(page);
        return /thinking|Loading/.test(r.status) ? null : r;
      }, 'the opponent', 60000, 300);
      expect(/Keep your advantage|now play it out/.test(s.status), 'the play-out should be on: ' + s.status);
      const a = await clockState(page);
      await wait(settings.timeLimit * 1000 + 2000);
      const b = await clockState(page);
      const r = await card.read(page);
      expect(r.side === 'front' && !/Time ran out|✗/.test(r.status), 'the play-out should not time out: ' + r.status);
      expect(a.text === b.text, 'the clock should stand still in the play-out: ' + a.text + ' → ' + b.text);
      await ctx.shot('front-waiting');
      let moves = 1;
      let e;
      for (;;) {
        e = await until(async () => {
          const x = await card.read(page);
          return /thinking|Loading/.test(x.status) ? null : x;
        }, 'the opponent', 60000, 300);
        if (/^[✓✗] (?!Good)/.test(e.status)) break;
        expect(moves < 12, 'the play-out should have ended: ' + e.status);
        const fen = await page.evaluate(() => document.getElementById('kr-root').getAttribute('data-fen'));
        await card.play(page, await goodMove(fen), t.pointer);
        moves++;
        await wait(200);
      }
      expect(!/Time ran out/.test(e.status), 'the play-out should end on its own, not by time: ' + e.status);
      await wait(settings.timeLimit * 1000); // nothing times out after the end either
      const after = await card.read(page);
      expect(after.status === e.status, 'the ended play-out changed: ' + e.status + ' → ' + after.status);
      await ctx.shot('front-end');
      return 'clock ' + b.text + '; ' + e.status.split(' | ')[0];
    },
  },
  {
    name: 'loads',
    about: 'The front mounts with board, controls and ⚙, and no errors',
    async run(t, ctx) {
      const page = await fresh(t, ctx);
      const s = await card.read(page);
      expect(/to move/.test(s.status), 'status should ask for a move, got: ' + s.status);
      expect(await page.$('.kr-gear'), 'no ⚙ button');
      expect(await page.$('cg-board'), 'no board');
      expect(!s.warning, 'unexpected settings warning: ' + s.warning);
      await ctx.shot('front');
    },
  },
  {
    name: 'solve',
    about: 'Playing the whole accepted line on the board solves the puzzle',
    async run(t, ctx) {
      const page = await fresh(t, ctx);
      const sol = await ctx.solution(page);
      for (const [i, m] of sol.line.entries()) {
        await card.play(page, m.uci, t.pointer);
        if (i < sol.line.length - 1) await card.waitStatus(page, /keep going/);
        await wait(BASE.autoReplyDelay + 400);
      }
      const s = await card.waitStatus(page, /Solved/);
      expect(s.side === 'front', 'should stay on the front with afterAnswer "stay"');
      await ctx.shot('solved');
    },
  },
  {
    name: 'wrong-move',
    about: "Playing the game's own (bad) move fails and shows the best move",
    async run(t, ctx) {
      const page = await fresh(t, ctx);
      const sol = await ctx.solution(page);
      await card.play(page, sol.rejected.uci, t.pointer);
      const s = await card.waitStatus(page, /✗/);
      expect(s.status.includes(sol.rejected.san), 'status should name ' + sol.rejected.san + ': ' + s.status);
      expect(/Best:/.test(s.status), 'status should list the best move(s)');
      await ctx.shot('failed');
    },
  },
  {
    name: 'nag-badge',
    about: "A move's classification shows as a badge on the board (shown on the front for any visible move, and on the back)",
    async run(t, ctx) {
      let page = await fresh(t, ctx);
      await card.setOverrides(page, { ...BASE, afterAnswer: 'flip', flipDelay: 200 });
      await card.waitMounted(page, 'front');
      await card.click(page, '.kr-giveup');
      const back = await waitBack(t);
      page = back;
      // Step to the game's move in the list.
      await page.evaluate(() => {
        const m = document.querySelector('.kr-move.kr-puzzle-move');
        if (m) m.click();
      });
      await wait(400);
      const glyph = await page.evaluate(() => {
        const m = document.querySelector('.kr-move.kr-puzzle-move .kr-glyph');
        const t = document.querySelector('.cg-custom-svgs text');
        return { list: m && m.textContent, board: t && t.textContent };
      });
      expect(!!glyph.list, 'the puzzle move has no glyph in the list');
      expect(glyph.board === glyph.list, 'board badge ' + glyph.board + ' should equal list glyph ' + glyph.list);
      await ctx.shot('badge');
    },
  },
  {
    name: 'export-menu',
    about: 'Export offers chess.com, Lichess and Copy FEN for the position on the board',
    async run(t, ctx) {
      const page = await fresh(t, ctx);
      await card.click(page, '.kr-export-btn');
      await wait(200);
      const m = await page.evaluate(() => ({
        fen: document.getElementById('kr-root').getAttribute('data-fen'),
        items: [...document.querySelectorAll('.kr-export-item')].map(e => [e.textContent, e.getAttribute('href')]),
      }));
      expect(m.items.length === 3, 'expected 3 menu items, got ' + m.items.length);
      const [chesscom, lichess] = m.items;
      expect(chesscom[1].startsWith('https://www.chess.com/analysis') && chesscom[1].includes(encodeURIComponent(m.fen)), 'chess.com link: ' + chesscom[1]);
      expect(lichess[1] === 'https://lichess.org/analysis/' + m.fen.replace(/ /g, '_'), 'lichess link: ' + lichess[1]);
      await ctx.shot('menu');
      await card.clickTextTrusted(page, '.kr-export-item', 'Copy FEN'); // a real tap: the clipboard needs a gesture
      await card.waitStatus(page, /./);
      await until(() => page.evaluate(() => /Copied/.test(document.querySelector('.kr-export-item:last-child')?.textContent || '')), 'copy feedback ("Copied", not "Copy failed")', 3000);
    },
  },
  {
    name: 'not-analysed',
    about: 'A legal move that is not in the PGN fails as "not in the analysis"',
    async run(t, ctx) {
      const page = await fresh(t, ctx);
      const sol = await ctx.solution(page);
      if (!sol.unknown) return 'skipped: every legal move is analysed';
      await card.play(page, sol.unknown.uci, t.pointer);
      await card.waitStatus(page, /not in the analysis/);
    },
  },
  {
    name: 'hint',
    about: 'Hint shows the text hint or the piece, and solving reports the hint',
    async run(t, ctx) {
      const page = await fresh(t, ctx);
      const sol = await ctx.solution(page);
      await card.click(page, '.kr-hint');
      await card.waitStatus(page, /💡/);
      await ctx.shot('hint');
      for (const [i, m] of sol.line.entries()) {
        await card.play(page, m.uci, t.pointer);
        await wait(BASE.autoReplyDelay + (i < sol.line.length - 1 ? 500 : 300));
      }
      await card.waitStatus(page, /Solved with 1 hint/);
    },
  },
  {
    name: 'timed-timeout',
    about: 'Timed with timeAffects "fail": when time runs out the card fails and the back says so',
    async run(t, ctx) {
      const timed = { ...BASE, afterAnswer: 'flip', flipDelay: 300, timed: true, timeLimit: 5, timeAffects: 'fail' };
      const page = await fresh(t, ctx, timed);
      expect(await page.$('.kr-clock'), 'no clock on the front');
      await card.waitStatus(page, /Time ran out/, 15000);
      const back = await waitBack(t);
      ctx.attach(back);
      const s = await card.read(back);
      expect(/Time ran out at 5 s/.test(s.status), 'back should say time ran out: ' + s.status);
      await ctx.shot('back-timeout');
    },
  },
  {
    name: 'timed-solved',
    about: 'Timed: solving within the limit shows "Solved in N s of M s" on the back',
    async run(t, ctx) {
      const timed = { ...BASE, afterAnswer: 'flip', flipDelay: 300, timed: true, timeLimit: 120, timeAffects: 'fail' };
      const page = await fresh(t, ctx, timed);
      const sol = await ctx.solution(page);
      for (const [i, m] of sol.line.entries()) {
        await card.play(page, m.uci, t.pointer);
        await wait(BASE.autoReplyDelay + (i < sol.line.length - 1 ? 500 : 300));
      }
      const back = await waitBack(t);
      ctx.attach(back);
      const s = await card.read(back);
      expect(/Solved in [\d.]+ s of 120 s/.test(s.status), 'back should show the time taken: ' + s.status);
      await ctx.shot('back-timed');
    },
  },
  {
    name: 'timed-clock-front',
    about: 'Timed: the clock counts down on the front, turns amber near the end and red when over; showClock off hides it',
    async run(t, ctx) {
      const page = await fresh(t, ctx, { ...TIMED, timeLimit: 10 });
      await until(async () => (await clockState(page)) && !(await clockState(page)).paused, 'the clock to run');
      const a = await clockState(page);
      await wait(2200);
      const b = await clockState(page);
      expect(b.width < a.width, `bar did not shrink: ${a.width} → ${b.width}`);
      expect(parseInt(b.text) < parseInt(a.text), `clock did not count down: ${a.text} → ${b.text}`);
      await until(async () => (await clockState(page)).low, 'the clock to turn amber (last 20%)', 9000);
      await ctx.shot('clock-low');
      await until(async () => (await clockState(page)).over, 'the clock to go over', 9000);
      const o = await clockState(page);
      expect(/over/.test(o.text), 'overtime text expected, got: ' + o.text);
      // timeAffects "nothing": the puzzle is still playable after time is up.
      const s = await card.read(page);
      expect(/to move/.test(s.status), 'puzzle should stay open after time is up: ' + s.status);
      await ctx.shot('clock-over');
      await card.setOverrides(page, { ...TIMED, showClock: false });
      await card.waitMounted(page, 'front');
      expect(!(await page.$('.kr-clock')), 'clock should be hidden with showClock off');
    },
  },
  {
    name: 'timed-over-graded-slow',
    about: 'Timed with timeAffects "nothing": solving after the limit still solves and the back says it was over the limit',
    async run(t, ctx) {
      const page = await fresh(t, ctx, { ...TIMED, afterAnswer: 'flip', flipDelay: 300, timeLimit: 5 });
      const sol = await ctx.solution(page);
      await until(async () => (await clockState(page)).over, 'the time to run out', 12000);
      for (const [i, m] of sol.line.entries()) {
        await card.play(page, m.uci, t.pointer);
        await wait(BASE.autoReplyDelay + (i < sol.line.length - 1 ? 500 : 300));
      }
      const back = await waitBack(t);
      ctx.attach(back);
      const s = await card.read(back);
      expect(/Solved in [\d.]+ s, over the 5 s limit/.test(s.status), 'back should say it was over the limit: ' + s.status);
    },
  },
  {
    name: 'timed-pauses-on-reply',
    about: "Timed: the clock stands still during the opponent's reply delay (uses a card with a multi-move answer)",
    async run(t, ctx) {
      const page = await fresh(t, ctx, { ...TIMED, autoReplyDelay: 3000 });
      const sol = await multiMoveCard(page, ctx);
      if (!sol) return 'skipped: no card in the sample deck has a multi-move answer';
      await wait(1500);
      await card.play(page, sol.line[0].uci, t.pointer);
      await until(async () => (await clockState(page)).paused, 'the clock to pause during the reply');
      const a = await clockState(page);
      await wait(1500);
      const b = await clockState(page);
      expect(a.text === b.text, `clock moved during the reply: ${a.text} → ${b.text}`);
      await until(async () => !(await clockState(page)).paused, 'the clock to resume after the reply', 6000);
    },
  },
  {
    name: 'timed-pauses-in-settings',
    about: 'Timed: opening ⚙ freezes the clock',
    async run(t, ctx) {
      const page = await fresh(t, ctx, TIMED);
      await wait(1500);
      await card.openSettings(page);
      await wait(300);
      const a = await clockState(page);
      expect(a && a.paused, 'clock should be paused while ⚙ is open');
      await wait(2000);
      const b = await clockState(page);
      expect(a.text === b.text, `clock moved while ⚙ was open: ${a.text} → ${b.text}`);
      await card.closeSettings(page);
    },
  },
  {
    name: 'timed-settings-after-timeout',
    about: 'Timed: after the time ran out, changing a ⚙ setting starts the puzzle again with a fresh clock, not the spent one',
    async run(t, ctx) {
      const timed = { ...TIMED, timeLimit: 5, timeAffects: 'fail' };
      const page = await fresh(t, ctx, timed);
      await card.waitStatus(page, /Time ran out/, 15000);
      await card.openSettings(page);
      await card.setSetting(page, 'showEval', false); // any change re-mounts the card on close
      await card.closeSettings(page);
      await card.waitMounted(page, 'front');
      await wait(800);
      const s = await card.read(page);
      expect(!/Time ran out/.test(s.status), 'the new attempt failed at once: ' + s.status);
      const c = await clockState(page);
      expect(c && !c.over && parseInt(c.text) >= 3, 'the new attempt did not get a fresh clock: ' + JSON.stringify(c));
      await ctx.shot('fresh-attempt');
    },
  },
  {
    name: 'timed-background',
    targets: ['android'],
    about: 'Timed: leaving the app (Home) pauses the clock; coming back does not time out the puzzle',
    async run(t, ctx) {
      let page = await fresh(t, ctx, { ...TIMED, timeLimit: 10, timeAffects: 'fail' });
      await wait(3000);
      const a = await clockState(page);
      t.disconnect();
      t.shell('input keyevent KEYCODE_HOME');
      await wait(13000); // longer than the whole limit
      t.launch();
      await wait(3000);
      expect(t.studyScreen(), 'the study screen did not come back: ' + t.topActivity());
      page = await t.page();
      ctx.attach(page);
      const s = await card.read(page);
      expect(s.mounted && s.side === 'front', 'card should still be on the front, got side ' + s.side);
      expect(!/Time ran out/.test(s.status), 'time ran out while the app was in the background: ' + s.status);
      const b = await clockState(page);
      // The 13 s away must not count: the clock only ran the few seconds the card was on screen.
      expect(b && !b.over && parseInt(b.text) > 0, `the background time was counted: ${a.text} → ${b && b.text}`);
      await ctx.shot('after-background');
    },
  },
  {
    name: 'give-up-flips',
    about: 'With afterAnswer "flip", giving up shows the back by itself',
    async run(t, ctx) {
      const page = await fresh(t, ctx, { ...BASE, afterAnswer: 'flip', flipDelay: 300 });
      await card.click(page, '.kr-giveup');
      const back = await waitBack(t);
      ctx.attach(back);
      const s = await card.read(back);
      expect(/Answer shown/.test(s.status), 'back should report the answer was shown: ' + s.status);
      await ctx.shot('back');
    },
  },
  {
    name: 'auto-grade',
    about: 'With afterAnswer "grade", the card answers itself (Again) and the next card shows (AnkiDroid new study screen: it says to use the answer buttons, which then grade)',
    async run(t, ctx) {
      // Again keeps the sample card in learning, so the deck never runs dry.
      const grade = { afterAnswer: 'grade', flipDelay: 300, gradeDelay: 800, gradeSolved: 1, gradeHinted: 1, gradeFailed: 1 };
      const page = await fresh(t, ctx, { ...BASE, ...grade });
      const before = await t.currentCard(page);
      const grades = !t.studyScreen || t.studyScreen() !== 'new'; // the card answers by itself here
      // the first automatic grade's note, as on a device that never had one (a rerun on a kept profile had it).
      // On desktop the add-on keeps it too, and an earlier scenario's back may have shown it: then it isn't checked.
      const noteDue = grades
        ? await page.evaluate(
            () =>
              new Promise(resolve => {
                localStorage.removeItem('kr:seen:autograde');
                document.cookie = 'kr_seen_autograde=; max-age=0; path=/';
                if (typeof pycmd !== 'function') return resolve(true);
                const t = setTimeout(() => resolve(true), 2000);
                pycmd('kr:hello', r => {
                  clearTimeout(t);
                  resolve(!(r && Array.isArray(r.seen) && r.seen.includes('autograde')));
                });
              }),
          )
        : false;
      await card.click(page, '.kr-giveup');
      const back = await waitBack(t);
      if (t.studyScreen && t.studyScreen() === 'new') {
        // No API grades there: the card must say so (and must not poke the screen's "not supported" dialog), and the native buttons grade.
        await card.waitStatus(back, /grade with the answer buttons/);
        await ctx.shot('note');
        expect(!t.dialogShown(), 'the card poked the study screen into its "features not supported" dialog');
        await t.gradeNative(1);
      } else {
        await card.waitStatus(back, /Marking as Again/);
        // the first automatic grade says where to turn it off, and waits for it
        if (noteDue) await card.waitStatus(back, /grades itself[\s\S]*⚙ → Then/);
        await ctx.shot('grading');
      }
      await until(
        async () => {
          const p = await t.page();
          const s = await card.read(p);
          if (!s.mounted || s.side !== 'front') return false;
          const now = await t.currentCard(p);
          return String(now.id) !== String(before.id);
        },
        'the next card after grading',
        12000,
      );
      await ctx.shot('next-card');
    },
  },
  {
    name: 'settings-dialog',
    about: '⚙ changes a setting on this device and the card uses it right away',
    async run(t, ctx) {
      const page = await fresh(t, ctx);
      await card.openSettings(page);
      await card.setSetting(page, 'intro', 'fullGame');
      await ctx.shot('dialog');
      // Only differences from the template are stored on the device.
      const stored = await card.storedOverrides(page);
      const templateIntro = await page.evaluate(() => (window.KR_CONFIG || {}).intro || 'lastMove');
      const has = /fullGame/.test(stored.cookie || stored.localStorage || '');
      expect(has === (templateIntro !== 'fullGame'), `stored ${JSON.stringify(stored)} with template intro "${templateIntro}"`);
      await card.closeSettings(page);
      await card.waitStatus(page, /Replaying the game/);
    },
  },
  {
    name: 'settings-survive',
    targets: ['android'],
    about: 'A ⚙ setting survives a full restart of the app',
    async run(t, ctx) {
      let page = await fresh(t, ctx, { ...BASE, intro: 'fullGame' });
      // Seen on AnkiDroid 2.25.3: its new study screen keeps neither the cookie nor localStorage over a restart
      // (each screen is served from a new port, and even "localStorage in the study screen" did not change that).
      if (t.studyScreen && t.studyScreen() === 'new') return 'skipped: the new study screen does not keep page storage across an app restart';
      page = await t.restartApp();
      ctx.attach(page);
      await card.waitMounted(page, 'front');
      const stored = await card.storedOverrides(page);
      expect(/fullGame/.test(stored.cookie || stored.localStorage || ''), 'setting lost after restart: ' + JSON.stringify(stored));
      await card.waitStatus(page, /Replaying the game/);
    },
  },
  {
    name: 'dismiss',
    targets: ['desktop'],
    about: "\"Don't show this puzzle again\" (desktop): the card is suspended and its note tagged, and the next card shows (#99)",
    async run(t, ctx) {
      const page = await fresh(t, ctx);
      const before = await t.currentCard();
      const [info] = await t.ac('cardsInfo', { cards: [before.id] });
      await card.click(page, '.kr-dismiss');
      await until(async () => (await t.ac('cardsInfo', { cards: [before.id] }))[0].queue === -1, 'the card to be suspended', 5000);
      const [note] = await t.ac('notesInfo', { notes: [info.note] });
      expect(note.tags.includes('knightly-dismissed'), 'the note was not tagged: ' + note.tags.join(' '));
      // The next card shows, or the deck is done when nothing else is due (the sample deck has few cards).
      // AnkiConnect errors ("Gui review is not currently active") once the review has closed: that is the deck.
      const reviewing = async () => { try { return await t.ac('guiCurrentCard'); } catch (_) { return null; } };
      await until(async () => { const c = await reviewing(); return !c || c.cardId !== before.id; }, 'the next card or the deck', 5000);
      const left = await reviewing();
      if (!left) {
        const due = await t.ac('findCards', { query: 'deck:"Knightly Review (sample)" is:due -is:suspended' });
        expect(due.length === 0, 'the review closed while ' + due.length + ' cards are due');
      }
    },
  },
  {
    name: 'save-all-devices',
    targets: ['desktop'],
    about: '"Save for all devices" (desktop add-on) writes the setting into the templates',
    async run(t, ctx) {
      const page = await fresh(t, ctx);
      const original = await t.templateConfig();
      const want = /intro: 'fullGame'/.test(original[0]) ? 'lastMove' : 'fullGame';
      try {
        await card.openSettings(page);
        await card.setSetting(page, 'intro', want);
        await card.clickText(page, '.kr-settings button', 'Save for all devices');
        await until(async () => /Saved to the card template/.test(await card.panelText(page)), 'the save to finish');
        const now = await t.templateConfig();
        expect(now.every(c => c.includes(`intro: '${want}'`)), 'templates were not updated: ' + now[0]);
        await card.closeSettings(page);
      } finally {
        // Put the test profile's template back as it was.
        const p = await t.page();
        await card.openSettings(p).catch(() => {});
        await card.setSetting(p, 'intro', want === 'fullGame' ? 'lastMove' : 'fullGame').catch(() => {});
        await card.clickText(p, '.kr-settings button', 'Save for all devices').catch(() => {});
        await wait(800);
        await card.closeSettings(p).catch(() => {});
      }
    },
  },
  {
    name: 'bad-setting-warns',
    about: 'An invalid stored setting shows the ⚠ banner instead of failing silently',
    async run(t, ctx) {
      const page = await fresh(t, ctx, { ...BASE, intro: 'fullgame' });
      const s = await card.waitMounted(page, 'front');
      expect(/intro/.test(s.warning), 'expected a warning about intro, got: ' + (s.warning || 'none'));
      await ctx.shot('warning');
    },
  },
  {
    name: 'review-judged',
    targets: ['desktop', 'android'],
    about: 'A review note (KRReview): a move the note does not accept is judged by lite, and Maia answers it (#138)',
    async run(t, ctx) {
      const r = await reviewFront(t, ctx);
      if (r.skip) return 'skipped: ' + r.skip;
      // d2-d4 is not in the note (the note's own answer is Nf3, and Bc4 is the mistake): lite judges it.
      await card.play(r.page, 'd2d4', t.pointer);
      // 'stay': the card stays on the front, where the solved status and the line (Maia's reply) show
      await card.waitStatus(r.page, /Solved — d4/, 30000);
      await ctx.shot('solved');
      if (t.name === 'desktop') {
        // The judged line is kept in the note's Judged field (the add-on writes it on the desktop only), with its count.
        const [info] = await t.ac('cardsInfo', { cards: await t.ac('findCards', { query: 'deck:"Knightly Review (sample)" "PGN:*KRReview*"' }) });
        const [note] = await t.ac('notesInfo', { notes: [info.note] });
        const judged = JSON.parse(note.fields.Judged.value || '{}');
        const lines = Object.values(judged).flatMap(x => Object.values(x));
        expect(lines.some(l => l.moves[0] === 'd2d4' && l.count >= 1), 'the judged line is not in the Judged field: ' + note.fields.Judged.value);
      }
    },
  },
  {
    name: 'review-known',
    targets: ['desktop'],
    about: 'A review note: a line already in its Judged field is accepted without a search, and its count goes up (#138)',
    async run(t, ctx) {
      const r = await reviewFront(t, ctx);
      if (r.skip) return 'skipped: ' + r.skip;
      // Put a judged line in the note, under this card's key (cardKey: FNV-1a of the PGN and the card number)
      const [review] = await t.ac('findCards', { query: 'deck:"Knightly Review (sample)" "PGN:*KRReview*"' }).then(ids => [ids[0]]);
      const [info] = await t.ac('cardsInfo', { cards: [review] });
      const [note] = await t.ac('notesInfo', { notes: [info.note] });
      const pgn = decodeField(note.fields.PGN.value);
      const key = cardKeyOf(pgn, 1);
      const judged = { [key]: { 'd2d4': { moves: ['d2d4'], loss: 0.5, count: 3 } } };
      await t.ac('updateNoteFields', { note: { id: note.noteId, fields: { Judged: JSON.stringify(judged) } } });
      // Reopen so the card reads the field; d2-d4 is the known line: accepted without lite, the count goes to 4
      const page = await t.openDeck();
      ctx.attach(page);
      await card.waitMounted(page, 'front');
      await card.play(page, 'd2d4', t.pointer);
      await card.waitStatus(page, /Solved — d4/, 30000);
      await ctx.shot('known');
      await wait(1500); // the add-on writes the count after the answer
      const [after] = await t.ac('notesInfo', { notes: [note.noteId] });
      const now = JSON.parse(after.fields.Judged.value || '{}');
      expect(now[key] && now[key]['d2d4'] && now[key]['d2d4'].count === 4, 'the count did not go to 4: ' + after.fields.Judged.value);
    },
  },
  {
    name: 'review-rejected',
    targets: ['desktop', 'android'],
    about: 'A review note (KRReview): a move lite judges too costly is failed, with no reply (#138)',
    async run(t, ctx) {
      const r = await reviewFront(t, ctx);
      if (r.skip) return 'skipped: ' + r.skip;
      // g2-g4 hangs the balance (Stockfish: about +0.4 for White before it, +1.4 for Black after it): lite rejects it
      await card.play(r.page, 'g2g4', t.pointer);
      await card.waitStatus(r.page, /gives up too much/, 30000);
      await ctx.shot('rejected');
    },
  },
];
