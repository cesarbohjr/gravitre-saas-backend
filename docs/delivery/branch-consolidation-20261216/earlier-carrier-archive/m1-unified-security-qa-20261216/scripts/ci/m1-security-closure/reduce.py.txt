"""Only export exact test identifiers and outcomes, no tokens or raw failure bodies."""
import json, sys, re
from pathlib import Path
import xml.etree.ElementTree as ET

xml, commit, tree, status, denied = sys.argv[1:]
required = {
 'test_msp_owner_create': 1,
 'test_workspace_creation_registered': 1,
 'test_msp_database_security': 6,
 'test_msp_rest_isolation': 1,
 'test_msp_live_acceptance': 3,
}
counts = {name: 0 for name in required}
nonpassing = []
cases = []
if Path(xml).is_file():
    cases = list(ET.parse(xml).iter('testcase'))
for c in cases:
    module = c.get('classname','').split('.')[-1]
    if module not in required:
        nonpassing.append({'test':c.get('name'),'status':'unexpected_module'})
        continue
    issue = next((k for k in ('failure','error','skipped') if c.find(k) is not None),None)
    if issue:
        detail = c.find(issue).text or ''
        # Capture only repository test path + source line, never exception values or raw response bodies.
        locations = sorted(set(re.findall(r'(?:tests/integration/)?(test_msp_[a-z_]+\.py):(\d+)', detail)))
        nonpassing.append({'test':c.get('name'),'status':issue,'locations':[{'file':f,'line':int(n)} for f,n in locations]})
    else:
        counts[module]+=1
names = [(c.get('classname'),c.get('name')) for c in cases]
passed = status=='0' and denied=='0' and counts==required and not nonpassing and len(names)==len(set(names))
print(json.dumps({'checkout':commit,'tree':tree,'passed':passed,'m1_certified':False,'test_counts':counts,'nonpassing':nonpassing,'denied_egress':int(denied),'pytest_exit':int(status)},sort_keys=True))
raise SystemExit(not passed)
