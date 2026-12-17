"""Export exact Git index merge diagnostics, with no commit or push."""
import hashlib, json, pathlib, subprocess, sys
out=pathlib.Path(sys.argv[1])
out.mkdir(exist_ok=True)
def git(*args):
    return subprocess.check_output(['git',*args])
def paths(data):
    return [p.decode('utf-8') for p in data.split(b'\0') if p]
changed=set(paths(git('diff','--cached','--name-only','-z','HEAD')))
entries={}
for item in git('ls-files','--stage','-z').split(b'\0'):
    if not item: continue
    header, name=item.split(b'\t',1)
    mode,sha,stage=header.decode().split()
    path=name.decode()
    if stage!='0': changed.add(path)
    entries.setdefault(path,[]).append({'mode':mode,'sha':sha,'stage':int(stage)})
manifest=[]
for i,path in enumerate(sorted(changed)):
    record={'path':path,'entries':entries.get(path,[])}
    for stage in record['entries']:
        if stage['mode']=='160000':
            continue
        blob=git('cat-file','blob',stage['sha'])
        name=f'blob-{i}-{stage["stage"]}'
        (out/name).write_bytes(blob)
        stage['artifact']=name
        stage['sha256']=hashlib.sha256(blob).hexdigest()
    if any(s['stage'] for s in record['entries']):
        p=pathlib.Path(path)
        if p.is_file() and not p.is_symlink():
            name=f'conflict-{i}'
            (out/name).write_bytes(p.read_bytes())
            record['conflict_preview']=name
    manifest.append(record)
result={'ours':git('rev-parse','HEAD').decode().strip(),
        'theirs':git('rev-parse','MERGE_HEAD').decode().strip(),
        'merge_base':git('merge-base','HEAD','MERGE_HEAD').decode().strip(),
        'ours_tree':git('rev-parse','HEAD^{tree}').decode().strip(),
        'theirs_tree':git('rev-parse','MERGE_HEAD^{tree}').decode().strip(),
        'changed':manifest,'conflicts':[r['path'] for r in manifest if any(s['stage'] for s in r['entries'])],
        'm1_certified':False}
(out/'manifest.json').write_text(json.dumps(result,indent=2))
print(json.dumps({k:v for k,v in result.items() if k!='changed'}))
