import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const events = new Map(), palette = {"--plot-outline": "outline", "--surface": "paper"};
const context = vm.createContext({Uint8Array, devicePixelRatio: 2,
    document: {documentElement: {}, createElement() { return {}; }},
    window: {addEventListener(name, handler) { events.set(name, handler); }},
    getComputedStyle() { return {getPropertyValue: key => palette[key] ?? key}; }});
for (const file of ["analysis-math.js", "analysis-plots.js"]) {
    vm.runInContext(readFileSync(new URL("../cmd/entropy-server/web/" + file, import.meta.url), "utf8"), context);
}
const plots = context.EntropyPlots, math = context.EntropyAnalysis;

// 256 x 255 plot area by default, one CSS pixel per histogram bar and byte level.
function canvas(width = 323) {
    const strokes = [], fills = [], labels = [], stack = [];
    let path = [];
    const ctx = {
        dash: [], setLineDash(values) { this.dash = Array.from(values); },
        save() { stack.push({dash: this.dash, strokeStyle: this.strokeStyle, lineWidth: this.lineWidth}); },
        restore() { Object.assign(this, stack.pop()); },
        setTransform() {}, rect() {}, clip() {},
        clearRect() { strokes.length = fills.length = labels.length = 0; },
        fillRect(x, y) { fills.push({x, y, color: this.fillStyle}); },
        fillText(text) { labels.push(text); },
        beginPath() { path = []; },
        moveTo(x, y) { path.push(["move", x, y]); },
        lineTo(x, y) { path.push(["line", x, y]); },
        stroke() { strokes.push({path, color: this.strokeStyle, dash: this.dash}); }
    };
    return {strokes, fills, labels, getContext: () => ctx, getBoundingClientRect: () => ({width, height: 321}),
        reference: () => strokes.find(s => s.color === palette["--plot-outline"] && s.dash.join() === "8,5")?.path};
}
function frame(bytes) {
    return {bytes, analyzedBytes: bytes.length, histogram: math.summarize(bytes).histogram};
}
const c = canvas(), a = frame(Uint8Array.from({length: 256}, (_, i) => i));
const b = frame(Uint8Array.from({length: 512}, (_, i) => i));
assert.equal(plots.histogram(c, a, {}, b), 0);
assert.equal(c.reference().length, 256);
assert.deepEqual(c.reference()[255], ["line", 308.5, c.fills[255].y], "equal percentages at unequal sample sizes");
assert.ok(c.strokes.some(s => s.dash.join() === "4,3"), "uniform marker retained");
plots.histogram(c, a, {unit: "count", scale: "auto"}, b);
assert.equal(278 - c.reference()[0][2], 2 * (278 - c.fills[0].y), "raw counts share the larger auto range");
const spike = frame(new Uint8Array(512).fill(99));
plots.histogram(c, a, {unit: "count", scale: "full"}, spike);
assert.equal(c.reference()[99][2], 23);
assert.equal(plots.histogram(c, a, {}, spike), 0, "reference clipping does not count as clipped live bars");
assert.equal(c.reference()[99][2], 23);
assert.equal(plots.histogram(c, spike), 1);
assert.equal(c.reference(), undefined);

const short = frame(Uint8Array.of(0, 1, 2, 50, 75, 100));
const geometry = plots.trace(c, a.bytes, {start: 3, span: 5, offset: 800, style: "steps"}, short);
assert.equal(geometry.x(805), 181);
assert.deepEqual(c.reference(), [["move", 53, 228], ["line", 117, 228], ["line", 117, 203],
    ["line", 181, 203], ["line", 181, 178]], "pan, step and stop without stretching");
plots.trace(c, a.bytes, {start: 5, span: 5, style: "dots"}, short);
assert.equal(c.fills.length, 5);
assert.equal(c.reference()[0][2], 178, "one reference byte still visible");
plots.trace(c, a.bytes, {start: 6, span: 5}, short);
assert.equal(c.reference(), undefined, "panned beyond the shorter frame");
const small = canvas(71);
assert.ok(plots.trace(small, a.bytes, {span: 12}, {bytes: Uint8Array.of(0, 10, 0, 20, 255, 20, 80)}).envelope);
assert.deepEqual(small.reference(), [["move", 53.5, 278], ["line", 54.5, 258], ["line", 55.5, 198],
    ["move", 53.5, 268], ["line", 54.5, 23], ["line", 55.5, 198]], "exact min/max, partial last column and spike");

const fft = math.spectrum(a.bytes), other = math.spectrum(b.bytes);
fft.power.fill(0); other.power.fill(0);
fft.power[64] = other.power[128] = 1;
const zoom = {min: .125, max: .375, floor: -10, ceiling: 10};
plots.spectrum(c, fft, zoom, {fft: other});
assert.deepEqual(c.strokes.find(s => s.color === "--plot-primary").path[32], ["line", 181, 150.5]);
assert.deepEqual(c.reference()[64], ["line", 181, 150.5], "different auto sizes share frequency and dB axes");
other.power[256] = 10;
plots.spectrum(small, fft, {...zoom, min: 0, max: .5}, {fft: other});
assert.deepEqual(small.reference().at(-1), ["line", 56.5, 23], "peak reduction retains Nyquist");
for (const mismatched of [null, {...other, removeMean: false}, {...other, window: "rectangular"}]) {
    plots.spectrum(c, fft, zoom, {fft: mismatched});
    assert.equal(c.reference(), undefined);
}
plots.spectrum(c, fft, {min: .001, max: .002}, {fft: other});
assert.ok(c.labels.includes("No FFT bin in this range"));
plots.spectrum(c, null, zoom, {fft: other});
assert.ok(c.labels.includes("Not enough bytes for this FFT size"));

palette["--plot-outline"] = "mono"; palette["--surface"] = "dark";
events.get("entropygraphpalettechange")();
plots.trace(c, a.bytes, {span: 16}, b);
assert.equal(c.reference().length, 16);
assert.equal(c.strokes.at(-2).color, "dark");
assert.deepEqual(c.getContext().dash, [], "no dashes leak into the next repaint");
plots.trace(c, a.bytes, {span: 16});
assert.equal(c.reference(), undefined);
assert.ok(c.strokes.every(s => s.dash.join() !== "8,5"));
console.log("Analysis overlays passed for shared scales, partial traces, FFT bins, palette changes and opt-out");
