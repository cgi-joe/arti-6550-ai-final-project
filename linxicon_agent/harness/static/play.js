"use strict";

// The human plays through the server's Environment (POST /api/play/*), and the
// page draws the Board from the Game's own Trace (GET /api/replay), so what is
// shown is exactly what was recorded.
let current = null, busy = false;

function showError(message) {
  text("error", message);
  $("error").hidden = !message;
}

async function lobby() {
  current = null;
  $("game").hidden = true;
  $("lobby").hidden = false;
  try {
    const data = await api("/api/games");
    const unfinished = data.games.filter((game) => game.player === "human" && game.type === "practice" && !game.complete && !game.trial);
    $("resume-list").replaceChildren();
    for (const game of unfinished) {
      const button = element("button", `${game.tl} → ${game.br} · ${game.placements} placed`);
      button.addEventListener("click", () => start({type: "practice", resume: game.id.replace(/\/trace\.jsonl$/, "")}));
      $("resume-list").append(button);
    }
    $("resumable").hidden = !unfinished.length;
  } catch (error) { showError(error.message); }
}

async function start(body) {
  if (busy) return;
  busy = true;
  showError("");
  for (const id of ["start-daily", "start-practice"]) $(id).disabled = true;
  try { await show(await api("/api/play/start", body)); }
  catch (error) { showError(error.message); }
  finally {
    busy = false;
    for (const id of ["start-daily", "start-practice"]) $(id).disabled = false;
  }
}

async function show(state) {
  if (!state.trace) { await lobby(); return; }
  const replay = await api(`/api/replay?id=${encodeURIComponent(state.trace)}`);
  current = {state, replay};
  const game = replay.game, frame = replay.frames.at(-1), placement = frame.placement;
  $("lobby").hidden = true;
  $("game").hidden = false;
  text("game-meta", `${game.type === "daily" ? "Daily Game" : "Practice Game"} / ${game.player}`);
  text("start-word", game.tl);
  text("target-word", game.br);
  text("game-path", game.id);
  text("game-result", state.playing ? "In progress" : statusName(state.status));
  text("metric-placement", `${frame.n} / ${game.budget}`);
  text("metric-left", frame.left);
  text("metric-words", frame.board.length);
  text("metric-links", frame.links.length);
  text("placement-number", placement ? `Placement ${frame.n}` : "Before the first Placement");
  text("placement-word", placement?.word || "Starting Board");
  text("placement-outcome", placement ? `${placement.outcome[0].toUpperCase()}${placement.outcome.slice(1)}${placement.reason ? ` · ${placement.reason}` : ""}` : "Place a word to see its Pair Scores against every Board word.");
  $("scores").replaceChildren();
  const scores = [...(placement?.scores || [])].sort((a, b) => b[1] - a[1]);
  text("scores-empty", scores.length ? "" : "No Pair Scores yet.");
  for (const [word, score] of scores) {
    const linked = frame.links.some((link) => [link.a, link.b].includes(word) && [link.a, link.b].includes(placement.word));
    const row = element("div", undefined, `score-row${linked ? " linked" : ""}`);
    row.append(element("span", word), element("span", `${number(score)}${linked ? " •" : ""}`));
    $("scores").append(row);
  }
  text("evictions", placement?.evicted.length ? `Evicted: ${placement.evicted.map(([a,b]) => `${a} ↔ ${b}`).join(", ")}` : "");
  text("chain", frame.chain ? `Chain · ${frame.chain.join(" → ")}` : "The Start Side and Target Side are not connected yet.");
  renderBoard($("board"), frame, game.tl, game.br);
  $("history").replaceChildren(...replay.frames.slice(1).map(({placement: p}) =>
    element("li", `${p.word} · ${p.outcome}${p.reason ? ` (${p.reason})` : ""}`, p.outcome)));
  $("place-form").hidden = !state.playing;
  $("place-note").hidden = !state.playing;
  $("back").hidden = state.playing;
  if (state.playing) $("word").focus();
}

$("start-daily").addEventListener("click", () => start({type: "daily"}));
$("start-practice").addEventListener("click", () => start({type: "practice"}));
$("place-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const word = $("word").value;
  if (busy || !word.trim()) return;
  busy = true;
  $("place").disabled = true;
  showError("");
  try {
    const state = await api("/api/play/place", {word});
    $("word").value = "";
    await show(state);
  } catch (error) {
    showError(error.message);
    await show(await api("/api/play"));
  } finally {
    busy = false;
    $("place").disabled = false;
  }
});
$("leave").addEventListener("click", async () => {
  try { await api("/api/play/leave", {}); await lobby(); }
  catch (error) { showError(error.message); }
});
$("back").addEventListener("click", lobby);
for (const format of ["svg", "png"]) $(`export-${format}`).addEventListener("click", async () => {
  const {game, frames} = current.replay;
  try { await exportBoard($("board"), `linxicon-${game.tl}-${game.br}-${frames.at(-1).n}`, format); }
  catch (error) { showError(`Export failed: ${error.message}`); }
});
api("/api/play").then(show).catch((error) => showError(error.message));
