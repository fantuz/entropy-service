// Regenerate the single-file Pages app from the assets embedded by Go.
// No network, external dependencies or checked-in copy of index.html.
import {readFileSync, writeFileSync} from "node:fs";
import {pathToFileURL} from "node:url";

const web = new URL("../cmd/entropy-server/web/", import.meta.url);
const read = name => readFileSync(new URL(name, web), "utf8").replaceAll("\r\n", "\n").trimEnd();

export function standaloneHTML() {
    const css = read("randomness-lab.css").split("/* Embedded service only.")[0].trimEnd();
    // The server loads a same-origin worklet and passes the size as an option.
    // Pages carries that worklet inline, with the chosen window size in its source.
    const worklet = read("randomness-capture.js")
        .replace("constructor({processorOptions})", "constructor()")
        .replace("processorOptions.size", "${job.n}")
        .replaceAll("\n", "\n  ");
    const js = read("randomness-lab.js")
        .replace("  try{await ac.audioWorklet.addModule('/randomness-capture.js')}", () =>
            "  const code=`" + worklet + "`;\n" +
            "  try{await ac.audioWorklet.addModule('data:text/javascript;charset=utf-8,'+encodeURIComponent(code))}")
        .replace(",processorOptions:{size:job.n}", "");
    // Replace the service navigation and styles with the original portfolio shell.
    const html = read("api-randomness.html")
        .replace(" data-i18n-skip", "")
        .replace(/<script src="\/theme\.js"><\/script>[\s\S]*?<link rel="stylesheet" href="\/randomness-lab\.css">/,
            () => "<style>\n" + css + "\n</style>")
        .replace('viewBox="0 0 32 32" aria-hidden="true"', 'viewBox="0 0 32 32" aria-hidden="true" style="stroke-width:3"')
        .replace('href="/api-sources.html"', 'href="../"')
        .replace("Source Lab</a>", "Portfolio</a>")
        .replace(/^  <button .*data-theme-toggle.*\n/m, "")
        .replace(/^<p class="formats">.*\n/m, "")
        .replace('<script src="/randomness-lab.js"></script>', () => "<script>\n" + js + "\n</script>");
    if (/randomness-capture\.js|(?:href|src)="\/|data-theme-toggle|processorOptions/.test(html)) {
        throw new Error("A service dependency remains in the standalone lab");
    }
    return html + "\n";
}

if (process.argv[1] && pathToFileURL(process.argv[1]).href === import.meta.url) {
    if (process.argv.length !== 3) throw new Error("Usage: node scripts/export-randomness-lab.mjs OUTPUT.html");
    writeFileSync(process.argv[2], standaloneHTML());
}
