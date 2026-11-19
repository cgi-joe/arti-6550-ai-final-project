"use strict";

// The control panel only starts operator commands and shows their output and
// today's status; the commands stay the source of truth.
let poll = null;

function showError(message) {
  text("error", message);
  $("error").hidden = !message;
}

function renderStatus(daily) {
  text("date", `${daily.date} (UTC)`);
  const pair = daily.pair;
  text("status-pair", pair ? `Recorded: #${pair.game_id} ${pair.tl} → ${pair.br}` : "Not recorded yet");
  $("status-pair").className = pair ? "ok" : "warn";
  if (!pair) {
    for (const id of ["status-human", "status-agents", "status-results"]) text(id, "—");
    return;
  }
  const human = daily.human;
  text("status-human", !human ? "Not started" : human.finished ? `Finished: ${statusName(human.status)} in ${human.placements} Placements`
    : `In progress: ${human.placements} Placements`);
  text("status-agents", daily.agents ? `${daily.agents_finished}/${daily.agents} finished` : "Not run yet");
  text("status-results", daily.human_done ? "Shown (human done)" : "Hidden until human done");
}

function renderJobs(jobs) {
  $("jobs-empty").hidden = jobs.length > 0;
  $("jobs").replaceChildren(...jobs.map((job) => {
    const box = element("details", undefined, "job");
    box.open = job === jobs[0];
    const state = job.running ? "running…" : job.exit_code === 0 ? "done" : `failed (exit ${job.exit_code})`;
    const summary = element("summary");
    summary.append(element("strong", job.name), element("span", ` · ${state} · ${new Date(job.started_at).toLocaleTimeString()}`, job.running ? "" : job.exit_code === 0 ? "ok" : "warn"));
    box.append(summary, element("pre", job.output || "(no output yet)"));
    return box;
  }));
  const running = jobs.some((job) => job.running);
  for (const button of document.querySelectorAll("[data-command]")) button.disabled = running;
  return running;
}

async function refresh() {
  try {
    const data = await api("/api/status");
    renderStatus(data.daily);
    const running = renderJobs(data.jobs);
    clearTimeout(poll);
    poll = setTimeout(refresh, running ? 1000 : 10000);
  } catch (error) {
    showError(error.message);
    poll = setTimeout(refresh, 10000);
  }
}

for (const button of document.querySelectorAll("[data-command]")) {
  button.addEventListener("click", async () => {
    showError("");
    try { await api("/api/commands", {name: button.dataset.command}); }
    catch (error) { showError(error.message); }
    await refresh();
  });
}
refresh();
