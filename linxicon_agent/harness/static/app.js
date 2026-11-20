"use strict";

const playerTypeName = (type) => ({human:"Human",a:"(a) Single Candidate",b:"(b) Choose from Candidates",c:"(c) Self-scored",J:"(J) Jev-scored"}[type] || "Unknown type");
let games = [], replay = null, index = 0, timer = null, request = 0;

function stop() {
  clearInterval(timer);
  timer = null;
  text("play", "Play");
}

function showMessage(message) {
  text("message", message);
  $("message").hidden = false;
  $("viewer").hidden = true;
}

async function refresh() {
  stop();
  $("refresh").disabled = true;
  try {
    const data = await api("/api/games");
    games = data.games;
    showNav(data.operator);
    const notes = [];
    if (data.hidden) notes.push(`${data.hidden} Daily agent recording(s) hidden until --human-done.`);
    if (data.unreadable) notes.push(`${data.unreadable} recording(s) could not be read.`);
    text("library-note", notes.join(" "));
    renderLibrary();
    const selected = new URLSearchParams(location.hash.slice(1)).get("game") || replay?.game.id;
    if (selected && games.some((game) => game.id === selected)) {
      await loadGame(selected, replay?.game.id === selected ? index : null);
    } else if (games.length) {
      await loadGame(games[0].id);
    } else {
      replay = null;
      showMessage("No visible recordings yet. Games recorded by the relay and agent runners will appear here. Refresh after a run.");
    }
  } catch (error) {
    showMessage(error.message);
    text("library-status", "Could not load games. Use Refresh to try again.");
  } finally {
    $("refresh").disabled = false;
  }
}

function renderLibrary() {
  const query = $("search").value.trim().toLowerCase();
  const type = $("type").value;
  const status = $("status").value;
  const playerType = $("player-type").value;
  const visible = games.filter((game) => {
    const gameType = game.dry_run ? "dry-run" : game.type;
    return (!query || `${game.tl} ${game.br} ${game.player} ${game.id}`.toLowerCase().includes(query)) &&
      (!type || type === gameType) && (!playerType || playerType === game.player_type) &&
      (!status || (status === "lost" ? game.status.endsWith("-lost") : status === game.status));
  });
  text("library-status", `${visible.length} of ${games.length} recordings`);
  $("games").replaceChildren();
  for (const game of visible) {
    const button = element("button", undefined, "game-card");
    button.setAttribute("aria-current", String(game.id === replay?.game.id));
    button.append(element("strong", `${game.tl} → ${game.br}`));
    const meta = element("div", undefined, "card-meta");
    meta.append(element("span", game.player), element("span", `${game.placements} · ${statusName(game.status)}`));
    const date = new Date(game.started_at).toLocaleString([], {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"});
    button.append(meta, element("div", `${game.dry_run ? "Dry run" : game.type === "daily" ? "Daily" : "Practice"} · ${date}${game.trial ? " · Trial" : ""}${game.audit ? " · Audit" : ""}`, "card-meta"));
    button.append(element("div", playerTypeName(game.player_type), "card-meta"));
    button.addEventListener("click", () => loadGame(game.id));
    $("games").append(button);
  }
  if (!visible.length && games.length) $("games").append(element("p", "No games match these filters.", "muted small"));
}

async function loadGame(id, desiredIndex = null) {
  stop();
  const current = ++request;
  showMessage("Loading the recorded Board…");
  try {
    const data = await api(`/api/replay?id=${encodeURIComponent(id)}`);
    if (current !== request) return;
    replay = data;
    index = desiredIndex === null ? data.frames.length - 1 : Math.min(desiredIndex, data.frames.length - 1);
    history.replaceState(null, "", `#${new URLSearchParams({game: id})}`);
    const game = data.game;
    text("game-meta", `${game.dry_run ? "Dry run" : game.type === "daily" ? "Daily Game" : "Practice Game"} / ${game.player}${game.trial ? " / Trial Agent" : ""}${game.audit ? " / Audit" : ""}`);
    text("start-word", game.tl);
    text("target-word", game.br);
    text("game-path", game.id);
    text("game-result", `${statusName(game.status)}${!game.complete ? " · Trace unfinished" : ""}`);
    $("step").max = data.frames.length - 1;
    $("timeline").replaceChildren();
    data.frames.forEach((frame, i) => {
      const button = element("button", i === 0 ? "Start" : `${frame.n} ${frame.placement.word}`);
      button.addEventListener("click", () => { stop(); setStep(i); });
      $("timeline").append(button);
    });
    $("message").hidden = true;
    $("viewer").hidden = false;
    renderLibrary();
    renderFrame();
  } catch (error) {
    if (current === request) showMessage(error.message);
  }
}

function setStep(value) {
  if (!replay) return;
  index = Math.max(0, Math.min(value, replay.frames.length - 1));
  renderFrame();
}

function renderFrame() {
  const frame = replay.frames[index], placement = frame.placement;
  const turn = frame.turns.at(-1);
  text("metric-placement", `${frame.n} / ${replay.game.budget}`);
  text("metric-left", frame.left);
  text("metric-words", frame.board.length);
  text("metric-links", frame.links.length);
  $("step").value = index;
  text("step-label", `${frame.n} / ${replay.game.placements}`);
  $("first").disabled = $("previous").disabled = index === 0;
  $("last").disabled = $("next").disabled = index === replay.frames.length - 1;
  $("play").disabled = replay.frames.length < 2;
  [...$("timeline").children].forEach((node, i) => node.setAttribute("aria-current", String(i === index)));
  const active = $("timeline").children[index];
  $("timeline").scrollLeft = Math.max(0, active.offsetLeft - $("timeline").offsetLeft - $("timeline").clientWidth / 2);
  text("placement-number", placement ? `Placement ${frame.n}` : "Before the first Placement");
  text("placement-word", placement?.word || "Starting Board");
  text("placement-outcome", placement ? `${placement.outcome[0].toUpperCase()}${placement.outcome.slice(1)}${placement.reason ? ` · ${placement.reason}` : ""}` : "The start and target words.");
  const anchor = turn?.anchor;
  text("anchor", anchor ? `Turn's Anchor Pair: ${anchor.start} ↔ ${anchor.target} · ${number(anchor.score)}` : "");
  $("scores").replaceChildren();
  const scores = [...(placement?.scores || [])].sort((a, b) => b[1] - a[1]);
  text("scores-empty", scores.length ? "" : "No Pair Scores recorded at this step.");
  for (const [word, score] of scores) {
    const linked = frame.links.some((link) => [link.a, link.b].includes(word) && [link.a, link.b].includes(placement.word));
    const row = element("div", undefined, `score-row${linked ? " linked" : ""}`);
    row.append(element("span", word), element("span", `${number(score)}${linked ? " •" : ""}`));
    $("scores").append(row);
  }
  text("evictions", placement?.evicted.length ? `Evicted: ${placement.evicted.map(([a,b]) => `${a} ↔ ${b}`).join(", ")}` : "");
  text("chain", frame.chain ? `Chain · ${frame.chain.join(" → ")}` : "The Start Side and Target Side are not connected at this step.");
  renderBoard($("board"), frame, replay.game.tl, replay.game.br);
  renderCandidates(frame.turns);
  const incidentData = [...frame.incidents];
  if (index === replay.frames.length - 1) incidentData.push(...replay.incidents, ...replay.pending_turns);
  $("incidents-panel").hidden = incidentData.length === 0;
  text("incidents-json", JSON.stringify(incidentData, null, 2));
}

function renderCandidates(turns) {
  const rows = turns.flatMap((turn) => (turn.candidates || []).map((candidate) => ({candidate, turn})));
  $("candidates").hidden = !rows.length;
  $("candidates-empty").hidden = !!rows.length;
  text("candidates-empty", "No Candidates recorded for this Placement. Human games contain Placements only.");
  const turn = turns.at(-1);
  text("selection", turn?.selection_reason ? `Selection: ${turn.selection_reason.replaceAll("_", " ")}` : "");
  const body = $("candidates").querySelector("tbody");
  body.replaceChildren();
  for (const {candidate: raw, turn} of rows) {
    const c = typeof raw === "string" ? {word: raw} : raw;
    const chosen = c.word === turn.selected && !c.filter_reason;
    const row = element("tr", undefined, c.filter_reason ? "filtered" : chosen ? "selected" : "");
    const values = [c.word, (c.intended_links || []).join(", ") || "—", number(c.P_S ?? c.p_start), number(c.P_T ?? c.p_target), number(c.V), (c.batch ?? 0) + 1, c.filter_reason || (chosen ? "Selected word" : "Considered")];
    values.forEach((value) => row.append(element("td", value)));
    body.append(row);
  }
  $("turn-details").hidden = !turns.length;
  text("turn-json", JSON.stringify(turns, null, 2));
}

$("refresh").addEventListener("click", refresh);
for (const id of ["search","type","status","player-type"]) $(id).addEventListener("input", renderLibrary);
$("step").addEventListener("input", (event) => { stop(); setStep(Number(event.target.value)); });
for (const [id, value] of [["first",()=>0],["previous",()=>index-1],["next",()=>index+1],["last",()=>replay.frames.length-1]]) {
  $(id).addEventListener("click", () => { stop(); setStep(value()); });
}
$("play").addEventListener("click", () => {
  if (timer) { stop(); return; }
  if (index === replay.frames.length-1) setStep(0);
  text("play","Pause");
  timer=setInterval(() => { setStep(index+1); if (index === replay.frames.length-1) stop(); }, 1000);
});
for (const format of ["svg","png"]) $(`export-${format}`).addEventListener("click", async () => {
  const {tl, br} = replay.game;
  try { await exportBoard($("board"), `linxicon-${tl}-${br}-${replay.frames[index].n}`, format); }
  catch (error) { text("chain", `Export failed: ${error.message}`); }
});
refresh();
