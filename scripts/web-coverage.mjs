// Preload only during coverage runs. The Node suites evaluate browser scripts
// with vm, where V8 would otherwise see a shared "evalmachine.<anonymous>".
// Attribute only complete, unmodified assets. Test snippets and transformed
// templates have different offsets and cannot be mapped back this way.
import {readFileSync, readdirSync} from "node:fs";
import vm from "node:vm";

const web = new URL("../cmd/entropy-server/web/", import.meta.url);
const filenames = new Map();
for (const name of readdirSync(web).filter(name => name.endsWith(".js"))) {
    const file = new URL(name, web);
    filenames.set(readFileSync(file, "utf8"), file.href);
}

for (const method of ["runInContext", "runInNewContext"]) {
    const run = vm[method];
    vm[method] = (source, context, options) => {
        const filename = filenames.get(source);
        return run(source, context, filename ? {...options, filename} : options);
    };
}
