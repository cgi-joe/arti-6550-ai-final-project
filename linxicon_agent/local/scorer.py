"""A local copy of the game's Pair Score: the max of a ConceptNet Numberbatch 19.08 cosine (clipped at 0)
and a fixed WordNet relation score (docs/local-scorer.md).

The game's FAQ names both sources. Against 206,355 observed Pair Scores, 80% equal the cosine to three
decimals, and shared synsets, hypernyms/hyponyms/derivations and sister terms account for most of the
fixed 1.0, 0.6 and 0.4 scores. Nothing here calls the game: the data are the public Numberbatch file
and NLTK's WordNet 3.0. `build-local-scorer` writes the files this module reads.
"""

from __future__ import annotations

from functools import cache, lru_cache
from pathlib import Path
from threading import RLock

import numpy as np

from linxicon_agent.jev.calibration import CalibrationMap

DATA = Path(__file__).resolve().parents[2] / "data" / "local"
VECTORS, VOCAB, MAP = DATA / "vectors.npy", DATA / "vocab.tsv", DATA / "map.json"
MODEL = "local/numberbatch-19.08+wordnet-3.0"

# The game's fixed WordNet scores, by relation between some sense of each word.
WORDNET_SCORES = {"same": 1.0, "hyper": 0.6, "hypo": 0.6, "deriv": 0.6, "other": 0.6, "sister": 0.4}

# NLTK's WordNet reader shares open files, so two threads reading it at once fail; run-daily plays its
# Players in parallel threads. Every WordNet read holds this lock (reentrant: `relations` calls `synsets`).
_WORDNET_LOCK = RLock()


def _wordnet():
    from nltk.corpus import wordnet
    try:
        wordnet.ensure_loaded()
    except LookupError as exc:
        raise RuntimeError("WordNet data is missing: run build-local-scorer, or "
                           "`uv run python -m nltk.downloader wordnet`") from exc
    return wordnet


@lru_cache(maxsize=None)
def synsets(word: str) -> frozenset:
    with _WORDNET_LOCK:
        return frozenset(_wordnet().synsets(word))


@lru_cache(maxsize=None)
def relations(word: str) -> dict[str, frozenset]:
    """Synsets one relation away from any sense of `word`, by `WORDNET_SCORES` family."""
    with _WORDNET_LOCK:
        return _relations(word)


def _relations(word: str) -> dict[str, frozenset]:
    found: dict[str, set] = {k: set() for k in WORDNET_SCORES if k != "same"}
    for s in synsets(word):
        up = s.hypernyms() + s.instance_hypernyms()
        found["hyper"].update(up)
        found["hypo"].update(s.hyponyms() + s.instance_hyponyms())
        for h in up:
            found["sister"].update(h.hyponyms())
        found["other"].update(s.similar_tos() + s.also_sees() + s.member_holonyms() + s.part_holonyms()
                              + s.substance_holonyms() + s.member_meronyms() + s.part_meronyms()
                              + s.substance_meronyms() + s.entailments() + s.causes() + s.attributes()
                              + s.verb_groups())
        for lemma in s.lemmas():
            for d in lemma.derivationally_related_forms() + lemma.pertainyms() + lemma.antonyms():
                found["deriv"].add(d.synset())
    return {k: frozenset(v) for k, v in found.items()}


def wordnet_score(a: str, b: str) -> float:
    """The highest fixed score of any WordNet relation between a sense of `a` and one of `b`; 0 for none."""
    sa, sb = synsets(a), synsets(b)
    if not sa or not sb:
        return 0.0
    if sa & sb:
        return WORDNET_SCORES["same"]
    rel = relations(a)
    return max((WORDNET_SCORES[k] for k, found in rel.items() if found & sb), default=0.0)


@lru_cache(maxsize=None)
def related_words(word: str) -> dict[str, float]:
    """Single-word lemmas WordNet relates to `word`, each with its fixed score."""
    with _WORDNET_LOCK:
        return _related_words(word)


def _related_words(word: str) -> dict[str, float]:
    out: dict[str, float] = {}
    families = [("same", synsets(word))] + list(relations(word).items())
    for family, found in families:
        for s in found:
            for name in s.lemma_names():
                if name.isalpha() and name.islower():
                    out[name] = max(out.get(name, 0.0), WORDNET_SCORES[family])
    out.pop(word, None)
    return out


class LocalScorer:
    """Pair Scores, and p (the chance a Pair Score clears the Link threshold) through an isotonic step map
    fit on observed Pair Scores: `map.json`'s `x` are each step's lowest local score, `y` its Link rate. `vocab.tsv` rows are `word, zipf frequency, in WordNet (0/1)`."""

    def __init__(self, data: Path = DATA) -> None:
        self.vectors = np.load(data / VECTORS.name, mmap_mode="r")
        rows = [line.split("\t") for line in (data / VOCAB.name).read_text().splitlines()]
        self.words = [r[0] for r in rows]
        self.zipf = np.array([float(r[1]) for r in rows], dtype=np.float32)
        self.in_wordnet = np.array([r[2] == "1" for r in rows])
        self.index = {w: i for i, w in enumerate(self.words)}
        self.map = CalibrationMap.load(data / MAP.name)
        self._x, self._y = np.array(self.map.x), np.array(self.map.y)

    @classmethod
    @cache
    def shared(cls) -> LocalScorer:
        """One scorer per process: loading it maps a 200 MB file."""
        return cls()

    def vector(self, word: str) -> np.ndarray | None:
        i = self.index.get(word)
        return None if i is None else np.asarray(self.vectors[i], dtype=np.float32)

    def cosine(self, a: str, b: str) -> float:
        va, vb = self.vector(a), self.vector(b)
        return 0.0 if va is None or vb is None else max(float(va @ vb), 0.0)

    def score(self, a: str, b: str) -> float:
        return max(self.cosine(a, b), wordnet_score(a, b))

    def p_of(self, score: float | np.ndarray) -> float | np.ndarray:
        """The map's Link rate for a local score: the step at or below it (the first step below the map)."""
        out = self._y[np.clip(np.searchsorted(self._x, score, side="right") - 1, 0, len(self._y) - 1)]
        return float(out) if np.ndim(out) == 0 else out

    def p(self, a: str, b: str) -> float:
        return self.p_of(self.score(a, b))
