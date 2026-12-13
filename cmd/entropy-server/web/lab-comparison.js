"use strict";

// The Source Lab's reference is a separate, fixed analysis window. It never
// enters acquisition, sample meters, previous-frame XOR or the download path.
(() => {
    const $ = id => document.getElementById(id);
    function byteMap(id, text) {
        const canvas = $("lab-" + id + "-map");
        const caption = $("lab-" + (id === "byte" ? "current" : id) + "-stats");
        let buffer = null, plane = null, image = null;
        return (bytes, stats, bit) => {
            if (!bytes) {
                if (buffer) canvas.width = canvas.height = 1;
                image = buffer = null;
                return;
            }
            if (bit < 0) {
                text(caption, "{count} bytes · {entropy} bits/B", {
                    count: bytes.length.toLocaleString(), entropy: stats.entropy.toFixed(4)
                });
            } else {
                text(caption, "Bit {bit} · {percent}% ones", {
                    bit, percent: (100 * stats.bitOnes[bit] / bytes.length).toFixed(2)
                });
            }
            if (buffer === bytes.buffer && plane === bit) return;
            const width = Math.ceil(Math.sqrt(bytes.length)), height = Math.ceil(bytes.length / width);
            const context = canvas.getContext("2d");
            if (!image || canvas.width !== width || canvas.height !== height) {
                canvas.width = width;
                canvas.height = height;
                image = context.createImageData(width, height);
            }
            const pixels = image.data;
            for (let i = 0; i < bytes.length; i++) {
                const gray = bit < 0 ? bytes[i] : ((bytes[i] >> bit) & 1) * 255;
                pixels[i*4] = pixels[i*4+1] = pixels[i*4+2] = gray;
                pixels[i*4+3] = 255;
            }
            // A short file page can have the same canvas dimensions as the
            // preceding page. Padding must not show pixels from that page.
            pixels.fill(0, bytes.length * 4);
            context.putImageData(image, 0, 0);
            buffer = bytes.buffer;
            plane = bit;
        };
    }

    window.EntropyLabComparison = function ({redraw, text}) {
        const analysis = window.EntropyAnalysis;
        const select = $("lab-reference"), pin = $("lab-pin"), refresh = $("lab-new-reference");
        const currentMap = byteMap("byte", text), referenceMap = byteMap("reference", text);
        let current = null, reference = null, fftKey = "";
        if (!globalThis.crypto?.getRandomValues) select.querySelector('[value="crypto"]').disabled = true;

        function replace(bytes) {
            reference = bytes ? {bytes, ...analysis.summarize(bytes)} : null;
            fftKey = "";
            if (!reference) referenceMap(null);
            $("lab-pinned").disabled = select.value !== "pinned";
            refresh.hidden = select.value !== "crypto";
        }
        function clearCurrent() {
            current = null;
            pin.disabled = refresh.disabled = true;
            currentMap(null);
        }
        pin.onclick = () => {
            if (!current) return;
            $("lab-pinned").disabled = false;
            select.value = "pinned";
            replace(new Uint8Array(current.buffer.slice(0)));
            redraw();
        };
        select.onchange = refresh.onclick = () => { replace(null); redraw(); };
        $("lab-plane").onchange = redraw;

        function draw(sample) {
            current = sample;
            const bit = Number($("lab-plane").value);
            pin.disabled = refresh.disabled = !sample;
            $("lab-current-view").hidden = !sample;
            $("lab-plane-info").hidden = !sample && !reference;
            if (bit === -1) text($("lab-plane-info"), "One pixel per byte, in reading order. Black is 0 and white is 255.");
            else text($("lab-plane-info"), "Bit {bit} · black is 0 and white is 1.", {bit});
            if (sample) {
                const bytes = new Uint8Array(sample.buffer);
                currentMap(bytes, sample, bit);
                if (!reference && (select.value === "counter" || select.value === "crypto")) {
                    replace(window.EntropyLabSamples.generate(select.value, bytes.length));
                }
            }
            $("lab-reference-view").hidden = !reference;
            $("lab-overlay-note").hidden = !reference || !sample;
            if (!reference) return;
            referenceMap(reference.bytes, reference, bit);
            if (!sample) return;
            const key = JSON.stringify(sample.fftOptions);
            if (fftKey !== key) {
                reference.fft = analysis.spectrum(reference.bytes, sample.fftOptions);
                fftKey = key;
            }
            return reference;
        }
        return {draw, clearCurrent, destroy() {
            clearCurrent();
            replace(null);
            select.onchange = pin.onclick = refresh.onclick = $("lab-plane").onchange = null;
        }};
    };
})();
