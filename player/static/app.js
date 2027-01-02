// The page itself: which lanes to show, what should be audible, and drawing.
// Every change goes through render() (rebuild lanes) or refresh() (same lanes, new mute/solo state).
import { Engine } from "./engine.js";

const $ = s => document.querySelector(s);
const FAMILIES = { vocals: "Vocals", drums: "Drums", bass: "Bass", guitar: "Guitars", keys: "Piano and keys", strings: "Strings", winds: "Brass and winds", other: "Other" };
const colour = f => getComputedStyle(document.documentElement).getPropertyValue(`--${f}`).trim();
const clock = (s, d = 0) => { const t = Math.floor(s * 10 ** d + 1e-6) / 10 ** d; return `${Math.floor(t / 60)}:${(t % 60).toFixed(d).padStart(d ? 3 + d : 2, "0")}`; };
function el(tag, props = {}, ...kids) {
  const { aria = {}, ...rest } = props, n = Object.assign(document.createElement(tag), rest);
  for (const k in aria) n.setAttribute(`aria-${k}`, aria[k]);
  n.append(...kids.filter(k => k !== null && k !== undefined));
  return n;
}

const S = {
  song: null, view: "parts", stack: null, families: ["guitar"], showSilent: false,
  off: new Set(), offGroups: new Set(), vol: {},   // what is silenced: single tracks (by id) and whole groups (by key)
  closed: new Set(["drums"]), at: null,            // groups folded up, and the group the arrow keys work in
  pick: null,                                      // the one version playing in Compare
  moreVersions: false,
  original: false, loop: null, loopOn: false, view0: 0, view1: 1, question: null,
};
let index, groups = [], lanes = [], peaks = new Map(), opening = 0;
const engine = new Engine(showTransport);

// ---- which lanes, and what is audible ----
const stem = id => S.song.stems.find(s => s.id === id);
const visible = s => S.showSilent || !s.silent;
// How many guitars a row holds: "1 guitar" when sure, "2+ guitars" for at least two, "up to 3+ guitars" when it varies.
const guitars = n => `${n} guitar${n === "1" ? "" : "s"}`;
const COUNT_HELP = "1+ guitars means at least one, so there may be more. 2+ is only used where two stereo positions play different notes.";
function howMany(s) {
  const all = (s.counts ?? []).map(c => c[2]), top = Math.max(...all.map(n => parseInt(n)));
  if (!all.length) return "";
  return `${all.every(n => parseInt(n) === top) ? "" : "up to "}${guitars(`${top}${all.includes(`${top}+`) ? "+" : ""}`)}`;
}
// "Other guitars (blended)" becomes a name and a second line, so the part in brackets is never cut off.
const nameOf = s => s.label.replace(/ \(.*\)$/, "");
const subOf = s => [howMany(s), s.label.match(/ \((.*)\)$/)?.[1] ?? s.detail.split(/[.;]/)[0], s.silent ? "almost silent" : ""].filter(Boolean).join(", ");
const leftover = s => s.label.includes("leftover");

// Tracks are grouped by instrument family, which comes with the data, so a new stem lands in its group by itself.
// A group is { key, name, tracks }, a track { stem, key, name, sub }. Where a track was split further, its parts are used.
// The view is "parts" (one separation), "check" (the same, with the groups a question is about first)
// or "compare" (one group holds versions of the same instrument, of which one plays at a time).
function buildGroups() {
  const from = S.view === "parts" ? S.stack : "rec", all = S.song.stems.filter(s => s.stack === from);
  let stems = all.filter(s => visible(s) && !all.some(k => k.parent === s.part)), first = [];
  if (S.view === "check") {
    const asked = S.question.tracks.map(stem);
    first = asked.map(s => s.family);
    if (asked.some(s => !stems.includes(s))) stems = [...asked, ...stems.filter(s => !first.includes(s.family))];
  }
  if (S.view === "compare") { first = S.families; stems = stems.filter(s => !first.includes(s.family)); }
  const track = s => ({ stem: s, key: s.family, name: nameOf(s), sub: subOf(s) });
  const out = Object.keys(FAMILIES).map(key => ({ key, name: FAMILIES[key], tracks: stems.filter(s => s.family === key).sort((a, b) => leftover(a) - leftover(b)).map(track) }));
  if (S.view === "compare") out.find(g => g.key === first[0]).tracks = versionTracks();
  return out.filter(g => g.tracks.length).sort((a, b) => first.includes(b.key) - first.includes(a.key));
}
function versionTracks() {
  const shown = versions().filter(s => S.moreVersions || worthHearing(s)), list = shown.length ? shown : versions();
  return [...new Set(list.map(s => s.label))].flatMap(label => list.filter(x => x.label === label).sort((a, b) => (b.stack === "rec") - (a.stack === "rec"))
    .map(s => ({ stem: s, key: s.family, version: true, label, name: s.how, sub: [s.stack === "rec" ? "recommended" : "", s.silent ? "almost silent" : coverage(s)].filter(Boolean).join(", ") })));
}
// The rows on screen: a group of one is a single row, a folded group hides its tracks (they keep playing).
function buildLanes() {
  return groups.flatMap(g => {
    const many = g.tracks.length > 1 || g.tracks[0].version, shut = many && S.closed.has(g.key);
    const head = { group: g, key: g.key, many, shut, name: many ? g.name : g.tracks[0].name, sub: many ? "" : g.tracks[0].sub, stems: many && !shut ? [] : g.tracks.map(t => t.stem), counts: many ? [] : g.tracks[0].stem.counts };
    if (!many || shut) return [head];
    const titles = new Set(g.tracks.map(t => t.label)).size > 1, rows = g.tracks.map(t => ({ ...t, track: t, stems: [t.stem], counts: t.stem.counts }));
    return [head, ...rows.flatMap((r, i) => titles && r.label !== rows[i - 1]?.label ? [{ title: r.label }, r] : [r])];
  });
}
const versions = () => S.song.stems.filter(s => S.families.includes(s.family) && visible(s));
// By default Compare lists our recommended tracks and whole-song alternatives to them. The rest are experiments.
function worthHearing(s) {
  if (s.stack === "rec" && !/^guitar_/.test(s.part)) return !leftover(s);
  if (/^guitar_/.test(s.part)) return false;   // one of several guitars, not a version of the whole
  return s.stack && coverage(s) === "whole song" && S.song.stems.some(r => r.stack === "rec" && r.label === s.label && !r.silent);
}
const coverage = s => s.ranges[0][1] - s.ranges[0][0] < S.song.frames / S.song.sr * 0.95 ? `only ${s.ranges.map(([a, b]) => `${clock(a)}–${clock(b)}`).join(", ")}` : "whole song";
const tracks = () => groups.flatMap(g => g.tracks);
const groupOf = t => groups.find(g => g.key === t.key);
const own = t => t.version ? S.pick === t.stem.id : !S.off.has(t.stem.id);   // on, as far as the track itself goes
const audible = t => !S.offGroups.has(t.key) && own(t);
const sounding = g => g.tracks.some(audible);
const soloTrack = t => groupOf(t).tracks.length > 1 && !t.version && groupOf(t).tracks.every(k => audible(k) === (k === t));
const soloGroup = g => groups.length > 1 && groups.every(k => sounding(k) === (k === g));
function gains() {
  if (S.original && S.song.mix) return { [S.song.mix.id]: 1 };
  return Object.fromEntries(tracks().filter(audible).map(t => [t.stem.id, (S.vol[t.stem.id] ?? 1) * (S.vol[t.key] ?? 1)]).filter(([, g]) => g > 0));
}
function refresh() {
  for (const l of lanes) if (l.node) {
    const on = l.group ? sounding(l.group) : audible(l.track), silenced = l.group ? !on : !own(l.track), alone = l.group ? soloGroup(l.group) : soloTrack(l.track);
    const mute = l.node.querySelector("[data-m]");
    l.on = on && !S.original;
    l.node.classList.toggle("off", !l.on);
    l.node.classList.toggle("cue", l.on && (alone || !!l.version));
    if (mute) { mute.setAttribute("aria-pressed", silenced); mute.textContent = silenced ? "Muted" : "Mute"; }
    l.node.querySelector("[data-s]")?.setAttribute("aria-pressed", alone);
    if (!l.many) l.node.querySelector(".pick").setAttribute("aria-pressed", on);
  }
  const quiet = S.offGroups.size || S.off.size;
  $("#corner").replaceChildren(quiet ? el("button", { id: "all", textContent: "Play everything", title: "Turn every group and track back on (Esc)", onclick: playAll }) : "Everything is playing");
  engine.setGains(gains());
  draw(); showTransport();
}

// ---- actions ----
// One rule at both levels: Mute silences the row itself, Solo silences the others next to it.
// For a group those are the other groups. For a track they are the other tracks in its group; other groups stay as they are.
const touch = key => { S.original = false; S.at = key; };
function wake(g) { S.offGroups.delete(g.key); if (!g.tracks.some(own)) for (const t of g.tracks) S.off.delete(t.stem.id); }
function playAll() { S.off.clear(); S.offGroups.clear(); S.original = false; refresh(); }
function toggleSoloGroup(g) {
  touch(g.key);
  if (soloGroup(g)) S.offGroups.clear();
  else { S.offGroups = new Set(groups.filter(k => k !== g).map(k => k.key)); wake(g); }
  refresh();
}
function toggleSoloTrack(t, again = true) {
  touch(t.key);
  const back = again && soloTrack(t);
  for (const k of groupOf(t).tracks) back || k === t ? S.off.delete(k.stem.id) : S.off.add(k.stem.id);
  S.offGroups.delete(t.key); refresh();
}
function toggleMuteGroup(g) { touch(g.key); sounding(g) ? S.offGroups.add(g.key) : wake(g); refresh(); }
function toggleMuteTrack(t) { touch(t.key); if (own(t)) S.off.add(t.stem.id); else { S.off.delete(t.stem.id); S.offGroups.delete(t.key); } refresh(); }
// Clicking a track's name: hear only this one, out of everything. Clicking it again brings everything back.
function hearOnly(t) {
  const was = !S.original && tracks().every(k => audible(k) === (k.stem.id === t.stem.id));
  if (was) return playAll();
  S.offGroups = new Set(groups.filter(k => k.key !== t.key).map(k => k.key)); toggleSoloTrack(t, false);
}
function pickVersion(t) { touch(t.key); S.pick = t.stem.id; S.offGroups.delete(t.key); refresh(); }
function fold(g) { S.closed.has(g.key) ? S.closed.delete(g.key) : S.closed.add(g.key); S.at = g.key; render(); }
// Arrow keys: solo the next track in the group you last used. The other groups stay as they are.
const arrowGroup = () => { const many = groups.filter(g => g.tracks.length > 1); return many.find(g => g.key === S.at) ?? many[0]; };
function step(d) {
  const g = arrowGroup(), now = engine.now() / S.song.sr;
  if (!g) return;
  const list = g.tracks.filter(t => own(t) || t.stem.ranges.some(([a, b]) => now >= a && now < b));   // skip versions with no audio here
  const on = list.filter(audible), i = on.length === 1 ? list.indexOf(on[0]) : -1;
  const to = list[i < 0 ? (d > 0 ? 0 : list.length - 1) : (i + d + list.length) % list.length];
  if (S.closed.has(g.key)) fold(g);
  to.version ? pickVersion(to) : toggleSoloTrack(to, false);
  lanes.find(l => l.track?.stem.id === to.stem.id)?.node.scrollIntoView({ block: "nearest" });
}
const length = () => S.song.frames / S.song.sr;
const SHORTEST = 0.2;   // seconds, for a loop
function setLoop(a, b, on = true) {
  S.loop = a === null ? null : { a: Math.max(0, Math.min(a, length() - SHORTEST)), b: Math.min(length(), b) }; S.loopOn = !!S.loop && on;
  sendLoop();
}
function sendLoop() {
  const sr = S.song.sr;
  engine.setLoop(S.loopOn ? { a: Math.round(S.loop.a * sr), b: Math.round(S.loop.b * sr) } : null);
  showTransport();
}
// Change the loop without jumping, unless the playhead ends up outside it.
function editLoop(a, b) {
  a = Math.max(0, Math.min(a, length() - SHORTEST)); setLoop(a, Math.max(a + SHORTEST, b));
  const t = engine.now() / S.song.sr;
  if (t < S.loop.a || t >= S.loop.b) engine.seek(S.loop.a * S.song.sr);
}
// Start a loop of this many seconds where the current one starts, or at the playhead.
function loopFor(seconds) {
  const a = Math.min(S.loop ? S.loop.a : engine.now() / S.song.sr, Math.max(0, length() - seconds)); editLoop(a, a + seconds);
  if (S.loop.a < S.view0 || S.loop.b > S.view1) zoomToLoop();
}

// What the timeline shows. It follows the playhead, unless you moved the view away from it.
let follow = true;
function setView(a, b) {
  const len = length(), span = Math.min(len, Math.max(2, b - a));
  S.view0 = Math.max(0, Math.min(a, len - span)); S.view1 = S.view0 + span;
  const t = engine.now() / S.song.sr; follow = t >= S.view0 && t <= S.view1;
  drawRuler(); draw(); showTransport();
}
const zoomed = () => S.view1 - S.view0 < length() - 0.01;
const wholeSong = () => setView(0, length());
function zoomToLoop() { const pad = (S.loop.b - S.loop.a) * 0.03; setView(S.loop.a - pad, S.loop.b + pad); }
function zoomBy(factor, at) {   // at: the second that stays put, normally the playhead
  const t = engine.now() / S.song.sr, span = S.view1 - S.view0;
  at ??= t >= S.view0 && t <= S.view1 ? t : (S.view0 + S.view1) / 2;
  const next = Math.min(length(), Math.max(2, span * factor)), a = at - (at - S.view0) * next / span;
  setView(a, a + next);
}
function goMoment(a, b) { setLoop(a, b); engine.seek(a * S.song.sr); zoomToLoop(); }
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
function setViewKind(v) {
  const changed = v !== S.view; S.view = v; S.question = null; S.original = false;
  if (changed) { S.off.clear(); S.offGroups.clear(); S.at = null; }
  renderLibrary(); render();
  if (changed && v === "compare") toggleSoloGroup(groups[0]);
}
function renderHead() {
  const s = S.song, fams = Object.keys(FAMILIES).filter(f => s.stems.some(x => x.family === f && visible(x)));
  const views = s.stacks.length > 1 ? tabs([["parts", "Arrangement"], ["compare", "Compare versions"]], v => v === S.view, setViewKind, "View") : null;
  const rows = [el("h1", {}, s.title, el("small", { textContent: s.artist }))];
  if (S.view === "check") rows.push(askBox(S.question));
  else if (S.view === "parts") {
    rows.push(el("div", { className: "row" }, views, s.stacks.length > 1 ? tabs(s.stacks.map(k => [k.id, k.label]), k => k === S.stack, pickStack, "Separated with") : null));
    if (s.stacks.length > 1) rows.push(el("p", { className: "note", textContent: s.stacks.find(k => k.id === S.stack).note }));
  } else {
    rows.push(el("div", { className: "row" }, views, tabs(fams.map(f => [f, FAMILIES[f]]), f => S.families.includes(f), f => { const only = soloGroup(groups[0]); S.families = [f]; S.pick = null; S.moreVersions = false; S.at = f; S.offGroups.delete(f); render(); if (only && !soloGroup(groups[0])) toggleSoloGroup(groups[0]); }, "Instrument")));
    rows.push(el("p", { className: "note", textContent: "The same instrument, separated by different methods. Start with the recommended one. Click a row, or press the up and down arrow keys, to switch without losing your place." }));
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
  S.stack = id; S.off.clear(); S.offGroups.clear(); S.original = false; render();
  const first = tracks()[0]?.stem; if (first) goWhereItPlays(first);
}
function laneNode(l) {
  if (l.title) return el("div", { className: "part-title", textContent: l.title });
  const g = l.group, t = l.track ?? (l.many ? null : g.tracks[0]), s = t?.stem, id = l.track ? s.id : l.key;
  const about = s ? [s.detail, `Made by: ${s.how}`, l.counts?.length ? COUNT_HELP : ""].filter(Boolean).join("\n") : "";
  const pick = l.many
    ? el("button", { className: "pick", title: [l.shut ? "Show the tracks" : "Hide the tracks. They keep playing.", l.key === "guitar" && S.view !== "compare" ? S.song.guitar_split ?? "" : ""].filter(Boolean).join("\n"), aria: { expanded: !l.shut }, onclick: () => fold(g) })
    : el("button", { className: "pick", title: `${l.version ? "Play this version." : "Hear only this. Click again to bring everything back."}\n${about}`, onclick: () => { if (l.version) { pickVersion(t); goWhereItPlays(s); } else hearOnly(t); } });
  pick.append(el("b", { textContent: l.name }), l.many ? el("span", { textContent: l.key === S.families[0] && S.view === "compare" ? "one at a time" : `${g.tracks.length} tracks` }) : l.sub ? el("span", { textContent: l.sub }) : "");
  const names = el("div", { className: "names" }, pick);
  if (!l.version) {
    const near = g ? "the other groups" : `the other tracks in ${groupOf(t).name}`;
    const level = v => { S.vol[id] = v; engine.setGains(gains()); };
    const m = el("button", { className: "ms", textContent: "Mute", title: `Turn ${l.name} off or on`, aria: { label: `Mute ${l.name}` }, onclick: () => g ? toggleMuteGroup(g) : toggleMuteTrack(t) }); m.dataset.m = "";
    const o = el("button", { className: "ms", textContent: "Solo", title: `Silence ${near}. Click again to bring them back.${g ? "" : " Other groups stay as they are."}`, aria: { label: `Solo ${l.name}` }, onclick: () => g ? toggleSoloGroup(g) : toggleSoloTrack(t) }); o.dataset.s = "";
    names.append(el("input", { className: "vol", type: "range", min: 0, max: 1.5, step: 0.05, value: S.vol[id] ?? 1, title: "Volume. Double-click to reset.", aria: { label: `${l.name} volume` }, oninput: e => level(+e.target.value), ondblclick: e => { e.target.value = 1; level(1); } }), m, o);
  }
  const row = el("div", { className: `lane${l.many ? " group" : ""}${l.shut ? " shut" : ""}${l.track ? " child" : ""}` }, names);
  row.style.setProperty("--c", `var(--${l.key})`);
  if (l.stems.length) { l.canvas = el("canvas", { title: l.counts?.length ? COUNT_HELP : "" }); row.append(l.canvas); } else row.append(el("div"));
  return row;
}
function render() {
  groups = buildGroups();
  if (S.view === "compare" && !groups[0].tracks.some(t => t.stem.id === S.pick)) S.pick = groups[0].tracks[0].stem.id;
  lanes = buildLanes();
  for (const l of lanes) { l.box = laneNode(l); if (!l.title) l.node = l.box; }
  const quiet = S.view === "parts" ? S.song.stems.filter(s => s.stack === S.stack && s.silent).length : 0;
  const extra = S.view === "compare" && versions().some(worthHearing) ? versions().length - versions().filter(worthHearing).length : 0;
  const more = (text, act) => el("button", { className: "more", textContent: text, onclick: () => { act(); render(); } });
  const boxes = lanes.map(l => l.box);
  if (extra && !lanes[0].shut) boxes.splice(lanes.findLastIndex(l => l.version) + 1, 0, more(S.moreVersions ? "Show only the main versions" : `Show ${extra} more experiment${extra > 1 ? "s" : ""}`, () => { S.moreVersions = !S.moreVersions; }));
  if (quiet) boxes.push(more(S.showSilent ? "Hide almost silent tracks" : `Show ${quiet} almost silent track${quiet > 1 ? "s" : ""}`, () => { S.showSilent = !S.showSilent; }));
  $("#lanes").replaceChildren(...boxes);
  $("#marks").style.height = `${$("#lanes").offsetHeight + 46}px`;
  renderHead();
  engine.setStems([...tracks().map(t => t.stem), ...(S.song.mix ? [S.song.mix] : [])]);
  for (const t of tracks()) loadPeaks(t.stem.id);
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
  const every = [0.1, 0.2, 0.5, 1, 2, 5, 10, 15, 30, 60, 120].find(s => s / span * w > 56) ?? 240, kids = [];
  for (let k = Math.ceil(S.view0 / every); k * every < S.view1; k++) { const t = k * every; const i = el("i", {}, el("span", { textContent: clock(t, every < 1 ? 1 : 0) })); i.style.left = `${x(t)}px`; kids.push(i); }
  const marks = [...S.song.moments, ...S.song.sections];
  for (const [i, m] of marks.entries()) {   // the tint shows the range; the text may run on until the next one starts
    const a = Math.max(0, x(m.start)), b = Math.min(w, x(m.end)), room = Math.min(w, marks[i + 1] ? x(marks[i + 1].start) : w);
    if (b <= 0 || a >= w) continue;
    const n = el("button", { className: "moment", textContent: m.label, title: `Loop ${m.label}, ${clock(m.start)} to ${clock(m.end)}`, onclick: () => goMoment(m.start, m.end) });
    n.style.left = `${a}px`; n.style.maxWidth = `${Math.max(4, room - a - 4)}px`; n.style.minWidth = `${Math.max(4, b - a - 2)}px`; n.style.setProperty("--len", `${b - a - 2}px`); kids.push(n);
  }
  r.replaceChildren(...kids, edges.a, edges.b);
}
const merged = new Map();
function peaksOf(stems) {   // a folded group shows the loudest of its tracks at each moment
  const all = stems.map(s => peaks.get(s.id)).filter(Boolean);
  if (stems.length < 2) return all[0];
  const key = stems.map(s => s.id).join() + all.length;
  if (!merged.has(key)) {
    const out = new Uint8Array(Math.max(0, ...all.map(p => p.length)));
    for (const p of all) for (let i = 0; i < p.length; i++) if (p[i] > out[i]) out[i] = p[i];
    merged.set(key, out);
  }
  return merged.get(key);
}
function draw() {
  const dpr = devicePixelRatio || 1;
  for (const l of lanes) {
    if (!l.canvas) continue;
    const c = l.canvas, w = Math.round(c.clientWidth * dpr), h = Math.round(c.clientHeight * dpr);
    if (!w) continue;
    if (c.width !== w || c.height !== h) { c.width = w; c.height = h; }
    const g = c.getContext("2d"), p = peaksOf(l.stems); g.clearRect(0, 0, w, h);
    if (!p) continue;
    const on = l.on, n = p.length / 2, per = (S.view1 - S.view0) / w * 100;
    const top0 = l.counts?.length ? 13 * dpr : 0, half = (h - top0) / 2, mid = top0 + half;   // room for the guitar counts
    for (const [k, alpha] of [[0, 0.32], [1, 1]]) {   // light: peaks, solid: average loudness
      g.globalAlpha = on ? alpha : alpha * 0.55; g.fillStyle = on ? colour(l.key) : "#b4bfc8"; g.beginPath();
      for (let x = 0; x < w; x++) {
        const from = S.view0 * 100 + x * per; let i = Math.floor(from), top = 0;
        const to = Math.min(n, Math.max(i + 1, Math.floor(from + per)));
        for (i = Math.max(0, i); i < to; i++) if (p[i * 2 + k] > top) top = p[i * 2 + k];
        if (top > 2) { const y = top / 255 * half * 0.94; g.rect(x, mid - y, 1, y * 2); }
      }
      g.fill();
    }
    g.globalAlpha = on ? 1 : 0.6; g.fillStyle = "#1b2433"; g.font = `600 ${11 * dpr}px "Avenir Next", "PingFang SC", sans-serif`; g.textBaseline = "top";
    for (const [a, b, n] of l.counts ?? []) {   // the count stays readable while its section is partly off screen
      const x0 = Math.max(0, (a - S.view0) / (S.view1 - S.view0) * w), x1 = Math.min(w, (b - S.view0) / (S.view1 - S.view0) * w);
      const text = [guitars(n), n].find(t => g.measureText(t).width + 8 * dpr < x1 - x0);
      if (!text) continue;
      g.fillRect(x0, dpr, dpr, 11 * dpr); g.fillText(text, x0 + 4 * dpr, 1.5 * dpr);
    }
  }
}
function frame() {
  requestAnimationFrame(frame);
  if (!S.song) return;
  const t = engine.now() / S.song.sr, w = $("#ruler").clientWidth, x = s => (s - S.view0) / (S.view1 - S.view0) * w;
  $("#now").textContent = clock(t, 1);
  if (t >= S.view0 && t <= S.view1) follow = true;
  else if (follow && !drag) setView(t, t + S.view1 - S.view0);   // playing past the edge of a zoomed view: turn the page
  $("#playhead").style.transform = `translateX(${x(t)}px)`;
  const m = $("#loop-mark"), lp = drag?.b !== undefined ? { a: Math.min(drag.a, drag.b), b: Math.max(drag.a, drag.b) } : S.loop;
  m.style.display = lp ? "block" : "none";
  if (lp) { m.style.left = `${x(lp.a)}px`; m.style.width = `${x(lp.b) - x(lp.a)}px`; m.classList.toggle("off", !S.loopOn && !drag); }
  for (const k of ["a", "b"]) { edges[k].hidden = !S.loop || drag?.b !== undefined; if (S.loop) edges[k].style.left = `${x(S.loop[k])}px`; }
  const pct = s => `${s / length() * 100}%`, put = (n, a, b) => { n.style.left = pct(a); n.style.width = pct(b - a); };
  put($("#window"), S.view0, S.view1); $("#here").style.left = pct(t);
  $("#mini-loop").hidden = !S.loop; if (S.loop) put($("#mini-loop"), S.loop.a, S.loop.b);
}
function hint(text, bad = false) { $("#hint").textContent = text; $("#hint").classList.toggle("bad", bad); }
function showTransport() {
  if (!S.song) return;
  $("#play").classList.toggle("on", engine.playing); $("#play").setAttribute("aria-label", engine.playing ? "Pause" : "Play");
  $("#total").textContent = `of ${clock(S.song.frames / S.song.sr)}`;
  const set = (id, on, can) => { $(id).setAttribute("aria-pressed", on); $(id).disabled = !can; };
  set("#original", S.original, !!S.song.mix); set("#loop", S.loopOn, !!S.loop);
  $("#zoom").disabled = !S.loop; $("#whole").disabled = $("#out").disabled = !zoomed(); $("#in").disabled = S.view1 - S.view0 <= 2.001;
  for (const k of ["a", "b"]) { const f = $(`#from-${k}`); f.disabled = !S.loop; if (f !== document.activeElement) f.value = S.loop ? clock(S.loop[k], 1) : ""; }
  for (const n of document.querySelectorAll("[data-nudge]")) n.disabled = !S.loop;
  for (const n of document.querySelectorAll("[data-len]")) n.setAttribute("aria-pressed", !!S.loop && Math.abs(S.loop.b - S.loop.a - n.dataset.len) < 0.05);
  $("#length").textContent = S.loop ? `${(S.loop.b - S.loop.a).toFixed(1)} s` : "Drag across the timeline, or pick a length";
  const span = S.question?.span, moved = span && S.loop && (Math.abs(S.loop.a - span[0]) > 0.05 || Math.abs(S.loop.b - span[1]) > 0.05);
  $("#reset").hidden = !moved; if (moved) $("#reset").textContent = `Back to ${clock(span[0])} to ${clock(span[1])}`;
  if (engine.error) hint(engine.error, true);
  else hint(`Space plays, ${arrowGroup() ? `↑ ↓ switches track in ${arrowGroup().name}, ` : ""}Esc plays everything, O is the original, drag to loop`);
}

// ---- input ----
const toggles = {
  play: () => engine.playing ? engine.pause() : engine.play().catch(e => { engine.pause(); hint(`Can't start audio: ${e.message}`, true); }),
  original: () => { if (S.song.mix) { S.original = !S.original; refresh(); } },
  loop: () => { if (S.loop) { S.loopOn = !S.loopOn; if (S.loopOn) { const t = engine.now() / S.song.sr; if (t < S.loop.a || t >= S.loop.b) engine.seek(S.loop.a * S.song.sr); } sendLoop(); } },
  zoom: () => { if (S.loop) zoomToLoop(); },
  whole: wholeSong,
  in: () => zoomBy(0.5),
  out: () => zoomBy(2),
  reset: () => goMoment(...S.question.span),
};
for (const k in toggles) $(`#${k}`).onclick = () => { if (S.song) toggles[k](); };

// The loop's start and end: type a time, press the up and down arrows, or use the - and + buttons.
const seconds = text => { const m = text.trim().match(/^(?:(\d+):)?(\d+(?:\.\d*)?)$/); return m ? (+m[1] || 0) * 60 + +m[2] : NaN; };
function moveEdge(k, t) {
  if (!S.loop || Number.isNaN(t)) return showTransport();
  const { a, b } = S.loop, long = b - a;   // a start past the end, or the reverse, moves the whole loop there
  if (k === "a") editLoop(t, t > b - SHORTEST ? t + long : b); else editLoop(t < a + SHORTEST ? t - long : a, t);
}
for (const k of ["a", "b"]) {
  const f = $(`#from-${k}`), commit = () => { const t = seconds(f.value); if (S.loop && f.value !== clock(S.loop[k], 1)) moveEdge(k, t); if (S.loop) f.value = clock(S.loop[k], 1); };
  f.onchange = commit;
  f.onkeydown = e => {
    if (e.key === "Enter") { commit(); f.blur(); }
    if (e.key === "Escape") { f.value = S.loop ? clock(S.loop[k], 1) : ""; f.blur(); }
    const d = { ArrowUp: 1, ArrowDown: -1 }[e.key];
    if (d && S.loop) { e.preventDefault(); moveEdge(k, S.loop[k] + d * (e.shiftKey ? 1 : 0.1)); f.value = clock(S.loop[k], 1); }
  };
}
for (const n of document.querySelectorAll("[data-nudge]")) n.onclick = e => { const k = n.dataset.nudge; if (S.loop) moveEdge(k, S.loop[k] + n.dataset.by * (e.shiftKey ? 10 : 1)); };
for (const n of document.querySelectorAll("[data-len]")) n.onclick = () => { if (S.song) loopFor(+n.dataset.len); };
$("#speed input").oninput = e => { $("#speed output").textContent = `${(+e.target.value).toFixed(2)}×`; engine.setRate(+e.target.value); };
addEventListener("keydown", e => {
  if (!S.song || e.metaKey || e.ctrlKey || e.altKey || e.target.matches("input:not([type=range]), textarea")) return;
  const t = engine.now() / S.song.sr, slider = e.target.matches("input");
  const act = { " ": toggles.play, o: toggles.original, l: toggles.loop, z: () => zoomed() ? wholeSong() : toggles.zoom(), "+": toggles.in, "=": toggles.in, "-": toggles.out, Escape: playAll,
    ...(slider ? {} : { ArrowUp: () => step(-1), ArrowDown: () => step(1), ArrowLeft: () => seekTo(Math.max(0, t - 5)), ArrowRight: () => seekTo(t + 5) }) }[e.key.length === 1 ? e.key.toLowerCase() : e.key];
  if (act) { e.preventDefault(); act(); }
});
// Space must always mean play, even when a button was just clicked.
addEventListener("keyup", e => { if (e.key === " " && e.target.matches("button")) e.preventDefault(); });

// Click the timeline to move there, drag across it to highlight a loop.
let drag = null;
const edges = Object.fromEntries(["a", "b"].map(k => [k, el("div", { className: `edge ${k}`, title: k === "a" ? "Drag to move the start of the loop" : "Drag to move the end of the loop", onpointerdown: e => { if (e.button === 0) { drag = { edge: k }; e.preventDefault(); e.stopPropagation(); } } })]));
const timeAt = e => { const r = $("#ruler").getBoundingClientRect(); return S.view0 + Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)) * (S.view1 - S.view0); };
$("#score").addEventListener("pointerdown", e => { if (e.button === 0 && e.target.closest("canvas, #ruler") && !e.target.closest(".moment")) { drag = { a: timeAt(e), x: e.clientX }; e.preventDefault(); document.activeElement?.blur(); } });
addEventListener("pointermove", e => {
  if (!drag?.edge) return;
  const t = timeAt(e);   // the sound follows when you let go
  if (drag.edge === "a") S.loop.a = Math.min(t, S.loop.b - SHORTEST); else S.loop.b = Math.max(t, S.loop.a + SHORTEST);
  showTransport();
});
addEventListener("pointermove", e => { if (drag && !drag.edge && (drag.b !== undefined || Math.abs(e.clientX - drag.x) > 5)) drag.b = timeAt(e); });
addEventListener("pointercancel", () => { drag = null; });
addEventListener("pointerup", () => {
  if (!drag) return;
  if (drag.edge) { drag = null; return editLoop(S.loop.a, S.loop.b); }
  const { a, b } = drag; drag = null;
  if (b === undefined || Math.abs(b - a) < 0.25) return seekTo(a);
  const from = Math.min(a, b); setLoop(from, Math.max(a, b)); engine.seek(from * S.song.sr);
});
// Pinch, or scroll with Ctrl or Cmd held, to zoom. Scroll sideways to move along the song.
$("#score").addEventListener("wheel", e => {
  if (!S.song || !e.target.closest("canvas, #ruler")) return;
  if (e.ctrlKey || e.metaKey) { e.preventDefault(); zoomBy(Math.exp(Math.max(-50, Math.min(50, e.deltaY)) * 0.01), timeAt(e)); }
  else if (Math.abs(e.deltaX) > Math.abs(e.deltaY)) { e.preventDefault(); const d = e.deltaX / $("#ruler").clientWidth * (S.view1 - S.view0); setView(S.view0 + d, S.view1 + d); }
}, { passive: false });
// The strip that stands for the whole song: click or drag to move the view.
const pan = e => { const r = $("#overview").getBoundingClientRect(), at = (e.clientX - r.left) / r.width * length(), half = (S.view1 - S.view0) / 2; setView(at - half, at + half); };
$("#overview").onpointerdown = e => { if (S.song) { $("#overview").setPointerCapture(e.pointerId); pan(e); } };
$("#overview").onpointermove = e => { if (S.song && $("#overview").hasPointerCapture(e.pointerId)) pan(e); };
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
    engine.setSong(S.song); peaks = new Map(); merged.clear();
    Object.assign(S, { stack: S.song.stacks[0].id, view: "parts", pick: null, vol: {}, loop: null, loopOn: false, at: null, view0: 0, view1: S.song.frames / S.song.sr, moreVersions: false });
    S.off.clear(); S.offGroups.clear();
  }
  const gone = question?.tracks.some(t => !stem(t));   // replaced on disk since the page was loaded
  if (gone) question = null;
  const reset = question || S.view === "check";
  if (reset) { S.view = question ? "check" : "parts"; S.off.clear(); S.offGroups.clear(); S.at = null; }
  S.question = question; S.original = false;
  renderLibrary(); render(); setView(S.view0, S.view1);
  if (question) {   // start with the groups it is about, unfolded, and the rest one click away
    const about = new Set(question.tracks.map(t => stem(t).family));
    for (const k of about) S.closed.delete(k);
    S.offGroups = new Set(groups.filter(g => !about.has(g.key)).map(g => g.key)); S.at = [...about][0]; render();
  }
  if (question) { goMoment(...question.span); $("#score").scrollTop = 0; }
  if (gone) hint("The tracks for this check are being replaced. Reload the page in a minute.", true);
}
window.player = { S, engine };  // handy in the browser console
try {
  const r = await fetch("/api/songs"); index = await r.json();
  await open(index.songs[0].id);
} catch (e) { $("#head").replaceChildren(el("h1", { textContent: "Music study" })); $("#lanes").replaceChildren(el("p", { className: "wait", textContent: `The song list didn't load: ${e.message}` })); }
frame();
