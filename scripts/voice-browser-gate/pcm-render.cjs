'use strict';
const path=require('node:path'), fs=require('node:fs'), os=require('node:os');
const {execFileSync:exec}=require('node:child_process'), assert=require('node:assert/strict');

async function run(){
  const [repo,pw,esbuild,mode]=process.argv.slice(2).map(x=>x==='--build-only'?x:path.resolve(x));
  const revision = expr => exec('git', ['-C',repo,'rev-parse',expr], {encoding:'utf8'}).trim();
  const sha = revision('HEAD'), tree = revision('HEAD^{tree}');
  assert.equal(sha, process.env.GITHUB_SHA);
  assert.equal(require(path.join(pw,'package.json')).version,'1.61.1');
  assert.equal(exec(esbuild,['--version'],{encoding:'utf8'}).trim(),'0.25.12');
  const dir=fs.mkdtempSync(path.join(os.tmpdir(),'gravitre-pcm-'));
  try{
    const assets=path.join(dir,'web');fs.mkdirSync(assets);
    // Materialize immutable source, independently of the checkout index or worktree.
    const blobs={"public/voice-worklets/voice-dsp.js":"ff7621d8538f5e0f2ab1c072e46a3bf57cb614c8","lib/voice-worklets.ts":"38691413de21fe315fba372672e34916a8662607","lib/voice-pcm-player.ts":"95b71180eaad1fc1be3e7259bc29bbb4368d1a5e","lib/voice-generation-fence.ts":"8feb9bdbbf49edfa467cf1d612d43124b9c25588","lib/voice-pcm-jitter.ts":"fcc2c56b8182ef296f52ae279be121418c52a73d","lib/voice-pcm-diagnostics.ts":"ebd5a1752ee6d6b5fd56adfb46d7ad84d48d0948","lib/voice-overlap-duck.ts":"9786e92113cb7660e02b30867cda996293b20cd9"};
    for(const [name,blob] of Object.entries(blobs)){
      assert.equal(revision('HEAD:apps/web/'+name), blob, 'Review changed receiver source: '+name);
      const dest=path.join(assets,name);fs.mkdirSync(path.dirname(dest),{recursive:true});
      fs.writeFileSync(dest,exec('git',['-C',repo,'cat-file','blob',blob]));
      assert.equal(exec('git',['hash-object',dest],{encoding:'utf8'}).trim(),blob);
    }
    fs.writeFileSync(path.join(assets,'entry.ts'),"export {createBufferSourcePcmPlayer} from './lib/voice-pcm-player'; export {classifyVoiceInterruption} from './lib/voice-generation-fence';");
    const bundle=path.join(dir,'bundle.js');
    exec(esbuild,['entry.ts','--bundle','--platform=browser','--global-name=Voice','--alias:@='+assets,'--outfile='+bundle],{cwd:assets});
    if(mode==='--build-only'){console.log('exact-source bundle OK');return;}
    const {chromium}=require(pw);const exe=chromium.executablePath();assert(exe.includes('chromium-1228/'));
    const browser=await chromium.launch({headless:true,executablePath:exe});
    try{
      assert.equal(browser.version(),'149.0.7827.55');
      const page=await browser.newPage();await page.route('**/*',r=>r.abort());await page.addScriptTag({path:bundle});
      const evidence=await page.evaluate(async()=>{
        async function trial(cut){
          const ctx=new OfflineAudioContext(1,24000,24000), states=[], nodes=[];
          const create=ctx.createBufferSource.bind(ctx);
          ctx.createBufferSource=()=>{const n=create();nodes.push(n);return n};
          const p=Voice.createBufferSourcePcmPlayer(ctx,{onActiveChange:x=>states.push(x)});
          const chunk=v=>new Int16Array(4800).fill(v);
          p.enqueue(chunk(10000),24000,1);
          const first=nodes[0],late=first.onended;
          if(cut){
            if(Voice.classifyVoiceInterruption(true,1,1)!=='apply')throw Error('current interruption refused');
            p.flush();p.enqueue(chunk(10000),24000,1);
            if(nodes.length!==1)throw Error('retired reply scheduled');
            p.enqueue(chunk(-10000),24000,2);
            if(Voice.classifyVoiceInterruption(true,1,2)!=='stale')throw Error('late interruption accepted');
            const count=states.length;late.call(first,new Event('ended'));
            if(states.length!==count || !p.isActive())throw Error('old onended changed successor');
          }
          const samples=(await ctx.startRendering()).getChannelData(0);
          const positive=samples.filter(v=>v>0.01).length,negative=samples.filter(v=>v< -0.01).length;
          if(cut?(positive!==0||negative<4000):(negative!==0||positive<4000))throw Error('wrong rendered samples '+[positive,negative]);
          // Rendering completion and delivery of the native ended event are separate tasks.
          for(let i=0;i<100 && p.isActive();i++) await new Promise(resolve=>setTimeout(resolve,10));
          if(p.isActive()||states.at(-1)!==false)throw Error('current source did not drain');
          p.dispose();return {positive,negative,states};
        }
        return {control:await trial(false),cut:await trial(true)};
      });
      console.log(JSON.stringify({sha,tree,blobs,browser:browser.version(),scope:'offline browser buffer-source PCM',...evidence}));
    }finally{await browser.close()}
  }finally{fs.rmSync(dir,{recursive:true,force:true})}
}
run().catch(e=>{console.error(e.message);process.exitCode=1});
