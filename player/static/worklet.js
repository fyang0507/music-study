// Runs on the browser's audio thread. It mixes all stems itself from one shared position,
// so they can't drift apart, and it slows down the finished mix so the pitch stays put.
const FADE = 256;              // samples blended at the loop point, so it doesn't click
const HOP = 1024, SEEK = 512;  // time-stretch block and how far it may slide to line up the waveform

class Mixer extends AudioWorkletProcessor {
  constructor() {
    super();
    this.stems = new Map();    // id -> {frames, gain, target, level, chunks: Map(index -> Int16Array)}
    this.pos = 0; this.end = 0; this.rate = 1; this.loop = null;
    this.playing = false; this.stalled = false; this.master = 0; this.pending = null; this.tick = 0;
    this.a = [new Float32Array(128), new Float32Array(128)];
    this.b = [new Float32Array(128), new Float32Array(128)];
    const n = HOP * 2 + SEEK * 2;
    this.region = [new Float32Array(n), new Float32Array(n)];
    this.tail = [new Float32Array(HOP), new Float32Array(HOP)];
    this.out = [new Float32Array(HOP), new Float32Array(HOP)];
    this.outAt = HOP; this.hasTail = false;
    this.port.onmessage = e => this[e.data.do](e.data);
  }
  stemsSet({ stems, end }) {
    this.end = end;
    const next = new Map();
    for (const s of stems) next.set(s.id, this.stems.get(s.id) ?? { ...s, level: 0, target: 0, chunks: new Map() });
    this.stems = next;
  }
  gains({ gains }) { for (const [id, s] of this.stems) s.target = gains[id] ?? 0; }
  chunk({ id, i, data }) { this.stems.get(id)?.chunks.set(i, data); }
  drop({ items }) { for (const [id, i] of items) this.stems.get(id)?.chunks.delete(i); }
  play({ on }) { this.playing = on; }
  seek({ pos }) { this.pending = pos; }
  setLoop({ loop }) { this.loop = loop; }
  setRate({ rate }) { this.rate = rate; this.resetStretch(); }
  resetStretch() { this.outAt = HOP; this.hasTail = false; }

  ready(p, n) {
    for (const s of this.stems.values()) {
      if (!s.target) continue;
      const from = Math.max(0, p), to = Math.min(s.frames, p + n);
      for (let i = Math.floor(from / sampleRate); i * sampleRate < to; i++) if (from < to && !s.chunks.has(i)) return false;
    }
    return true;
  }
  // Mix n samples from position p into [L, R]. With `ramp`, mute/solo changes glide over about 12 ms.
  read(p, n, [L, R], ramp) {
    L.fill(0, 0, n); R.fill(0, 0, n);
    const step = 1 / (0.012 * sampleRate);
    for (const s of this.stems.values()) {
      const g0 = ramp ? s.level : s.target;
      const d = ramp ? Math.sign(s.target - s.level) * step : 0;
      if (ramp) s.level = Math.abs(s.target - s.level) <= step * n ? s.target : s.level + d * n;
      if (!g0 && !s.target) continue;
      const lo = Math.min(g0, s.target), hi = Math.max(g0, s.target), k = s.gain / 32768;
      let j = Math.max(0, -p);
      const stop = Math.min(n, s.frames - p);
      while (j < stop) {
        const q = p + j, i = Math.floor(q / sampleRate), off = q - i * sampleRate;
        const m = Math.min(stop - j, sampleRate - off), c = s.chunks.get(i);
        if (c) for (let t = 0; t < m; t++) {
          const g = Math.min(hi, Math.max(lo, g0 + d * (j + t))) * k, at = (off + t) * 2;
          L[j + t] += c[at] * g; R[j + t] += c[at + 1] * g;
        }
        j += m;
      }
    }
  }
  direct(L, R) {
    const n = L.length, lp = this.loop;
    this.read(this.pos, n, this.a, true);
    L.set(this.a[0]); R.set(this.a[1]);
    if (lp && this.pos < lp.b && this.pos + n > lp.b - FADE) {
      const back = lp.b - lp.a;
      this.read(this.pos - back, n, this.b, false);
      for (let t = 0; t < n; t++) {
        const w = Math.min(1, Math.max(0, (this.pos + t - (lp.b - FADE)) / FADE));
        L[t] += (this.b[0][t] - L[t]) * w; R[t] += (this.b[1][t] - R[t]) * w;
      }
      if (this.pos + n >= lp.b) { this.pos += n - back; return; }
    }
    this.pos += n;
  }
  // WSOLA: overlap blocks taken at a slower pace, each slid to where it best matches the end of the last one.
  stretchBlock() {
    const [RL, RR] = this.region, [TL, TR] = this.tail;
    this.read(this.pos - SEEK, RL.length, this.region, false);
    let best = SEEK;
    if (this.hasTail) {
      const score = (d, skip) => {
        let xy = 0, yy = 1e-9;
        for (let t = 0; t < HOP; t += skip) { const y = RL[d + t] + RR[d + t]; xy += (TL[t] + TR[t]) * y; yy += y * y; }
        return xy / Math.sqrt(yy);
      };
      let top = -Infinity;
      for (let d = 0; d <= SEEK * 2; d += 8) { const v = score(d, 4); if (v > top) { top = v; best = d; } }
      const mid = best; top = -Infinity;
      for (let d = Math.max(0, mid - 7); d <= Math.min(SEEK * 2, mid + 7); d++) { const v = score(d, 2); if (v > top) { top = v; best = d; } }
    }
    for (let t = 0; t < HOP; t++) {
      const w = this.hasTail ? 0.5 - 0.5 * Math.cos(Math.PI * (t + 0.5) / HOP) : 1;
      this.out[0][t] = TL[t] * (1 - w) + RL[best + t] * w;
      this.out[1][t] = TR[t] * (1 - w) + RR[best + t] * w;
    }
    TL.set(RL.subarray(best + HOP, best + HOP * 2)); TR.set(RR.subarray(best + HOP, best + HOP * 2));
    this.hasTail = true; this.outAt = 0;
    const before = this.pos;
    this.pos += Math.round(HOP * this.rate);
    if (this.loop && before < this.loop.b && this.pos >= this.loop.b) this.pos -= this.loop.b - this.loop.a;
  }
  stretched(L, R) {
    if (this.outAt >= HOP) this.stretchBlock();
    L.set(this.out[0].subarray(this.outAt, this.outAt + L.length));
    R.set(this.out[1].subarray(this.outAt, this.outAt + R.length));
    this.outAt += L.length;
    for (const s of this.stems.values()) s.level = s.target;
  }
  process(_, [[L, R]]) {
    if (this.pending !== null && this.master === 0) { this.pos = this.pending; this.pending = null; this.resetStretch(); }
    const want = this.playing && this.pending === null ? 1 : 0;
    if (want || this.master > 0) {
      const ok = this.ready(this.pos, this.rate === 1 ? L.length : HOP * 2);
      if (ok !== !this.stalled) { this.stalled = !ok; this.port.postMessage({ stalled: this.stalled }); }
      if (!ok) this.master = 0;
      else {
        this.rate === 1 ? this.direct(L, R) : this.stretched(L, R);
        const step = 1 / 400;
        for (let t = 0; t < L.length; t++) {
          this.master = want ? Math.min(1, this.master + step) : Math.max(0, this.master - step);
          L[t] = Math.max(-1, Math.min(1, L[t] * this.master)); R[t] = Math.max(-1, Math.min(1, R[t] * this.master));
        }
      }
      if (this.pos >= this.end) { this.playing = false; this.master = 0; this.port.postMessage({ ended: true }); }
    }
    if (++this.tick % 8 === 0) this.port.postMessage({ pos: this.pending ?? this.pos });
    return true;
  }
}
registerProcessor("mixer", Mixer);
