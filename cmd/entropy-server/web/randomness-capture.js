class Capture extends AudioWorkletProcessor {
  constructor({processorOptions}){
    super();
    this.ring=new Uint8Array(processorOptions.size);
    this.cursor=0;this.count=0;this.due=this.ring.length;
    this.port.onmessage=()=>{this.pending=false};
  }
  process(inputs){
    const src=inputs[0][0];
    if(!src)return true;
    const ring=this.ring;
    for(let i=0;i<src.length;i++){
      ring[this.cursor]=Math.min(255,Math.max(0,Math.round((src[i]+1)*127.5)));
      this.cursor=(this.cursor+1)&(ring.length-1);
    }
    this.count+=src.length;
    if(this.count>=this.due&&!this.pending){
      const windowBytes=new Uint8Array(ring.length);
      windowBytes.set(ring.subarray(this.cursor));windowBytes.set(ring.subarray(0,this.cursor),ring.length-this.cursor);
      this.pending=true;this.port.postMessage(windowBytes,[windowBytes.buffer]);
      this.due=this.count+Math.ceil(sampleRate/10);
    }
    return true;
  }
}
registerProcessor('capture',Capture)
