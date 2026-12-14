// Exercise the real local file adapter without allocating a large fixture.
import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const tick = () => new Promise(resolve => setImmediate(resolve));
const window = {Uint8Array, DOMException, performance, setTimeout, clearTimeout};
window.window = window;
const context = vm.createContext(window);
for (const name of ["lab-samples", "lab-adapters"]) {
    const path = new URL(`../cmd/entropy-server/web/${name}.js`, import.meta.url);
    vm.runInContext(readFileSync(path, "utf8"), context);
}

const start = 2 ** 33, size = 4096;
const ranges = [];
const file = {
    name: "sparse.bin", size: start + size + 3,
    slice(from, to) {
        assert.ok(from >= 0 && from < to && to <= this.size && to - from <= size);
        ranges.push([from, to]);
        return {arrayBuffer: async () => new Uint8Array(to - from).fill(from / size).buffer};
    }
};

function session() {
    const controller = new AbortController();
    const samples = [];
    const callbacks = {
        signal: controller.signal, ready() {},
        emit(bytes, encoding, audio, image, offset) {samples.push({bytes, encoding, offset});},
        end(message) {controller.abort(message);},
        error(error) {controller.abort(error);}
    };
    return {
        samples, controller,
        run(patch = {}) {
            return window.EntropyLabAdapters.start({kind: "file", file, size, refresh: 1,
                fileOffset: start, ...patch}, callbacks);
        },
        stopped: new Promise(resolve => controller.signal.addEventListener("abort", () => resolve(controller.signal.reason)))
    };
}

const continuous = session();
await continuous.run();
assert.equal(await continuous.stopped, "File reached EOF");
assert.deepEqual(ranges, [[start, start + size], [start + size, file.size]]);
assert.deepEqual(continuous.samples.map(s => [s.offset, s.bytes.length]), [[start, size], [start + size, 3]]);
assert.equal(continuous.samples[1].encoding, `Local file bytes [${start + size}, ${file.size}) · sparse.bin`);

const xor = session();
await xor.run({transform: "xor", single: true, refresh: 60000});
await tick();
xor.controller.abort();
assert.deepEqual(xor.samples.map(s => s.offset), [start - size, start]);
const delta = window.EntropyLabSamples.transform(xor.samples[1].bytes, "xor", xor.samples[0].bytes);
assert.ok(delta.every(byte => byte === 255));

// A replaced read must never emit, warm the next XOR sample or report EOF.
let release;
const delayed = session();
await delayed.run({transform: "xor", file: {...file, slice: () => ({
    arrayBuffer: () => new Promise(resolve => {release = resolve;})
})}});
delayed.controller.abort("replaced");
release(new ArrayBuffer(size));
await tick();
assert.deepEqual(delayed.samples, []);

const invalid = session();
await assert.rejects(invalid.run({file: {...file, size: 0}}), /nonempty/);
await assert.rejects(invalid.run({fileOffset: file.size}), /Start byte/);
await assert.rejects(invalid.run({size: 0}), /byte limit/);
await assert.rejects(invalid.run({maxBytes: size - 1}), /byte limit/);
const truncated = session();
await truncated.run({file: {...file, slice: () => new Blob([])}});
assert.match((await truncated.stopped).message, /could not be read/);
assert.deepEqual(truncated.samples, []);
console.log("Local file paging beyond 8 GiB, exact EOF, XOR seek, cancellation and invalid reads: passed");
