"use strict";

const $ = (id) => document.getElementById(id);
const text = (id, value) => { $(id).textContent = value; };
const number = (value) => typeof value === "number" ? value.toFixed(3) : "—";
const statusName = (status) => ({won: "Won", "budget-lost": "Budget used", "game-cap-lost": "Board full", in_progress: "Unfinished"}[status] || status);
const playerTypeName = (type) => ({human:"Human",a:"(a) Single Candidate",b:"(b) Choose from Candidates",c:"(c) Self-scored",J:"(J) Jev-scored"}[type] || "Unknown type");
let games = [], replay = null, index = 0, timer = null, request = 0;

function element(tag, value, className) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (className) node.className = className;
  return node;
}

async function api(path) {
  const response = await fetch(path);
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Could not load the recording.");
  return data;
}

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
  renderBoard(frame);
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

function svgNode(tag, attrs, value) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, val] of Object.entries(attrs)) node.setAttribute(key, val);
  if (value !== undefined) node.textContent = value;
  return node;
}

function mixBoardColor(from, to, amount) {
  // Linxicon interpolates in CIELAB (D50), rather than RGB, so intermediate
  // shades keep their brightness. Emit plain RGB for portable SVG/PNG exports.
  // Reference: https://linxicon.com/_build/assets/datetime-Biz2F2GU.js (2026-11-18).
  const toLab = (hex) => {
    const [r,g,b] = hex.match(/[a-f\d]{2}/gi).map((part) => {
      const c = parseInt(part,16)/255;
      return c <= .04045 ? c/12.92 : ((c+.055)/1.055)**2.4;
    });
    const f = (v) => v > (6/29)**3 ? Math.cbrt(v) : v/(3*(6/29)**2)+4/29;
    const x = f((.4360747*r+.3850649*g+.1430804*b)/.96422);
    const y = f(.2225045*r+.7168786*g+.0606169*b);
    const z = f((.0139322*r+.0971045*g+.7141733*b)/.82521);
    return [116*y-16,500*(x-y),200*(y-z)];
  };
  const a = toLab(from), b = toLab(to);
  const [l,ab,bb] = a.map((value,i) => value+(b[i]-value)*amount);
  const f = (v) => v > 6/29 ? v**3 : 3*(6/29)**2*(v-4/29);
  const y = f((l+16)/116), x = .96422*f((l+16)/116+ab/500), z = .82521*f((l+16)/116-bb/200);
  const rgb = [3.1338561*x-1.6168667*y-.4906146*z, -.9787684*x+1.9161415*y+.033454*z, .0719453*x-.2289914*y+1.4052427*z];
  return `rgb(${rgb.map((v) => Math.max(0,Math.min(255,Math.round(255*(v<=.0031308 ? 12.92*v : 1.055*v**(1/2.4)-.055))))).join(", ")})`;
}

function renderBoard(frame) {
  const svg = $("board"), {tl, br} = replay.game;
  const chain = frame.chain || [];
  // Give every Chain word its own vertical space, even on long solutions.
  const height = Math.max(560, (chain.length-1)*48+110);
  svg.setAttribute("viewBox", `0 0 900 ${height}`);
  svg.replaceChildren(svgNode("title", {}, `${tl} to ${br}, Placement ${frame.n}: ${frame.board.length} Board words and ${frame.links.length} Links`));
  svg.append(svgNode("rect", {width:900, height, fill:"#fff"}));
  const distances = (root) => {
    const found = new Map([[root,0]]), queue = [root];
    for (let i=0; i<queue.length; i++) {
      const word = queue[i];
      for (const link of frame.links) {
        const other = link.a === word ? link.b : link.b === word ? link.a : null;
        if (other && !found.has(other)) { found.set(other,found.get(word)+1); queue.push(other); }
      }
    }
    return found;
  };
  const start = distances(tl), target = distances(br);
  const blue = "#0044CC", red = "#B2003C", gray = "#555555";
  // Same distance rule as Linxicon's No(): both Sides blend blue→red;
  // one Side fades toward gray over five Links; neither Side stays gray.
  const colors = new Map(frame.board.map((word) => {
    const s = start.get(word), t = target.get(word);
    const color = word===tl ? blue : word===br ? red : s!==undefined && t!==undefined
      ? mixBoardColor(blue,red,s/(s+t)) : s!==undefined ? mixBoardColor(blue,gray,Math.min(s,5)/5)
      : t!==undefined ? mixBoardColor(red,gray,Math.min(t,5)/5) : gray;
    return [word,color];
  }));
  const color = (word) => colors.get(word);
  const nodes = frame.board.map((word, i) => ({word, x:450 + Math.cos(i * 2.4) * 230, y:280 + Math.sin(i * 2.4) * 180, width:Math.max(64, word.length * 8 + 24)}));
  const byWord = new Map(nodes.map((node) => [node.word, node]));
  const spine = new Map(chain.map((word,i) => [word, {x:110+680*i/(chain.length-1),y:55+(height-110)*i/(chain.length-1)}]));
  const length = Math.hypot(680,height-110);
  const normal = {x:-(height-110)/length,y:680/length};
  const homes = new Map(chain.map((word) => [word, {anchor:word,side:0}]));
  const queue = [...chain];
  let branch = 0;
  // Attach each branch to its nearest Chain word. Keep its descendants on
  // the same side of the solution so they do not pull across the main path.
  for (let i=0; i<queue.length; i++) {
    const word = queue[i], home = homes.get(word);
    for (const link of frame.links) {
      const other = link.a===word ? link.b : link.b===word ? link.a : null;
      if (other && !homes.has(other)) {
        homes.set(other, {anchor:home.anchor,side:home.side || (++branch%2 ? 1 : -1)});
        queue.push(other);
      }
    }
  }
  const widest = Math.max(0,...chain.map((word) => byWord.get(word).width));
  const clearance = (node) => ((widest+node.width)/2+16)*Math.abs(normal.x)+50*Math.abs(normal.y);
  if (chain.length) nodes.forEach((node,i) => {
    if (spine.has(node.word)) return;
    if (!homes.has(node.word)) homes.set(node.word, {anchor:chain[i%chain.length],side:i%2 ? 1 : -1});
    const home = homes.get(node.word), anchor = spine.get(home.anchor);
    node.x = anchor.x+normal.x*home.side*clearance(node)+Math.cos(i*2.4)*20;
    node.y = anchor.y+normal.y*home.side*clearance(node)+Math.sin(i*2.4)*20;
  });
  const pin = () => {
    if (chain.length) {
      for (const [word,position] of spine) Object.assign(byWord.get(word),position);
    } else {
      Object.assign(byWord.get(tl), {x:110,y:110});
      Object.assign(byWord.get(br), {x:790,y:450});
    }
  };
  pin();
  // Deterministic layout; a frame always renders the same way on replay/export.
  for (let iteration = 0; iteration < 260; iteration++) {
    const forces = new Map(nodes.map((node) => {
      const home = homes.get(node.word), anchor = home && spine.get(home.anchor);
      const x = anchor ? anchor.x+normal.x*home.side*clearance(node) : 450;
      const y = anchor ? anchor.y+normal.y*home.side*clearance(node) : 280;
      return [node.word, {x:(x-node.x)*.006,y:(y-node.y)*.006}];
    }));
    for (let i = 0; i < nodes.length; i++) for (let j = i+1; j < nodes.length; j++) {
      const a=nodes[i], b=nodes[j], dx=a.x-b.x, dy=a.y-b.y;
      const distance=Math.max(1, Math.hypot(dx,dy));
      const force=1700/(distance*distance) + (Math.abs(dx)<(a.width+b.width)/2+16 && Math.abs(dy)<42 ? 6 : 0);
      forces.get(a.word).x += dx/distance*force; forces.get(a.word).y += dy/distance*force;
      forces.get(b.word).x -= dx/distance*force; forces.get(b.word).y -= dy/distance*force;
    }
    for (const link of frame.links) {
      const a=byWord.get(link.a), b=byWord.get(link.b), dx=b.x-a.x, dy=b.y-a.y;
      const distance=Math.max(1,Math.hypot(dx,dy)), force=(distance-135)*.018;
      forces.get(a.word).x += dx/distance*force; forces.get(a.word).y += dy/distance*force;
      forces.get(b.word).x -= dx/distance*force; forces.get(b.word).y -= dy/distance*force;
    }
    for (const node of nodes) {
      if (spine.has(node.word)) continue;
      const f=forces.get(node.word);
      node.x+=Math.max(-8,Math.min(8,f.x));
      node.y+=Math.max(-8,Math.min(8,f.y));
      const home = homes.get(node.word);
      if (home) {
        const distance = ((node.x-110)*normal.x+(node.y-55)*normal.y)*home.side;
        const offset = Math.max(0,clearance(node)-distance)*home.side;
        node.x+=normal.x*offset;
        node.y+=normal.y*offset;
      }
      node.x=Math.max(node.width/2+10, Math.min(890-node.width/2,node.x));
      node.y=Math.max(35,Math.min(height-35,node.y));
    }
    pin();
  }
  const chainLinks = new Set((frame.chain || []).slice(1).map((word,i) => [word,frame.chain[i]].sort().join("|")));
  const chainWords = new Set(frame.chain || []);
  const gradients = svgNode("defs", {});
  svg.append(gradients);
  const drawLink = (a,b,score,evicted=false) => {
    const source=byWord.get(a), dest=byWord.get(b);
    if (!source || !dest) return;
    const inChain=chainLinks.has([a,b].sort().join("|"));
    const gradientId = `board-link-${gradients.children.length}`;
    const gradient = svgNode("linearGradient", {id:gradientId,gradientUnits:"userSpaceOnUse",x1:source.x,y1:source.y,x2:dest.x,y2:dest.y});
    gradient.append(svgNode("stop", {offset:"0%","stop-color":color(a)}), svgNode("stop", {offset:"100%","stop-color":color(b)}));
    gradients.append(gradient);
    const line=svgNode("line", {x1:source.x,y1:source.y,x2:dest.x,y2:dest.y,stroke:evicted?gray:`url(#${gradientId})`,"stroke-opacity":evicted ? .6 : inChain ? 1 : chain.length ? .35 : .65,"stroke-width":inChain?3:1.7,"stroke-dasharray":evicted?"6 5":"none"});
    line.append(svgNode("title", {}, `${a} ↔ ${b}: ${number(score)}${evicted ? " (evicted)" : ""}`));
    svg.append(line);
  };
  const orderedLinks = [...frame.links].sort((a,b) => Number(chainLinks.has([a.a,a.b].sort().join("|")))-Number(chainLinks.has([b.a,b.b].sort().join("|"))));
  for (const link of orderedLinks) drawLink(link.a,link.b,link.score);
  for (const link of frame.placement?.evicted || []) drawLink(...link,true);
  for (const node of nodes) {
    const c=color(node.word), isEndpoint=node.word===tl || node.word===br, latest=node.word===frame.placement?.word;
    const filled=isEndpoint || chainWords.has(node.word);
    const group=svgNode("g", {});
    if (latest) group.append(svgNode("rect", {x:node.x-node.width/2-4,y:node.y-21,width:node.width+8,height:42,rx:17,fill:"none",stroke:c,"stroke-opacity":.3,"stroke-width":2}));
    group.append(svgNode("rect", {x:node.x-node.width/2,y:node.y-17,width:node.width,height:34,rx:13,fill:filled?c:"#fff",stroke:c,"stroke-width":1.5}));
    group.append(svgNode("text", {x:node.x,y:node.y+5,"text-anchor":"middle","font-family":"system-ui, sans-serif","font-size":13,"font-weight":isEndpoint?600:400,fill:filled?"#fff":c}, node.word));
    svg.append(group);
  }
}

function download(blob, extension) {
  const url=URL.createObjectURL(blob), link=element("a");
  link.href=url;
  link.download=`linxicon-${replay.game.tl}-${replay.game.br}-${replay.frames[index].n}.${extension}`;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function exportBoard(format) {
  try {
    const clone=$("board").cloneNode(true);
    const width=1800, height=Math.round(width*clone.viewBox.baseVal.height/clone.viewBox.baseVal.width);
    clone.setAttribute("width", width); clone.setAttribute("height", height);
    const blob=new Blob([new XMLSerializer().serializeToString(clone)], {type:"image/svg+xml;charset=utf-8"});
    if (format === "svg") { download(blob,"svg"); return; }
    const url=URL.createObjectURL(blob);
    try {
      const img=new Image(); img.src=url;
      await img.decode();
      const canvas=document.createElement("canvas"); canvas.width=width; canvas.height=height;
      canvas.getContext("2d").drawImage(img,0,0);
      const png=await new Promise((resolve) => canvas.toBlob(resolve,"image/png"));
      if (!png) throw new Error("PNG export failed");
      download(png,"png");
    } finally { URL.revokeObjectURL(url); }
  } catch (error) { text("chain", `Export failed: ${error.message}`); }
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
$("export-svg").addEventListener("click", () => exportBoard("svg"));
$("export-png").addEventListener("click", () => exportBoard("png"));
refresh();
