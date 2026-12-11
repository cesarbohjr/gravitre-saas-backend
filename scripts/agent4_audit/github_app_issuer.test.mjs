import assert from 'node:assert/strict';
import {test} from 'node:test';
import {generateKeyPairSync,verify} from 'node:crypto';
import {createAuditorTokenIssuer,diagnoseIssuerFailure} from './github_app_issuer.mjs';
const {privateKey,publicKey}=generateKeyPairSync('rsa',{modulusLength:2048});
const key=privateKey.export({type:'pkcs8',format:'pem'});
const NOW=Date.parse('2026-12-11T00:00:00Z');
const token='fixture-token-never-live-123456';
const permissions={actions:'read',checks:'read',contents:'read',metadata:'read'};
const repo={id:1219502745,full_name:'cesarbohjr/gravitre-saas-backend'};
const env={AUDITOR_GITHUB_APP_ID:'12345',AUDITOR_GITHUB_INSTALLATION_ID:'67890',
  AUDITOR_GITHUB_PRIVATE_KEY:key,AUDITOR_GITHUB_REPOSITORY:repo.full_name,AUDITOR_GITHUB_REF:'refs/heads/development'};
const defaults={token,expires_at:new Date(NOW+3600000).toISOString(),permissions,repositories:[repo]};
function withFetch({issued=defaults,members=[repo],postStatus=201,getStatus=200,fail=false}={}) {
  const requests=[];
  const fetchImpl=async(raw,opt)=>{
    const u=new URL(raw);
    assert.equal(u.origin,'https://api.github.com');
    assert.equal(opt.redirect,'error');
    assert.equal(opt.headers['x-github-api-version'],'2022-11-28');
    assert(opt.signal instanceof AbortSignal);
    requests.push(opt.method);
    if (fail) throw Error(token+' private arbitrary remote payload');
    if(opt.method==='POST'){
      assert.equal(u.pathname,'/app/installations/67890/access_tokens');
      assert.deepEqual(JSON.parse(opt.body),{repository_ids:[repo.id],permissions});
      const [head,claims,sig]=opt.headers.authorization.slice(7).split('.');
      assert.deepEqual(JSON.parse(Buffer.from(head,'base64url')),{alg:'RS256',typ:'JWT'});
      assert.deepEqual(JSON.parse(Buffer.from(claims,'base64url')),{iat:NOW/1000-60,exp:NOW/1000+300,iss:'12345'});
      assert(verify('RSA-SHA256',Buffer.from(head+'.'+claims),publicKey,Buffer.from(sig,'base64url')));
      return {status:postStatus,json:async()=>issued};
    }
    assert.equal(opt.method,'GET');assert.equal(u.pathname,'/installation/repositories');
    assert.equal(u.searchParams.get('per_page'),'2');assert(!Object.hasOwn(opt,'body'));
    assert.equal(opt.headers.authorization,'Bearer '+issued.token);
    return {status:getStatus,json:async()=>({total_count:members.length,repositories:members})};
  };
  return {requests,issue:createAuditorTokenIssuer({env,fetchImpl,clock:()=>NOW})};
}
test('supported RS256 installation grant is narrowed and actual repository is independently bound',async()=>{
  const h=withFetch();
  assert.equal(await h.issue(),token);
  assert.deepEqual(h.requests,['POST','GET']);
});
test('reject a different config path, repo, or wrong PEM before credential traffic',()=>{
  for(const override of [
    {AUDITOR_GITHUB_REF:'main'}, {AUDITOR_GITHUB_REPOSITORY:'elsewhere/repo'},
    {AUDITOR_GITHUB_PRIVATE_KEY:'invalid synthetic key'}, {AUDITOR_GITHUB_INSTALLATION_ID:'9/extra'}
  ]) assert.throws(()=>createAuditorTokenIssuer({env:{...env,...override}}),/^Error: github_app_configuration_not_eligible$/);
});
test('reject missing, extra or write-capable permissions without handing token to reader',async()=>{
  for(const permissions of [
    {actions:'read',checks:'read',contents:'read'},
    {...defaults.permissions,contents:'write'},
    {...defaults.permissions,pull_requests:'read'}
  ]) {
    const h=withFetch({issued:{...defaults,permissions}});
    await assert.rejects(h.issue(),/^Error: github_app_issued_scope_not_eligible$/);
    assert.deepEqual(h.requests,['POST']);
  }
});
test('reject malformed, excessive-lifetime and expired minted tokens and wrong repository scope',async()=>{
  for(const issued of [
    {...defaults,token:'anything\nelse-with-token-123'},
    {...defaults,expires_at:new Date(NOW).toISOString()},
    {...defaults,expires_at:new Date(NOW+10000000).toISOString()},
    {...defaults,repositories:[{...repo,id:1}]}
  ]) await assert.rejects(withFetch({issued}).issue(),/^Error: github_app_issued_scope_not_eligible$/);
  for (const members of [[],[{...repo,id:1}],[repo,{id:2,full_name:'wrong/repo'}]])
    await assert.rejects(withFetch({members}).issue(),/^Error: github_app_repository_scope_not_eligible$/);
});
test('HTTP or transport denial returns only a fixed error without upstream body or token',async()=>{
  for(const context of [{fail:true},{postStatus:403},{getStatus:404}])
    await assert.rejects(withFetch(context).issue(),/^Error: github_app_request_failed$/);
});

test('stateless installation bearer value is opaque and still undergoes repository readback',async()=>{
  const dotted='ghs_12345_fixtureSegment.payloadSegment.signatureSegment', h=withFetch({issued:{...defaults,token:dotted}});
  assert.equal(await h.issue(),dotted);assert.deepEqual(h.requests,['POST','GET']);
});
test('control characters and whitespace never reach repository readback',async()=>{
  for(const suffix of ['\r','\n',' ','\r\nX-Test: x','\t']){
    const h=withFetch({issued:{...defaults,token:token+suffix}});
    await assert.rejects(h.issue(),e=>diagnoseIssuerFailure(e).stage==='token_format');
    assert.deepEqual(h.requests,['POST']);
  }
});
test('bounded trusted diagnostics do not echo remote responses',async()=>{
  for(const [fixture,stage,http] of [[{postStatus:403},'mint','4xx'],[{getStatus:503},'repository_readback','5xx'],[{fail:true},'mint','transport']]){
    await assert.rejects(withFetch(fixture).issue(),e=>{
      assert.deepEqual(diagnoseIssuerFailure(e),{code:'github_app_request_failed',stage,http});
      return true;
    });
  }
  assert.deepEqual(diagnoseIssuerFailure(new Error(token)),{code:'unclassified',stage:'issuer'});
});
