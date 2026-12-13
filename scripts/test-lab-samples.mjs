import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import vm from "node:vm";
import {standaloneHTML} from "./export-randomness-lab.mjs";
const root=new URL("../cmd/entropy-server/web/",import.meta.url);

// Pin the reviewed standalone release without keeping a second HTML copy.
assert.equal(createHash("sha256").update(standaloneHTML()).digest("hex"),
    "8cfff61667d6da47c0ddd5f9fc2c5877059c2ed8664b870d19533d8ab7ffb22e",
    "Check the compact lab export against the intended Pages release");

// Exercise the server worklet independently of the single-file export.
const windows=[];
let Capture;
vm.runInNewContext(readFileSync(new URL("randomness-capture.js",root),"utf8"),{
    AudioWorkletProcessor:class {port={postMessage:bytes=>windows.push(Array.from(bytes))}},
    registerProcessor(name,processor){assert.equal(name,"capture");Capture=processor;},
    sampleRate:40
});
const capture=new Capture({processorOptions:{size:4}});
capture.process([[[-1,0]]]);
assert.equal(windows.length,0);
capture.process([[[1,0.5]]]);
assert.deepEqual(windows,[[0,128,255,191]]);
capture.process([[[-1,-1,-1,-1]]]);
assert.equal(windows.length,1,"only one audio window may be in flight");
capture.port.onmessage();
capture.process([[[1]]]);
assert.deepEqual(windows[1],[0,0,0,255],"the next accepted window is the latest four samples");

const context=vm.createContext({Uint8Array,URL,location:{href:"https://example.test/api-sources.html",protocol:"https:"}});
vm.runInContext(readFileSync(new URL("lab-samples.js",root),"utf8"),context);
const lab=context.EntropyLabSamples;
assert.deepEqual(Array.from(lab.pattern("00 ff 3a")),[0,255,58]);
for(const value of ["f","zz","","00".repeat(513)])assert.throws(()=>lab.pattern(value));
assert.deepEqual(Array.from(lab.generate("counter",4,{sequence:254})),[254,255,0,1]);
assert.deepEqual(Array.from(lab.generate("pattern",7,{sequence:2,bytes:Uint8Array.of(1,2,3)})),[3,1,2,3,1,2,3]);
assert.deepEqual(Array.from(lab.generate("constant",3,{value:128})),[128,128,128]);
assert.throws(()=>lab.generate("constant",3,{value:256}));assert.throws(()=>lab.generate("crypto",lab.MAX_BYTES+1));
const requests=[];
const crypto={getRandomValues(bytes){requests.push(bytes.length);bytes.fill(42);}};
const output=lab.generate("crypto",lab.MAX_BYTES,{crypto});
assert.equal(output.length,8388608);assert.equal(requests.length,128);assert.ok(requests.every(n=>n<=65536));assert.ok(output.every(n=>n===42));
const bytes=Uint8Array.of(0,1,127,128,254,255);
assert.deepEqual(Array.from(lab.transform(bytes,"lsb")),[0,255,255,0,0,255]);
assert.equal(lab.transform(bytes,"xor"),null);
assert.deepEqual(Array.from(lab.transform(bytes,"xor",bytes)),[0,0,0,0,0,0]);
const meter=new lab.Meter();meter.reset(100);meter.add(1000,110);assert.equal(meter.snapshot(120).bytesPerSecond,null);
const trend=new lab.MediaTrend();
assert.equal(trend.add(new Uint8Array(300),0),0);
assert.equal(trend.add(bytes,20),undefined);
assert.equal(trend.add(lab.generate("counter",256),100),8);
assert.equal(trend.add(Uint8Array.of(0,255),60001),1);
assert.equal(trend.points.length,2);
assert.equal(trend.points[0].time,100);
for(let ms=60002;ms<130000;ms+=20)trend.add(bytes,ms);
assert.ok(trend.points.length<=601);
assert.deepEqual(Object.keys(trend.points[0]),["time","bits"]);
meter.add(2000,310);let snapshot=meter.snapshot(600);assert.equal(snapshot.bytesPerSecond,6000);assert.equal(snapshot.meanIntervalMs,200);
meter.stop(1100);snapshot=meter.snapshot(9100);assert.equal(snapshot.bytesPerSecond,3000);assert.equal(snapshot.elapsedMs,1000);
assert.equal(lab.endpoint("/stream","http").href,"https://example.test/stream");
for(const [url,kind]of[["http://x.test","http"],["ws://x.test","websocket"],["https://u:p@x.test","http"],["file:///etc/passwd","http"],["https://x.test/#frag","http"]])assert.throws(()=>lab.endpoint(url,kind));
console.log("Lab generators, 64 KiB Web Crypto calls, transformations, meters and URL validation: passed");
