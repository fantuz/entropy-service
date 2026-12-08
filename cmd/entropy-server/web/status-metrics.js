"use strict";

// Generic, bounded Prometheus charts for the service-status page. The server's
// canonical exposition has a deliberately small, fixed label vocabulary; the
// parser still applies defensive limits so a misconfigured proxy cannot turn
// the browser dashboard into an unbounded DOM or memory consumer.
(() => {
    const MAX_BODY_BYTES = 128 * 1024;
    const MAX_LINES = 1024;
    const MAX_LINE_BYTES = 4096;
    const MAX_SERIES = 96;
    const MAX_LABELS = 16;
    const MAX_LABEL_BYTES = 256;
    const MAX_POINTS = 60;
    const MIN_DRAW_INTERVAL_MS = 500;
    const records = new Map();
    let lastDrawAt = 0;
    let order = [];

    const t = (message, values = {}) => window.EntropyI18n?.t(message, values) ??
        message.replace(/\{(\w+)\}/g, (match, key) => Object.hasOwn(values, key) ? String(values[key]) : match);
    function setText(node, message, values = {}) {
        if (window.EntropyI18n) window.EntropyI18n.set(node, message, values);
        else node.textContent = t(message, values);
    }

    function parseLabels(source) {
        if (!source) return [];
        if (source[0] !== "{" || source.at(-1) !== "}") throw new Error("invalid labels");

        const labels = [];
        const seen = new Set();
        let offset = 1;
        while (offset < source.length - 1) {
            const key = source.slice(offset).match(/^([a-zA-Z_][a-zA-Z0-9_]*)=/);
            if (!key || seen.has(key[1])) throw new Error("invalid labels");
            seen.add(key[1]);
            offset += key[0].length;
            if (source[offset] !== '"') throw new Error("invalid labels");
            offset++;

            let value = "";
            let closed = false;
            while (offset < source.length - 1) {
                const character = source[offset++];
                if (character === '"') { closed = true; break; }
                if (character !== "\\") {
                    value += character;
                } else {
                    const escaped = source[offset++];
                    if (escaped === "n") value += "\n";
                    else if (escaped === "\\" || escaped === '"') value += escaped;
                    else throw new Error("invalid label escape");
                }
                if (value.length > MAX_LABEL_BYTES) throw new Error("label too long");
            }
            if (!closed || labels.length >= MAX_LABELS) throw new Error("invalid labels");
            labels.push([key[1], value]);
            if (source[offset] === ",") {
                offset++;
                if (offset >= source.length - 1) throw new Error("invalid labels");
            }
            else if (offset !== source.length - 1) throw new Error("invalid labels");
        }
        labels.sort((a, b) => a[0].localeCompare(b[0]) || a[1].localeCompare(b[1]));
        return labels;
    }

    function seriesKey(name, labels) {
        return name + labels.map(([key, value]) => `\u0000${key}\u0000${value}`).join("");
    }

    function parse(exposition) {
        if (typeof exposition !== "string" || exposition.length > MAX_BODY_BYTES) {
            throw new Error("metrics response too large");
        }
        const lines = exposition.split(/\r?\n/);
        if (lines.length > MAX_LINES) throw new Error("too many metric lines");

        const help = new Map();
        const types = new Map();
        const samples = [];
        const seen = new Set();
        for (const line of lines) {
            if (!line) continue;
            if (line.length > MAX_LINE_BYTES) throw new Error("metric line too long");

            let match = line.match(/^# HELP ([a-zA-Z_:][a-zA-Z0-9_:]*) (.*)$/);
            if (match) { help.set(match[1], match[2]); continue; }
            match = line.match(/^# TYPE ([a-zA-Z_:][a-zA-Z0-9_:]*) (counter|gauge|histogram|summary|untyped)$/);
            if (match) { types.set(match[1], match[2]); continue; }
            if (line[0] === "#") continue;

            match = line.match(/^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{.*\})?\s+(\S+)(?:\s+\d+)?$/);
            if (!match) throw new Error("invalid metric sample");
            const value = Number(match[3]);
            if (!Number.isFinite(value)) continue;
            const labels = parseLabels(match[2]);
            const key = seriesKey(match[1], labels);
            if (seen.has(key)) throw new Error("duplicate metric series");
            seen.add(key);
            if (samples.length >= MAX_SERIES) throw new Error("too many metric series");
            samples.push({key, name: match[1], labels, raw: match[3], value});
        }

        for (const sample of samples) {
            sample.help = help.get(sample.name) ?? "";
            sample.type = types.get(sample.name) ?? "untyped";
        }
        return samples.sort((a, b) => a.name.localeCompare(b.name) || a.key.localeCompare(b.key));
    }

    function labelText(labels) {
        if (!labels.length) return "";
        return "{" + labels.map(([key, value]) => `${key}=${JSON.stringify(value)}`).join(", ") + "}";
    }

    function makeElement(name, className, text) {
        const element = document.createElement(name);
        if (className) element.className = className;
        if (text !== undefined) element.textContent = text;
        return element;
    }

    function createCard(sample) {
        const card = makeElement("article", "status-series-card");
        const heading = makeElement("h3", "status-series-name", sample.name);
        const labels = makeElement("code", "status-series-labels", labelText(sample.labels));
        if (!sample.labels.length) labels.hidden = true;
        const value = makeElement("output", "status-series-value", "—");
        const canvas = makeElement("canvas", "status-series-plot");
        canvas.width = 256;
        canvas.height = 80;
        canvas.setAttribute("role", "img");
        if (window.EntropyI18n) {
            window.EntropyI18n.attr(canvas, "aria-label", "Metric history for {series}", {series: sample.name + labelText(sample.labels)});
        } else {
            canvas.setAttribute("aria-label", t("Metric history for {series}", {series: sample.name + labelText(sample.labels)}));
        }
        const meta = makeElement("p", "status-series-meta", sample.type.toUpperCase());
        const help = makeElement("p", "status-series-help", sample.help);
        if (!sample.help) setText(help, "Prometheus metric");
        card.append(heading, labels, value, canvas, meta, help);
        return {node: card, value, canvas, history: []};
    }

    function counterDecreased(previous, sample) {
        if (!previous) return false;
        if (/^\+?\d{1,128}$/.test(previous.raw) && /^\+?\d{1,128}$/.test(sample.raw)) {
            try { return BigInt(previous.raw) > BigInt(sample.raw); }
            catch { /* Fall back to the finite plotting values. */ }
        }
        return previous.value > sample.value;
    }

    function draw(record) {
        const canvas = record.canvas;
        const context = canvas.getContext?.("2d");
        if (!context) return;
        const cssWidth = Math.min(512, Math.max(160, Math.round(canvas.getBoundingClientRect?.().width || 256)));
        const cssHeight = 80;
        const scale = Math.min(1.5, window.devicePixelRatio || 1);
        const width = Math.round(cssWidth * scale);
        const height = Math.round(cssHeight * scale);
        if (canvas.width !== width || canvas.height !== height) {
            canvas.width = width;
            canvas.height = height;
        }
        context.setTransform(scale, 0, 0, scale, 0, 0);
        context.clearRect(0, 0, cssWidth, cssHeight);
        const style = getComputedStyle(document.documentElement);
        const line = style.getPropertyValue("--plot-primary").trim() || "#006b48";
        const grid = style.getPropertyValue("--border").trim() || "#bdcfc5";
        context.strokeStyle = grid;
        context.globalAlpha = .55;
        context.beginPath();
        context.moveTo(0, cssHeight - .5);
        context.lineTo(cssWidth, cssHeight - .5);
        context.stroke();
        context.globalAlpha = 1;

        const history = record.history;
        if (!history.length) return;
        const minimum = Math.min(...history.map(point => point.value));
        const maximum = Math.max(...history.map(point => point.value));
        // Scale before subtracting: two valid finite Prometheus samples near
        // opposite float64 limits would otherwise overflow the range to
        // Infinity and hand NaN coordinates to Canvas.
        const magnitude = Math.max(1, Math.abs(minimum), Math.abs(maximum));
        const scaledMinimum = minimum / magnitude;
        const scaledSpan = maximum / magnitude - scaledMinimum;
        const first = history[0].at;
        const span = Math.max(1, history.at(-1).at - first);
        context.strokeStyle = line;
        context.lineWidth = 2;
        context.beginPath();
        history.forEach((point, index) => {
            const x = history.length === 1 ? cssWidth / 2 : (point.at - first) / span * (cssWidth - 4) + 2;
            const ratio = scaledSpan === 0 ? .5 : (point.value / magnitude - scaledMinimum) / scaledSpan;
            const y = cssHeight - 3 - Math.max(0, Math.min(1, ratio)) * (cssHeight - 8);
            if (index === 0) context.moveTo(x, y);
            else context.lineTo(x, y);
        });
        context.stroke();
        if (history.length === 1) {
            context.fillStyle = line;
            context.beginPath();
            context.arc(cssWidth / 2, cssHeight / 2, 2.5, 0, Math.PI * 2);
            context.fill();
        }
    }

    function setScope(count) {
        const scope = document.getElementById("metrics-series-scope");
        if (!scope) return;
        scope.dataset.state = "full";
        setText(scope, "FULL CANONICAL VIEW · {count} SERIES", {count});
    }

    function update(exposition, {at = Date.now()} = {}) {
        const samples = parse(exposition);
        const grid = document.getElementById("metrics-series");
        setScope(samples.length);
        if (!grid) return samples;

        const present = new Set();
        const redraw = at - lastDrawAt >= MIN_DRAW_INTERVAL_MS || lastDrawAt === 0;
        for (const sample of samples) {
            present.add(sample.key);
            let record = records.get(sample.key);
            const created = !record;
            if (!record) {
                record = createCard(sample);
                records.set(sample.key, record);
            }
            if (record.value.textContent !== sample.raw) record.value.textContent = sample.raw;
            if (sample.type === "counter" && counterDecreased(record.history.at(-1), sample)) record.history.length = 0;
            record.history.push({at, raw: sample.raw, value: sample.value});
            if (record.history.length > MAX_POINTS) record.history.splice(0, record.history.length - MAX_POINTS);
            if (redraw || created) draw(record);
        }
        if (redraw) lastDrawAt = at;
        for (const [key, record] of records) {
            if (!present.has(key)) {
                record.node.remove();
                records.delete(key);
            }
        }
        const nextOrder = samples.map(sample => sample.key);
        if (nextOrder.length !== order.length || nextOrder.some((key, index) => key !== order[index])) {
            grid.replaceChildren(...nextOrder.map(key => records.get(key).node));
            order = nextOrder;
        }
        grid.hidden = samples.length === 0;
        return samples;
    }

    function unavailable() {
        records.clear();
        order = [];
        lastDrawAt = 0;
        const grid = document.getElementById("metrics-series");
        if (grid) { grid.replaceChildren(); grid.hidden = true; }
        const scope = document.getElementById("metrics-series-scope");
        if (scope) {
            scope.dataset.state = "unavailable";
            setText(scope, "FULL METRICS REQUIRE SAME-ORIGIN /METRICS");
        }
    }

    function resetHistory() {
        for (const record of records.values()) record.history.length = 0;
        lastDrawAt = 0;
    }

    window.addEventListener("entropythemechange", () => {
        for (const record of records.values()) draw(record);
    });

    window.EntropyStatusMetrics = {parse, update, unavailable, resetHistory};
})();
