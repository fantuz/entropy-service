'use strict';
const $ = id => document.getElementById(id);
const names = {crypto:'Web Crypto',counter:'Counter',pattern:'Pattern',file:'Local file',media:'Media'};
let source='crypto', localFile=null, offset=0, pattern=[0,64,128,192,255,192,128,64];
let current=null, reference=null, revision=0, spectrum=false;
const format = n => n.toLocaleString('en-US');
const cryptoBytes = n => crypto.getRandomValues(new Uint8Array(n));
const counterBytes = n => new Uint8Array(n).map((_,i)=>i&255);

// Compute a one-sided amplitude spectrum. A radix-2 FFT runs on the leading full window.
function fft(data){
  const n=2**Math.floor(Math.log2(data.length));
  if(n<8) return null;
  const re=new Float64Array(n), im=new Float64Array(n);
  let sum=0, weight=0;
  for(let i=0;i<n;i++) sum+=data[i];
  for(let i=0;i<n;i++){
    const w=0.5-0.5*Math.cos(2*Math.PI*i/(n-1));
    weight+=w;
    re[i]=(data[i]-sum/n)*w/127.5;
  }
  for(let i=1,j=0;i<n;i++){
    let bit=n>>1;
    while(j&bit){j^=bit;bit>>=1}
    j^=bit;
    if(i<j) [re[i],re[j]]=[re[j],re[i]];
  }
  for(let len=2;len<=n;len*=2){
    for(let k=0;k<len/2;k++){
      const a=-2*Math.PI*k/len, c=Math.cos(a), s=Math.sin(a);
      for(let i=k;i<n;i+=len){
        const b=i+len/2, x=re[b]*c-im[b]*s, y=re[b]*s+im[b]*c;
        re[b]=re[i]-x;im[b]=im[i]-y;re[i]+=x;im[i]+=y;
      }
    }
  }
  const db=new Float64Array(n/2+1);
  for(let i=0;i<=n/2;i++){
    const gain=(i===0||i===n/2)?1:2;
    db[i]=Math.max(-100,20*Math.log10(gain*Math.hypot(re[i],im[i])/weight));
  }
  return db;
}

// Pearson correlation of neighboring bytes, without wrapping the last to the
// first. The two marginals omit opposite endpoints from the byte histogram.
function adjacentCorrelation(bytes,hist,deltas){
  const pairs=bytes.length-1;
  if(pairs<2)return null;
  let x=0,y=0,xx=0,yy=0,differenceSquares=0;
  for(let value=0;value<256;value++){
    const left=hist[value]-Number(value===bytes[pairs]);
    const right=hist[value]-Number(value===bytes[0]);
    x+=value*left;y+=value*right;
    xx+=value*value*left;yy+=value*value*right;
    differenceSquares+=value*value*deltas[value];
  }
  // Sum (a-b)^2 = sum a^2 + sum b^2 - 2 sum ab. All the sums are exact
  // integers for windows up to 64 KiB, even for nearly constant samples.
  const xy=(xx+yy-differenceSquares)/2;
  const denom=Math.sqrt((pairs*xx-x*x)*(pairs*yy-y*y));
  return denom?(pairs*xy-x*y)/denom:null;
}

function inspect(bytes){
  const hist=new Uint32Array(256), deltas=new Uint32Array(256), n=bytes.length;
  let entropy=0, ones=0, distinct=0;
  for(let i=0;i<n;i++){
    hist[bytes[i]]++;
    if(i)deltas[Math.abs(bytes[i]-bytes[i-1])]++;
  }
  for(let i=0;i<256;i++){
    if(!hist[i])continue;
    const p=hist[i]/n;
    entropy-=p*Math.log2(p);distinct++;
    for(let v=i;v;v&=v-1) ones+=hist[i];
  }
  const corr=adjacentCorrelation(bytes,hist,deltas);
  const metrics=[entropy.toFixed(4),corr===null?'—':corr.toFixed(4),(100*ones/(8*n)).toFixed(2)+'%',String(distinct)];
  return {bytes,hist,metrics,db:fft(bytes)};
}

function mapSample(){
  const data=current.bytes, map=$('map'), w=Math.ceil(Math.sqrt(data.length)), bit=Number($('bit').value);
  map.width=map.height=w;
  const ctx=map.getContext('2d'), img=ctx.createImageData(w,w);
  const colors=[[6,18,28],[18,99,103],[98,235,195],[239,255,241]];
  for(let i=0;i<data.length;i++){
    const v=bit<0?data[i]/85:((data[i]>>bit)&1)*3, j=Math.min(2,Math.floor(v));
    for(let k=0;k<3;k++) img.data[4*i+k]=colors[j][k]+(v-j)*(colors[j+1][k]-colors[j][k]);
    img.data[4*i+3]=255;
  }
  ctx.putImageData(img,0,0);
  $('high').textContent=bit<0?'255':'1';
  $('ramp').style.background=bit<0?'':'linear-gradient(90deg,#06121c 50%,#effff1 50%)';
}

function graph(canvas,type){
  const ctx=canvas.getContext('2d'), dpr=window.devicePixelRatio||1;
  const w=canvas.clientWidth, h=canvas.clientHeight;
  canvas.width=Math.round(w*dpr);canvas.height=Math.round(h*dpr);ctx.scale(dpr,dpr);
  ctx.font='11px Consolas, monospace';ctx.fillStyle='#a3b2bb';
  const series=$('compare').checked?[current,reference]:[current];
  const trace=type==='trace', freq=type==='fft';
  if(freq&&!current.db){ctx.fillText('Spectrum needs at least 8 bytes',0,24);return}
  const n=trace?Math.min(512,current.bytes.length):freq?current.db.length:256;
  const top=freq?5:trace?255:Math.max(...series.map(s=>Math.max(...s.hist)));
  const bottom=freq?-100:0, l=trace?31:44, r=w-(freq?17:12), t=7, b=h-21;
  const X=p=>l+p*(r-l), Y=v=>b-(b-t)*(v-bottom)/(top-bottom);
  ctx.strokeStyle='#29373f';ctx.lineWidth=1;
  for(let i=0;i<=4;i++){
    const val=freq?[0,-25,-50,-75,-100][i]:Math.round(top*(1-i/4));
    const x=X(i/4), y=Y(val);
    ctx.beginPath();ctx.moveTo(x,t);ctx.lineTo(x,b);ctx.stroke();
    if(i===0||i===2||i===4){
      ctx.beginPath();ctx.moveTo(l,y);ctx.lineTo(r,y);ctx.stroke();
      ctx.textAlign='right';
      if(top>1||i!==2)ctx.fillText(val,l-7,y+4);
    }
    ctx.textAlign='center';
    if(n>=5||i===0||(n>1&&i===4))ctx.fillText(freq?(source==='media'&&selected==='audio'?String(+(session.hz*i/8000).toFixed(2)):String(i/8)):Math.round(i*(n-1)/4),x,h-4);
  }
  series.forEach((s,j)=>{
    const color=j?'#ffc274':'#62ebc3';
    const values=trace?s.bytes:freq?s.db:s.hist, count=freq?Math.min(n,Math.floor(r-l)):n;
    const bars=!trace&&!freq&&!j;
    ctx.beginPath();ctx.strokeStyle=ctx.fillStyle=color;ctx.lineWidth=j?1.7:1.15;
    ctx.setLineDash(j&&(!freq||n<=128)?[5,3]:[]);
    for(let i=0;i<count;i++){
      const x=X(i/Math.max(1,count-1));
      let v=values[Math.floor(i*n/count)];
      if(freq&&count<n)for(let k=Math.floor(i*n/count)+1;k<Math.floor((i+1)*n/count);k++)v=Math.max(v,values[k]);
      const y=Y(v);
      if(bars)ctx.fillRect(x-(r-l)/512,y,(r-l)/256*.86,b-y);
      else if(count===1)ctx.fillRect(x-2,y-2,4,4);
      else if(i===0)ctx.moveTo(x,y);
      else ctx.lineTo(x,y);
    }
    if(!bars)ctx.stroke();
  });
}

function draw(){
  if(!current)return;
  $('plotTitle').textContent=spectrum?(source==='media'&&selected==='audio'?'dB · kHz':'dB · cycles/byte'):'Frequency';
  trend();
  graph($('trace'),'trace');
  graph($('distribution'),spectrum?'fft':'hist');
}
function render(){
  const ref=source==='crypto'?'Counter':'Web Crypto', compare=$('compare').checked;
  $('sourceLabel').textContent=names[source];
  $('refLabel').textContent=ref;$('refLabel').hidden=!compare;
  const bytesLabel=format(current.bytes.length)+' bytes';
  if($('nbytes').textContent!==bytesLabel)$('nbytes').textContent=bytesLabel;
  $('traceLabel').textContent='First '+Math.min(512,current.bytes.length)+' bytes';
  document.querySelectorAll('.metrics div').forEach((div,i)=>{
    div.querySelector('b').textContent=current.metrics[i];
    const span=div.querySelector('span');
    span.textContent=reference.metrics[i]+' '+ref;span.hidden=!compare;
  });
  mapSample();draw();
}
function controls(){
  for(const btn of $('sources').children)btn.setAttribute('aria-pressed',btn.dataset.source===source);
  $('patternBox').hidden=source!=='pattern';
  $('fileBox').hidden=source!=='file';
  $('devices').hidden=source!=='media';
  if(source!=='media'){
    session=null;$('size').disabled=false;
    downloadLabel('Download sample as binary');
    for(const id of ['sound','picture','trend'])$(id).getContext('2d').clearRect(0,0,$(id).width,$(id).height);
  }
  $('runLabel').textContent=source==='crypto'?'New sample':'New reference';
  $('run').disabled=source!=='crypto'&&!$('compare').checked;
  if(source==='file'){
    $('filename').textContent=localFile.name+' · bytes '+format(offset+1)+'–'+format(offset+current.bytes.length)+' of '+format(localFile.size);
    $('prev').disabled=offset===0;
    $('next').disabled=offset+current.bytes.length>=localFile.size;
  }
}
async function sample(kind=source,file=localFile,start=0){
  finishCapture();
  const token=++revision,n=Number($('size').value);
  $('msg').textContent='';
  try{
    let bytes;
    if(kind==='crypto') bytes=cryptoBytes(n);
    if(kind==='counter') bytes=counterBytes(n);
    if(kind==='pattern') bytes=new Uint8Array(n).map((_,i)=>pattern[i%pattern.length]);
    if(kind==='file'){
      if(!file.size)throw Error('This file is empty. Choose a file containing at least one byte.');
      bytes=new Uint8Array(await file.slice(start,start+n).arrayBuffer());
      if(token!==revision)return;
      if(!bytes.length)throw Error('No bytes available. Please choose the file again.');
    }
    source=kind;offset=start;localFile=kind==='file'?file:null;
    current=inspect(bytes);
    reference=inspect(source==='crypto'?counterBytes(bytes.length):cryptoBytes(bytes.length));
    controls();render();
  }catch(err){
    if(token===revision)$('msg').textContent=err.message;
  }
}
// The device session owns all tracks. A stopped session retains only the latest
// displayed windows and scalar readings, never a recording of the stream.
let active=null, session=null, selected='audio';
const stopTracks=stream=>stream?.getTracks().forEach(t=>t.stop());
const mediaKeys=['audio','video'];

// A window is always n bytes, independent of the pixel format. Take a
// row-major prefix of the smallest centered square that can supply it.
function cameraWindow(n,mode){
  const channels={gray:1,rgb:3,rgba:4}[mode];
  const label={gray:'Grayscale',rgb:'RGB8',rgba:'RGBA8'}[mode];
  const side=Math.ceil(Math.sqrt(n/channels)),pixels=Math.floor(n/channels);
  const tail='RGBA'.slice(0,n%channels);
  const crop=side+' × '+side;
  const details=mode==='gray'?'One brightness byte per pixel.':
    mode==='rgba'?'R, G, B, A per pixel. Alpha is usually 255 and affects entropy.':
    format(pixels)+' complete RGB pixels'+(tail?' + next '+tail:'')+'. Only complete pixels appear in the preview.';
  return {n,channels,label,side,pixels,crop,
    description:label+' · '+crop+' centered crop · '+format(n)+' bytes. '+details};
}
function cameraBytes(rgba,spec){
  const bytes=new Uint8Array(spec.n);
  if(spec.channels===4)bytes.set(rgba.subarray(0,bytes.length));
  else if(spec.channels===3){
    for(let i=0;i<bytes.length;i++)bytes[i]=rgba[Math.floor(i/3)*4+i%3];
  }else{
    for(let i=0;i<bytes.length;i++)bytes[i]=Math.round((77*rgba[4*i]+150*rgba[4*i+1]+29*rgba[4*i+2])/256);
  }
  return bytes;
}
function cameraPreview(ctx,bytes,spec){
  // ImageData starts transparent. Incomplete and unsampled pixels stay blank.
  const image=ctx.createImageData(spec.side,spec.side);
  for(let i=0;i<spec.pixels;i++){
    const src=i*spec.channels,dst=i*4;
    image.data[dst]=bytes[src];
    image.data[dst+1]=spec.channels===1?bytes[src]:bytes[src+1];
    image.data[dst+2]=spec.channels===1?bytes[src]:bytes[src+2];
    image.data[dst+3]=spec.channels===4?bytes[src+3]:255;
  }
  ctx.putImageData(image,0,0);
}
function downloadLabel(label){
  $('save').title=label;
  $('save').setAttribute('aria-label',label);
}
function cameraConstraints(facing){
  const video={width:{ideal:640},height:{ideal:480},frameRate:{ideal:15}};
  if(facing==='user'||facing==='environment')video.facingMode={ideal:facing};
  return video;
}
function facingReport(preference,actual){
  const labels={user:'Front',environment:'Rear',left:'Left-facing',right:'Right-facing'};
  const known=labels[actual];
  if(preference==='auto')return known?known+' camera selected automatically.':'Auto camera · direction not reported.';
  if(actual===preference)return known+' camera.';
  const requested=labels[preference]+' camera requested. ';
  return requested+(known?'The browser selected the '+known.toLowerCase()+' camera instead.':'Camera direction not reported. Check the preview.');
}
function facingSupported(){
  const supported=navigator.mediaDevices.getSupportedConstraints?.();
  return !supported||!!supported.facingMode;
}
function describeFacing(){
  const selector=$('cameraFacing');
  selector.disabled=!facingSupported();
  if(selector.disabled)selector.value='auto';
  $('facingHint').textContent=selector.disabled?'This browser supports automatic camera selection only.':
    selector.value==='auto'?'Auto lets your browser choose the camera.':
    'The browser may use a different camera if your preference is unavailable.';
}
function describeMedia(){
  const n=Number($('size').value);
  $('cameraHint').textContent=cameraWindow(n,$('cameraFormat').value).description;
  $('captureText').textContent='Microphone · '+format(n)+' mono samples (about '+(n/48000).toFixed(2)+' s at 48 kHz).';
}
$('cameraFormat').onchange=describeMedia;
$('cameraFacing').onchange=describeFacing;
function pendingUI(wait){
  for(const id of ['mic','camera','both','live','single','cameraFormat'])$(id).disabled=wait;
  $('cameraFacing').disabled=wait||!facingSupported();
}
function finishCapture(message=''){
  const job=active;
  if(!job)return;
  active=null;
  clearTimeout(job.audioTimer);clearTimeout(job.timeout);clearInterval(job.watch);
  if(job.video){
    job.video.cancelVideoFrameCallback?.(job.frameId);
    clearTimeout(job.frameTimer);
    job.video.pause();job.video.srcObject=null;
  }
  if(job.worklet){job.worklet.port.onmessage=null;job.worklet.disconnect()}
  job.input?.disconnect();
  stopTracks(job.stream);
  if(job.audio)job.audio.close().catch(()=>{});
  pendingUI(false);
  if(session===job){
    job.audio=job.video=job.stream=job.worklet=job.input=null;
    deviceControls();
    if(message)$('msg').textContent=message;
  }else if(message)$('progress').textContent=message;
}
function showMedia(){
  finishCapture();
  if(!navigator.mediaDevices?.getUserMedia){
    $('msg').textContent='Media input requires HTTPS, browser support and an available device.';return;
  }
  describeMedia();
  describeFacing();
  $('progress').textContent='';
  $('media').showModal();
}
function cancelCapture(){
  finishCapture();
  if(source==='media')$('size').value=current.bytes.length;
  $('media').close();
}
$('media').oncancel=$('cancel').onclick=cancelCapture;
window.addEventListener('pagehide',cancelCapture);
document.addEventListener('visibilitychange',()=>{if(document.hidden&&active)cancelCapture()});
$('stop').onclick=()=>finishCapture();
$('again').onclick=showMedia;
function deviceControls(){
  const live=!!active&&active===session;
  $('devices').dataset.live=live;
  $('stop').hidden=$('rate').hidden=!live;
  $('again').hidden=live;
  $('size').disabled=live;
  $('size').title=live?'Stop capture to change the window size':'';
  if(!session)return;
  $('state').textContent=live?'Live':session.live?'Stopped':'Snapshot';
  $('elapsed').hidden=!session.live;
  for(const key of mediaKeys){
    const el=$(key+'View');
    el.hidden=!session.keys.includes(key);
    el.disabled=session.keys.length===1;
    el.setAttribute('aria-pressed',key===selected);
  }
  const details=selected==='audio'?'8-bit mono PCM · '+format(session.hz)+' Hz.':session.camera.description;
  $('captureInfo').textContent=details+(session.keys.length===2?' Select a device to inspect its window.':'')+(live?' Stop to freeze the latest sample.':' Devices off.');
  downloadLabel('Download the current '+(selected==='audio'?'microphone':session.camera.label+' camera')+' window as binary');
}
function putPreview(key,data){
  const canvas=$(key==='audio'?'sound':'picture'),ctx=canvas.getContext('2d'),a=data.latest.bytes;
  if(key==='video'){
    const {side}=session.camera;
    if(canvas.width!==side)canvas.width=canvas.height=side;
    cameraPreview(ctx,a,session.camera);
    $('frames').textContent=format(data.count)+(data.count===1?' frame':' frames');
  }else{
    ctx.clearRect(0,0,120,120);ctx.fillStyle='#62ebc3';
    let sum=0;
    for(let x=0;x<120;x++){
      let min=255,max=0;
      for(let i=Math.floor(x*a.length/120);i<Math.floor((x+1)*a.length/120);i++){
        const v=a[i];min=Math.min(min,v);max=Math.max(max,v);sum+=((v-128)/128)**2;
      }
      ctx.fillRect(x,60-(max-128)*.44,1,Math.max(1,(max-min)*.44));
    }
    $('level').textContent=(sum?Math.round(10*Math.log10(sum/a.length)):'−∞')+' dBFS RMS';
  }
}
function trend(){
  if(!session||source!=='media')return;
  const list=session.data[selected].history;
  const c=$('trend'),w=c.clientWidth,h=c.clientHeight,scale=Math.min(2,devicePixelRatio||1);
  if(c.width!==Math.round(w*scale)||c.height!==Math.round(h*scale)){c.width=Math.round(w*scale);c.height=Math.round(h*scale)}
  const g=c.getContext('2d');
  g.setTransform(scale,0,0,scale,0,0);g.clearRect(0,0,w,h);
  g.fillStyle='#33454b';
  for(let i=0;i<=4;i++)g.fillRect(0,2+(h-5)*i/4,w,1);
  let min=8,max=0,x,y;const last=list.at(-1)[0];
  g.strokeStyle=g.fillStyle='#62ebc3';g.lineWidth=1.7;g.beginPath();
  for(const [t,e] of list){
    x=w-3-(last-t)/60000*(w-6);y=2+(8-e)/8*(h-5);
    min=Math.min(min,e);max=Math.max(max,e);g.lineTo(x,y);
  }
  g.stroke();g.beginPath();g.arc(x,y,2.4,0,Math.PI*2);g.fill();
  $('range').textContent=(min===max?'':min.toFixed(2)+' – ')+max.toFixed(2)+' bits/B';
}
function selectDevice(key){
  if(!session?.data[key])return;
  selected=key;
  current=session.data[key].latest;
  names.media=key==='audio'?'Microphone':'Camera';
  deviceControls();render();
}
for(const k of mediaKeys)$(k+'View').onclick=()=>selectDevice(k);
function receive(job,key,bytes){
  if(job!==active)return;
  const now=performance.now(),data=job.data[key];
  if(!job.live&&data.latest)return;
  if(data.latest&&now-data.time<Number($('rate').value)-5)return;
  data.time=now;data.latest=inspect(bytes);data.count++;
  data.history.push([now,Number(data.latest.metrics[0])]);
  while(data.history[0][0]<now-60000)data.history.shift();
  if(job!==session){
    if(!job.keys.every(k=>job.data[k].latest))return;
    clearTimeout(job.timeout);
    source='media';localFile=null;session=job;
    reference=inspect(cryptoBytes(job.n));current=data.latest;
    $('audioFormat').textContent=job.hz?(job.hz/1000)+' kHz · mono':'';
    $('videoFormat').textContent=job.camera?job.camera.label+' · '+job.camera.crop+' crop':'';
    const report=$('facingReport');
    report.textContent=job.camera?facingReport(job.camera.preference,job.camera.actual):'';
    report.dataset.warning=!!job.camera&&job.camera.preference!=='auto'&&job.camera.preference!==job.camera.actual;
    for(const k of mediaKeys){
      if(job.keys.includes(k))putPreview(k,job.data[k]);
      else{
        const c=$(k==='audio'?'sound':'picture');
        c.getContext('2d').clearRect(0,0,c.width,c.height);
      }
    }
    $('progress').textContent='';
    $('media').close();controls();selectDevice(job.keys[0]);
    if(!job.live){finishCapture();return}
  }else{
    putPreview(key,data);
    if(key===selected){current=data.latest;render()}
  }
  const secs=Math.floor((now-job.start)/1000);
  $('elapsed').textContent=String(Math.floor(secs/60)).padStart(2,'0')+':'+String(secs%60).padStart(2,'0');
}
function readCamera(job,stream){
  const video=job.video=document.createElement('video'),w=job.camera.side;
  video.muted=true;video.playsInline=true;video.srcObject=stream;
  const frame=document.createElement('canvas');frame.width=frame.height=w;
  const ctx=frame.getContext('2d',{willReadFrequently:true});
  function tick(){
    if(active!==job)return;
    try{
      const side=Math.min(video.videoWidth,video.videoHeight);
      if(side>0&&video.readyState>=2&&performance.now()-job.data.video.time>=Number($('rate').value)-5){
        ctx.drawImage(video,(video.videoWidth-side)/2,(video.videoHeight-side)/2,side,side,0,0,w,w);
        receive(job,'video',cameraBytes(ctx.getImageData(0,0,w,w).data,job.camera));
      }
      if(active!==job||(!job.live&&job.data.video.latest))return;
      if(video.requestVideoFrameCallback)job.frameId=video.requestVideoFrameCallback(tick);
      else job.frameTimer=setTimeout(tick,50);
    }catch(err){finishCapture('Camera stopped. '+err.message)}
  }
  return video.play().then(tick);
}
// Keep a rolling mono window on the audio thread. Only one window may be in
// transit at once, so slow drawing cannot queue a recording in the main thread.
async function readAudio(job,stream){
  const ac=job.audio;
  job.hz=ac.sampleRate;
  job.input=ac.createMediaStreamSource(stream);
  function fallback(){
    if(job.n>32768)throw Error('Choose 16 KiB or smaller for this browser.');
    const analyser=ac.createAnalyser();analyser.fftSize=job.n;
    job.input.connect(analyser);
    function next(){
      if(active!==job)return;
      const bytes=new Uint8Array(job.n);analyser.getByteTimeDomainData(bytes);
      receive(job,'audio',bytes);
      if(job===active&&job.live)job.audioTimer=setTimeout(next,Number($('rate').value));
    }
    job.audioTimer=setTimeout(next,1000*job.n/job.hz+100);
    return;
  }
  if(!ac.audioWorklet||!window.AudioWorkletNode)return fallback();
  try{await ac.audioWorklet.addModule('/randomness-capture.js')}
  catch{if(active===job)return fallback();return}
  if(active!==job)return;
  const worker=job.worklet=new AudioWorkletNode(ac,'capture',{channelCount:1,channelCountMode:'explicit',processorOptions:{size:job.n}});
  worker.onprocessorerror=()=>{if(active===job)finishCapture('The audio processor stopped. Please start a new session.')};
  worker.port.onmessage=e=>{
    if(active!==job)return;
    try{
      receive(job,'audio',e.data);
      if(active===job&&job.live)worker.port.postMessage(1);
    }catch(err){finishCapture('Microphone stopped. '+err.message)}
  };
  // The processor produces silence. No microphone samples go to the speakers.
  job.input.connect(worker).connect(ac.destination);
}
async function capture(kind){
  if(active)return;
  const n=Number($('size').value),keys=kind==='both'?mediaKeys:[kind],data={};
  for(const k of keys)data[k]={time:-Infinity,count:0,history:[]};
  const camera=keys.includes('video')?cameraWindow(n,$('cameraFormat').value):null;
  if(camera)camera.preference=$('cameraFacing').value;
  const job=active={keys,data,n,camera,live:$('live').checked};
  ++revision;
  $('msg').textContent='';
  $('progress').textContent='Waiting for device permission…';
  pendingUI(true);
  try{
    const audio=keys.includes('audio'),video=keys.includes('video');
    if(audio){
      job.audio=new (window.AudioContext||window.webkitAudioContext)();
      job.audio.resume().catch(()=>{});
    }
    const stream=await navigator.mediaDevices.getUserMedia({
      audio:audio?{channelCount:1,echoCancellation:false,noiseSuppression:false,autoGainControl:false}:false,
      video:video?cameraConstraints(camera.preference):false
    });
    if(job!==active){stopTracks(stream);return}
    job.stream=stream;
    if(document.hidden){cancelCapture();return}
    if(camera)camera.actual=stream.getVideoTracks()[0]?.getSettings?.()?.facingMode;
    job.start=performance.now();
    for(const t of stream.getTracks())t.onended=()=>{if(job===active)finishCapture('Capture stopped because a device disconnected.')};
    $('progress').textContent='Reading the first sample…';
    job.timeout=setTimeout(()=>{if(active===job)finishCapture('No sample received. Check your devices or try one input at a time.')},10000);
    job.watch=setInterval(()=>{
      if(job===active&&session===job&&keys.some(k=>performance.now()-data[k].time>5000))finishCapture('Capture stopped because an input stopped sending data.');
    },1000);
    await Promise.all([audio&&readAudio(job,stream),video&&readCamera(job,stream)]);
  }catch(err){
    if(active!==job)return;
    if(camera&&camera.preference!=='auto'&&['NotFoundError','OverconstrainedError'].includes(err.name)){
      finishCapture('The requested inputs are unavailable. Try Auto or select one input at a time.');
      return;
    }
    finishCapture('Could not access this input. '+(err.name==='NotAllowedError'?'Check browser permissions.':err.message)+(kind==='both'?' Try one device at a time.':''));
  }
}
$('mic').onclick=()=>capture('audio');
$('camera').onclick=()=>capture('video');
$('both').onclick=()=>capture('both');
$('sources').onclick=e=>{
  const kind=e.target.closest('button')?.dataset.source;
  if(kind==='file'){finishCapture();$('file').click()}
  else if(kind==='media')showMedia();
  else if(kind)sample(kind);
};
$('pick').onclick=()=>$('file').click();
$('file').onchange=e=>{
  const f=e.target.files[0];
  if(f)sample('file',f);
  e.target.value='';
};
$('prev').onclick=()=>sample('file',localFile,Math.max(0,offset-Number($('size').value)));
$('next').onclick=()=>sample('file',localFile,offset+current.bytes.length);
$('patternBox').onsubmit=e=>{
  e.preventDefault();
  const parts=$('hex').value.trim().split(/\s+/);
  if(parts.length>512||!parts.every(v=>/^([\da-f]{2})+$/i.test(v))||parts.join('').length>1024){
    $('msg').textContent='Use 1–512 complete hex bytes, for example 00 FF 7F.';return;
  }
  pattern=parts.join('').match(/../g).map(v=>parseInt(v,16));sample();
};
$('run').onclick=()=>{
  if(source==='crypto')sample();
  else {reference=inspect(cryptoBytes(current.bytes.length));render()}
};
$('size').onchange=()=>source==='media'?showMedia():sample();
$('bit').onchange=mapSample;
$('compare').onchange=()=>{controls();render()};
for(const mode of ['hist','fft'])$(mode).onclick=()=>{
  spectrum=mode==='fft';
  $('hist').setAttribute('aria-pressed',!spectrum);
  $('fft').setAttribute('aria-pressed',spectrum);
  $('distribution').setAttribute('aria-label',spectrum?'Amplitude in decibels by cycles per byte':'Frequency of each byte value');
  draw();
};
$('save').onclick=()=>{
  const link=document.createElement('a');
  link.href=URL.createObjectURL(new Blob([current.bytes],{type:'application/octet-stream'}));
  let name=source==='media'?names.media.toLowerCase():source;
  if(source==='media'&&selected==='video'){
    const {label,side}=session.camera;
    name+='-'+label.toLowerCase()+'-'+side+'x'+side;
  }
  link.download='entropy-'+name+'-'+current.bytes.length+'.bin';link.click();
  setTimeout(()=>URL.revokeObjectURL(link.href),30000);
};
new ResizeObserver(draw).observe(document.querySelector('.workspace'));
sample();
