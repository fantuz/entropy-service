import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const events = new Map();
const elements = new Map();
class Element {
    constructor(tag, id = "") {
        this.tagName = tag.toUpperCase();
        this.id = id;
        this.children = [];
        this.parent = null;
        this.textContent = "";
        this.className = "";
        this.dataset = {};
        this.attributes = new Map();
        this.hidden = false;
        this.width = 0;
        this.height = 0;
        this.context = tag === "canvas" ? {
            arcCalls: 0, setTransform() {}, clearRect() {}, beginPath() {},
            moveTo(x, y) { assert.ok(Number.isFinite(x) && Number.isFinite(y)); },
            lineTo(x, y) { assert.ok(Number.isFinite(x) && Number.isFinite(y)); },
            stroke() {},
            arc(x, y, radius) {
                assert.ok(Number.isFinite(x) && Number.isFinite(y) && Number.isFinite(radius));
                this.arcCalls++;
            },
            fill() {},
        } : null;
    }
    append(...children) {
        for (const child of children) {
            child.remove();
            child.parent = this;
            this.children.push(child);
        }
    }
    replaceChildren(...children) {
        for (const child of this.children) child.parent = null;
        this.children = [];
        this.append(...children);
    }
    remove() {
        if (!this.parent) return;
        const index = this.parent.children.indexOf(this);
        if (index >= 0) this.parent.children.splice(index, 1);
        this.parent = null;
    }
    setAttribute(name, value) { this.attributes.set(name, String(value)); }
    getBoundingClientRect() { return {width: 280}; }
    getContext() { return this.context; }
}
const grid = new Element("div", "metrics-series");
const scope = new Element("p", "metrics-series-scope");
elements.set(grid.id, grid);
elements.set(scope.id, scope);
const document = {
    documentElement: new Element("html"),
    createElement(tag) { return new Element(tag); },
    getElementById(id) { return elements.get(id) ?? null; },
};
const window = {devicePixelRatio: 2, addEventListener(type, callback) { events.set(type, callback); }};
const source = readFileSync(new URL("../cmd/entropy-server/web/status-metrics.js", import.meta.url), "utf8");
vm.runInNewContext(source, {window, document, Intl, Date, getComputedStyle: () => ({getPropertyValue: () => ""})});

const {parse, update, unavailable, resetHistory} = window.EntropyStatusMetrics;
const exposition = `# HELP rng_ready Serving root readiness
# TYPE rng_ready gauge
rng_ready 1
# HELP tcp_connections_active Accepted TCP connections by boundary
# TYPE tcp_connections_active gauge
tcp_connections_active{boundary="private"} 2
tcp_connections_active{boundary="public"} 3
# HELP escaped_label Fixture
# TYPE escaped_label counter
escaped_label{quote="a\\\"b",slash="c\\\\d",newline="e\\nf"} 4
future_metric 9007199254740993
ignored_nan NaN
ignored_inf +Inf
`;

const samples = parse(exposition);
assert.equal(samples.length, 5, "non-finite samples must not become plots");
assert.deepEqual(Array.from(samples, sample => sample.name), [
    "escaped_label", "future_metric", "rng_ready", "tcp_connections_active", "tcp_connections_active",
]);
assert.equal(samples[2].help, "Serving root readiness");
assert.equal(samples[2].type, "gauge");
assert.equal(samples[1].raw, "9007199254740993", "display text must remain exact beyond Number.MAX_SAFE_INTEGER");
assert.equal(JSON.stringify(samples[0].labels), JSON.stringify([["newline", "e\nf"], ["quote", 'a"b'], ["slash", "c\\d"]]));
assert.notEqual(samples[3].key, samples[4].key, "each bounded tcp boundary series needs its own plot");
assert.equal(update(exposition, {at: 1}).length, 5, "headless parsing should not require a DOM grid");
assert.equal(grid.children.length, 5, "every finite labeled series must have one card");
const future = grid.children.find(card => card.children[0].textContent === "future_metric");
assert.equal(future.children[2].textContent, "9007199254740993", "current counter text must remain exact");

update("# TYPE reset_counter counter\nreset_counter 9007199254740993\n", {at: 1000});
let resetCard = grid.children[0];
let resetCanvas = resetCard.children[3];
assert.equal(resetCanvas.context.arcCalls, 1, "a one-point counter history is plotted as a point");
update("# TYPE reset_counter counter\nreset_counter 9007199254740992\n", {at: 2000});
assert.equal(resetCanvas.context.arcCalls, 2, "a decreasing counter must clear pre-reset history");
resetHistory();
update("# TYPE reset_counter counter\nreset_counter 9007199254740994\n", {at: 3000});
resetCard = grid.children[0];
resetCanvas = resetCard.children[3];
assert.equal(resetCanvas.context.arcCalls, 3, "resetHistory must make the next observation a new one-point plot");
update("extreme_metric -1e308\n", {at: 4000});
update("extreme_metric 1e308\n", {at: 5000});
unavailable();
assert.equal(grid.children.length, 0);
assert.equal(grid.hidden, true);
assert.equal(scope.dataset.state, "unavailable");
events.get("entropythemechange")();

for (const invalid of [
    "metric{label=\"value\",} 1\n",
    "metric{label=\"bad\\tescape\"} 1\n",
    "metric 1\nmetric 2\n",
    "not a prometheus sample\n",
]) {
    assert.throws(() => parse(invalid), undefined, invalid);
}

const tooMany = Array.from({length: 97}, (_, index) => `metric_${index} ${index}`).join("\n");
assert.throws(() => parse(tooMany), /too many metric series/);
assert.throws(() => parse("x".repeat(128 * 1024 + 1)), /too large/);

console.log("Bounded all-series Prometheus parser: passed");
