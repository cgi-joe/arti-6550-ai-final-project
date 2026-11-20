# Linxicon Agent

An agent that solves semantic-bridging word games by pairing an LLM (which proposes words) with Jev (which scores them). Linxicon is the first game it plays.

## Language

**Environment**:
A word game the agent plays through a common interface. Linxicon is the first Environment; Semantle and Wikipedia racing are possible later ones.
_Avoid_: Game backend, simulator (unless a simulated Environment is specifically meant)

**Daily Game**:
Linxicon's fixed puzzle of the day, the same for every player. Scarce: one per day, so it is the shared test set across Players.
_Avoid_: Daily puzzle, live game (both Game types are live)

**Practice Game**:
A randomly generated Linxicon puzzle from the site's Practice mode. Plentiful, so it is used for volume and for building up knowledge.
_Avoid_: Demo Game, random game

**Pair Set**:
A fixed, recorded list of Practice Game pairs, each kept on its own cookie so any Player can replay it later: Linxicon replays a Practice pair only on the cookie that holds it.
_Avoid_: Pair list, pair pool

**Practice-train Set**:
A fixed, recorded sequence of Practice Game pairs that agents play with their Knowledge Base on, to build it up before evaluation.
_Avoid_: Training data, warm-up games

**Practice-eval Set**:
A fixed, recorded set of Practice Game pairs, disjoint from the Practice-train Set, that every Player using it plays in the same order so results can be compared pair by pair.
_Avoid_: Test set (unqualified: Daily Games are also a test set)

**Warm-up Checkpoint**:
A frozen copy of an agent's Knowledge Base taken after its first n Practice-train Set games.
_Avoid_: Snapshot (unqualified), epoch

**Practice-eval Player**:
A Player that plays the Practice-eval Set: one of the KB-off ladder ((a), (b), (c)-off, (J)-off) or a Checkpoint Player, (c) or (J) reading one Warm-up Checkpoint and learning nothing as it plays (`c-cp25`, `J-cp100`).
_Avoid_: Eval agent, test Player

**Trace**:
The complete record of one Player's Game, from which its Board at any Placement, its metrics, and its Knowledge Base writes can all be recovered.
_Avoid_: Log (unqualified), transcript

**Player**:
Whatever chooses the words in a Game: an agent configuration or a human. Every Player plays through the same interface so their results can be compared.

**Roster**:
The fixed set of Players whose Games count in results. Frozen from the first Daily Game it plays: a Roster agent is never changed, only joined by new Players.
_Avoid_: Experiment agents, production agents

**Trial Agent**:
An agent configuration played outside the Roster, often forked from a Roster agent. Its Games never count in results, and it never writes to a Roster Player's Knowledge Base.
_Avoid_: Sandbox agent, dev agent, test agent

**Game Memory**:
What a Player knows about the game in progress, such as the chain so far and its rejected words. Discarded when the game ends.
_Avoid_: Memory (unqualified), context, scratchpad

**Knowledge Base**:
What a Player keeps from past games and reuses in later ones. Whether an agent has one, and what it learns from, is an experimental variable.
_Avoid_: Memory (unqualified), long-term memory, RAG store

**Candidate**:
A word an agent generates and considers, but has not yet submitted to the game.
_Avoid_: Guess, proposal

**Placement**:
A word submitted to the game, whatever its outcome. This is what "words proposed" counts. Every Placement has exactly one outcome: Refused, Unlinked, or Linked.
_Avoid_: Guess, move, proposal

**Refused**:
A Placement the game will not put on the Board, because the word is invalid or already there. It still counts against the Placement Budget.
_Avoid_: Rejected (ambiguous with Unlinked)

**Unlinked**:
A Placement that goes on the Board but forms no Links. It still takes up a Board slot.
_Avoid_: Rejected, failed

**Linked**:
A Placement that goes on the Board and forms at least one Link.
_Avoid_: Accepted (ambiguous with Unlinked)

**Board**:
Every word in play in a game: the start word, the target word, and every Unlinked or Linked Placement. Words with no Links stay on the Board as floating pieces.
_Avoid_: Grid, graph

**Link**:
A connection between two Board words whose score clears the game's threshold and survives the game's rule that each word keeps only its strongest few Links. A newer, stronger Link can remove an older one.
_Avoid_: Edge, connection (a sub-threshold score is not a Link)

**Pair Score**:
The score the game reports between two words when the later one is placed, whether or not it clears the threshold. A pair's score is the same on every Board; whether it becomes a Link depends on the Board.
_Avoid_: Similarity, link score (a Pair Score below the threshold is not a Link)

**Chain**:
The Board words along a path of Links from a game's start word to its target word. Chain length counts these words.
_Avoid_: Path, bridge (a bridge is one Link, not the whole Chain)

**Start Side**:
The start word and every Board word connected to it by a path of Links. It grows as words link in, and can shrink when a Link is removed.
_Avoid_: Start component, start chain

**Target Side**:
The target word and every Board word connected to it by a path of Links. The game is won when the Start Side and Target Side become one.
_Avoid_: Target component, target chain

**Anchor Pair**:
The Start Side word and Target Side word with the highest Pair Score between them: where the gap between the two Sides looks narrowest, and so what a turn aims to bridge.
_Avoid_: Frontier, focus pair

**Stuck turn**:
A turn that comes after 2 Placements without a new Link, counted from the last Link or the last Stuck turn. On it the agent moves on to the next-ranked Anchor Pair, if there is another. A long run without Links has a Stuck turn every other turn.

**Nudge**:
A fixed tip of general word knowledge that an opt-in Player's prompt shows only on Stuck turns. The generic-verb Nudge says that everyday verbs with many meanings (like set or take) can Link to many words.
_Avoid_: Hint (the Knowledge Base's hints come from past games), anchor words

**Lesson**:
A general rule a Player writes for itself after a Game, such as which kinds of words tend to Link, kept in a short book its prompt shows on every turn. A rule never names the Game's words; a few example words may illustrate it. Lessons are a trial-only kind of Knowledge Base.
_Avoid_: Insight, reflection, hint (the Knowledge Base's hints are words from past games)

**Placement Budget**:
The most Placements a Player may make in one game. A game that is not connected within the budget counts as unsolved.
_Avoid_: Word budget, guess limit
