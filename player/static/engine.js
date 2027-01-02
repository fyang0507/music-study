// Feeds the audio thread: fetches one-second slices of each stem shortly before they are needed.
const AHEAD = 10, BEHIND = 3, PARALLEL = 6;

export class Engine {
  constructor(onState) {
    this.onState = onState;
    this.stems = new Map(); this.have = new Map(); this.busy = new Set();
    this.gains = {}; this.pos = 0; this.stamp = 0; this.loop = null; this.rate = 1;
    this.playing = false; this.stalled = false; this.sr = 44100; this.frames = 0; this.retryAt = 0;
    setInterval(() => this.feed(), 250);
  }
  // Browsers only allow sound after a click, so the audio context is created on first play.
  async start() {
    if (this.ctx?.sampleRate !== this.sr) {
      await this.ctx?.close();
      const ctx = this.ctx = new AudioContext({ sampleRate: this.sr, latencyHint: "interactive" });
      await ctx.audioWorklet.addModule("worklet.js");
      if (this.ctx !== ctx) return;
      this.node = new AudioWorkletNode(ctx, "mixer", { numberOfInputs: 0, outputChannelCount: [2] });
      this.node.connect(ctx.destination);
      this.node.port.onmessage = e => this.heard(e.data);
      this.have.clear();
      this.sync();
    }
    await this.ctx.resume();
  }
  send(what, data, transfer) { this.node?.port.postMessage({ do: what, ...data }, transfer ?? []); }
  sync() {
    this.send("stemsSet", { stems: [...this.stems.values()], end: this.frames });
    this.send("gains", { gains: this.gains });
    this.send("setLoop", { loop: this.loop });
    this.send("setRate", { rate: this.rate });
    this.send("seek", { pos: this.pos });
  }
  heard(m) {
    if (m.pos !== undefined && !(this.ignoreUntil > performance.now())) { this.pos = m.pos; this.stamp = performance.now(); }
    if (m.stalled !== undefined) { this.stalled = m.stalled; this.onState(); }
    if (m.ended) { this.playing = false; this.seek(0); this.onState(); }
  }
  setSong(song) {
    this.pause(); this.sr = song.sr; this.frames = song.frames; this.stems.clear(); this.have.clear();
    this.loop = null; this.pos = 0;
    this.node?.disconnect(); this.node = null; this.ctx?.close(); this.ctx = null;
  }
  setStems(list) {
    this.stems = new Map(list.map(s => [s.id, { id: s.id, frames: s.frames, gain: s.gain }]));
    for (const id of this.have.keys()) if (!this.stems.has(id)) this.have.delete(id);
    this.send("stemsSet", { stems: [...this.stems.values()], end: this.frames });
    this.feed();
  }
  setGains(gains) { this.gains = gains; this.send("gains", { gains }); this.feed(); }
  setLoop(loop) { this.loop = loop; this.send("setLoop", { loop }); this.feed(); }
  setRate(rate) { this.rate = rate; this.send("setRate", { rate }); }
  seek(pos) {
    this.pos = Math.max(0, Math.min(this.frames - 1, Math.round(pos))); this.stamp = performance.now();
    this.ignoreUntil = this.stamp + 60;  // position reports already on their way are stale
    this.send("seek", { pos: this.pos }); this.feed();
  }
  async play() { this.playing = true; this.onState(); await this.start(); this.send("play", { on: this.playing }); this.feed(); }
  pause() { this.playing = false; this.stalled = false; this.send("play", { on: false }); this.onState(); }
  // Where the sound coming out of the speakers is now, for drawing.
  now() {
    if (!this.playing || this.stalled) return this.pos;
    const late = (this.ctx?.outputLatency || 0) - (performance.now() - this.stamp) / 1000;
    return Math.max(0, this.pos - late * this.rate * this.sr);
  }
  // Slices we want in memory, most urgent first.
  wanted() {
    const sec = this.pos / this.sr, spans = [], lp = this.loop && { a: this.loop.a / this.sr, b: this.loop.b / this.sr };
    const inside = lp && sec < lp.b;
    spans.push([sec - 0.1, inside ? Math.min(sec + AHEAD, lp.b + 0.1) : sec + AHEAD]);
    if (inside) spans.push([lp.a - 0.1, Math.min(lp.a + 4, lp.b)]);
    const out = [];
    for (const [id, s] of this.stems) {
      const last = Math.ceil(s.frames / this.sr) - 1, loud = this.gains[id] ? 0 : 6;
      for (const [a, b] of spans)
        for (let i = Math.max(0, Math.floor(a)); i <= Math.min(last, Math.floor(b)); i++)
          out.push({ id, i, cost: loud + i - a });
    }
    return out.sort((x, y) => x.cost - y.cost);
  }
  feed() {
    if (!this.node) return;
    const sec = this.pos / this.sr, wanted = this.wanted(), keep = new Set(wanted.map(w => `${w.id}|${w.i}`)), gone = [];
    for (const [id, set] of this.have) {
      for (const i of set) if (!keep.has(`${id}|${i}`) && (i < sec - BEHIND || i > sec + AHEAD + 2)) { set.delete(i); gone.push([id, i]); }
    }
    if (gone.length) this.send("drop", { items: gone });
    if (performance.now() < this.retryAt) return;
    for (const w of wanted) {
      if (this.busy.size >= PARALLEL) break;
      const key = `${w.id}|${w.i}`;
      if (this.have.get(w.id)?.has(w.i) || this.busy.has(key)) continue;
      this.fetch(w, key);
    }
  }
  async fetch({ id, i }, key) {
    this.busy.add(key);
    const node = this.node;
    try {
      const r = await fetch(`/api/pcm?id=${encodeURIComponent(id)}&start=${i * this.sr}&frames=${this.sr}`);
      if (!r.ok) throw new Error((await r.json()).error);
      const data = new Int16Array(await r.arrayBuffer());
      if (node === this.node && this.stems.has(id)) {
        if (!this.have.has(id)) this.have.set(id, new Set());
        this.have.get(id).add(i);
        this.send("chunk", { id, i, data }, [data.buffer]);
      }
      if (this.error) { this.error = null; this.onState(); }
    } catch (e) {
      this.retryAt = performance.now() + 1500;
      this.error = e instanceof TypeError ? "The player's server isn't running. Start it again with: uv run player/server.py" : `Can't read ${id}: ${e.message}`;
      this.onState();
    } finally {
      this.busy.delete(key);
      if (!this.error) this.feed();
    }
  }
}
