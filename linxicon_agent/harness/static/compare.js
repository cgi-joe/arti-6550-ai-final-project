"use strict";

const playerTypeName = (type) => ({human:"Human",a:"(a)",b:"(b)",c:"(c)",J:"(J)"}[type] || "Unknown type");
const gameTypeName = (type) => ({daily:"Daily", practice:"Practice", "dry-run":"Dry run"}[type] || type);
let comparison = null, request = 0;

function pairKey(pair) {
  return new URLSearchParams({type: pair.type, tl: pair.tl, br: pair.br}).toString();
}

async function refresh() {
  $("refresh").disabled = true;
  try {
    const data = await api("/api/games");
    showNav(data.operator);
    const pairs = new Map();
    for (const game of data.games) {
      const pair = {type: game.dry_run ? "dry-run" : game.type, tl: game.tl, br: game.br};
      const key = pairKey(pair);
      if (!pairs.has(key)) pairs.set(key, {...pair, games: 0, latest: game.started_at});
      pairs.get(key).games += 1;
    }
    // Pairs played most often first: those are the ones worth comparing.
    const sorted = [...pairs.entries()].sort(([, a], [, b]) => b.games - a.games || b.latest.localeCompare(a.latest));
    $("pair").replaceChildren(...sorted.map(([key, pair]) => {
      const option = element("option", `${pair.tl} → ${pair.br} · ${gameTypeName(pair.type)} · ${pair.games} Game${pair.games === 1 ? "" : "s"}`);
      option.value = key;
      return option;
    }));
    const wanted = location.hash.slice(1);
    if (pairs.has(wanted)) $("pair").value = wanted;
    if (sorted.length) await load($("pair").value);
    else text("status", "No visible recordings yet.");
  } catch (error) {
    text("status", error.message);
  } finally {
    $("refresh").disabled = false;
  }
}

async function load(key) {
  const current = ++request;
  text("status", "Loading the pair's Games…");
  try {
    const data = await api(`/api/compare?${key}`);
    if (current !== request) return;
    comparison = data;
    history.replaceState(null, "", `#${key}`);
    const longest = Math.max(0, ...data.games.map((replay) => replay.frames.at(-1).n));
    $("step").max = longest;
    $("step").value = longest;
    text("status", `${data.games.length} Game${data.games.length === 1 ? "" : "s"}${data.hidden ? ` · ${data.hidden} Daily agent Game(s) hidden until --human-done` : ""}`);
    renderColumns();
    renderStep();
  } catch (error) {
    if (current === request) text("status", error.message);
  }
}

function renderColumns() {
  $("columns").replaceChildren(...comparison.games.map((replay, i) => {
    const game = replay.game;
    const column = element("section", undefined, "panel compare-column");
    const heading = element("div", undefined, "panel-heading");
    heading.append(element("h3", game.player), element("span", `${statusName(game.status)}${game.complete ? "" : " · Trace unfinished"}`, "badge"));
    const tags = [playerTypeName(game.player_type), new Date(game.started_at).toLocaleString([], {month: "short", day: "numeric", hour: "2-digit", minute: "2-digit"})];
    if (game.trial) tags.push("Trial");
    if (game.audit) tags.push("Audit");
    const final = replay.frames.at(-1);
    const facts = element("dl", undefined, "compare-facts");
    for (const [name, value] of [["Placements", `${game.placements} / ${game.budget}`],
      ["Chain", final.chain ? final.chain.join(" → ") : "Not connected"],
      ["Incidents", String(game.incidents)]]) facts.append(element("dt", name), element("dd", value));
    const svg = svgNode("svg", {id: `board-${i}`, viewBox: "0 0 900 560", role: "img", class: "compare-board"});
    const open = element("a", "Open in viewer", "button");
    open.href = `/#${new URLSearchParams({game: game.id})}`;
    const placed = replay.frames.slice(1).map((frame) => frame.placement.word);
    const words = element("p", placed.length ? `Placed in order: ${placed.join(", ")}` : "No Placements", "muted small compare-words");
    column.append(heading, element("p", tags.join(" · "), "eyebrow"), facts, svg, element("p", "", "chain"), words, open);
    return column;
  }));
}

function renderStep() {
  const n = Number($("step").value);
  text("step-label", `${n} / ${$("step").max}`);
  [...$("columns").children].forEach((column, i) => {
    const replay = comparison.games[i];
    // Each Board as it stood after Placement n, or its last Placement if it finished sooner.
    const frame = replay.frames.findLast((f) => f.n <= n);
    renderBoard(column.querySelector("svg"), frame, replay.game.tl, replay.game.br);
    column.querySelector(".chain").textContent = frame.chain ? `At ${frame.n}: ${frame.chain.join(" → ")}` : `At ${frame.n}: not connected`;
  });
}

$("refresh").addEventListener("click", refresh);
$("pair").addEventListener("input", (event) => load(event.target.value));
$("step").addEventListener("input", renderStep);
refresh();
