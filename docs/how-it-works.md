# How it works

Stockfish does the analysis. Every position of your games is first searched until the grades it implies stop changing, and the ones that look like mistakes are then searched to the depth in the same box as its threads and hash size, with every legal move scored. A higher depth judges more accurately and takes longer. Stockfish is the only supported engine.

The settings in **Advanced** (the engine's depth, threads and hash; the mistake thresholds) change this; the defaults suit most players.
