"use strict";

// Help starts closed on navigation and when the browser restores a cached page.
window.addEventListener("pageshow", () => {
    for (const details of document.querySelectorAll(".lab-help details")) details.open = false;
});

// pagehide releases the analysis worker and sources. A cached page needs a
// fresh workspace before it can sample again; media is never resumed silently.
window.addEventListener("pageshow", event => { if(event.persisted)location.reload(); });

(() => {
    const t = (message, values = {}) => window.EntropyI18n?.t(message, values) ??
        message.replace(/\{(\w+)\}/g, (match, key) => Object.hasOwn(values, key) ? String(values[key]) : match);
    function setText(node, message, values = {}) {
        if (window.EntropyI18n) window.EntropyI18n.set(node, message, values);
        else node.textContent = t(message, values);
    }
    const $=id=>document.getElementById(id), helpers=window.EntropyLabSamples;
    const guidance=window.EntropyLabRegistration;
    function browserExample(kind){const example=guidance.schemaFor(kind).example;return location.protocol==="https:"?example.replace(/^http:/,"https:").replace(/^ws:/,"wss:"):example;}
    function endpoint(raw,protocol,kind){try{return helpers.endpoint(raw,protocol);}catch(error){throw new Error(`${error.message}. Example: ${browserExample(kind)}`);}}
    if($("lab-page-preset"))for(const preset of guidance.pagePresets){const option=document.createElement("option");option.value=preset.url;setText(option,preset.label);$("lab-page-preset").append(option);}
    const meter=new helpers.Meter(), storageKey="entropy-service:lab:measurements:v1", records=[];
    try {
        const raw=sessionStorage.getItem(storageKey);
        if(raw&&raw.length<=131072){
            const saved=JSON.parse(raw);
            if(Array.isArray(saved))records.push(...saved.filter(record=>typeof record?.source==="string"&&typeof record?.representation==="string"&&
                Number.isSafeInteger(record?.window?.bytes)&&record.window.bytes>0&&record.window.bytes<=helpers.MAX_BYTES&&
                Number.isFinite(record?.statistics?.entropy)&&record.statistics.entropy>=0&&record.statistics.entropy<=8&&
                (record?.meter?.bytesPerSecond===null||Number.isFinite(record?.meter?.bytesPerSecond))).slice(-50));
        }
    }catch(_){/* Restricted storage leaves measurements usable in memory. */}
    let generation=0,controller=null,cleanup=null,running=false,paused=false,once=false,finishing=false;
    let options=null,lastInput=null,previous=null,lastAccepted=-Infinity,finalFrame=0,frame=0,analysedBytes=0,analysedFrames=0;
    let lastSubmittedFrame=0,catalog={sources:[],allowed:false,max_bytes:helpers.MAX_BYTES};
    let audioRequest=0,disposed=false;
    const audioHelp=$("lab-audio-help")?.dataset.i18n||$("lab-audio-help")?.querySelector("[data-i18n]")?.dataset.i18n||$("lab-audio-help")?.textContent;
    let audioNotice="";
    function updateAudioHelp(){if($("lab-audio-help"))setText($("lab-audio-help"),audioNotice?audioNotice+" "+audioHelp:audioHelp);}
    async function refreshAudioInputs(){
        if(!$("lab-audio-device")||disposed)return;
        const request=++audioRequest;
        $("lab-audio-refresh").disabled=true;
        try{
            const devices=await window.EntropyLabAdapters.audioInputs();
            if(disposed||request!==audioRequest)return;
            if(devices===null){audioNotice="This browser cannot list audio devices. Select the physical input in system sound settings, then use Microphone PCM with System default.";updateAudioHelp();return;}
            const select=$("lab-audio-device"),selected=select.value;
            const option=document.createElement("option");option.value="";setText(option,"System default");select.replaceChildren(option);
            devices.forEach((device,index)=>{
                const option=document.createElement("option");option.value=device.id;if(device.label)option.textContent=device.label;else setText(option,"Audio input {number}",{number:index+1});select.append(option);
            });
            if(selected&&!devices.some(device=>device.id===selected)){
                const missing=document.createElement("option");missing.value=selected;setText(missing,"Selected input unavailable");missing.dataset.unavailable="true";select.append(missing);
            }
            select.value=selected;
            audioNotice="";updateAudioHelp();
        }catch(_){if(!disposed&&request===audioRequest){audioNotice="Could not list audio inputs. Check this site's audio permission or use System default.";updateAudioHelp();}}
        finally{if(!disposed&&request===audioRequest)$("lab-audio-refresh").disabled=false;}
    }
    const audioKind=kind=>["microphone","linein","media"].includes(kind);
    // Keep the facing report independent of the microphone level notice in
    // combined mode. Undefined means no capture yet, null an unknown direction.
    let cameraResult;
    function describeCamera(){
        const select=$("lab-camera-facing");
        if(!select||!["camera","media"].includes($("lab-kind").value))return;
        select.disabled=!window.EntropyLabAdapters.facingSupported();
        if(select.disabled)select.value="auto";
        const actual={user:"Front camera selected.",environment:"Rear camera selected.",
            left:"Left-facing camera selected.",right:"Right-facing camera selected."};
        setText($("lab-camera-actual"),cameraResult===undefined?"":actual[cameraResult]||"Camera direction not reported. Check the preview.");
        let note="";
        if(select.disabled)note="This browser supports automatic camera selection only.";
        else if(cameraResult===undefined)note="Check the preview to confirm which camera the browser uses.";
        else if(cameraResult&&select.value!=="auto"&&select.value!==cameraResult)
            note="The browser selected a different camera than requested.";
        setText($("lab-camera-note"),note);
    }
    const audioDevicesChanged=()=>{if(audioKind($("lab-kind").value))void refreshAudioInputs();};
    const trends={audio:new helpers.MediaTrend(),camera:new helpers.MediaTrend()};
    function clearTrends(){
        if(!$("lab-trends"))return;
        for(const [id,trend] of Object.entries(trends)){
            trend.points.length=0;
            $(id+"-reading").textContent="—";
            $(id+"-history").removeAttribute("d");
        }
    }
    function trendSample(id,bytes,now) {
        const trend=trends[id],bits=trend.add(bytes,now);
        if(bits===undefined)return;
        $(id+"-reading").textContent=bits.toFixed(4);
        const points=trend.points.map(p=>`${(499-(now-p.time)*498/60000).toFixed(1)},${(59-p.bits*58/8).toFixed(2)}`);
        $(id+"-history").setAttribute("d","M"+points.join(" L")+" h.1");
    }
    $("lab-audio-refresh")?.addEventListener("click",()=>void refreshAudioInputs());
    if($("lab-audio-device"))navigator.mediaDevices?.addEventListener?.("devicechange",audioDevicesChanged);
    function status(state,text,values={}){$("lab-status").dataset.state=state;setText($("lab-status"),text,values);}
    // The socket lab shares this script but has no file controls. Keep the
    // committed page separate from a jump number the user is still typing.
    const pageInput=$("lab-file-page");
    let filePage=1,replayFile=false;
    function fileControls(page){
        if(!pageInput||$("lab-kind").value!=="file")return;
        const file=$("lab-file").files[0],size=Number($("lab-bytes").value);
        const pages=file?.size&&Number.isSafeInteger(size)&&size>0?Math.ceil(file.size/size):0;
        const locked=!pages||running&&!once;
        if(page!==undefined||filePage>pages){
            filePage=Math.max(1,Math.min(pages,page??filePage));
            pageInput.value=filePage;
        }
        pageInput.max=Math.max(1,pages);
        pageInput.disabled=$("lab-file-go").disabled=locked;
        // With XOR the first page is the baseline for page two.
        $("lab-file-prev").disabled=locked||filePage<=($("lab-transform").value==="xor"?2:1);
        $("lab-file-next").disabled=locked||filePage>=pages;
        if(!pages){setText($("lab-file-range"),"Choose a nonempty local file");return;}
        const start=(filePage-1)*size;
        setText($("lab-file-range"),"Page {page} of {pages} · bytes [{start}, {end}) of {total}",{
            page:filePage.toLocaleString(),pages:pages.toLocaleString(),start:start.toLocaleString(),
            end:Math.min(file.size,start+size).toLocaleString(),total:file.size.toLocaleString()});
    }
    function buttons(){
        $("lab-start").disabled=$("lab-once").disabled=running;
        $("lab-stop").disabled=!running;
        $("pause-plots").disabled=!running||once;
        setText($("pause-plots"),!running?"Plots frozen":paused?"Resume plots":"Pause plots");
        $("pause-plots").setAttribute("aria-pressed",String(paused||!running));
        $("analysis-size").disabled=$("analysis-offset").disabled=running&&paused;
        const have=workspace.sample?.sourceId===generation;
        $("lab-record").disabled=$("lab-download").disabled=!have;
        $("lab-export").disabled=!records.length;
        fileControls();
        if($("lab-monitor"))$("lab-monitor").disabled=$("lab-kind").value!=="media"||paused||finishing||running&&once;
    }
    const meterClock=window.EntropyDisplayClock.create(()=>{
        const data=meter.snapshot(performance.now());
        $("lab-input-bytes").textContent=data.bytes.toLocaleString();$("lab-input-frames").textContent=data.frames.toLocaleString();
        setText($("lab-input-unit"),data.frames===1?"sample":"samples");
        $("lab-rate").textContent=data.bytesPerSecond===null?"—":(data.bytesPerSecond/1e6).toFixed(4);
        $("lab-interval").textContent=data.meanIntervalMs===null?"—":data.meanIntervalMs.toFixed(2);
        $("lab-analysis-bytes").textContent=analysedBytes.toLocaleString();$("lab-analysis-frames").textContent=analysedFrames.toLocaleString();
        setText($("lab-analysis-unit"),analysedFrames===1?"window":"windows");
    });
    function updateMeters(){meterClock.submit(true);}
    const workspace=window.EntropyWorkspace({kind:"stream",isFile:()=>options?.kind==="file",
        describe:data=>t("{source} · {representation} · sample #{frame} · [{start}, {end}) of {total} bytes · worker {milliseconds} ms",{source:data.sourceName,representation:data.representation,frame:data.frame.toLocaleString(),start:data.offset.toLocaleString(),end:(data.offset+data.analyzedBytes).toLocaleString(),total:data.totalBytes.toLocaleString(),milliseconds:data.analysisMs.toFixed(1)}),
        onAnalyzed(data){if(data.sourceId===generation){analysedFrames++;analysedBytes+=data.analyzedBytes;updateMeters();}},
        onRender(data){
            if(data.sourceId!==generation)return;
            if(options.kind==="file"&&!data.reanalysis){
                const page=Math.floor(data.offset/options.size)+1;
                if(page!==filePage)fileControls(page);
            }
            if(finishing&&data.frame===finalFrame){finishing=false;workspace.setFrozen(true);status("ready","Sample captured · source released");}
            buttons();
        },
        onError(message){stop("error",message);},
        onSelectionChange(){workspace.clear("Window changed · sample again to analyse the new selection.");lastAccepted=-Infinity;buttons();}
    });
    function stopTransport(){controller?.abort();controller=null;const close=cleanup;cleanup=null;if(close)close();if(options)options.credentials=null;meter.stop(performance.now());running=false;updateMeters();}
    function stop(state="disconnected",message="Source stopped · plots frozen"){
        finishing=false;stopTransport();workspace.setFrozen(true);paused=false;status(state,message);buttons();
    }
    function finish(message,ended=false){
        const wasPaused=paused;stopTransport();paused=false;
        if(options.kind==="file"&&ended){
            replayFile=!once;
            if(options.transform==="xor"&&(!lastInput||previous?.length!==options.size)){
                const warning="XOR needs two equal-length pages. Choose a full page or switch to Original bytes.";
                setText($("lab-transport-info"),warning);
                if(!lastInput){workspace.setFrozen(true);status("error",warning);buttons();return;}
            }
        }
        if(wasPaused){workspace.setFrozen(true);status("disconnected",message+" · plots frozen");}
        else if(lastInput){
            finalFrame=lastInput.frame;
            if(workspace.sample?.frame===finalFrame&&workspace.sample.sourceId===generation){workspace.setFrozen(true);status("ready",message+" · source released");}
            else{
                finishing=true;
                status("waiting",message+" · finishing analysis");
                if(lastSubmittedFrame!==finalFrame)submit(lastInput,true);
            }
        }
        else{workspace.setFrozen(true);status("disconnected",message+" · no complete represented sample");}
        buttons();
    }
    function submit(sample,force=false){
        if(!sample)return;
        const now=performance.now();
        if(!force&&(paused||document.hidden||now-lastAccepted<1000/Number($("display-fps").value)))return;
        const offset=Number($("analysis-offset").value);
        if(!Number.isSafeInteger(offset)||offset<0||offset>=sample.bytes.length){
            if(force){
                finishing=false;workspace.setFrozen(true);
                if(options.kind==="file"){
                    fileControls(sample.fileOffset/options.size+1);
                    workspace.clear("Start byte must be within the represented sample");
                }
            }
            status("error","Start byte must be within the represented sample");return;
        }
        lastAccepted=now;lastSubmittedFrame=sample.frame;
        workspace.submit(sample.bytes.buffer.slice(sample.bytes.byteOffset+offset,sample.bytes.byteOffset+Math.min(sample.bytes.length,offset+Number($("analysis-size").value))),
            {totalBytes:options.kind==="file"?options.file.size:sample.bytes.length,offset:sample.fileOffset+offset,sourceId:generation,frame:sample.frame,time:sample.time,captureTime:sample.captureTime,
                sourceName:options.label,representation:options.transform,encoding:sample.encoding,audioMetadata:sample.audioMetadata});
    }
    function capture(bytes,encoding,token,audioMetadata,image,fileOffset=0){
        if(token!==generation||!controller||controller.signal.aborted)return;
        const valid=data=>data instanceof Uint8Array&&data.length>0&&data.length<=Math.min(helpers.MAX_BYTES,catalog.max_bytes);
        if(!valid(bytes)||(options.kind==="media"&&!valid(image?.bytes))){stop("error","Source sample exceeds the configured lab byte limit (at most 8 MiB)");return;}
        const now=performance.now();
        if(!paused){
            if(audioKind(options.kind))trendSample("audio",bytes,now);
            if(options.kind==="camera"||image)trendSample("camera",image?.bytes??bytes,now);
        }
        if(image&&options.monitor==="camera"){
            bytes=image.bytes;encoding=image.encoding;audioMetadata=undefined;
        }
        meter.add(bytes.length,now);frame++;
        const output=helpers.transform(bytes,options.transform,previous);
        previous=options.transform==="xor"?bytes.slice():null;
        setText($("lab-source-info"),"{source} · {encoding} · representation: {representation}",{source:options.label,encoding,representation:options.transform});
        if($("lab-body-preview")&&(options.selection==="http"||options.registeredKind==="webpage"))$("lab-body-preview").textContent=new TextDecoder().decode(bytes.subarray(0,2048));
        updateMeters();
        if(!output){status("waiting","XOR warming up · needs two equal-length samples");return;}
        lastInput={bytes:output,encoding,frame,fileOffset,time:Date.now(),captureTime:now,audioMetadata:options.transform==="raw"?audioMetadata:undefined};
        status("ready",paused?"Receiving · plots paused":"Source active");
        if(once){finish("One sample collected");return;}
        submit(lastInput);
    }
    function readOptions(){
        if(!$("lab-config").reportValidity())return null;
        const selected=$("lab-kind").value,size=Number($("lab-bytes").value),refresh=Number($("lab-refresh").value);
        const result={kind:selected,selection:selected,size,refresh,maxBytes:Math.min(helpers.MAX_BYTES,catalog.max_bytes),cadenceApplied:!["websocket","serial"].includes(selected),transform:$("lab-transform").value,label:$("lab-kind").selectedOptions[0].textContent,
            value:Number($("lab-constant")?.value||0),pattern:selected==="pattern"?helpers.pattern($("lab-pattern").value):Uint8Array.of(0,255),
            file:$("lab-file")?.files[0],resolution:$("lab-resolution")?.value||"320x240",format:$("lab-format")?.value||"rgb",baud:Number($("lab-baud")?.value||115200)};
        if(selected==="camera"||selected==="media")result.cameraFacing=$("lab-camera-facing").value;
        if(selected==="media"){
            result.monitor=$("lab-monitor").value;
            result.label=$("lab-monitor").selectedOptions[0].textContent;
        }
        if(audioKind(selected)){
            const input=$("lab-audio-device");
            if(input.selectedOptions[0]?.dataset.unavailable)throw new Error("Selected audio input is unavailable; refresh inputs and choose another device or System default");
            result.audioDeviceId=input.value;result.audioChannel=$("lab-audio-channel").value;
            if(selected==="linein"&&!result.audioDeviceId)throw new Error("Choose a line-in / external input; allow microphone permission in your browser and refresh inputs if needed");
        }
        if(selected==="self-ws"||selected==="self-http"||selected==="peer-ws"||selected==="peer-http"){
            const base=selected.startsWith("self")?new URL(location.href):endpoint($("lab-url").value,"http",selected==="peer-ws"?"entropy-ws":"entropy-http");
            const websocket=selected.endsWith("ws");
            const url=new URL(websocket?"/stream":"/v1/data/random",base);
            url.searchParams.set("bytes",size);url.searchParams.set("refresh",refresh);
            if(websocket)url.protocol=url.protocol==="https:"?"wss:":"ws:";
            result.kind=websocket?"websocket":"http";result.url=url.href;result.label+=` · ${base.host}`;
        }else if(selected==="bridge"||selected==="rtsp"||(selected==="http"&&$("lab-http-route")?.value==="registered")){
            const source=catalog.sources.find(value=>value.id===$("lab-registered").value);
            if(!source)throw new Error("No active matching source: save the registry on the server and restart with -lab-sources=lab-sources.json");
            if(!catalog.allowed)throw new Error("Bridge access is restricted: use a loopback client or the operator's -lab-allow-remote configuration");
            if(size>Math.min(source.max_bytes,catalog.max_bytes))throw new Error("Sample exceeds the registered source byte limit");
            const url=new URL("/lab/stream",location.href);url.protocol=location.protocol==="https:"?"wss:":"ws:";
            url.searchParams.set("source",source.id);url.searchParams.set("bytes",size);url.searchParams.set("refresh",refresh);
            url.searchParams.set("events","1");
            result.kind="websocket";result.events=true;result.registeredId=source.id;result.registeredKind=source.kind;result.url=url.href;result.label=`Registered ${source.name} (${source.kind})`;
            if(selected==="rtsp"){
                if(!source.width)throw new Error("Choose a registered RTSP/ONVIF camera");
                result.camera={width:source.width,height:source.height};result.preview=$("lab-show-preview").checked;
                result.credentials={username:$("lab-camera-user").value,password:$("lab-camera-password").value};
                if(result.credentials.password&&!result.credentials.username)throw new Error("Enter a camera username with the password");
                if((result.credentials.username||result.credentials.password)&&location.protocol!=="https:"&&!["localhost","127.0.0.1","[::1]"].includes(location.hostname))throw new Error("Use HTTPS to send camera credentials to a remote entropy-server");
                if(result.preview&&source.width*source.height*3>catalog.max_bytes)throw new Error("Preview exceeds server byte limit; choose a smaller registered camera size or disable preview");
                $("lab-camera-password").value="";
                url.searchParams.set("preview",result.preview?"1":"0");result.url=url.href;
            }
        }else if(selected==="http"||selected==="websocket"){
            const url=endpoint($("lab-url").value,selected,selected);result.url=url.href;result.label+=` · ${url.host}`;
        }
        return result;
    }
    async function start(single=false){
        let requested;try{requested=readOptions();}catch(error){status("error",error.message);return;}
        if(!requested)return;
        if(requested.kind==="file"){
            if(!requested.file?.size){status("error","Choose a nonempty local file");return;}
            if(pageInput&&!pageInput.reportValidity())return;
            const page=replayFile&&!single?1:Number(pageInput?.value||1);
            requested.fileOffset=(page-1)*requested.size;
            requested.single=single;
            replayFile=false;
            fileControls(page);
            setText($("lab-source-info"),"");
        }
        stopTransport();generation++;options=requested;once=single;finishing=false;paused=false;running=true;
        cameraResult=undefined;describeCamera();
        clearTrends();
        setText($("lab-transport-info"),"");
        if($("lab-body-preview"))$("lab-body-preview").textContent="";
        lastInput=null;previous=null;frame=0;analysedBytes=0;analysedFrames=0;lastAccepted=-Infinity;lastSubmittedFrame=0;
        meter.reset(performance.now());workspace.clear();workspace.setFrozen(false);controller=new AbortController();
        const signal=controller.signal,token=generation;
        status("waiting","Connecting or awaiting source permission…");buttons();updateMeters();
        try{
            const close=await window.EntropyLabAdapters.start(options,{signal,video:$("lab-video"),
                info(message,key=message,values={}){if(token===generation&&!signal.aborted)setText($("lab-transport-info"),key,values);},
                cameraInfo(actual){if(token===generation&&!signal.aborted){cameraResult=actual;describeCamera();}},
                previewEnabled:()=>$("lab-show-preview").checked,previewCanvas:$("lab-network-preview"),
                ready(){if(token===generation&&!signal.aborted){meter.reset(performance.now());status("waiting","Source ready · awaiting sample");if(audioKind(options.kind))void refreshAudioInputs();}},
                emit:(bytes,encoding,audioMetadata,image,fileOffset)=>capture(bytes,encoding,token,audioMetadata,image,fileOffset),
                end:message=>{if(token===generation&&!signal.aborted)finish(message,true);},
                error:error=>{if(token===generation&&!signal.aborted)stop("error",error.message);}
            });
            if(token!==generation||signal.aborted)close?.();else cleanup=close;
        }catch(error){if(token===generation&&!signal.aborted)stop("error",error.message);}
    }
    function sourceFields(refreshDevices=true){
        const kind=$("lab-kind").value;
        if(document.body.dataset.lab==="sources")$("lab-catalog-info").hidden=kind!=="rtsp";
        if(refreshDevices&&audioKind(kind))void refreshAudioInputs();
        const serverHTTP=kind==="http"&&$("lab-http-route")?.value==="registered";
        if($("lab-registered")){
            const select=$("lab-registered"),selected=select.value;
            const available=catalog.sources.filter(source=>document.body.dataset.lab==="sources"?source.width>0:serverHTTP?["http","webpage","entropy-http"].includes(source.kind):!source.width);
            if(select.dataset.ids!==available.map(source=>source.id).join("|")){
                select.replaceChildren();
                for(const source of available){const option=document.createElement("option");option.value=source.id;option.textContent=`${source.name} (${source.kind})`;select.append(option);}
                if(!available.length){const option=document.createElement("option");option.value="";setText(option,"No matching registrations");select.append(option);}
                if(available.some(source=>source.id===selected))select.value=selected;
                select.dataset.ids=available.map(source=>source.id).join("|");
            }
        }
        document.querySelectorAll("[data-modes]").forEach(label=>{
            label.hidden=!label.dataset.modes.split(" ").includes(kind);
            if(label.querySelector("#lab-url"))label.hidden=label.hidden||serverHTTP;
            if(label.querySelector("#lab-registered")&&kind==="http")label.hidden=!serverHTTP;
            if(label.querySelector("#lab-page-preset"))label.hidden=label.hidden||serverHTTP;
            label.querySelectorAll("input,select").forEach(control=>{control.disabled=label.hidden;});
        });
        if($("lab-url"))$("lab-url").required=["peer-ws","peer-http","http","websocket"].includes(kind)&&!serverHTTP;
        if($("lab-url-label")){
            const sourceKind=kind==="websocket"?"websocket":kind==="peer-ws"?"entropy-ws":kind==="peer-http"?"entropy-http":"webpage",schema=guidance.schemaFor(sourceKind);
            setText($("lab-url-label"),schema.label);$("lab-url").placeholder=browserExample(sourceKind);
        }
        if($("lab-file"))$("lab-file").required=kind==="file";
        describeCamera();
        $("lab-preview-card").hidden=!["camera","media","rtsp"].includes(kind);
        const source=catalog.sources.find(value=>value.id===$("lab-registered")?.value);
        if($("lab-route-help")){
            let hint="";
            if(kind==="http"){
                if(serverHTTP)hint=source?"Server route: reads a registered endpoint using entropy-server's network access. "+guidance.schemaFor(source.kind).help:"No HTTP sources are active. Download/import a registry, restart with -lab-sources=lab-sources.json, then select its source ID here.";
                else hint="Browser route: the target must allow CORS; this page cannot grant that permission. Try HTTPBin or the public README examples. For ordinary pages, register a webpage source and restart with -lab-sources=lab-sources.json.";
                if(!serverHTTP){const preset=guidance.pagePresets.find(p=>p.url===$("lab-page-preset").value);if(preset)hint=preset.hint+" "+hint;}
            }else if(kind==="bridge"&&source)hint=guidance.schemaFor(source.kind).help;
            else if(["websocket","peer-ws","peer-http"].includes(kind))hint=guidance.schemaFor(kind==="websocket"?kind:kind==="peer-ws"?"entropy-ws":"entropy-http").help;
            setText($("lab-route-help"),hint);
        }
        if($("lab-body-card"))$("lab-body-card").hidden=kind!=="http"&&!(kind==="bridge"&&source?.kind==="webpage");
        const limit=Math.min(helpers.MAX_BYTES,catalog.max_bytes,kind==="bridge"||kind==="rtsp"||serverHTTP?source?.max_bytes||helpers.MAX_BYTES:helpers.MAX_BYTES);
        $("lab-bytes").max=limit;if(Number($("lab-bytes").value)>limit)$("lab-bytes").value=limit;
        fileControls();
    }
    if(pageInput){
        pageInput.required=true;
        const seek=delta=>{
            if(pageInput.disabled||disposed)return;
            if(delta)fileControls(filePage+delta);
            void start(true);
        };
        pageInput.addEventListener("input",()=>{replayFile=false;});
        pageInput.addEventListener("keydown",event=>{if(event.key==="Enter"){event.preventDefault();seek(0);}});
        $("lab-file-go").addEventListener("click",()=>seek(0));
        $("lab-file-prev").addEventListener("click",()=>seek(-1));
        $("lab-file-next").addEventListener("click",()=>seek(1));
        for(const id of ["lab-file","lab-bytes"])$(id).addEventListener("change",()=>{replayFile=false;fileControls(1);});
    }
    $("lab-config").addEventListener("submit",event=>{event.preventDefault();void start(false);});
    $("lab-config").addEventListener("change",()=>{cameraResult=undefined;clearTrends();});
    $("lab-monitor")?.addEventListener("change",()=>{
        // Changing the inspected input never changes the device grant. Start
        // a new worker epoch and XOR baseline so neither can mix input types.
        if(!running||options?.kind!=="media"||paused||once)return;
        options.monitor=$("lab-monitor").value;
        options.label=$("lab-monitor").selectedOptions[0].textContent;
        lastInput=previous=null;lastAccepted=-Infinity;lastSubmittedFrame=0;
        analysedFrames=analysedBytes=frame=0;meter.reset(performance.now());
        workspace.clear();setText($("lab-source-info"),"");
        status("waiting","Source ready · awaiting sample");updateMeters();buttons();
    });
    $("lab-show-preview").addEventListener("change",()=>{
        if($("lab-kind").value==="rtsp"&&running)stop("disconnected","Preview changed · Start to apply");
        $("lab-video").hidden=!$("lab-show-preview").checked||!$("lab-video").srcObject;
        if(!$("lab-show-preview").checked){$("lab-network-preview").hidden=true;$("lab-network-preview").width=$("lab-network-preview").width;}
    });
    $("lab-page-preset")?.addEventListener("change",()=>{if($("lab-page-preset").value)$("lab-url").value=$("lab-page-preset").value;});
    $("lab-once").addEventListener("click",()=>void start(true));$("lab-stop").addEventListener("click",()=>stop());
    $("lab-config").addEventListener("change",()=>{stop();workspace.clear();lastInput=null;setText($("lab-transport-info"),"");if($("lab-body-preview"))$("lab-body-preview").textContent="";setText($("lab-source-info"),"No source active.");sourceFields();status("waiting","Settings changed · Start or Sample once to apply");buttons();});
    $("pause-plots").addEventListener("click",()=>{paused=!paused;workspace.setFrozen(paused);lastAccepted=-Infinity;buttons();status("ready",paused?"Receiving · plots paused":"Source active");});
    document.addEventListener("visibilitychange",()=>{if(document.hidden&&running)stop("disconnected","Hidden tab · source stopped");});
    function download(blob,name){
        const url=URL.createObjectURL(blob),anchor=document.createElement("a");anchor.href=url;anchor.download=name;anchor.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
    }
    $("lab-download").addEventListener("click",()=>{
        const sample=workspace.sample;if(sample?.sourceId!==generation)return;
        const range=options.kind==="file"?`-${sample.offset}-${sample.offset+sample.analyzedBytes}`:"";
        download(new Blob([sample.buffer.slice(0)],{type:"application/octet-stream"}),`entropy-lab-${options.monitor??options.kind}-${options.transform}${range}.bin`);
    });
    function renderRecords(){
        const body=$("lab-measurements").tBodies[0];body.replaceChildren();
        const labels=["Source","Representation","Window bytes","Shannon bits/B","Session sampled MB/s"];
        for(const record of records){
            const row=document.createElement("tr");row.setAttribute("role","row");
            const values=[record.source,record.representation,record.window.bytes.toLocaleString(),record.statistics.entropy.toFixed(6),record.meter.bytesPerSecond===null?"—":(record.meter.bytesPerSecond/1e6).toFixed(4)];
            values.forEach((value,index)=>{
                const cell=document.createElement("td"),content=document.createElement("span");cell.setAttribute("role","cell");cell.dataset.label=t(labels[index]);content.textContent=value;cell.append(content);
                if(index===0){
                    const note=document.createElement("small");note.className="lab-record-note";
                    setText(note,record.capturedAt?(record.frozen?"Frozen sample #{frame} · {time}":"Live sample #{frame} · {time}"):(record.frozen?"Frozen sample #{frame} · capture time unavailable":"Live sample #{frame} · capture time unavailable"),{frame:record.window.frame,time:record.capturedAt?new Date(record.capturedAt).toLocaleTimeString():""});
                    content.append(note);cell.title=t(record.capturedAt?"Captured: {captured}\nRecorded: {recorded}\nMeters describe the source session at recording time.":"Captured: unavailable (older record)\nRecorded: {recorded}\nMeters describe the source session at recording time.",{captured:record.capturedAt,recorded:record.recordedAt||record.timestamp});
                }
                row.append(cell);
            });body.append(row);
        }
        try{sessionStorage.setItem(storageKey,JSON.stringify(records));}catch(_){}
        buttons();
    }
    $("lab-record").addEventListener("click",()=>{
        const sample=workspace.sample;if(sample?.sourceId!==generation)return;
        const recordedAt=new Date().toISOString(),now=performance.now();
        records.push({timestamp:recordedAt,recordedAt,capturedAt:new Date(sample.time).toISOString(),sampleAgeMs:Math.max(0,now-sample.captureTime),source:sample.sourceName,encoding:sample.encoding,representation:sample.representation,
            sourceKind:options.monitor??options.selection,transportKind:options.kind,registeredSource:options.registeredId||null,upstreamKind:options.registeredKind||null,settings:{sampleBytes:options.size,cadenceMs:options.refresh,cadenceApplied:options.cadenceApplied},window:{offset:sample.offset,bytes:sample.analyzedBytes,frame:sample.frame},
            statistics:{entropy:sample.entropy,mean:sample.mean,stddev:sample.stddev,ones:sample.ones,zeros:sample.zeros,bitOnes:Array.from(sample.bitOnes)},
            meter:{...meter.snapshot(now),scope:"source-session",measuredAt:recordedAt},frozen:workspace.frozen});
        if(records.length>50)records.shift();renderRecords();
    });
    $("lab-clear-records").addEventListener("click",()=>{records.length=0;renderRecords();});
    $("lab-export").addEventListener("click",()=>download(new Blob([JSON.stringify({format:"entropy-lab-measurements-v1",rateUnit:"sampled bytes/second",records},null,2)],{type:"application/json"}),"entropy-lab-measurements.json"));
    if($("lab-registered"))void(async()=>{
        try{
            const response=await fetch("/lab/sources",{cache:"no-store"});if(!response.ok)throw new Error(response.status===403?"Registered sources are restricted. Use this instance's localhost address or ask its operator to configure LAB access.":"Source catalog unavailable");catalog=await response.json();
            if(!Array.isArray(catalog.sources))throw new Error("Invalid source catalog");
            if(typeof catalog.platform==="string"&&Array.isArray(catalog.source_kinds)&&catalog.source_kinds.every(kind=>typeof kind==="string")){
                const info=$("lab-platform-info");
                setText(info,"Server: {platform}. LAB registration types: {kinds}. Network cameras also require FFmpeg.",
                    {platform:({linux:"Linux",windows:"Windows",darwin:"macOS"})[catalog.platform]||catalog.platform,kinds:catalog.source_kinds.join(", ")});
                info.hidden=false;
            }
            $("lab-registered").replaceChildren();
            const available=catalog.sources.filter(source=>document.body.dataset.lab==="sources"?source.width>0:!source.width);
            for(const source of available){const option=document.createElement("option");option.value=source.id;option.textContent=`${source.name} (${source.kind})`;$("lab-registered").append(option);}
            if(!available.length){const option=document.createElement("option");option.value="";setText(option,"No sources registered");$("lab-registered").append(option);}
            setText($("lab-catalog-info"),catalog.sources.length?(catalog.allowed?"{count} registered source(s) · bridge available · operator setup: -lab-sources=FILE":"{count} registered source(s) · bridge restricted to loopback clients · operator setup: -lab-sources=FILE"):document.body.dataset.lab==="sources"?"No network-camera registrations are active. Local browser sources work without a registry. Install the prepared JSON and restart with -lab-sources=lab-sources.json to add network cameras.":"No registered sources are active. Preparing JSON here does not load it: save it on the server and restart with -lab-sources=lab-sources.json. Browser HTTP still needs target-site CORS permission.",{count:catalog.sources.length});
            sourceFields();
        }catch(error){setText($("lab-catalog-info"),error.message);}
    })();
    window.addEventListener("pagehide",()=>{disposed=true;audioRequest++;navigator.mediaDevices?.removeEventListener?.("devicechange",audioDevicesChanged);stopTransport();generation++;meterClock.cancel();workspace.destroy();});
    window.addEventListener("entropylanguagechange",()=>{sourceFields(false);renderRecords();buttons();updateAudioHelp();updateMeters();});
    sourceFields();renderRecords();buttons();
})();
