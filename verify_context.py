from pathlib import Path
import hashlib,json,re
root=Path(__file__).resolve().parent
ctx=root/'context'
expected={x['path']:x for x in json.loads((root/'CONTEXT_LOCK.json').read_text(encoding='utf-8'))['files']}
assert len(expected)>0
assert all(not p.is_symlink() for p in ctx.rglob('*'))
actual={p.relative_to(ctx).as_posix() for p in ctx.rglob('*') if p.is_file()}
assert actual==set(expected), sorted(actual^set(expected))
for rel in sorted(actual):
    assert not re.search(r'(?i)(^|/)(?:vault|holdouts?|final_holdout|credentials?|secrets?|research_datasets|datasets?|data_cache|node_modules|\.git|\.env[^/]*)(?:/|$)',rel),rel
    data=(ctx/rel).read_bytes()
    assert len(data)==expected[rel]['bytes'],rel
    assert hashlib.sha256(data).hexdigest()==expected[rel]['sha256'],rel
docker=(ctx/'Dockerfile').read_text()
assert 'COPY vault' not in docker and 'COPY docs' not in docker
rules=(ctx/'.dockerignore').read_text().splitlines()
assert rules[0]=='**' and {r[1:] for r in rules[1:] if not r.endswith('/')}==actual
print('Context verified:',len(actual),'files, SHA-256 per file')

