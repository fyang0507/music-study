// The page itself: which lanes to show, what should be audible, and drawing.
// Every change goes through render() (rebuild lanes) or refresh() (same lanes, new mute/solo state).
import { Engine } from "./engine.js";

const $ = s => document.querySelector(s);
const FAMILIES = { vocals: "Vocals", drums: "Drums", bass: "Bass", guitar: "Guitar", keys: "Piano and keys", strings: "Strings", winds: "Brass and winds", other: "Other" };
const colour = f => getComputedStyle(document.documentElement).getPropertyValue(`--${f}`).trim();
const clock = (s, d = 0) => { const t = Math.floor(s * 10 ** d + 1e-6) / 10 ** d; return `${Math.floor(t / 60)}:${(t % 60).toFixed(d).padStart(d ? 3 + d : 2, "0")}`; };
function el(tag, props = {}, ...kids) {
  const { aria = {}, ...rest } = props, n = Object.assign(document.createElement(tag), rest);
  for (const k in aria) n.setAttribute(`aria-${k}`, aria[k]);
  n.append(...kids.filter(k => k !== null && k !== undefined));
  return n;
}

const S = {
  song: null, view: "parts", stack: null, families: ["guitar"], split: new Set(["guitar", "other"]), showSilent: false,
  mute: new Set(), solo: new Set(), vol: {}, pick: null,      // pick: the one version playing in Compare
  original: false, loop: null, loopOn: false, zoomed: false, view0: 0, view1: 1, question: null,
};
let index, lanes = [], peaks = new Map(), opening = 0;
const engine = new Engine(showTransport);

// ---- which lanes, and what is audible ----
const stem = id => S.song.stems.find(s => s.id === id);
const visible = s => S.showSilent || !s.silent;
const quietest = s => [s.detail, s.silent ? "almost silent" : ""].filter(Boolean).join(", ");

function buildLanes() {
  const out = [], all = S.song.stems;
  if (S.view === "compare") {
    const pool = all.filter(s => S.families.includes(s.family) && visible(s));
    const labels = [...new Set([...(S.question?.labels ?? []).filter(x => pool.some(s => s.label === x)), ...pool.map(s => s.label)])];
    for (const label of labels) {
      out.push({ title: label });
      for (const s of pool.filter(x => x.label === label)) out.push({ stem: s, name: s.how, sub: [s.detail, s.silent ? "almost silent" : coverage(s)].filter(Boolean).join(", ") });
    }
    return out;
  }
  const mine = all.filter(s => s.stack === S.stack && visible(s)), focus = S.question?.focus;
  const tops = mine.filter(s => !s.parent).sort((a, b) => (b.part === focus) - (a.part === focus));   // what a check is about comes first
  for (const s of tops) {
    const kids = mine.filter(k => k.parent === s.part);
    const open = kids.length && S.split.has(s.part);
    out.push({ stem: s, name: s.label, sub: open && s.part === "guitar" ? "early split, mostly by stereo position" : open ? "" : quietest(s), group: open, kids, splittable: kids.length > 0 });
    if (open) for (const k of kids) out.push({ stem: k, name: k.label, sub: quietest(k), child: true, up: s.id });
  }
  return out;
}
const coverage = s => s.ranges[0][1] - s.ranges[0][0] < S.song.frames / S.song.sr * 0.95 ? `only ${s.ranges.map(([a, b]) => `${clock(a)}–${clock(b)}`).join(", ")}` : "whole song";
const players = () => lanes.filter(l => l.stem && !l.group);
function audible(l) {
  if (S.view === "compare") return S.pick === l.stem.id;
  const on = set => set.has(l.stem.id) || (l.up && set.has(l.up));
  return S.solo.size ? on(S.solo) : !on(S.mute);
}
function gains() {
  if (S.original && S.song.mix) return { [S.song.mix.id]: 1 };
  return Object.fromEntries(players().filter(audible).map(l => [l.stem.id, S.view === "compare" ? 1 : S.vol[l.stem.id] ?? 1]).filter(([, g]) => g > 0));
}
function refresh() {
  for (const l of lanes) if (l.node) {
    const on = l.group ? lanes.some(k => k.up === l.stem.id && audible(k)) : audible(l);
    l.node.classList.toggle("off", !on || S.original);
    l.node.classList.toggle("cue", !S.original && (S.view === "compare" ? on : S.solo.has(l.stem.id)));
    l.node.querySelector("[data-m]")?.setAttribute("aria-pressed", S.mute.has(l.stem.id));
    l.node.querySelector("[data-s]")?.setAttribute("aria-pressed", S.solo.has(l.stem.id));
    l.node.querySelector(".pick").setAttribute("aria-pressed", S.view === "compare" ? on : S.solo.has(l.stem.id));
  }
  renderCorner();
  engine.setGains(gains());
  draw(); showTransport();
}

// Top left of the lanes: how many parts there are, or the way back when some are silenced.
function renderCorner() {
  const n = players().length;
  if (S.view === "compare") $("#corner").textContent = `${n} versions, one plays at a time`;
  else if (S.solo.size || S.mute.size) $("#corner").replaceChildren(el("button", { id: "all", textContent: "Play all parts", title: "Clear every solo and mute (Esc)", onclick: playAll }));
  else $("#corner").textContent = `${n} parts, all playing`;
}

// ---- actions ----
function playAll() { S.solo.clear(); S.mute.clear(); S.original = false; refresh(); }
// Clicking a name means "let me hear just this"; clicking it again brings everything back.
function hearOnly(id, keep = false) {
  S.original = false;
  if (S.view === "compare") S.pick = id;
  else S.solo = !keep && S.solo.size === 1 && S.solo.has(id) ? new Set() : new Set([id]);
  refresh();
}
function flip(set, id) { S.original = false; set.has(id) ? set.delete(id) : set.add(id); refresh(); }
function step(d) {
  // In Compare, skip versions that have no audio here, so the arrow keys never land on silence.
  const t = engine.now() / S.song.sr;
  const list = players().filter(l => S.view === "parts" || S.pick === l.stem.id || l.stem.ranges.some(([a, b]) => t >= a && t < b));
  if (!list.length) return;
  const now = S.view === "compare" ? S.pick : S.solo.size === 1 ? [...S.solo][0] : null;
  const i = list.findIndex(l => l.stem.id === now);
  const to = list[i < 0 ? (d > 0 ? 0 : list.length - 1) : (i + d + list.length) % list.length];
  hearOnly(to.stem.id, true);
  to.node.scrollIntoView({ block: "nearest" });
}
function setLoop(a, b, on = true) {
  const len = S.song.frames / S.song.sr;
  S.loop = a === null ? null : { a: Math.max(0, a), b: Math.min(len, b) }; S.loopOn = !!S.loop && on;
  if (!S.loop) S.zoomed = false;
  sendLoop();
}
function sendLoop() {
  const sr = S.song.sr;
  engine.setLoop(S.loopOn ? { a: Math.round(S.loop.a * sr), b: Math.round(S.loop.b * sr) } : null);
  setView(); showTransport();
}
function setView() {
  const len = S.song.frames / S.song.sr;
  if (S.zoomed && S.loop) { const pad = (S.loop.b - S.loop.a) * 0.03; S.view0 = Math.max(0, S.loop.a - pad); S.view1 = Math.min(len, S.loop.b + pad); }
  else { S.view0 = 0; S.view1 = len; }
  drawRuler(); draw();
}
function goMoment(a, b) { S.zoomed = true; setLoop(a, b); engine.seek(a * S.song.sr); }
function seekTo(t) {
  if (S.loopOn && (t < S.loop.a || t >= S.loop.b)) { S.loopOn = false; sendLoop(); }
  engine.seek(t * S.song.sr); showTransport();
}
// Some versions were only made for a 40 s excerpt. Jump there instead of playing silence.
function goWhereItPlays(s) {
  const t = engine.now() / S.song.sr;
  if (!s.ranges.some(([a, b]) => t >= a && t < b)) goMoment(...s.ranges[0]);
}

// ---- building the page ----
function renderLibrary() {
  const now = S.song?.id;
  $("#library").replaceChildren(
    el("h2", { textContent: "Songs" }),
    ...index.songs.map(s => el("button", { className: "song", aria: { current: now === s.id && !S.question }, onclick: () => open(s.id) }, el("b", { textContent: s.title }), el("span", { textContent: s.artist }))),
    index.questions.length ? el("h2", { textContent: "Needs your ears" }) : "",
    ...index.questions.map(q => el("button", { className: "question", aria: { current: S.question?.id === q.id }, onclick: () => open(q.song, q) },
      el("b", { textContent: q.title }), el("span", { textContent: answered(q) }))));
}
function tabs(items, isOn, pick, label) {
  return el("div", { className: "tabs", role: "group", aria: { label } }, ...items.map(([id, text]) => el("button", { textContent: text, aria: { pressed: isOn(id) }, onclick: () => pick(id) })));
}
function renderHead() {
  const s = S.song, fams = Object.keys(FAMILIES).filter(f => s.stems.some(x => x.family === f && visible(x)));
  const views = s.stacks.length > 1 ? tabs([["parts", "Arrangement"], ["compare", "Compare versions"]], v => v === S.view, v => { S.view = v; S.question = null; S.original = false; renderLibrary(); render(); }, "View") : null;
  const rows = [el("h1", {}, s.title, el("small", { textContent: s.artist }))];
  if (S.question) rows.push(askBox(S.question));
  if (S.view === "parts") {
    rows.push(el("div", { className: "row" }, views, s.stacks.length > 1 ? tabs(s.stacks.map(k => [k.id, k.label]), k => k === S.stack, pickStack, "Separated with") : null));
    if (s.stacks.length > 1) rows.push(el("p", { className: "note", textContent: s.stacks.find(k => k.id === S.stack).note }));
  } else {
    rows.push(el("div", { className: "row" }, views, tabs(fams.map(f => [f, FAMILIES[f]]), f => S.families.includes(f), f => { S.families = [f]; S.pick = null; S.question = null; renderLibrary(); render(); }, "Instrument")));
    rows.push(el("p", { className: "note", textContent: "Each row is the same instrument taken out of the recording by a different method. Click a row, or use the up and down arrow keys, to switch without losing your place." }));
  }
  $("#head").replaceChildren(...rows);
}
function askBox(q) {
  const saved = index.verdicts[q.id] ?? { answers: {}, note: "" };
  const note = el("input", { value: saved.note, placeholder: "What did you notice? (optional)", aria: { label: "Note" } });
  const save = async answers => {
    try {
      const r = await fetch("/api/verdict", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: q.id, answers, note: note.value }) });
      if (!r.ok) throw new Error((await r.json()).error);
      index.verdicts = await r.json(); renderLibrary(); if (S.question === q) renderHead();
    } catch (e) { hint(`Your answer wasn't saved: ${e.message}`, true); }
  };
  note.onchange = () => save(saved.answers);
  return el("div", { id: "ask" }, ...q.asks.flatMap(a => [el("p", { textContent: a.ask }),
    el("div", { className: "row" }, ...a.answers.map(t => el("button", { textContent: t, aria: { pressed: saved.answers[a.id] === t }, onclick: () => save({ ...saved.answers, [a.id]: t }) })))]),
    note, q.note ? el("span", { className: "note", textContent: q.note }) : null);
}
function answered(q) {
  const n = Object.keys(index.verdicts[q.id]?.answers ?? {}).length, title = index.songs.find(s => s.id === q.song).title;
  return n === 0 ? title : n < q.asks.length ? `${title}, ${n} of ${q.asks.length} answered` : `${title}, answered`;
}
function pickStack(id) {
  S.stack = id; S.solo.clear(); S.mute.clear(); S.original = false; render();
  const first = players()[0]?.stem; if (first) goWhereItPlays(first);
}
function laneNode(l) {
  if (l.title) return el("div", { className: "part-title", textContent: l.title });
  const id = l.stem.id, cmp = S.view === "compare";
  const pick = el("button", { className: "pick", title: cmp ? l.name : `Hear only this. Click again to bring the others back.${l.stem.detail ? `\n${l.stem.detail}` : ""}\nMade by: ${l.stem.how}`, onclick: () => { hearOnly(id); if (cmp) goWhereItPlays(l.stem); } },
    el("b", { textContent: l.name }), l.sub ? el("span", { textContent: l.sub }) : null);
  const names = el("div", { className: "names" }, pick);
  if (l.splittable) names.append(el("button", { className: "split", textContent: l.group ? "Merge" : `Split in ${l.kids.length}`, onclick: () => { for (const x of [l.stem, ...l.kids]) { S.solo.delete(x.id); S.mute.delete(x.id); } S.split.has(l.stem.part) ? S.split.delete(l.stem.part) : S.split.add(l.stem.part); render(); } }));
  if (!cmp) {
    if (!l.group) names.append(el("input", { className: "vol", type: "range", min: 0, max: 1.5, step: 0.05, value: S.vol[id] ?? 1, title: "Volume. Double-click to reset.", aria: { label: `${l.name} volume` }, oninput: e => { S.vol[id] = +e.target.value; engine.setGains(gains()); }, ondblclick: e => { e.target.value = S.vol[id] = 1; engine.setGains(gains()); } }));
    const m = el("button", { className: "ms", textContent: "Mute", title: `Silence ${l.name}`, aria: { label: `Mute ${l.name}` }, onclick: () => flip(S.mute, id) }); m.dataset.m = "";
    const s = el("button", { className: "ms", textContent: "Solo", title: "Play only this part. Click again for all parts. Shift-click to add it to the parts already soloed.", aria: { label: `Solo ${l.name}` }, onclick: e => e.shiftKey ? flip(S.solo, id) : hearOnly(id) }); s.dataset.s = "";
    names.append(m, s);
  }
  const row = el("div", { className: `lane${l.group ? " group" : ""}${l.child ? " child" : ""}` }, names);
  row.style.setProperty("--c", `var(--${l.stem.family})`);
  if (!l.group) { l.canvas = el("canvas"); row.append(l.canvas); } else row.append(el("div"));
  return row;
}
function render() {
  lanes = buildLanes();
  if (S.view === "compare" && !players().some(l => l.stem.id === S.pick)) S.pick = players()[0]?.stem.id ?? null;
  for (const l of lanes) { const n = laneNode(l); if (l.stem) l.node = n; l.box = n; }
  const scope = S.view === "compare" ? S.song.stems.filter(s => S.families.includes(s.family)) : S.song.stems.filter(s => s.stack === S.stack);
  const quiet = scope.filter(s => s.silent).length;
  $("#lanes").replaceChildren(...lanes.map(l => l.box),
    quiet ? el("button", { className: "more", textContent: S.showSilent ? "Hide almost silent parts" : `Show ${quiet} almost silent part${quiet > 1 ? "s" : ""}`, onclick: () => { S.showSilent = !S.showSilent; render(); } }) : "");
  $("#marks").style.height = `${$("#lanes").offsetHeight + 46}px`;
  renderHead();
  engine.setStems([...players().map(l => l.stem), ...(S.song.mix ? [S.song.mix] : [])]);
  for (const l of players()) loadPeaks(l.stem.id);
  drawRuler(); refresh();
}
async function loadPeaks(id) {
  if (peaks.has(id)) return;
  peaks.set(id, null);
  try {
    const r = await fetch(`/api/peaks?id=${encodeURIComponent(id)}`);
    if (!r.ok) throw 0;
    peaks.set(id, new Uint8Array(await r.arrayBuffer())); draw();
  } catch { peaks.delete(id); }
}

// ---- drawing ----
function drawRuler() {
  const r = $("#ruler"), w = r.clientWidth, span = S.view1 - S.view0, x = t => (t - S.view0) / span * w;
  const every = [1, 2, 5, 10, 15, 30, 60, 120].find(s => s / span * w > 56) ?? 240, kids = [];
  for (let t = Math.ceil(S.view0 / every) * every; t < S.view1; t += every) { const i = el("i", {}, el("span", { textContent: clock(t) })); i.style.left = `${x(t)}px`; kids.push(i); }
  const marks = [...S.song.moments, ...S.song.sections];
  for (const [i, m] of marks.entries()) {   // the tint shows the range; the text may run on until the next one starts
    const a = Math.max(0, x(m.start)), b = Math.min(w, x(m.end)), room = Math.min(w, marks[i + 1] ? x(marks[i + 1].start) : w);
    if (b <= 0 || a >= w) continue;
    const n = el("button", { className: "moment", textContent: m.label, title: `Loop ${m.label}, ${clock(m.start)} to ${clock(m.end)}`, onclick: () => goMoment(m.start, m.end) });
    n.style.left = `${a}px`; n.style.maxWidth = `${Math.max(4, room - a - 4)}px`; n.style.minWidth = `${Math.max(4, b - a - 2)}px`; n.style.setProperty("--len", `${b - a - 2}px`); kids.push(n);
  }
  r.replaceChildren(...kids);
}
function draw() {
  const dpr = devicePixelRatio || 1;
  for (const l of lanes) {
    if (!l.canvas) continue;
    const c = l.canvas, w = Math.round(c.clientWidth * dpr), h = Math.round(c.clientHeight * dpr);
    if (!w) continue;
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    const g = c.getContext("2d"), p = peaks.get(l.stem.id); g.clearRect(0, 0, w, h);
    if (!p) continue;
    const on = audible(l) && !S.original, n = p.length / 2, per = (S.view1 - S.view0) / w * 100, mid = h / 2;
    for (const [k, alpha] of [[0, 0.32], [1, 1]]) {   // light: peaks, solid: average loudness
      g.globalAlpha = on ? alpha : alpha * 0.55; g.fillStyle = on ? colour(l.stem.family) : "#b4bfc8"; g.beginPath();
      for (let x = 0; x < w; x++) {
        const from = S.view0 * 100 + x * per; let i = Math.floor(from), top = 0;
        const to = Math.min(n, Math.max(i + 1, Math.floor(from + per)));
        for (i = Math.max(0, i); i < to; i++) if (p[i * 2 + k] > top) top = p[i * 2 + k];
        if (top > 2) { const y = top / 255 * mid * 0.94; g.rect(x, mid - y, 1, y * 2); }
      }
      g.fill();
    }
  }
}
function frame() {
  requestAnimationFrame(frame);
  if (!S.song) return;
  const t = engine.now() / S.song.sr, w = $("#ruler").clientWidth, x = s => (s - S.view0) / (S.view1 - S.view0) * w;
  $("#now").textContent = clock(t, 1);
  if (S.zoomed && !drag && (t < S.view0 || t > S.view1)) {   // playing past the edge of a zoomed view: turn the page
    const span = S.view1 - S.view0, len = S.song.frames / S.song.sr;
    S.view0 = Math.max(0, Math.min(t, len - span)); S.view1 = S.view0 + span; drawRuler(); draw();
  }
  $("#playhead").style.transform = `translateX(${x(t)}px)`;
  const m = $("#loop-mark"), lp = drag?.b !== undefined ? { a: Math.min(drag.a, drag.b), b: Math.max(drag.a, drag.b) } : S.loop;
  m.style.display = lp ? "block" : "none";
  if (lp) { m.style.left = `${x(lp.a)}px`; m.style.width = `${x(lp.b) - x(lp.a)}px`; m.classList.toggle("off", !S.loopOn && !drag); }
}
function hint(text, bad = false) { $("#hint").textContent = text; $("#hint").classList.toggle("bad", bad); }
function showTransport() {
  if (!S.song) return;
  $("#play").classList.toggle("on", engine.playing); $("#play").setAttribute("aria-label", engine.playing ? "Pause" : "Play");
  $("#total").textContent = `of ${clock(S.song.frames / S.song.sr)}`;
  const set = (id, on, can) => { $(id).setAttribute("aria-pressed", on); $(id).disabled = !can; };
  set("#original", S.original, !!S.song.mix); set("#loop", S.loopOn, !!S.loop); set("#zoom", S.zoomed, !!S.loop);
  if (engine.error) hint(engine.error, true);
  else hint("Space plays, ↑ ↓ solos the next part, Esc plays all, O is the original, drag to loop");
}

// ---- input ----
const toggles = {
  play: () => engine.playing ? engine.pause() : engine.play().catch(e => { engine.pause(); hint(`Can't start audio: ${e.message}`, true); }),
  original: () => { if (S.song.mix) { S.original = !S.original; refresh(); } },
  loop: () => { if (S.loop) { S.loopOn = !S.loopOn; if (S.loopOn) { const t = engine.now() / S.song.sr; if (t < S.loop.a || t >= S.loop.b) engine.seek(S.loop.a * S.song.sr); } sendLoop(); } },
  zoom: () => { if (S.loop) { S.zoomed = !S.zoomed; setView(); showTransport(); } },
};
for (const k in toggles) $(`#${k}`).onclick = toggles[k];
$("#speed input").oninput = e => { $("#speed output").textContent = `${(+e.target.value).toFixed(2)}×`; engine.setRate(+e.target.value); };
addEventListener("keydown", e => {
  if (!S.song || e.metaKey || e.ctrlKey || e.altKey || e.target.matches("input:not([type=range]), textarea")) return;
  const t = engine.now() / S.song.sr, slider = e.target.matches("input");
  const act = { " ": toggles.play, o: toggles.original, l: toggles.loop, z: toggles.zoom, Escape: playAll,
    ...(slider ? {} : { ArrowUp: () => step(-1), ArrowDown: () => step(1), ArrowLeft: () => seekTo(Math.max(0, t - 5)), ArrowRight: () => seekTo(t + 5) }) }[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (act) { e.preventDefault(); act(); }
});
// Space must always mean play, even when a button was just clicked.
addEventListener("keyup", e => { if (e.key === " " && e.target.matches("button")) e.preventDefault(); });

// Click the timeline to move there, drag across it to highlight a loop.
let drag = null;
const timeAt = e => { const r = $("#ruler").getBoundingClientRect(); return S.view0 + Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * (S.view1 - S.view0); };
$("#score").addEventListener("pointerdown", e => { if (e.button === 0 && e.target.closest("canvas, #ruler") && !e.target.closest(".moment")) { drag = { a: timeAt(e), x: e.clientX }; e.preventDefault(); document.activeElement?.blur(); } });
addEventListener("pointermove", e => { if (drag && (drag.b !== undefined || Math.abs(e.clientX - drag.x) > 5)) drag.b = timeAt(e); });
addEventListener("pointercancel", () => { drag = null; });
addEventListener("pointerup", () => {
  if (!drag) return;
  const { a, b } = drag; drag = null;
  if (b === undefined || Math.abs(b - a) < 0.25) return seekTo(a);
  const from = Math.min(a, b); setLoop(from, Math.max(a, b)); engine.seek(from * S.song.sr);
});
new ResizeObserver(() => { if (S.song) { drawRuler(); draw(); $("#marks").style.height = `${$("#lanes").offsetHeight + 46}px`; } }).observe($("#score"));

// ---- start ----
async function open(id, question = null) {
  const turn = ++opening;
  if (S.song?.id !== id) {
    engine.pause();
    const title = index.songs.find(s => s.id === id).title;
    $("#head").replaceChildren(el("h1", { textContent: title })); $("#lanes").replaceChildren(el("p", { className: "wait", textContent: "Reading the separated parts. The first time takes a few seconds." }));
    lanes = []; S.song = null;
    try {
      const r = await fetch(`/api/song?id=${encodeURIComponent(id)}`), d = await r.json();
      if (turn !== opening) return;
      if (!r.ok) throw new Error(d.error);
      S.song = d;
    } catch (e) { if (turn === opening) $("#lanes").replaceChildren(el("p", { className: "wait", textContent: `Couldn't open ${title}: ${e.message}` })); return; }
    engine.setSong(S.song); peaks = new Map();
    Object.assign(S, { stack: S.song.stacks[0].id, view: "parts", pick: null, vol: {}, loop: null, loopOn: false, zoomed: false });
    S.solo.clear(); S.mute.clear();
  }
  if (S.question && !question) { S.view = "parts"; S.solo.clear(); }   // leaving a check for the song itself
  S.question = question; S.original = false;
  if (question?.view === "compare") Object.assign(S, { view: "compare", families: question.families, pick: question.start });
  if (question?.view === "parts") {
    const top = S.song.stems.find(s => s.part === question.focus && s.stack === "rec" && !s.parent);
    S.view = "parts"; S.stack = "rec"; S.split.add(question.focus); S.mute.clear(); S.solo = new Set([top.id]);
  }
  renderLibrary(); render(); setView();
  if (question) { goMoment(...question.span); $("#score").scrollTop = 0; }
}
window.player = { S, engine };  // handy in the browser console
try {
  const r = await fetch("/api/songs"); index = await r.json();
  await open(index.songs[0].id);
} catch (e) { $("#head").replaceChildren(el("h1", { textContent: "Music study" })); $("#lanes").replaceChildren(el("p", { className: "wait", textContent: `The song list didn't load: ${e.message}` })); }
frame();
