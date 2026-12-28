# Changelog

All notable changes are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and the project follows [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.5.1] - 2026-12-28

### Added

- When you leave a card with unsaved moves or comments, the question whether to save them has *Remember my choice and don't ask again*. The choice is then used for every card. Change it in the settings, under *Leaving a card with unsaved changes*.

### Fixed

- A comment written on the back just before answering the card is no longer lost.
- When your moves and comments can't be saved as you leave a card, for example because the game's file can't be written, a message says so. Before, the add-on could also stop offering to save on later cards until Anki was restarted.
- On AnkiDroid, the board on the back takes moves also while *Stockfish + Maia-3* is off. Before, only the buttons and the move list worked.

## [0.5.0] - 2026-12-27

### Added

- *Play from here* has a *Take back* button on your turn: it takes back your last move and Maia-3's reply, as many times as you like, down to the starting position, and gives the clocks back. It is there too when the game has ended, unless you resigned (#166).
- *SF arrows* and *Maia arrows* on the back show the moves Stockfish finds good, those Maia-3 expects from players of that rating, or both. Maia-3's have a purple outline. The choice is remembered. Maia-3's moves are now there on your turn too, and Stockfish's on the opponent's (#159).
- *Threats* on the back also shows what the side that is not to move would win by a move now: 5 % win chance or more beyond what any free move is worth, a mate, or a quarter of the advantage once the game is decided. Its arrows are striped. It follows the *SF arrows* and *Maia arrows* buttons, is off at first, and is remembered (#160).
- The statistics show the rating you and your opponents play like, by Maia-3, beside the real ratings, by month, on the scale of the site most of your games come from, and how many errors were unexpected at the player's rating, by the rule of the card's comment. Games annotated before count too (#161).
- New cards come in the order of what teaches most: mistakes that cost you much, that players at your rating can avoid, that you repeat, and that are recent. Of a mistake you made in several games, one card comes early and the others last. You get at most one new card of each game a day. For this the deck gets an options preset of its own, a copy of the one it had; your other decks and all reviews stay as they are. It is on for everyone and can be turned off in the settings, which brings back the deck's preset (#163).
- The cards have sounds: moves, captures, castling and checks, a right and a wrong answer, and the end of a game in *Play from here*. They are made by the card itself, so nothing is added to your media. The speaker button on the front and the back turns them off and on, and *⚙* beside it sets the volume (#165).
- A card opens with the opponent's last move being played, and *Replay* on the front shows the last three moves of the game that led to the position (#165).
- A good move found at the first try, without the hint, gets a message over the board: "Played like a 2200!" when Maia-3 expects it most only from a rating above yours, on the scale of the site and time control the game was played at, and "Played like a machine!" for Stockfish's best move when Maia-3 gives it under 10 % at every rating up to 2600. *⚙* turns the messages off. Any other gets how much more accurate it is than the move you played, such as "+42% accuracy". On AnkiDroid, games annotated before get only the last one (#165).
- The pieces each player has captured, and who is ahead in material, such as "+3", are beside the names above and below the board. They follow the position shown, also in *Play from here*. The names are now there in games without clocks too. *⚙* turns the captured pieces off (#168).

### Changed

- The width of an arrow follows how likely Maia-3 finds the move at the rating of the player to move. Their colour is still Stockfish's verdict: a thin green arrow is a good move that is hard to find, a wide red one a tempting mistake. The move played in the game is dashed, in every position of the game (#167).
- The statistics page says how well you play. *What stands out* lists what you do well, what is on par and what costs you the most, against your opponents. Only differences that matter and are unlikely to be chance count. Everything is for one time class at a time, in the terms chess players use: accuracy, brilliant moves, only moves, converting winning positions. Openings, pieces and squares are folded under *More*. Rows that repeated others or misled, such as the time per error, are gone (#162).
- The statistics window opens at once and shows how far it is with reading your games. The first time takes about half as long as before; afterwards only new and changed games are read (#188).
- Accuracy in the statistics is the average of your games' accuracies, as the sites show it, not of all moves together (#162).
- *Play from here* pauses only when your move loses 20 % win chance or more against the best move, not at every ?, ?? or ?!. A slower mate or a forced mate given up while still clearly winning no longer stops the game; the move keeps its mark in the list (#166).
- The ratings in the comments are on the scale of the site and time control the game was played at, no longer on Lichess's. The ratings you and your opponent played like, in the summary of a game, are too. The comments of games annotated before are converted once, at the next update; a file with something else in it, such as a second game, is left as it is (#165, #189).
- The comment of a mistake gives the best move's win % once: "Loses 12% (54% → 42%). Best was Nf3." Games annotated before keep their comments (#157).

### Fixed

- On phones, Maia-3 takes the players' Chess.com ratings for what they are on Lichess's scale, as on the desktop. It plays and predicts stronger moves in those games (#189).
- In Chess.com games of 25 minutes or more, the deeper search and *Play from here* no longer take the players' ratings too high for Maia-3 (#189).
- The statistics page fits a narrow window (#187).
- On AnkiDroid, turning on *Stockfish + Maia-3* started both engines twice, and turning it off left one Stockfish running, which drained the battery.
- On AnkiDroid, *Stockfish + Maia-3* says that it is loading from the start until the first result. The line was blank at times. When Stockfish or Maia-3 fails, it says which and why: before, a failed Stockfish seemed to load forever.
- AnkiDroid remembers whether *Stockfish + Maia-3* was on from one review to the next.
- When Stockfish or Maia-3 stops during *Play from here*, the board no longer takes moves. A move made then left the game stuck, without a way back to the card.
- *Play from here* on desktop says so when a move can't be judged, for example because Stockfish or Maia-3 is not set up, instead of waiting forever (#171).
- A double click on *Continue* in *Play from here* no longer leaves the game (#171).
- When a game in *Play from here* ends on time or by resigning, the clock stays where it stopped instead of going back to the start of the turn.
- A card whose mistake turns out to hold in the deeper analysis on its back is removed when you leave it, and the review moves on to the next card. It takes a clearly deeper search than the annotation's, whose latest result still says so. The game loses the mistake's mark in its PGN file and note, so the card doesn't come back. The note goes with its last card, and no empty cards are left behind (#158).
- When such a removal is undone in Anki, the card goes again at the next sync, as its PGN file says that the move holds.
- The back of a card no longer asks for the analysis over and over when Stockfish or Maia-3 is not set up or fails to start (#173).
- The comment box follows the board when a move is added while the cursor is in it, so a comment is not written to the wrong move. Until the move is there, the box takes no text and *Play from here* does not start (#175).
- Comments written while Stockfish or Maia-3 is not set up are kept, and can be saved (#176).
- A comment written while the card looks for moves by itself, which can take a minute, is no longer lost on leaving the card or missing after *Save analysis*. A move you add meanwhile no longer waits for it.
- After Stockfish or Maia-3 stops, or once their paths are corrected, the analysis on the back starts again when you go to another position, without leaving the card (#177).
- An error on the back goes away when you go to another position (#178).
- Moves you add and save after a game's last one no longer count as moves of the game: they get no cards, and are left out of the statistics and of your games that reached a position (#186).
- The arrows on the back meet the middle of the squares at every window size; they were up to 8 pixels off.

## [0.4.1] - 2026-12-21

### Fixed

- Anki no longer slows down, freezes or runs out of memory while games are annotated or cards reviewed: games are read without leaving garbage behind, unchanged files are not read again, and the index of your games is brought up to date instead of built again on almost every card (#156).
- There is one Stockfish process at most: the analysis on the back, the judging of played moves, the growing of a game and the annotation take turns on it.
- Leaving a card stops the growing of its game, so the next card's analysis starts right away.
- Your games from the same position follow PGN files you edit or delete, and changes to the look-back, time controls and *Rated games only*, without restarting Anki.
- A PGN file with an invalid starting position or an unknown variant no longer keeps your other games from showing.
- Adding more than 30 games' cards at once no longer fails with "target undo op not found".

## [0.4.0] - 2026-12-16

Knightly Review is rewritten around one thing: annotating your own games and reviewing them.

### Upgrading from 0.3

- Stockfish **and Maia-3** are required: open *Tools → Knightly Review → Settings* and download Maia-3 if you didn't have it.
- Cards are a new note type, "Knightly Review Games". Notes made by earlier versions stay in your collection, untouched and with their review history; no new ones are made.

### Added

- Each game is annotated into its own PGN file (`~/Knightly Review` by default): win%-based marks, `□`, `!!` and `!?` with Maia-3, the good moves at every mistake, and comments on the mistakes and on the game as a whole.
- One note per game and one card per mistake of yours. Your move is checked against the good moves, with a hint if you want one; the back is the annotated game, with a suggested grade.
- Stockfish and Maia-3 on the card, on desktop and on AnkiDroid: live analysis, both evaluation bars, and your other games from the same position.
- *Play from here*: the position against Maia-3 on the game's clocks, with marks on every move, a pause on your mistakes and a hint. On desktop and AnkiDroid.
- *Tools → Knightly Review → Statistics*: your games against your opponents', by phase, piece and square, and your results by colour and opening.
- `knightly annotate` annotates from the command line.

### Removed

- Puzzle cards and solution trees, play-out cards, timers, the old statistics page, guess-the-move cards, the daemon, the MCP server and the sample deck.

## [0.3.0] - 2026-12-15

### Added

- **New documentation, with videos.** `docs/` is rewritten in the style of the Arch Wiki: one page per subject
  (installation, getting started, reviewing cards, settings, move grades, tags, how cards are made, mobile, tips,
  troubleshooting, command line), and the README is now a short front page with a video of a first run. Four short
  narrated videos and one long video with music are made from storyboards in `docs/video`, by
  `card/e2e/video.mjs` and `card/e2e/video-full.mjs`. `tools/check_docs.py` runs in CI and fails on a broken link,
  an unused picture or video, an unknown video action, or a setting key that is not in the source.
- **Review notes (#138), on by default.** A note is now your annotated game, and its card asks for a move at the biggest
  mistake of the game that has no card yet. There is no solution tree and no punishment card. A move the note stores as
  good is accepted at once; any other move is judged on the card by Stockfish lite (30 000 nodes), accepted if it loses
  at most `good_move` against lite's best, and Maia-3 then answers at your Elo. The annotated line and its explanation
  show after your answer. A line judged before is kept in the note's new `Judged` field (written by Anki desktop; the
  count of times you played it is kept there too) and accepted again without a search. Notes made before keep their
  own cards.
- **Dismiss a puzzle (#99).** On Anki desktop the card's 🚫 button suspends its puzzle and keeps it (it is not made again), and the next card shows. Dismissed puzzles don't count toward a game's limit, so the next mistake takes their place. Undo: remove the tag `knightly-dismissed` and unsuspend the note in the browser.
- **Starting profiles (#98).** The welcome window asks you to start with Casual, Serious (the defaults) or Coach; the profile's settings are written when you save.
- **Settings grouped (#98).** Games and Puzzles come first; Engine, Annotating, Candidates, Other players and Notes in Anki are under an Advanced heading. The settings window says which profile your settings match, or Custom.
- **Trained patterns found again (#97).** When an update reads new games, the progress window says how many of your trained positions came up again and what you played. A repeated mistake tags its note `knightly-repeated`; scheduling is unchanged. The card's back lists the dates it came up again, and the statistics page has a "Trained positions" table by month.
- **Sample puzzles while you wait (#92).** During the first update, the progress window offers "Play sample puzzles
  while you wait". It adds ten puzzles from anonymised games of players at several levels, all play-out cards, to the
  deck "Knightly Review (sample)" and opens it. The updates never touch that deck; delete it whenever you like.
- **Engine checks over MCP (#115), for developers.** `python -m knightly mcp` (with `pip install knightly[mcp]`) answers
  `analyse`, `grade` and `card` from an MCP client with the project's own definitions: win rate from WDL, the NAGs of
  the cards, a card's position graded again at another depth with the differences. It reads the add-on's cache
  without writing to it, runs Stockfish on 2 threads, and says so when the add-on's engine is busy. The add-on
  doesn't need it.
- **A play-out length for each card (#87).** The update walks Stockfish's main line from each card's position until
  it settles: two plies in a row with no capture, check or promotion, over which the win% moves less than 3 points
  (or a mate). The card's play-out then asks for your moves up to there plus 2, between 3 and 10 (`[%krt N]` in the
  note). Positional puzzles get 3 moves, and long combinations or attacks up to 10. The "Your moves" setting
  (`playOutMoves`) is for notes without one, such as those made before this version or with solution trees on.
- **A hint on a slip in the play-out (#87).** When a move lets the advantage slip (the first of the two verdicts
  that fail a play-out), the card says so and names the move that kept it, with a green arrow before your last move.
  The play-out goes on, and the next move must win the advantage back. That counts as a hint: a solved card grades
  as hinted (`gradeHinted`); with hints off the card only warns. Needs the play-out engines of this version (older
  ones give no move, and the card only warns).
- **Play-out cards (#87), on by default for new collections.** With "Play it out" on (⚙), a correct first move
  doesn't end the puzzle. You play the position out against Maia-3, a human-like opponent at the game's rating. Stockfish lite judges
  each of your moves against the best winning chance you have had so far: one slip is forgiven, and two in a row (confirmed by a longer search) fail
  the card. It is solved when you complete your moves (`playOutMoves`, 6), when Maia-3 rates the game won for a
  player of your rating, or when you mate. Both engines run inside the card, on Anki desktop and on AnkiDroid. The
  add-on puts their files (about 39 MB) in the collection media when it creates the note type, or once the setting
  is saved for all devices (a collection made before keeps its setting, off: a card settings block that doesn't name it means off; turn
  it on in ⚙). An add-on without the engine files keeps growing solution trees. Turning the play-out off leaves the
  engines in the media.
  Without those files, the card plays as it would without the setting, with its own replies. If the engines stop during the play-out, the card ends
  there and counts as solved: your first move was right, and the failure is not yours.
- **Puzzles game by game, with limits per game.** A game gives its candidates as soon as it is annotated
  completely, without waiting for the others or for the end of the annotating run (candidates and puzzles are made
  as each game is annotated), and puzzles are made game by game, newest first, its biggest mistakes
  first. Each game gets at most `max_puzzles_per_game` (3) puzzles, and at most so many per game phase
  (`max_opening_puzzles`, `max_middlegame_puzzles`, `max_endgame_puzzles`: 1 each; 0 = none, -1 = no limit): a phase
  that has its puzzles lets a smaller mistake of another phase in. Games can be left without puzzles (`skip_rules`,
  none by default): games you won, or played above an accuracy (Lichess's formula), above an estimated Elo, or below
  an average centipawn loss, combined with any/all (`skip_logic`). The numbers leave out the opening, decided
  positions and forced mates, and say nothing with fewer than 10 moves.
- **New cards as the deck needs them.** Instead of a number per run (`max_new_cards`), the add-on keeps the deck's
  queue of new cards full: today's new cards per day, less the ones studied today and the ones still waiting, and
  `new_card_days` (1) days more. With 20 a day, 8 studied and 10 waiting: 22 cards. The Puzzles stage stops between
  games once it has them, and the engine goes back to annotating.
- **Maia-3, optional.** Settings → Engine can download Maia-3 (CSSLab's model of the moves players of each rating
  make; the 5M model and onnxruntime, 66 MB), or use a Python where the `maia3` package is installed (found by itself when the settings open, through the
  `maia3-*` scripts on the PATH, as Stockfish is). With it, the
  estimated Elo of a game comes from your moves rather than from the average centipawn loss: on 300 Chess.com games it
  follows the real rating (r ≈ 0.34, against ≈ 0 for the ACPL formula), reading about 500 points high.
- **Lichess and Chess.com ratings.** The Elo threshold of `skip_rules` is on Lichess's or Chess.com's scale
  (`skip_elo_site`, by default the site most of your games come from); the settings show it on both, side by side.
  Ratings are converted per time control from ChessGoals' rating comparison (July 2026): Lichess reads 200–500
  points higher for beginners, less higher up.
- **Candidates by loss, then by the game's limits.** A move is a candidate when it loses more than `min_loss` (3 %),
  and each game keeps only its biggest ones, up to its limits (above): no spread to measure and no number of
  annotated games to wait for. A missed mate is no longer a puzzle by itself. Copies of a game (the same moves) count
  once.
- **Several accounts, yours or other players'.** The settings now have a table of accounts: any number of Lichess
  and Chess.com usernames, each marked as yours or as another player's (a master, a rival, someone to compare
  with). Puzzles come from your games; other players' games are downloaded, exported, and become
  guess-the-move cards (below). Your old Lichess and Chess.com usernames become accounts of yours.
- **Games from PGN files.** Add PGN files, or folders of them, in the settings. Games where one of your names
  plays become puzzles like your online games; a name listed as another player's is followed too.
- **PGN export.** Choose an export folder to have every account's games written there as PGN after each update,
  or use **Tools → Knightly Review → Export games…** once. Your games come annotated: each move the engine
  looked at gets its grade (?!, ?, ??) and the evaluation after it, which Lichess and ChessBase draw as a graph
  (Annotating page; on by default). The folder is written again as more moves are annotated.
- **An optional email for Chess.com**, sent with its downloads, as Chess.com asks of programs using its API.
- **Settings for the notes already in Anki:** keep them up to date (on by default; off leaves them as they are),
  replace their `knightly::` tags when they are written again (on by default), and suspend the notes this
  version can no longer keep up to date (off by default): notes from versions before puzzle keys, and notes made
  under older rules whose game is no longer among your games. Suspending is part of the update's undo step.
- **Guess the move, from other players' games.** For each account marked as another player's, positions you
  also reach (any move order) where they played a good move you never played there become cards: you play
  their move, then their next ones while they stay good. Any good move counts and the back says which one
  they played; the card setting **only their move counts** makes it stricter. A few per run, the positions
  you reach most first (**Other players** page). Tagged `knightly::guess` and `knightly::player::<name>`.
- **Statistics:** **Tools → Knightly Review → Statistics** shows how the engine judged your moves: inaccuracies,
  mistakes and blunders per 100 moves by month, by phase of the game and by time control; your most played
  openings with your score; results by colour; and how many puzzles are made and waiting. **Save as HTML…**
  keeps a copy to open in any browser (also `python -m knightly stats --addon <folder>`).
  With **Compare them with you in the statistics** (**Other players** page, off by default), the other
  players' moves are annotated too, after all of yours, and the page compares their rates with yours, overall
  and by phase of the game; the PGN export grades their moves as well.
- **Clock times:** games now keep how much time each player had left after each move (Lichess, Chess.com and
  `[%clk]` in PGN files; games stored by earlier versions are downloaded once more for theirs). A puzzle
  from a move played low on time (under 30 s, or a tenth of the starting time when that is less) is tagged
  `knightly::clock::low`, Statistics compares your moves low on time with the others, and the PGN export
  writes the clock (`[%clk]`, `TimeControl`).
- **Missed mates are always puzzles:** a move that misses a forced mate in 3 or fewer (**Candidates** page;
  `missed_mate_moves`, 0 = off) becomes a puzzle however little win rate it lost; in a won position a slower
  win often loses almost none. A move that still mates, only slower, is no miss.
- **Which answers count, for every device:** the **Puzzles** page sets the grades that count as a correct
  answer, whether "no grade" moves count too, and whether only the fastest mate counts in a forced mate. They
  are written into the card templates, so they sync; ⚙ on a card can still change them on one device.
- **A companion process, `knightly daemon`,** to fetch games, annotate them and make puzzles while Anki is
  closed: `python -m knightly daemon --addon <your addons21 folder>/<Knightly Review's folder>`. It uses the
  add-on's settings (read again when they change), cache and Lichess login, and puts the notes it makes where
  the add-on picks them up as Anki opens. When Anki opens, the daemon stops after its current search and
  waits until Anki closes. Notes already in Anki are only changed or suspended by the add-on.

### Changed

- **Explanations tell what is certain (#96).** A move's sentence now names one fact of the engine's line: what the
  move wins or loses once the captures are over ("Qxe4 wins a bishop", "Nxe6 loses a knight for a pawn", "Kxf6
  recaptures on f6"), the captures of the line one by one ("After Qc3, Rxe4+ takes your bishop, dxe4 takes a rook and
  Kxg6 takes your rook"), the opponent's answer when it takes, or when a pawn chases a piece away ("After Nc3, the
  opponent answers d4, attacking your knight on c3"), a fork ("Rxd7 wins a pawn: it forks the bishops on d6 and b7"),
  the best move's gain the played move misses ("Bg4 misses Bxe6+, which wins a knight and a pawn"), what the best
  move's line wins within four moves each when its own captures win nothing ("f5+ wins a knight", "a6 wins a knight
  for a pawn": a trapped piece), for a best move with no material to tell and a line that gives up no piece, a plain
  positional fact ("O-O castles your king", "Nf3 develops your knight", "Rd1 puts
  your rook on the open d-file", "Ne5 puts your knight in the center", "d5 pushes your passed pawn to d5"), how the
  played move changed the game ("The game was a draw; now you are losing") and the best move's motif (on a mistake's
  card). The rules come from your review of the first texts. The comparisons of legal moves, space and weak pawns are
  gone, and so are line-end material comparisons, which often named pieces that weren't the ones won. A move with no
  such fact gets the win rate it keeps or loses and the first moves of the engine's line ("a3 loses 35% win rate. The
  engine's line: a3 Qxb2 Nd2 Qc3."), always true if it says little of why; a later editor will let you replace it. An
  audit of 86 benchmark positions (`core/tests/fixtures/why_audit.jsonl`, `why_audit_2.jsonl`) keeps the texts and their labels; a test
  fails when a text changes. Notes already in the collection, made from games still in the look-back, get the new
  texts at the next update (not the notes of solution-tree positions, which play-out no longer rebuilds; texts only: a
  note whose game is gone is not out of date for it). The sample puzzles were made again with them, so most of the ten
  are new positions. Sample notes already in a collection stay as they are.
- **Cards grade themselves by default (#94).** A new collection's cards answer for you once the puzzle is over: Good
  when solved, Hard with a hint (a play-out slip's hint included), Again when missed. The back shows 0.8 s after the
  puzzle ends, and the grade follows 1.5 s later; tap anywhere to stay and grade yourself. The first time it waits
  5 s, with a line that says where to turn it off (⚙ → Then). Collections that already have the note type keep their setting.
- **No solution trees with the play-out on (#87).** When the Knightly Review note type's settings turn "Play it out"
  on, the update no longer grows a solution tree under each mistake: a note is the mistake and its punishment, every
  first move graded by the full search, and the play-out takes over after the first move. The trees' decision
  positions no longer become notes of their own, which also ends the long tree searches (#116).
  - Tree notes made before stay as they are; a mistake's note rebuilt by an update (new rules) loses its replies.
  - The new notes hold no opponent replies, so without the engine files their cards end at the first move. Turning
    the play-out off rebuilds them with their trees (when `update_notes` is on).
  - The core's setting is `solution_trees` (on by default); the add-on sets it from the card's settings and stores
    it for the daemon.

- **Clear puzzles only, from bigger mistakes (#93).** A move must lose more than 10 points of win rate to become a
  puzzle (`min_loss`, was 3; a stored 3 takes the new one, also one picked on purpose, as the settings page stores the
  value either way), and a puzzle needs a clear answer:
  no other move may lose more than a good move but less than 10 points (`clear_gap`, new; 0 turns it off). The
  punishment card and the notes inside a solution tree follow the same rule; notes made before stay as they are (one the new rules can't rebuild is tried again on each update, from the
  cached searches).
  Near the good-move line the grades change with the depth and the engine:
  depth 13 accepts exactly depth 20's moves on 73 % of the bench's card positions, and depth 20 depth 24's on 67 %.
  On the clear ones, depth 13 teaches what depth 20 does on 98.8 % (as does Lc0, 98.7 %), so `sf_depth` stays 13
  (by level: 100 % at 850 and 1500, 96.4 % at 2200, one root of 28; depth 16 does no better). About 6 in
  10 of the candidates stay. Report: docs/bench/accuracy-budget.md.

- **Solution trees stop at drawish positions.** A line of a puzzle's solution tree ends where the best move draws
  90 % of the games or more (Stockfish's WDL): it gets no note of its own and its replies are not followed. Such
  positions have many moves that keep the draw, and following all of the opponent's made a single mistake grow
  into hundreds of notes. The puzzle itself is still made.
- **Faster solution trees.** A tree position gets the full search (every legal move) only where the solver's line
  goes on, which becomes a card, or where the side to move may win whatever it plays. Every other position gets a
  probe: the good moves and the first other one, a few lines at a time, stopped once the answers hold from depth 10,
  never deeper than the full search. About 0.2 s a position instead of about 8 s, as accurate as the full search
  repeated.
- **One update path.** `knightly update` runs the same stages as the add-on, in turn, until nothing is left (or its
  time or card limit is reached), and prints the notes. The one-shot path that ran a single loop (`pipeline.py`,
  `jobs.py`) is gone. The command's JSON loses `stats` and gains `finished`; `--small-base` (default `mine`) sets
  what to do with too few annotated games.
- **Sacrifices are counted by a small material search, not along Stockfish's line.** After a move, the captures
  and promotions on the board are played out (checks that may follow are not); a move that leaves 2 points of
  material below the current balance and below the move that keeps the most is a sacrifice. So 1.e4 e5 2.Nf3 f6
  3.Nxe5 is one, even though Qh5+ wins the material back. Its results are cached. `!?` now means a good
  sacrifice while another move is good too, and each game's moves are graded from two engine lines instead of
  three. The `sacrifice_plies` setting is gone.
- **Annotating stops on its own, game by game.** Each position is searched with its two best lines until the
  grades they imply stop changing, instead of to a fixed depth: easy positions stop early, hard ones go deeper.
  Against much longer searches it grades as well as a fixed depth 13 at about a tenth of the work, and a little
  faster than the old scan. Games are annotated whole, newest first, your opponents' moves too; a move played
  that isn't one of the two lines is valued by the position it leads to. The PGN export writes the depth of
  each evaluation (`[%eval 0.35,14]`), and forced moves get the evaluation too. The **Scan depth** setting is gone.
- **A good move is now within 3 % of the best, not 1 %, and a puzzle needs a loss of more than 3 %.** Stockfish
  can't reliably tell moves 1 % apart: the same position searched twice often grades them differently. A
  setting you already saved (**Good move**, `min_loss`) is kept.
- **One Stockfish search at a time on the computer.** Stockfish searches from other programs using Knightly Review
  (another Anki profile, the command line) now wait for each other through a lock that the system frees if a
  program crashes, instead of competing for the CPU. The progress shows who is using Stockfish.
- **Settings in pages, one per stage:** Games, Engine, Annotating, Candidates, Puzzles and Notes in Anki, each
  saying what that stage does. New there: which time controls count, rated games only, the scan depth, where an
  inaccuracy starts, and how much a move must lose to become a puzzle.
- **The progress window shows each stage:** its progress or its last result, and a button to run it now; plus the
  engine at work, and the log.
- **The work runs in stages, each on its own.** Fetching games, annotating your moves, choosing puzzle candidates,
  making cards and maintaining your notes each run on a thread of their own, as soon as the stage before them
  has something new, sharing Stockfish (making cards comes before annotating). An update no longer has to finish
  everything in one go: annotating carries on where it stopped, and each run of the card stage makes up to your
  "new cards per update". New cards are written into Anki every few seconds, each batch one undo step.
- **"Keep analysing after the update" is now "keep annotating in the background"**, at low priority. "Keep adding
  cards with no limit" is gone: cards are made up to your limit each time the card stage runs. Your setting
  carries over.
- Changing Stockfish's threads or memory no longer makes the next update analyse everything again. The first
  update after this version does analyse again once, mostly from the searches already saved.
- Only one program runs Stockfish at a time on the same data: an update from the command line waits while Anki's
  update is searching (and the other way round), instead of both loading the CPU at once.

### Fixed

- **A Stockfish search that goes silent is stopped after a minute.** Stockfish 19 can loop inside one line of a
  search, saying nothing, at full CPU (official-stockfish/Stockfish#7156). The 10-minute cap ended those; now a
  search Stockfish says nothing in for 60 s (`SILENCE_SECONDS`) is stopped, which it answers at once. In one endgame
  puzzle tree it looped on nearly every search, so that tree took 10 minutes a position.
- **Fewer of those loops: the hash is cleared before each full search** (the search with one line per move; the
  others never looped). What earlier searches leave in the hash sets most of them off: replaying that endgame tree,
  49 of 120 full searches looped with the hash kept and 12 with it cleared, and the tree took 21 minutes instead of 50
  (clearing takes 0.17 s, and the searches that don't loop get faster too). See #89.
- **An update no longer hangs on one search.** Stockfish 19 can search one line of a fixed-depth search for hours
  without a word (a search explosion, official-stockfish/Stockfish#7156), most often in decided positions with many
  lines. Each full search now also stops after 10 minutes, and a search cut short is saved with the depth it reached,
  so it is searched again later instead of standing for a full one.
- **Lichess games that were still being played during an update are no longer lost.** Each update moved past them,
  so a game in progress at that moment (most often a correspondence game) never reached your cards once it ended.
  Updates now keep track of such games and add them once they end. The next update downloads your history window from Lichess once more to pick up
  the games missed so far; games you already have are not added twice.
- **Undo after answering a card undoes the answer again.** The card's record of which replies it showed was saved
  as an Anki change of its own, so Ctrl+Z undid that record instead of your last answer. It is now saved when you
  answer the card, as part of the same undo step.
- **Wider game filters now bring in the games they used to leave out.** The time controls and "rated only" are
  applied while downloading, so adding a time control or turning "rated only" off had no effect on games already
  passed over. The next update now downloads your history window again from Lichess and Chess.com. Turning
  "rated only" on now also leaves out casual games that were downloaded before.
- **Castling no longer restarts the fifty-move count** on the card, so a line that reaches the fifty-move rule
  ends there as a draw.
- The Lichess login token file is now private to your user from the moment it is written.

## [0.2.1] - 2026-11-27

### Fixed

- **"The game is decided" on equal positions.** A game now counts as decided only when after every legal move the
  same side wins more than half the time, by Stockfish's win/draw/loss estimate. Before, an expected score just
  under or over 50 % was enough, which cut solution trees short, dropped real mistakes and left out punishment
  cards.
- **Notes made before this fix are repaired** by the next update, before any new puzzles: they are edited in place
  (your review history stays), and missing punishment cards and positions are added, within the usual limit of new
  cards per update. No card is removed. Mistakes that were wrongly dropped are looked at again. Left as they are:
  notes whose game is older than the history setting, notes made on another computer (this one has no record of
  them), and notes that would lose a card under your current settings.

## [0.2.0] - 2026-11-27

### Changed

- **Analysis is a cheap scan, then a full search of the suspects.** Every position first gets a scan at a fixed low
  depth (10) with the fewest lines that can measure a loss: one line for the best move, and each move the games
  played searched on its own. Only the positions where a played move looks worse than half of `min_loss` get the
  full search, to the configured depth with one line per legal move (Stockfish's MultiPV set to the number of legal
  moves). With a single line, Stockfish prunes the moves it thinks are worse and only bounds their scores;
  searching them all gives every move an exact score from the same search, so a move's loss against the best move is
  comparable. This replaces the old ladder of increasing depths (5, 9, 13). On a 10-thread desktop a scan takes
  about 0.02 s, a full search about 4 s at depth 13 and about 20 s at depth 16.
- **Grades on the game's other moves** (`!!`, `□`, `!?`, `?!`, `?`, `??`) come from a cheap look (the three best lines
  and the move played, at the scan depth), or from the full search where there already is one.
- The analysis cache is rebuilt on the first update (its searches are of a different kind now); games are kept.
- The progress window shows the position being analysed and one Stockfish row.

### Removed

- **Lc0.** It overrode Stockfish's judgement, but on 5 % of moves each engine said "mistake" where the other said
  "good", with no sign that Lc0 was the one that was right. It needed a separate install and added a second engine
  path, settings and analysis time. The `use_lc0` and `lc0_path` settings and the `--lc0` option are gone; old
  settings are ignored.

### Fixed

- The settings window no longer says "20+ recommended" next to the depth.
- The README's grade thresholds match the code (Good move 1 %, `?!` from 5 %).
- The README pictures show the current windows and cards, including the explorer-style stats.

## [0.1.0] - 2026-11-26

First public release.

### Added

- **Games from Lichess and Chess.com.** Lichess downloads are incremental (and faster when you log in); Chess.com
  months are downloaded once, and the current month is re-checked.
- **Engine analysis.** Stockfish judges every position at a fixed depth (13 by default, increasing depth for the
  biggest suspected mistakes first). Lc0 can run as an optional second engine. Judgements use the engine's win rate
  from its win/draw/loss output, and are cached in SQLite. The add-on finds installed engines and can download the
  official Stockfish build for you.
- **Puzzles from your mistakes.** A move that loses more than 1 % of win rate becomes a puzzle. Each pick is checked
  with a multi-line analysis that grades every candidate move and keeps the accepted alternatives; forced mates only
  accept moves that keep the mate. One note per position, with up to two cards: find the move, and punish the mistake.
  Puzzles are added to Anki as soon as they are built, in one undoable step.
- **Tags** for phase, site, colour, time control, result, opening, severity and tactical motif (motifs come from
  lichess-puzzler's tagger), plus opening-explorer-style statistics from your own games in the Notes field.
- **An interactive card** with a chessground board: hints, move-grade badges and NAGs, drawing arrows with the right
  mouse button, position export (copy FEN), optional timed puzzles, and a settings panel on the card whose changes
  sync to your other devices through the note type. Tested on Anki desktop and AnkiDroid 2.25 (both study screens).
- **A settings and progress window** with a live row per engine, rate and ETA. Updates run at startup and every few
  hours, skip work when nothing changed, and can keep analysing in the background.
- Opt-in modes: puzzles from your opponents' mistakes, ordering cards by opening or by motif, and the original ranked
  mode.
- A command-line interface (`python -m knightly`) and a sample deck (`knightly-sample.apkg`).

### Requirements

- Anki 25.07 or newer (the add-on needs Python 3.11 or newer; building from source also needs Python 3.11+ and
  Node.js).

[Unreleased]: https://github.com/NeTiFeSi/knightly-review/compare/v0.5.1...HEAD
[0.5.1]: https://github.com/NeTiFeSi/knightly-review/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/NeTiFeSi/knightly-review/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/NeTiFeSi/knightly-review/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/NeTiFeSi/knightly-review/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/NeTiFeSi/knightly-review/compare/v0.2.1...v0.3.0
[0.2.1]: https://github.com/NeTiFeSi/knightly-review/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/NeTiFeSi/knightly-review/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/NeTiFeSi/knightly-review/releases/tag/v0.1.0
