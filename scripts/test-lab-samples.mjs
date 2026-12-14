import assert from "node:assert/strict";
import {createHash} from "node:crypto";
import {readFileSync} from "node:fs";
import vm from "node:vm";
import {standaloneHTML} from "./export-randomness-lab.mjs";
const root=new URL("../cmd/entropy-server/web/",import.meta.url);

// Pin the reviewed standalone release without keeping a second HTML copy.
assert.equal(createHash("sha256").update(standaloneHTML()).digest("hex"),
    "d4f44987470dd5ab9fac0806ebe43f7208295587bc7589c0270debb03872282f",
    "Check the compact lab export against the intended Pages release");

// Run the compact lab's pure sampling functions before its first DOM binding.
const compact={};
const script=readFileSync(new URL("randomness-lab.js",root),"utf8");
vm.runInNewContext(script.split("$('cameraFormat').onchange")[0],compact);
assert(!("facingMode" in compact.cameraConstraints("auto")));
for(const facing of ["user","environment"]){
    const video=compact.cameraConstraints(facing);
    assert.equal(video.facingMode.ideal,facing);
    assert(!("exact" in video.facingMode));
}
assert.match(compact.facingReport("auto","environment"),/Rear camera/);
assert.equal(compact.facingReport("user","user"),"Front camera.");
assert.match(compact.facingReport("user","environment"),/rear camera instead/);
assert.match(compact.facingReport("environment",undefined),/not reported/);
compact.navigator={mediaDevices:{getSupportedConstraints:()=>({})}};
assert.equal(compact.facingSupported(),false);
compact.navigator.mediaDevices.getSupportedConstraints=()=>({facingMode:true});
assert.equal(compact.facingSupported(),true);

for(const size of [1024,4096,16384,65536]){
    for(const [mode,channels] of [["gray",1],["rgb",3],["rgba",4]]){
        const spec=compact.cameraWindow(size,mode);
        assert.equal(spec.side,Math.ceil(Math.sqrt(size/channels)));
        const rgba=Uint8ClampedArray.from({length:4*spec.side**2},(_,i)=>i%256);
        const bytes=compact.cameraBytes(rgba,spec);
        assert.equal(bytes.length,size);
        let preview;
        compact.cameraPreview({
            createImageData:(w,h)=>({data:new Uint8ClampedArray(4*w*h)}),
            putImageData:image=>{preview=image.data;}
        },bytes,spec);
        assert.equal(preview.length,rgba.length);
        if(mode==="gray"){
            assert.deepEqual([...bytes.slice(0,3)],[1,5,9]);
            assert.deepEqual([...preview.slice(0,4)],[1,1,1,255]);
        }else if(mode==="rgb"){
            assert.deepEqual([...bytes.slice(0,6)],[0,1,2,4,5,6]);
            assert.equal(bytes.at(-1),rgba[4*Math.floor(size/3)],"retain the final red byte");
            assert.deepEqual([...preview.slice(0,8)],[0,1,2,255,4,5,6,255]);
            assert(preview.subarray(4*Math.floor(size/3)).every(v=>v===0),"no invented RGB pixels");
        }else{
            assert.deepEqual([...bytes],[...rgba],"include the original alpha channel");
            assert.deepEqual(preview,rgba);
        }
    }
}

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
