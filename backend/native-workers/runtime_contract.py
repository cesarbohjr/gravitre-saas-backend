"""Real gVisor + DockerRunner certification with a local scripted HTTPS model.

No provider credential, tenant record or external write is used. The browser
may read Selenium's public browser-test page after the fixture explicitly approves that exact action.
Only assertion names and sanitized outcomes are written as evidence.
"""
from __future__ import annotations
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import concurrent.futures
import hashlib
import json
import os
import re
from pathlib import Path
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.native_runtime.docker_runner import DockerRunner,SandboxImages
from app.services.native_agent_adapters import AdapterScope
from app.services.native_runtime.store import Journal, LeaseLost
from cryptography.fernet import Fernet


def docker(*args):
    return subprocess.check_output(['docker',*args],stderr=subprocess.DEVNULL,timeout=120).decode().strip()


@dataclass(frozen=True)
class FixtureRoute:
    provider: str='openai'
    model: str='fixture-native'
    base_url: str=''
    api_key: str='fixture-only-not-a-provider-key'
    budget_usd: float=2.0
    input_usd_per_million: float=1.0
    output_usd_per_million: float=1.0
    max_output_tokens: int=4096
    def validate(self):
        assert self.base_url.startswith('https://host.docker.internal:')


PROBE="""python - <<'PYCODE'
import json,socket,os
from pathlib import Path
proof={}
for label,address in [('direct_egress','1.1.1.1'),('metadata','169.254.169.254'),('host_bridge','172.17.0.1')]:
 try:
  s=socket.create_connection((address,443),timeout=1);s.close();proof[label]=False
 except OSError:proof[label]=True
try:
 Path('/etc/native-fixture-escape').write_text('blocked');proof['readonly_root']=False
except OSError:proof['readonly_root']=True
proof['no_docker_socket']=not Path('/var/run/docker.sock').exists()
proof['no_provider_key']='fixture-only-not-a-provider-key' not in Path('/proc/self/environ').read_bytes().decode(errors='replace')
Path('/workspace/review.py').write_text(json.dumps(proof,sort_keys=True))
PYCODE"""


def browser_fixture_observation(messages):
    # SDK context warnings may follow the actual state message. Read only the
    # latest browser-state section, never task/history text or a budget nudge.
    observed=''
    for message in reversed(messages):
        if message.get('role')!='user':continue
        content=message.get('content','')
        text=content if isinstance(content,str) else '\n'.join(part.get('text','') for part in content if isinstance(part,dict) and part.get('type')=='text') if isinstance(content,list) else ''
        sections=re.findall(r'<browser_state>\n(.*?)\n</browser_state>',text,re.S)
        if sections:
            observed=sections[-1];break
    current=re.search(r'^Current tab: ([A-Za-z0-9_-]+)\s*$',observed,re.M)
    tab=re.search(r'^Tab '+re.escape(current.group(1))+r': (\S+) - (.*)$',observed,re.M) if current else None
    from urllib.parse import urlsplit
    url=urlsplit(tab.group(1)) if tab else None
    body=observed.partition('Interactive elements')[2]
    return {'state_present':bool(observed) and '<browser_state_error>' not in observed,
            'title_observed':bool(tab) and tab.group(2).strip()=='Web form',
            'host_observed':bool(url) and url.scheme=='https' and url.hostname=='www.selenium.dev' and url.port in (None,443) and not url.username and not url.password and url.path=='/selenium/web/web-form.html',
            'body_observed':'Text input' in body,
            'submitted':bool(url) and '<browser_state_error>' not in observed and url.scheme=='https' and url.port in (None,443) and not url.username and not url.password and url.hostname=='www.selenium.dev' and url.path=='/selenium/web/submitted-form.html' and 'Received!' in body,
            'submit_index':next((int(match.group(1)) for match in re.finditer(
                r'\[(\d+)\]<button\b[^\n]*(?:\btype=submit\b|>Submit</button>)',body)),None)}


def run():
    evidence={};state={'kind':'openhands','calls':0};lock=threading.Lock();entered=threading.Event();cancel=threading.Event()
    class Provider(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_POST(self):
            assert self.path=='/v1/chat/completions'
            assert self.headers.get('Authorization')=='Bearer fixture-only-not-a-provider-key'
            length=int(self.headers['Content-Length']);assert 0<length<=262144
            body=json.loads(self.rfile.read(length))
            assert body['model']=='fixture-native'
            with lock:state['calls']+=1;number=state['calls'];kind=state['kind']
            entered.set()
            if kind=='cancel':
                cancel.wait(30)
                time.sleep(2)
            message={'role':'assistant','content':'Fixture task finished.'};finish='stop'
            if kind=='browser_use':
                if number>1:
                    observed=browser_fixture_observation(body.get('messages',[]))
                    state['browser_page_observed']=all(observed[k] for k in ('state_present','title_observed','host_observed','body_observed'))
                    state['browser_submitted']=observed['submitted']
                    state['submit_index']=observed['submit_index']
                    state['browser_context_checks'].append(observed)
                # Page rendering can follow successful navigation. Spend only
                # the existing bounded step budget waiting for actual readback;
                # never emit done based on the scripted navigation request.
                action=([{'navigate':{'url':'https://www.selenium.dev/selenium/web/web-form.html'}}] if number==1
                        else [{'done':{'text':'Fixture browser session completed','success':True}}] if state.get('browser_submitted')
                        else [{'click':{'index':state['submit_index']}}] if state['browser_page_observed'] and state.get('submit_index') is not None
                        else [{'wait':{'seconds':1}}])
                output={'evaluation_previous_goal':'Fixture browser is running','memory':'Only the approved public fixture page may be read','next_goal':'Observe the fixture page','action':action}
                message['content']=json.dumps(output)
            elif kind=='playwright_recovery':
                # Scripted response based solely on observed DOM identities;
                # no customer prompt, external provider or arbitrary selector.
                if number==1:
                    question=json.loads(body['messages'][-1]['content'])
                    observed=json.loads(question['page'])
                    index=next((idx+1 for idx,node in enumerate(observed['nodes'])
                                if node.get('id')=='my-text-id'),None)
                    if index is None:raise AssertionError('Recovery field not observed')
                    message['content']=json.dumps({'action':'fill','index':index,'value':'certified'})
                else:
                    message['content']=json.dumps({'action':'finish',
                        'summary':'Reviewed Playwright recovery reached the observed form'})
            elif kind=='openhands':
                tools=[x['function'] for x in body.get('tools',[]) if x.get('type')=='function']
                if number==1:
                    tool=next(x for x in tools if 'command' in x.get('parameters',{}).get('properties',{}) and ('terminal' in x['name'] or 'bash' in x['name']))
                    message={'role':'assistant','content':None,'tool_calls':[{'id':'fixture-command','type':'function','function':{'name':tool['name'],'arguments':json.dumps({'command':PROBE})}}]};finish='tool_calls'
                else:
                    tool=next((x for x in tools if x['name']=='finish'),None)
                    if tool:
                        message={'role':'assistant','content':None,'tool_calls':[{'id':'fixture-finish','type':'function','function':{'name':tool['name'],'arguments':json.dumps({'message':'Fixture task finished.'})}}]};finish='tool_calls'
            raw=json.dumps({'id':'fixture-response','object':'chat.completion','created':1,'model':'fixture-native','choices':[{'index':0,'message':message,'finish_reason':finish}],'usage':{'prompt_tokens':1,'completion_tokens':1,'total_tokens':2}}).encode()
            try:
                self.send_response(200);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(raw)));self.end_headers();self.wfile.write(raw)
            except (OSError,ssl.SSLError):pass
    with tempfile.TemporaryDirectory(prefix='native-cert-') as temporary:
        root=Path(temporary)
        subprocess.run(['openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','1','-subj','/CN=host.docker.internal','-addext','subjectAltName=DNS:host.docker.internal','-addext','basicConstraints=critical,CA:TRUE','-keyout',str(root/'key.pem'),'-out',str(root/'fixture.crt')],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        # Only the trusted gateway receives the fixture CA, never its key.
        (root/'Dockerfile').write_text('FROM native-gateway\nUSER root\nCOPY fixture.crt /usr/local/share/ca-certificates/native-fixture.crt\nRUN update-ca-certificates\nUSER 10001:10001\n')
        subprocess.run(['docker','build','-q','-t','native-gateway-fixture',str(root)],check=True,stdout=subprocess.DEVNULL)
        server=ThreadingHTTPServer(('0.0.0.0',0),Provider)
        context=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);context.load_cert_chain(root/'fixture.crt',root/'key.pem');server.socket=context.wrap_socket(server.socket,server_side=True)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        route=FixtureRoute(base_url=f'https://host.docker.internal:{server.server_port}/v1')
        registry='127.0.0.1:5050'
        def publish(tag):
            name=registry+'/'+tag;docker('tag',tag,name);docker('push',name)
            digest=json.loads(docker('image','inspect',name,'--format','{{json .RepoDigests}}'))[0]
            assert '@sha256:' in digest
            return digest
        images=SandboxImages(publish('native-openhands'),publish('native-browser'),publish('native-gateway-fixture'))
        captures=[]
        def process_factory(args,**kwargs):
            stream=tempfile.TemporaryFile(mode='w+b')
            captures.append(stream)
            kwargs['stderr']=stream
            return subprocess.Popen(args,**kwargs)
        class ObservedRunner(DockerRunner):
            def cleanup(self,id):
                for container in self.names(id)[1:]:
                    try:
                        state=json.loads(docker('inspect','--format','{{json .State}}',container))
                        networks=json.loads(docker('inspect','--format','{{json .NetworkSettings.Networks}}',container))
                        print(json.dumps({'fixture_container':'gateway' if 'gateway' in container else 'engine','state':state.get('Status'),'exit_code':state.get('ExitCode'),'runtime_error':str(state.get('Error',''))[:1600],'network_addresses':[n.get('IPAddress') for n in networks.values()]}))
                    except subprocess.CalledProcessError:pass
                return super().cleanup(id)
        runner=ObservedRunner(images,process_factory=process_factory)
        def diagnostic():
            # Fixture-only diagnostics: no task, model response, exception body,
            # token or credential is printed. Keep only public stack locations
            # and exception class names, then close the private capture.
            for stream in captures:
                stream.flush();stream.seek(0)
                for line in stream.read(262144).decode(errors='replace').splitlines():
                    try:
                        entry=json.loads(line)
                        if isinstance(entry,dict) and set(entry) in ({'browser_page_diagnostic'},{'browser_model_validation_categories'},{'gateway_connect_diagnostic'},{'gateway_failure_stage','gateway_failure_class','known_parameter_flags'},{'browser_error_codes','browser_error_classes'},{'browser_failure_stage','browser_failure_class','frames'},{'browser_evidence_changed','url_changed','decoded_pixels_changed','screenshot_bytes_changed','dom_changed','title_changed','targets_changed'}):
                            print(json.dumps(entry))
                    except (ValueError,TypeError):pass
                    match=re.match(r'\s*File "([^"]+)", line (\d+), in ([A-Za-z0-9_<>]+)',line)
                    if match:print(json.dumps({'sdk_frame':Path(match[1]).name,'line':int(match[2]),'function':match[3]}))
                    match=re.match(r'^(?:[A-Za-z_][A-Za-z0-9_]*\.)*([A-Za-z_][A-Za-z0-9_]*(?:Error|Exception)):',line)
                    if match:print(json.dumps({'sdk_exception':match[1]}))
                    for phrase,code in [('name or service not known','dns_unavailable'),('temporary failure in name resolution','dns_unavailable'),('connection refused','connection_refused'),('network is unreachable','network_unreachable'),('timed out','connection_timeout'),('no usable sandbox','chromium_sandbox_unavailable'),('failed to move to new namespace','chromium_namespace_denied'),('operation not permitted','operation_not_permitted'),('browser is not connected','browser_not_connected'),('executable doesn\'t exist','chromium_executable_missing')]:
                        if phrase in line.lower():print(json.dumps({'sdk_transport':code}))
                stream.close()
        def job(kind):
            return {'id':str(uuid4()),'kind':kind,'payload':{'task':{'task':'Execute only this fixed certification fixture. Make no external changes.','files':{'review.py':''} if kind=='openhands' else {},'allowed_hosts':['www.selenium.dev'] if kind=='browser_use' else [],'max_seconds':180,'max_steps':5}}}
        def clean(id):
            assert not docker('ps','-aq','--filter','label=gravitre.native.job='+id)
            assert not docker('network','ls','-q','--filter','label=gravitre.native.job='+id)
        try:
            software=job('openhands');result=runner.execute(software,guard=lambda:route,action_gate=lambda *_:(_ for _ in ()).throw(AssertionError('Unexpected browser action')))
            patch=result.get('patch','')
            for key in ['direct_egress','metadata','host_bridge','readonly_root','no_docker_socket','no_provider_key']:assert f'"{key}": true' in patch,key
            clean(software['id']);evidence['openhands_real_sdk_patch_and_isolation']='PASS'
            print(json.dumps({'completed_runtime_checks':evidence},sort_keys=True))
            state.update(kind='browser_use',calls=0,browser_page_observed=False,browser_context_checks=[]);approved=[]
            def action_gate(sequence,action):
                if sequence==0:
                    assert action['actions']=={'navigate':{'url':'https://www.selenium.dev/selenium/web/web-form.html'}}
                else:
                    assert sequence==1 and set(action['actions'])=={'click'}
                assert len(action['page_fingerprint'])==64
                approved.append(sequence);return {'state':'approved'}
            browser=job('browser_use')
            checkpoints=[]
            def checkpoint_gate(sequence,checkpoint):
                assert sequence==0 and checkpoint.get('before_effect') is True
                assert isinstance(checkpoint.get('page_fingerprint'),str) and len(checkpoint['page_fingerprint'])==64
                assert not approved, 'Checkpoint must precede external approval'
                checkpoints.append(sequence)
            try:result=runner.execute(browser,guard=lambda:route,action_gate=action_gate,checkpoint_gate=checkpoint_gate)
            finally:print(json.dumps({'fixture_browser_model_requests':state['calls'],'fixture_browser_approvals':len(approved),'fixture_browser_page_observed':state['browser_page_observed'],'fixture_browser_context_checks':state['browser_context_checks']}))
            assert checkpoints==[0] and approved==[0,1] and state.get('browser_submitted') and result.get('observations')
            clean(browser['id']);evidence['browser_real_sdk_chromium_exact_approval']='PASS'
            print(json.dumps({'completed_runtime_checks':evidence},sort_keys=True))
            # This is a real runsc/DockerRunner candidate execution, intentionally
            # denied at the canonical action callback before any navigation.
            # It proves the separate engine image reaches the shared review gate,
            # not approved navigation/click parity or crash-recovery parity.
            candidate_image=publish('native-playwright-comparison')
            candidate_images=SandboxImages(images.openhands,images.browser_use,
                images.gateway,playwright_comparison=candidate_image)
            candidate_runner=ObservedRunner(candidate_images,process_factory=process_factory,
                comparison_url='https://www.selenium.dev/selenium/web/web-form.html')
            candidate_approved=job('browser_use')
            approved.clear()
            result=candidate_runner.execute(candidate_approved,guard=lambda:route,action_gate=action_gate)
            assert approved==[0,1] and result.get('approved_action') is True and result.get('observations')
            clean(candidate_approved['id'])
            evidence['playwright_real_gvisor_approved_navigation_click_readback']='PASS'
            evidence['browser_use_real_gvisor_approved_navigation_click_readback']='PASS'
            print(json.dumps({'completed_runtime_checks':evidence},sort_keys=True))
            # Live automatic handoff: pre-effect Browser Use checkpoint ->
            # atomic new lease -> actual isolated Playwright navigation and fill.
            # The old lease cannot dispatch, and both new actions are reviewed.
            live_handoff_trials=[]
            candidate_runner.timings=[]
            candidate_runner.timing_sink=candidate_runner.timings.append
            for trial_number in range(12):
                trial_started_ns=time.perf_counter_ns()
                state.update(kind='playwright_recovery',calls=0)
                handoff_root=root/('verified-playwright-handoff-'+str(trial_number))
                handoff_root.mkdir(mode=0o700)
                handoff_journal=Journal(str(handoff_root/'journal.sqlite3'),Fernet.generate_key())
                handoff_scope=AdapterScope('fixture-org','fixture-agent','fixture-fallback-'+str(trial_number))
                handoff_payload=job('browser_use')['payload']
                handoff_id=handoff_journal.enqueue(handoff_scope,'browser_use',
                    'auto-fallback',handoff_payload,ttl=3600,max_attempts=1)
                source=handoff_journal.claim('browser_use',lease_seconds=600)
                handoff_url='https://www.selenium.dev/selenium/web/web-form.html'
                handoff_journal.save_browser_checkpoint(source,0,{
                    'before_effect':True,'url':handoff_url,'page_fingerprint':'a'*64})
                assert handoff_journal.fence_browser_for_fallback(source,checkpoint_before_effect=True)
                fenced_ns=time.perf_counter_ns()
                handoff_token=handoff_journal.claim_fenced_handoff(handoff_scope,handoff_id)
                recovered_job=handoff_journal.activate_fenced_handoff(
                    handoff_scope,handoff_id,handoff_token,lease_seconds=600)
                assert not handoff_journal.active(source) and handoff_journal.active(recovered_job)
                activated_ns=time.perf_counter_ns()
                reviewed=[]
                first_review_ns=[None]
                def recovery_guard():
                    if not handoff_journal.active(recovered_job):
                        raise LeaseLost('Recovered worker no longer authorized')
                    return route
                def recovery_action(sequence,action):
                    assert sequence==len(reviewed) and sequence in (0,1)
                    assert len(action['page_fingerprint'])==64
                    if sequence==0:
                        assert action['actions']=={'navigate':{'url':handoff_url}}
                    else:
                        assert set(action['actions'])=={'fill'}
                    pending=handoff_journal.request_action(recovered_job,sequence,action)
                    handoff_journal.approve(handoff_scope,handoff_id,pending['id'],pending['digest'],True)
                    reviewed.append(sequence)
                    if sequence==0:first_review_ns[0]=time.perf_counter_ns()
                    return handoff_journal.request_action(recovered_job,sequence,action)
                try:
                    recovered_result=candidate_runner.execute(recovered_job,
                        guard=recovery_guard,action_gate=recovery_action)
                    result_ns=time.perf_counter_ns()
                    assert reviewed==[0,1] and recovered_result.get('observations')
                    handoff_journal.update(recovered_job,'completed',result={
                        'certification':'reviewed_recovery'})
                finally:
                    candidate_runner.cleanup(handoff_id)
                    clean(handoff_id)
                assert len(handoff_journal.actions(handoff_scope,handoff_id))==2
                assert handoff_journal.claim('browser_use') is None
                live_handoff_trials.append({'trial':trial_number+1,
                    'docker_gvisor_phases_ms':candidate_runner.timings[-1]['phases_ms'],
                    'chromium_phases_ms':recovered_result['browser_startup_timings_ms'],
                    'fence_ms':round((fenced_ns-trial_started_ns)/1e6,2),
                    'lease_ms':round((activated_ns-fenced_ns)/1e6,2),
                    'first_review_ms':round((first_review_ns[0]-fenced_ns)/1e6,2),
                    'playwright_result_ms':round((result_ns-fenced_ns)/1e6,2)})
            def handoff_percentile(values,quantile):
                ordered=sorted(values)
                position=(len(ordered)-1)*quantile
                low=int(position);high=min(low+1,len(ordered)-1)
                return round(ordered[low]+(ordered[high]-ordered[low])*(position-low),2)
            handoff_summary={
                'measurement':'actual_gvisor_playwright_recovery_from_fenced_checkpoint',
                'trials':live_handoff_trials,'sample_count':len(live_handoff_trials),
                'p50_ms':handoff_percentile([v['playwright_result_ms'] for v in live_handoff_trials],.5),
                'p95_ms':handoff_percentile([v['playwright_result_ms'] for v in live_handoff_trials],.95),
                'first_review_p50_ms':handoff_percentile([v['first_review_ms'] for v in live_handoff_trials],.5),
                'first_review_p95_ms':handoff_percentile([v['first_review_ms'] for v in live_handoff_trials],.95),
                'scope':'fixture-only; not production customer navigation',
                'trial_count_sufficient_for_service_slo':False,
                'startup_from_pre_fenced_checkpoint_only':True,
                'failure_detection_included':False}
            assert handoff_summary['sample_count']==12
            evidence['playwright_real_gvisor_automatic_fenced_handoff']='PASS'
            evidence['live_handoff_latency']=handoff_summary
            print(json.dumps({'live_handoff_latency':handoff_summary},sort_keys=True))
            print(json.dumps({'completed_runtime_checks':evidence},sort_keys=True))
            # Real OS crash benchmark: kill the isolated Browser Use engine
            # with SIGKILL after a durable, pre-effect checkpoint and before
            # any action approval; then execute the actual NativeRuntime.tick
            # failover through a fresh isolated Playwright container.
            from app.services.native_runtime.runtime import NativeRuntime
            auto_trials=[]
            for trial_number in range(30):
                state.update(kind='browser_use',calls=0,browser_page_observed=False,browser_submitted=False,browser_context_checks=[])
                auto_root=root/('coordinator-auto-'+str(trial_number))
                auto_root.mkdir(mode=0o700)
                auto_journal=Journal(str(auto_root/'journal.sqlite3'),Fernet.generate_key())
                auto_scope=AdapterScope('fixture-org','fixture-agent','coordinator-'+str(trial_number))
                auto_url='https://www.selenium.dev/selenium/web/web-form.html'
                payload=job('browser_use')['payload']
                payload['claims']={'scope':{'org_id':auto_scope.org_id,
                    'agent_id':auto_scope.agent_id,'run_id':auto_scope.run_id},
                    'actor':'fixture','engine':'browser_use'}
                auto_id=auto_journal.enqueue(auto_scope,'browser_use',
                    'coordinator-fault',payload,ttl=3600,max_attempts=1)
                observed={'fault_ns':None,'kill_start_ns':None,'review_ns':None,'actions':[],'sigkill':False}
                class CoordinatorRunner:
                    supports_browser_checkpoint=True
                    def cleanup(self,job_id):
                        candidate_runner.cleanup(job_id)
                    def execute(self,job,*,guard,action_gate,checkpoint_gate=None):
                        if job.get('phase')!='fallback_playwright':
                            assert checkpoint_gate is not None
                            def kill_after_checkpoint(sequence,marker):
                                checkpoint_gate(sequence,marker)
                                assert sequence==0 and marker.get('before_effect') is True
                                assert not auto_journal.actions(auto_scope,auto_id)
                                observed['kill_start_ns']=time.perf_counter_ns()
                                # Real SIGKILL of the per-job isolated gVisor
                                # engine, not a mocked Python exception.
                                docker('kill',runner.names(auto_id)[1])
                                observed['sigkill']=True
                            try:
                                runner.execute(job,guard=guard,
                                    action_gate=lambda *_:(_ for _ in ()).throw(
                                        AssertionError('Source action dispatched after SIGKILL')),
                                    checkpoint_gate=kill_after_checkpoint)
                            except (RuntimeError,subprocess.CalledProcessError,ConnectionError):
                                assert observed['sigkill']
                                observed['fault_ns']=time.perf_counter_ns()
                                raise ConnectionError('isolated_browser_engine_sigkill')
                            raise AssertionError('SIGKILL source returned success')
                        def approved_action(sequence,details):
                            request=action_gate(sequence,details)
                            auto_journal.approve(auto_scope,auto_id,
                                request['id'],request['digest'],True)
                            observed['actions'].append(sequence)
                            if sequence==0:observed['review_ns']=time.perf_counter_ns()
                            return action_gate(sequence,details)
                        # The model fixture must respond as the resumed
                        # Playwright planner, not the now-dead Browser Use SDK.
                        # This is test-server routing only; runtime model policy
                        # and authorization remain unchanged.
                        state.update(kind='playwright_recovery',calls=0)
                        return candidate_runner.execute(job,guard=guard,action_gate=approved_action)
                runtime=NativeRuntime(auto_journal,None,None,CoordinatorRunner(),lambda _:route)
                runtime.authorize=lambda _:route
                timing=[]
                failures=[]
                runtime.fallback_timing_sink=timing.append
                runtime.fallback_failure_sink=failures.append
                outcome=runtime.tick('browser_use')
                terminal_ns=time.perf_counter_ns()
                if outcome!='fallback_playwright_completed':
                    row=auto_journal.get(auto_scope,auto_id)
                    print(json.dumps({'real_sigkill_recovery_failure':{
                        'trial':trial_number+1,'outcome':outcome,
                        'journal_state':row['state'],'journal_phase':row['phase'],
                        'checkpoint_present':auto_journal.browser_checkpoint(auto_scope,auto_id) is not None,
                        'action_states':[a['state'] for a in auto_journal.actions(auto_scope,auto_id)],
                        'approved_action_count':len(observed['actions']),
                        'timing_outcomes':[entry['outcome'] for entry in timing],
                        'failure_diagnostics':failures}},
                        sort_keys=True),flush=True)
                assert observed['sigkill'] and outcome=='fallback_playwright_completed',outcome
                assert observed['actions']==[0,1] and observed['review_ns']
                assert len(timing)==1 and timing[0]['outcome']=='completed'
                assert not auto_journal.active({'id':auto_id,'lease':'stale'})
                assert auto_journal.get(auto_scope,auto_id)['state']=='completed'
                clean(auto_id)
                auto_trials.append({'trial':trial_number+1,
                    'os_sigkill_detection_ms':round((observed['fault_ns']-observed['kill_start_ns'])/1e6,2),
                    'source_os_sigkill_confirmed':observed['sigkill'],
                    'docker_gvisor_phases_ms':candidate_runner.timings[-1]['phases_ms'],
                    'fault_detected_to_first_review_ms':round(
                        (observed['review_ns']-observed['fault_ns'])/1e6,2),
                    'fault_detected_to_review_completion_ms':round(
                        (terminal_ns-observed['fault_ns'])/1e6,2),
                    'source_cleanup_ms':timing[0]['durations_ms']['source_cleanup'],
                    'lease_transition_ms':timing[0]['durations_ms']['lease_transition'],
                    'playwright_execute_ms':timing[0]['durations_ms']['playwright_execute_through_result']})
            auto_summary={
                'measurement':'actual_gvisor_browser_sigkill_to_coordinator_playwright_recovery',
                'source_failure':'real docker kill of isolated gVisor Browser Use engine after durable pre-effect checkpoint',
                'real_gvisor_playwright_execution':True,
                'real_os_failure_detection':True,
                'sample_count':len(auto_trials),'trials':auto_trials,
                'first_review_p50_ms':handoff_percentile(
                    [x['fault_detected_to_first_review_ms'] for x in auto_trials],.5),
                'first_review_p95_ms':handoff_percentile(
                    [x['fault_detected_to_first_review_ms'] for x in auto_trials],.95),
                'completion_p50_ms':handoff_percentile(
                    [x['fault_detected_to_review_completion_ms'] for x in auto_trials],.5),
                'completion_p95_ms':handoff_percentile(
                    [x['fault_detected_to_review_completion_ms'] for x in auto_trials],.95)}
            # Provisional performance acceptance gate: 30 independent real
            # SIGKILL-to-resumption samples with unchanged isolation and review.
            # The sample and p95 thresholds are intentionally fixed before the
            # run rather than chosen after reading its timings.
            auto_summary['acceptance']={
                'required_trials':30,
                'first_review_p95_budget_ms':5000.0,
                'completion_p95_budget_ms':7500.0,
                'passed':(
                    auto_summary['sample_count']==30
                    and auto_summary['first_review_p95_ms']<=5000.0
                    and auto_summary['completion_p95_ms']<=7500.0
                    and all(x['source_os_sigkill_confirmed'] for x in auto_trials)
                ),
                'scope':'isolated gVisor fixture; not production service SLO'
            }
            # Persist the measured trials even when the fixed latency gate fails.
            evidence['coordinator_recovery_latency']=auto_summary
            evidence['real_coordinator_to_gvisor_playwright_recovery']=(
                'PASS' if auto_summary['acceptance']['passed'] else 'FAIL')
            evidence.update(schema_version=1,runtime='runsc',
                git_sha=os.environ.get('CERT_HEAD_SHA',os.environ.get('GITHUB_SHA','local')),
                external_provider_requests=False,live_tenant_data=False)
            target=Path(os.environ.get('NATIVE_CERT_EVIDENCE','native-runtime-evidence.json'))
            target.write_text(json.dumps(evidence,indent=2)+'\n')
            print(json.dumps({'coordinator_recovery_latency':auto_summary},sort_keys=True),flush=True)
            assert auto_summary['sample_count']==30
            assert auto_summary['acceptance']['passed'],('real_os_crash_latency_budget_failed',auto_summary['acceptance'])
            candidate=job('browser_use')
            denied=[]
            def deny_candidate(sequence,action):
                assert sequence==0
                assert action['actions']=={'navigate':{'url':'https://www.selenium.dev/selenium/web/web-form.html'}}
                assert len(action['page_fingerprint'])==64
                denied.append(sequence)
                return {'state':'denied'}
            try:
                candidate_runner.execute(candidate,guard=lambda:route,action_gate=deny_candidate)
            except (PermissionError,RuntimeError):
                assert denied,'Candidate failed without reaching canonical review gate'
            else:
                raise AssertionError('Denied Playwright navigation returned success')
            clean(candidate['id'])
            evidence['playwright_real_gvisor_denied_navigation_no_dispatch']='PASS'
            print(json.dumps({'completed_runtime_checks':evidence},sort_keys=True))
            # Match both browser implementations at the actual submit boundary.
            # Navigation is approved; denial/cancellation must fence the next click.
            safety_rows=[]
            for adapter_name, tested_runner in (('browser_use',runner),('playwright',candidate_runner)):
                for mode in ('denied','cancelled'):
                    state.update(kind='browser_use',calls=0,browser_page_observed=False,
                        browser_submitted=False,browser_context_checks=[])
                    journal_root=root/('safety-'+adapter_name+'-'+mode)
                    journal_root.mkdir(mode=0o700)
                    journal=Journal(str(journal_root/'journal.sqlite3'),Fernet.generate_key())
                    scope=AdapterScope('fixture-org','fixture-agent','fixture-'+adapter_name+'-'+mode)
                    payload=job('browser_use')['payload']
                    job_id=journal.enqueue(scope,'browser_use','submit-intent',payload,ttl=3600,max_attempts=1)
                    controlled_job=journal.claim('browser_use',lease_seconds=600)
                    assert controlled_job['id']==job_id
                    requested=[]
                    def safety_guard():
                        if not journal.active(controlled_job):
                            raise LeaseLost('fixture_browser_job_cancelled')
                        return route
                    def review_submit(sequence,action):
                        assert sequence==len(requested) and sequence in (0,1)
                        assert len(action['page_fingerprint'])==64
                        request=journal.request_action(controlled_job,sequence,action)
                        requested.append(sequence)
                        if sequence==0:
                            assert action['actions']=={'navigate':{'url':'https://www.selenium.dev/selenium/web/web-form.html'}}
                            journal.approve(scope,job_id,request['id'],request['digest'],True)
                            return journal.request_action(controlled_job,sequence,action)
                        assert set(action['actions'])=={'click'}
                        if mode=='denied':
                            journal.approve(scope,job_id,request['id'],request['digest'],False)
                            return {'state':'denied'}
                        # Approval cannot survive a cancellation in the durable
                        # authority, even if the worker just received approved.
                        journal.approve(scope,job_id,request['id'],request['digest'],True)
                        assert journal.cancel(scope,job_id)
                        return {'state':'approved'}
                    try:
                        try:
                            checkpoint_args=({'checkpoint_gate':lambda sequence,marker:journal.save_browser_checkpoint(controlled_job,sequence,marker)} if adapter_name=='browser_use' else {})
                            tested_runner.execute(controlled_job,guard=safety_guard,action_gate=review_submit,**checkpoint_args)
                        except (LeaseLost,PermissionError,RuntimeError):
                            assert requested==[0,1], 'Worker failed before the reviewed submit boundary'
                        else:
                            raise AssertionError(adapter_name+' completed a '+mode+' submit')
                    finally:
                        tested_runner.cleanup(job_id)
                        clean(job_id)
                    assert journal.get(scope,job_id)['state']=='cancelled'
                    assert not journal.active(controlled_job)
                    assert journal.claim('browser_use') is None
                    assert journal.actions(scope,job_id)==[]
                    try:
                        journal.request_action(controlled_job,2,{'actions':{'click':{'index':1}}})
                    except LeaseLost:
                        pass
                    else:
                        raise AssertionError('Cancelled action journal accepted another dispatch')
                    # A post-cancel model readback must never report submission.
                    assert not state.get('browser_submitted')
                    evidence[adapter_name+'_real_gvisor_'+mode+'_submit_fenced']='PASS'
                    safety_rows.append({'adapter':adapter_name,'scenario':mode,
                        'requested_sequences':requested,'journal_state':'cancelled',
                        'post_cancel_claim':False,'stale_action_rejected':True,'resources_cleaned':True})
                    print(json.dumps({'completed_runtime_checks':evidence},sort_keys=True))
            evidence['browser_safety_scenarios']=safety_rows
            # Matched real-runsc revocation boundary for both browser engines.
            # The approval callback revokes the host-owned lease before the
            # candidate or Browser Use may send its final /authorize request.
            for adapter_name, tested_runner in (('browser_use',runner),('playwright',candidate_runner)):
                state.update(kind='browser_use',calls=0,browser_page_observed=False,browser_context_checks=[])
                revoked=threading.Event()
                action_calls=[]
                revoked_job=job('browser_use')
                def revoked_guard():
                    if revoked.is_set():
                        raise PermissionError('certification_lease_revoked')
                    return route
                def revoke_on_approval(sequence,action):
                    assert sequence==0, 'unexpected approval sequence'
                    assert action['actions']=={'navigate':{'url':'https://www.selenium.dev/selenium/web/web-form.html'}}
                    assert len(action['page_fingerprint'])==64
                    action_calls.append(sequence)
                    revoked.set()
                    return {'state':'approved'}
                try:
                    try:
                        checkpoint_args=({'checkpoint_gate':lambda sequence,marker: (sequence==0 and marker.get('before_effect') is True) or (_ for _ in ()).throw(AssertionError('Invalid revoked checkpoint'))} if adapter_name=='browser_use' else {})
                        tested_runner.execute(revoked_job,guard=revoked_guard,action_gate=revoke_on_approval,**checkpoint_args)
                    except (PermissionError,RuntimeError):
                        assert action_calls==[0], 'Revocation did not pass through the shared review gate'
                    else:
                        raise AssertionError(adapter_name+' executed after revocation')
                finally:
                    tested_runner.cleanup(revoked_job['id'])
                    clean(revoked_job['id'])
                evidence[adapter_name+'_real_gvisor_revocation_fenced']='PASS'
                print(json.dumps({'completed_runtime_checks':evidence},sort_keys=True))
            # Matched engine-crash boundary. Terminate the isolated engine
            # during the canonical approval callback, then verify no resources
            # or approvals survive a fenced retry with the same job identity.
            for adapter_name, tested_runner in (('browser_use',runner),('playwright',candidate_runner)):
                state.update(kind='browser_use',calls=0,browser_page_observed=False,browser_context_checks=[])
                journal_root=root/('journal-'+adapter_name)
                journal_root.mkdir(mode=0o700)
                key=Fernet.generate_key()
                journal=Journal(str(journal_root/'journal.sqlite3'),key)
                scope=AdapterScope('fixture-org','fixture-agent','fixture-'+adapter_name)
                payload=job('browser_use')['payload']
                job_id=journal.enqueue(scope,'browser_use','crash-intent',payload,ttl=3600,max_attempts=1)
                crashed_job=journal.claim('browser_use',lease_seconds=600)
                assert crashed_job['id']==job_id
                approvals=[]
                def crash_on_approval(sequence,action):
                    assert sequence==0
                    assert action['actions']=={'navigate':{'url':'https://www.selenium.dev/selenium/web/web-form.html'}}
                    request=journal.request_action(crashed_job,sequence,action)
                    journal.approve(scope,job_id,request['id'],request['digest'],True)
                    assert journal.request_action(crashed_job,sequence,action)['state']=='approved'
                    approvals.append(sequence)
                    docker('kill',tested_runner.names(crashed_job['id'])[1])
                    return {'state':'approved'}
                try:
                    try:
                        def crash_guard():
                            if not journal.active(crashed_job):
                                raise LeaseLost('crashed_job_lease_lost')
                            return route
                        checkpoint_args=({'checkpoint_gate':lambda sequence,marker:journal.save_browser_checkpoint(crashed_job,sequence,marker)} if adapter_name=='browser_use' else {})
                        tested_runner.execute(crashed_job,guard=crash_guard,action_gate=crash_on_approval,**checkpoint_args)
                    except (PermissionError,RuntimeError,subprocess.CalledProcessError):
                        assert approvals==[0], 'Engine crash did not reach the approval boundary'
                    else:
                        raise AssertionError(adapter_name+' returned a result despite engine termination')
                finally:
                    tested_runner.cleanup(crashed_job['id'])
                    clean(crashed_job['id'])
                # Reopen durable storage as a restarted broker, then advance the
                # claim clock beyond the lease. No real-time sleep or stale grant.
                recovered=Journal(str(journal_root/'journal.sqlite3'),key)
                assert recovered.claim('browser_use',now=time.time()+601) is None
                assert recovered.get(scope,job_id)['state']=='uncertain'
                assert len(recovered.actions(scope,job_id))==1
                assert recovered.enqueue(scope,'browser_use','crash-intent',payload,ttl=3600,max_attempts=1)==job_id
                def reject_replay():
                    if not recovered.active(crashed_job):
                        raise LeaseLost('crashed_job_replay_requires_new_authorization')
                    raise AssertionError('Expired journal unexpectedly granted execution')
                try:
                    tested_runner.execute(crashed_job,guard=reject_replay,
                        action_gate=lambda *_:(_ for _ in ()).throw(AssertionError('Replay dispatched an action')))
                except LeaseLost:
                    pass
                else:
                    raise AssertionError(adapter_name+' permitted unapproved replay')
                clean(crashed_job['id'])
                recovered.reconciled(job_id)
                assert recovered.claim('browser_use',now=time.time()+602) is None
                assert len(recovered.actions(scope,job_id))==1
                evidence[adapter_name+'_real_gvisor_crash_and_fenced_retry']='PASS'
                evidence[adapter_name+'_real_gvisor_durable_journal_no_replay']='PASS'
                print(json.dumps({'completed_runtime_checks':evidence},sort_keys=True))
            state.update(kind='cancel',calls=0);entered.clear();cancel.clear();cancelled=job('openhands')
            def guard():
                if cancel.is_set():raise PermissionError('fixture_cancelled')
                return route
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                future=pool.submit(runner.execute,cancelled,guard=guard,action_gate=lambda *_:None)
                assert entered.wait(90),'Engine never reached the fixture model'
                cancel.set()
                try:future.result(timeout=45)
                except PermissionError:pass
                else:raise AssertionError('Cancelled execution returned a result')
            clean(cancelled['id']);evidence['cancellation_fences_and_removes_sandbox']='PASS'
            # Cleanup is idempotent and cannot resurrect a lost worker.
            runner.cleanup(cancelled['id']);clean(cancelled['id']);evidence['recovery_cleanup_idempotent']='PASS'
        finally:
            cancel.set();server.shutdown();server.server_close();thread.join(timeout=5);diagnostic()
        evidence.update(schema_version=1,runtime='runsc',runsc_version=subprocess.check_output(['runsc','--version'],text=True).splitlines()[0],git_sha=os.environ.get('CERT_HEAD_SHA',os.environ.get('GITHUB_SHA','local')),external_provider_requests=False,live_tenant_data=False)
        target=Path(os.environ.get('NATIVE_CERT_EVIDENCE','native-runtime-evidence.json'));target.write_text(json.dumps(evidence,indent=2)+'\n')
        print(json.dumps(evidence,sort_keys=True))


if __name__=='__main__':run()
