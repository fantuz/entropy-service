import assert from "node:assert/strict";
import {readFileSync} from "node:fs";
import vm from "node:vm";

const root = new URL("../cmd/entropy-server/web/", import.meta.url);
const source = readFileSync(new URL("entropy-display.js", root), "utf8");
// Count visible English fallback text once; translation keys repeat it in attributes.
const html = name => readFileSync(new URL(name, root), "utf8").replace(/\sdata-i18n(?:-[\w-]+)?="[^"]*"/g, "");
const css = html("theme.css");

function simulateFrame(view, frame) {
    const elements = new Map(), documentListeners = new Map();
    const document = {
        hidden: false,
        body: { dataset: { entropyView: view }, style: {} },
        currentScript: {src: "http://localhost/entropy-display.js"},
        addEventListener(type, cb) { documentListeners.set(type, cb); },
        getElementById(id) {
            if (!elements.has(id)) {
                elements.set(id, {textContent: "", hidden: false, dataset: {}, style: {}});
            }
            return elements.get(id);
        },
    };
    const listeners = new Map();
    const window = {
        addEventListener(type, cb) {listeners.set(type, cb);},
    };
    const workers = [];
    class FakeWorker {
        constructor(url) {this.url = url; workers.push(this); this.messages = [];}
        postMessage(data) {this.messages.push(data);}
        terminate() { this.terminated = true; }
    }
    const context = {
        document, window, Worker: FakeWorker, URL, URLSearchParams,
        location: { href: "http://localhost/api-" + view + ".html", protocol: "http:", search: "" },
        requestAnimationFrame: callback => {callback(); return 1;},
        cancelAnimationFrame() {}, clearTimeout, setTimeout, performance: {now: () => 0},
    };
    vm.createContext(context);
    vm.runInContext(readFileSync(new URL("display-clock.js", root), "utf8"), context);
    vm.runInContext(source, context);
    assert.equal(workers.length, 1);
    workers[0].onmessage({data: {type: "frame", ...frame}});
    return {value: id => document.getElementById(id).textContent, style: document.body.style,
        swatch: document.getElementById("hash").style, worker: workers[0], workers,
        page(type, persisted = false) { listeners.get(type)({persisted}); },
        visible(value) { document.hidden = !value; documentListeners.get("visibilitychange")(); }};
}

const hash = "0123456789abcdef".repeat(4);
const frame = {hash, hex: "11 22", base64: "ESI=", bytes: 64, previewBytes: 2};
const colors = simulateFrame("colors", frame);
assert.equal(colors.value("hash"), hash.slice(0, 32) + "\n" + hash.slice(32));
assert.equal(colors.value("hash").split("\n").length, 2);
assert.ok(colors.value("hash").split("\n").every(part => part.length === 32));
assert.equal(colors.swatch.backgroundColor, "rgb(0.5,17.5,34.5)");
assert.equal(colors.swatch.color, "#fff");
assert.equal(colors.style.backgroundColor, undefined, "page chrome follows the selected theme");
assert.equal(simulateFrame("colors", {...frame, hash: "f".repeat(64)}).swatch.color, "#000", "bright sample swatches need dark digest text");
const bytes = simulateFrame("bytes", frame);
assert.equal(new URL(bytes.worker.messages[0].url).searchParams.get("format"), "preview");
assert.equal(new URL(colors.worker.messages[0].url).searchParams.get("format"), "hash");
assert.match(bytes.value("sample-info"), /64 bytes generated\. Received 2 preview bytes/);
assert.equal(bytes.value("hash"), hash);
assert.equal(bytes.value("base64"), "ESI=");
assert.equal(bytes.value("hex"), "11 22");
assert.equal(bytes.style.backgroundColor, undefined);

// View-only subscriptions stop producing while hidden, and overlapping
// visibility/pageshow notifications attach one fresh worker on return.
const retired = bytes.worker.onmessage;
bytes.page("pageshow"); bytes.page("pageshow", true);
assert.equal(bytes.workers.length, 1);
bytes.visible(false); bytes.visible(false);
assert.equal(bytes.worker.terminated, true);
retired({data: {type: "frame", ...frame, hash: "ff".repeat(32)}});
assert.equal(bytes.value("hash"), hash, "a retired worker cannot paint while hidden");
bytes.visible(true); bytes.page("pageshow", true);
assert.equal(bytes.workers.length, 2);
bytes.workers[1].onmessage({data: {type: "frame", ...frame, hash: "ab".repeat(32)}});
retired({data: {type: "frame", ...frame, hash}});
assert.equal(bytes.value("hash"), "ab".repeat(32), "retired results cannot replace the new subscription");
bytes.page("pagehide", true); bytes.page("pageshow", true); bytes.page("pageshow", true);
assert.equal(bytes.workers[1].terminated, true);
assert.equal(bytes.workers.length, 3, "BFCache pageshow resumes exactly once");

const failingWorker = bytes.workers.at(-1), lateMessage = failingWorker.onmessage;
lateMessage({data: {type: "status", state: "error", text: "Invalid preview response"}});
assert.equal(failingWorker.terminated, true);
lateMessage({data: {type: "frame", ...frame, hash: "ff".repeat(32)}});
assert.equal(bytes.value("stream-notice"), "Invalid preview response");
assert.equal(bytes.value("hash"), "ab".repeat(32), "late worker data must not replace the last good frame");

const worker = {self: {}, ArrayBuffer, Uint8Array, DataView, btoa};
vm.runInNewContext(readFileSync(new URL("entropy-display-worker.js", root), "utf8"), worker);
for (const size of [1, 255, 256, 257, 32 << 20]) {
    const prefixSize = Math.min(size, 256);
    const data = new ArrayBuffer(36 + prefixSize);
    const header = new DataView(data);
    header.setUint32(0, size);
    new Uint8Array(data, 4, 32).fill(0xab);
    new Uint8Array(data, 36).fill(0x5a);
    const decoded = worker.decodeDisplayFrame(data, "bytes");
    assert.equal(decoded.bytes, size);
    assert.equal(decoded.hash, "ab".repeat(32));
    assert.equal(decoded.hex, "5a".repeat(prefixSize));
    assert.equal(decoded.base64, Buffer.alloc(prefixSize, 0x5a).toString("base64"));
    assert.throws(() => worker.decodeDisplayFrame(data.slice(0, -1), "bytes"), /Invalid preview/);
    header.setUint32(0, 0);
    assert.throws(() => worker.decodeDisplayFrame(data, "bytes"), /Invalid preview/);
    header.setUint32(0, (32 << 20) + 1);
    assert.throws(() => worker.decodeDisplayFrame(data, "bytes"), /Invalid preview/);
}
assert.throws(() => worker.decodeDisplayFrame(new ArrayBuffer(293), "bytes"), /Invalid preview/);

// The old inline CSS hid the shared Base64 layout; the new page must use only
// the common stylesheet. The WebSocket path labels must be flex-pinned.
assert.ok(!html("api-bytes.html").includes("<style>"));
assert.match(html("api-bytes.html"), /id="base64"/);
assert.match(css, /\.page-bytes #base64/);
assert.match(css, /\.page-home \.websocket-grid > \.card > \.path/);
assert.match(css, /margin-top:\s*auto/);
assert.match(css, /\.page-colors #hash[\s\S]*?white-space:\s*pre-line/);

// Upload metadata precedes the same shared analysis panels used by the stream.
// IDs remain unique; the generated markup must not drift between the two labs.
const upload = html("api-upload.html");
assert.ok(!upload.includes("<style>"));
assert.ok(!upload.includes("</br>"));
const ordered = ["uploadForm", "upload-status", "file-entropy", "file-sha256",
    "analysis-size", "analysis-offset", "entropy", "pie", "wave", "histogram", "fft", "mosaic"];
let previous = -1;
for (const id of ordered) {
    const token = 'id="' + id + '"';
    const position = upload.indexOf(token);
    assert.ok(position > previous, "DOM ordering of " + id);
    assert.equal(upload.split(token).length, 2, "unique ID " + id);
    previous = position;
}
assert.match(upload, /class="analysis-card upload-input-card"/);
for (const page of [upload, html("api-stream.html")]) {
    assert.match(page, /class="analysis-card entropy-alert-card"/);
    assert.match(page, /page-analysis-lab/);
    assert.match(page, /src="\/analysis-workspace.js"/);
}
assert.match(upload, /id="server-report-content"/);
// Homepage API examples belong under the output explanation, before legacy links.
// The curl/WebSocket example uses a real HTTP/1.1 Upgrade request rather than
// treating a ws:// URL as a plain HTTP download. Curl exposes raw WS framing.
const home = html("index.html");
const pos = value => home.indexOf(value);
assert.ok(pos('id="ws-title"') < pos('id="scope-title"'));
assert.ok(pos('id="scope-title"') < pos("HTTP example · download 4,096 bytes"));
assert.ok(pos("HTTP example · download 4,096 bytes") < pos("WebSocket example · stream 4,096 bytes per message"));
assert.ok(pos("WebSocket example · stream 4,096 bytes per message") < pos("Legacy navigation shortcuts (optional)"));
assert.match(home, /Sec-WebSocket-Key: \$\(openssl rand -base64 16\)/);
assert.match(home, /Sec-WebSocket-Version: 13/);
assert.match(home, /Connection: Upgrade/);
assert.match(home, /--max-time 3/);
assert.match(home, /raw WebSocket frames/);
assert.match(home, /bytes=4096&amp;refresh=500/);
// The compatibility aliases now live alongside examples, directly before
// the optional legacy navigation group, not in the top monitoring section.
const compatibility = home.indexOf("Compatibility health and metrics aliases");
const legacy = home.indexOf("Legacy navigation shortcuts (optional)");
const scopeStart = home.indexOf('id="scope-title"');
const statusStart = home.indexOf('id="status-title"');
const browserStart = home.indexOf('id="explore-title"');
assert.ok(statusStart < browserStart);
assert.ok(scopeStart < compatibility && compatibility < legacy);
assert.equal(home.split("Compatibility health and metrics aliases").length, 2);
for (const route of ["/health-1", "/health-2", "/metrics-1"]) {
    assert.match(home.slice(compatibility, legacy), new RegExp(route));
}
assert.ok(pos("WebSocket example · stream 8 MiB to rngtest") < compatibility);
assert.match(home, /curl --no-buffer -N "ws:\/\/127\.0\.0\.1:8080\/stream\?bytes=\$\(echo 1024\*1024\*8 \| bc\)&amp;refresh=500"/);
assert.match(home, /rngtest --pipe &gt;\/dev\/null|rngtest --pipe >\/dev\/null/);
assert.match(home, /curl build supporting the/);

console.log("Browser layout and digest formatting: passed");
