"use strict";

(() => {
    const tr = (message, params = {}) => globalThis.window?.EntropyI18n?.t(message, params) ??
        message.replace(/\{(\w+)\}/g, (_, key) => Object.hasOwn(params, key) ? String(params[key]) : `{${key}}`);
    function text(element, message, params = {}) {
        if (globalThis.window?.EntropyI18n) window.EntropyI18n.set(element, message, params);
        else element.textContent = tr(message, params);
    }
    function uiError(message, params = {}) {
        return Object.assign(new Error(tr(message, params)), {uiMessage: message, uiParams: params});
    }
    const $ = id => document.getElementById(id), controls = $("stream-controls");
    let ws = null, endpoint = null, pageActive = true;
    let receivedFrames = 0, receivedBytes = 0, analyzedFrames = 0, analyzedBytes = 0;
    let lastAccepted = -Infinity, fatal = false, closed = false;
    function showNotice(state, message, params = {}) {
        $("stream-notice").hidden = false;
        $("stream-notice").dataset.state = state;
        text($("stream-notice"), message, params);
    }
    const statsClock = window.EntropyDisplayClock.create(() => {
        for (const [id, value] of [["received-bytes", receivedBytes], ["received-frames", receivedFrames],
            ["analysed-bytes", analyzedBytes], ["analysed-frames", analyzedFrames]]) $(id).textContent = value.toLocaleString();
    });
    function statistics() { statsClock.submit(true); }
    function setPaused(value) {
        workspace.setFrozen(value);
        text($("pause-plots"), value ? "Resume plots" : "Pause plots");
        $("pause-plots").setAttribute("aria-pressed", String(value));
        $("analysis-size").disabled = $("analysis-offset").disabled = value;
        text($("capture-state"), value ? "Paused · plots frozen; received counters continue. Pan, inspect or change FFT settings." :
            "Live · receiving continues while plots are paused. Hidden tabs skip analysis.");
        lastAccepted = -Infinity;
    }
    let workspace;
    function fail(message, params = {}) {
        if (fatal || !pageActive) return;
        fatal = true;
        showNotice("error", message, params);
        workspace?.suspend();
        ws?.close();
    }
    try {
        workspace = window.EntropyWorkspace({kind: "stream",
            describe: (data, frozen) => tr(frozen ? "FROZEN FRAME #{frame} · {total} bytes received · [{start}, {end}) analysed · {time} · worker {duration} ms" :
                "LATEST FRAME #{frame} · {total} bytes received · [{start}, {end}) analysed · {time} · worker {duration} ms", {
                    frame: data.frame.toLocaleString(), total: data.totalBytes.toLocaleString(), start: data.offset.toLocaleString(),
                    end: (data.offset + data.analyzedBytes).toLocaleString(), time: new Date(data.time).toLocaleTimeString(), duration: data.analysisMs.toFixed(1)}),
            onAnalyzed(data) { analyzedFrames++; analyzedBytes += data.analyzedBytes; statistics(); },
            onRender() { if (!fatal && !closed) $("stream-notice").hidden = true; },
            onError(message) { fail(message === "ANALYSIS WORKER FAILED" ? message : "{error}", {error: message}); },
            onSelectionChange() { workspace.clear("Waiting for the next frame at the new shared window."); lastAccepted = -Infinity; }
        });
        $("pause-plots").addEventListener("click", () => setPaused(!workspace.frozen));
        document.addEventListener("visibilitychange", () => {
            if (document.hidden) workspace.invalidate(); else { lastAccepted = -Infinity; workspace.redraw(); }
        });
        const args = new URLSearchParams(location.search);
        const quantity = parseOption(args, "bytes", 65536, 32 * 1024 * 1024), refresh = parseOption(args, "refresh", 500, 60000);
        controls.elements.namedItem("bytes").value = quantity; controls.elements.namedItem("refresh").value = refresh;
        endpoint = new URL("/stream", location.href);
        endpoint.protocol = location.protocol === "https:" ? "wss:" : "ws:";
        endpoint.searchParams.set("bytes", quantity); endpoint.searchParams.set("refresh", refresh);
        connect();
    } catch (error) { fatal = true; showNotice("error", error.uiMessage || "{error}", error.uiParams || {error: error.message}); }
    function connect() {
        if (ws !== null || !pageActive || endpoint === null) return;
        const active = new WebSocket(endpoint.href);
        ws = active; active.binaryType = "arraybuffer"; fatal = false; closed = false;
        active.onopen = () => { if (ws === active && pageActive && !fatal) showNotice("waiting", "AWAITING FIRST SAMPLE"); };
        active.onerror = () => {
            if (ws === active) fail("STREAM ERROR — CHECK SERVER AND REQUEST LIMITS");
        };
        active.onclose = () => {
            if (ws !== active || !pageActive) return;
            closed = true; if (!fatal) showNotice("disconnected", "STREAM CLOSED — RELOAD TO RETRY");
        };
        active.onmessage = event => {
            if (ws !== active || !pageActive || fatal) return;
            if (!(event.data instanceof ArrayBuffer) || !event.data.byteLength) {
                fail("UNEXPECTED STREAM FRAME"); return;
            }
            receivedFrames++; receivedBytes += event.data.byteLength; statistics();
            const now = performance.now();
            if (workspace.frozen || document.hidden || now - lastAccepted < 1000 / Number($("display-fps").value)) return;
            const offset = Number($("analysis-offset").value);
            if (!Number.isSafeInteger(offset) || offset < 0 || offset >= event.data.byteLength) {
                showNotice("waiting", "START BYTE MUST BE WITHIN THE RECEIVED FRAME"); return;
            }
            lastAccepted = now;
            workspace.submit(event.data.slice(offset, Math.min(event.data.byteLength, offset + Number($("analysis-size").value))),
                {totalBytes: event.data.byteLength, offset, frame: receivedFrames, time: Date.now(), captureTime: now});
        };
    }
    function parseOption(params, key, fallback, max) {
        const all = params.getAll(key);
        if (!all.length) return fallback;
        const number = Number(all[0]);
        if (all.length !== 1 || !/^\d+$/.test(all[0]) || !Number.isSafeInteger(number) || number < 1 || number > max) throw uiError("{option} MUST BE 1–{max}", {option: key.toUpperCase(), max});
        return number;
    }
    controls.addEventListener("submit", event => {
        event.preventDefault(); if (controls.reportValidity()) location.search = new URLSearchParams(new FormData(controls)).toString();
    });
    window.addEventListener("pagehide", event => {
        pageActive = false; statsClock.cancel();
        const active = ws; ws = null;
        if (active) {
            active.onopen = active.onmessage = active.onerror = active.onclose = null;
            active.close();
        }
        if (event.persisted) workspace?.suspend(); else workspace?.destroy();
    });
    window.addEventListener("pageshow", event => {
        pageActive = true;
        if (event.persisted) { workspace?.resume(); lastAccepted = -Infinity; connect(); }
    });
})();
