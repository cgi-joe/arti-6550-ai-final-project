# Smoke test results

The S1 smoke test (spec §3) checks the Linxicon adapter against the live site, on Practice Games only. Its result decides how S8 picks Practice pairs. If same-cookie retry passes every check, Players share Practice pairs via retry and paired statistics apply. If it fails, each Player gets fresh unpaired pairs and the statistics are unpaired.

How to run it: [runbook](runbook.md#smoke-test).

## Run 2026-11-17 (`runs/smoke/20261117T155659Z`)

Pair `twenty/writing`, won with the bridge `note`, `write`, the first pair tried. 242 requests at ≥1 s apart: 101 `update-semantics` (oracle, the search only; the cache already held 13,783 scores from earlier failed runs), 72 Placements, 22 retries, 46 page loads, 1 discovery.

| Check | Result |
|---|---|
| `connections` covers every Board word (70 Placements) | PASS |
| Won game still renders its Board (4 words, 3 Connections) | PASS |
| Lost game (50-word cap) still renders its Board (50 words, 14 Connections) | PASS |
| Retry after a won round replays the pair | PASS |
| Retry after a lost round replays the pair | PASS |
| Retry 20 times in a row | PASS |
| Retry on a day-old round (26.1 h, run 2026-11-18) | PASS |

Each replay has the same pair, a new `roundId`, revision 0, status `in_progress` and a Board of only the two pair words.

**Verdict:** same-cookie retry works, including on a day-old round. S8 uses shared, paired Practice pairs, and the Practice statistics are paired.

## Findings along the way

- Practice pairs are general vocabulary, often abstract (`though/growth`, `host/significant`, `pray/lake`). Against a 712-word list of concrete nouns, ends like `though` and `significant` have no word scoring ≥ 0.41, so the first three runs never found a bridge. Fixes: a 1,960-word list that adds common English base forms, and dropping a pair whose end has fewer than 3 neighbours in favour of a new one.
- `update-semantics` refuses some words with `"<word>" is not allowed.` (a profanity filter), as well as `"<word>" not found in dictionary.`. The oracle treats both as unplayable.
- Pair Scores cluster at 1.0, 0.6 and 0.4 (shared senses), with other scores in between. Scores are symmetric and stable, so the oracle caches them in `runs/smoke/oracle_cache.json`.
