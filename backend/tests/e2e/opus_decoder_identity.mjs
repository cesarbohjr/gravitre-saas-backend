// Exact timestamp contract until hosted evidence establishes a normalization rule.
export class DecoderIdentity {
 constructor(epoch){this.epoch=epoch;this.pending=null;this.retired=false;this.last=-1}
 submit(seq){if(this.retired||this.pending!==null||!Number.isSafeInteger(seq)||seq!==this.last+1)throw Error('invalid decoder submission');this.pending=seq}
 output(epoch,timestamp,frames,duration){if(this.retired||epoch!==this.epoch)return false;if(this.pending===null)throw Error('unsubmitted decoder output');if(timestamp!==this.pending*20000||frames!==960||duration!==20000)throw Error('unexpected decoder identity');this.last=this.pending;this.pending=null;return true}
 retire(){this.retired=true;this.pending=null}
}
