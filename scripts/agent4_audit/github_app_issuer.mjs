// Narrow installation-token issuer for the existing Agent 4 identity.
// https://docs.github.com/en/rest/apps/apps#create-an-installation-access-token-for-an-app
// https://docs.github.com/en/apps/creating-github-apps/authenticating-with-a-github-app/generating-a-json-web-token-jwt-for-a-github-app
import {createPrivateKey,sign} from 'node:crypto';

const API = 'https://api.github.com';
const REPOSITORY = 'cesarbohjr/gravitre-saas-backend';
const REPOSITORY_ID = 1219502745;
const read = Object.freeze({actions:'read', checks:'read', contents:'read', metadata:'read'});
const enc = (x) => Buffer.from(JSON.stringify(x)).toString('base64url');
const safeIntegerId = (s) => typeof s === 'string' && /^[1-9]\d{0,15}$/.test(s) && Number.isSafeInteger(Number(s));
const safe = (code) => new Error(code);

function scopes(permissions) {
  if (!permissions || typeof permissions !== 'object' || Array.isArray(permissions)) return false;
  return Object.keys(read).every(k=>permissions[k]==='read') &&
    Object.keys(permissions).every(k=>Object.hasOwn(read,k));
}
function exactRepository(list) {
  return Array.isArray(list) && list.length===1 && list[0]?.id===REPOSITORY_ID &&
    list[0]?.full_name===REPOSITORY;
}
async function call(fetchImpl,path,{method,token,body},expectedStatus) {
  try {
    const r=await fetchImpl(API+path,{method,redirect:'error',signal:AbortSignal.timeout(15000),
      headers:{authorization:'Bearer '+token,accept:'application/vnd.github+json',
        'x-github-api-version':'2022-11-28',...(body?{'content-type':'application/json'}:{})},
      ...(body?{body:JSON.stringify(body)}:{})});
    if(r.status!==expectedStatus) throw safe('github_app_request_failed');
    return await r.json();
  } catch {throw safe('github_app_request_failed');}
}
/** No output, direct process.env access, token storage, credential updates or rotation.
 * Each issuance narrows access and verifies the exact repo with the same token. */
export function createAuditorTokenIssuer({env,fetchImpl=globalThis.fetch,clock=Date.now}={}) {
  const id=env?.AUDITOR_GITHUB_APP_ID, installation=env?.AUDITOR_GITHUB_INSTALLATION_ID;
  const repo=env?.AUDITOR_GITHUB_REPOSITORY,ref=env?.AUDITOR_GITHUB_REF;
  let raw=env?.AUDITOR_GITHUB_PRIVATE_KEY;
  if(!safeIntegerId(id)||!safeIntegerId(installation)||repo!==REPOSITORY||
     !['refs/heads/development','development'].includes(ref)||typeof raw!=='string'||raw.length>16384)
    throw safe('github_app_configuration_not_eligible');
  let key;
  try{
    if(!raw.includes('\n')) raw=raw.replaceAll('\\n','\n');
    key=createPrivateKey(raw);
    if(key.asymmetricKeyType!=='rsa'||key.asymmetricKeyDetails.modulusLength<2048)
      throw safe('github_app_configuration_not_eligible');
  } catch {throw safe('github_app_configuration_not_eligible');}
  finally {raw=undefined;}
  return async function issueToken(){
    const now=Math.floor(clock()/1000);
    if(!Number.isSafeInteger(now)||now<60) throw safe('github_app_clock_not_eligible');
    const part=enc({alg:'RS256',typ:'JWT'})+'.'+enc({iat:now-60,exp:now+300,iss:id});
    let jwt;
    try {jwt=part+'.'+sign('RSA-SHA256',Buffer.from(part),key).toString('base64url');}
    catch {throw safe('github_app_signing_failed');}
    const minted=await call(fetchImpl,'/app/installations/'+installation+'/access_tokens',
      {method:'POST',token:jwt,body:{repository_ids:[REPOSITORY_ID], permissions:read}},201);
    jwt=undefined;
    const token=minted?.token, exp=Date.parse(minted?.expires_at);
    if(typeof token!=='string'||!/^[-A-Za-z0-9_]{20,2048}$/.test(token)||!Number.isFinite(exp)||
      exp<=(now+60)*1000||exp>(now+3900)*1000||!scopes(minted.permissions)||
      (minted.repository_selection!==undefined&&minted.repository_selection!=='selected')||
      (minted.repositories!==undefined&&!exactRepository(minted.repositories)))
      throw safe('github_app_issued_scope_not_eligible');
    const repos=await call(fetchImpl,'/installation/repositories?per_page=2',
      {method:'GET',token},200);
    if(repos?.total_count!==1||!exactRepository(repos.repositories))
      throw safe('github_app_repository_scope_not_eligible');
    return token;
  };
}
