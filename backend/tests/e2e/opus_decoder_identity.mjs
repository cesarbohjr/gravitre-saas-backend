// Streaming Chromium emitted 259999us for submitted sequence 13 (260000us),
// with 960 samples and 20000us duration in all three hosted repetitions.
// Permit only the exact one-sided residual for a pending positive boundary.
// The control decoder retains strict nominal identity.
export class DecoderIdentity {
 constructor(epoch,{streaming=false,allowGaps=false}={}){this.epoch=epoch;this.streaming=streaming;this.allowGaps=allowGaps;this.pending=null;this.retired=false;this.last=-1;this.completed=0}
 submit(seq){if(this.retired||this.pending!==null||!Number.isSafeInteger(seq)||(this.allowGaps?seq<=this.last:seq!==this.last+1))throw Error('invalid decoder submission');this.pending=seq;return this.completed*20000}
 output(epoch,timestamp,frames,duration){if(this.retired||epoch!==this.epoch)return false;if(this.pending===null)throw Error('unsubmitted decoder output');// Network sequence may skip lost frames; codec time counts submitted audio.
 const expected=this.completed*20000;const matches=timestamp===expected||(this.streaming&&this.completed>0&&timestamp===expected-1);if(!Number.isSafeInteger(timestamp)||!matches||frames!==960||duration!==20000)throw Error('unexpected decoder identity');this.last=this.pending;this.pending=null;this.completed++;return true}
 retire(){this.retired=true;this.pending=null}
}
