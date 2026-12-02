"""Check tracked/staged release files only; never scan or print private runtime data."""
import re,subprocess
from pathlib import Path
root=Path(__file__).resolve().parents[1]
names=subprocess.check_output(['git','ls-files','-z'],cwd=root).decode().split('\0')
errors=[]
for name in filter(None,names):
 p=root/name;parts=Path(name).parts
 if any(x in parts for x in ('data','node_modules','.venv','.next','sample-data')) or p.suffix in ('.sqlite3','.safetensors','.ckpt','.pt','.pth','.comicstudio') or name.startswith('docs/') and not name.startswith('docs/public/'):
  errors.append(name+': private/runtime artifact')
 if p.stat().st_size>5*1024*1024:errors.append(name+': oversized release file')
 if p.suffix in ('.py','.ts','.tsx','.json','.md','.yml','.ps1'):
  text=p.read_text(encoding='utf-8-sig')
  if re.search(r'gh[pousr]_[A-Za-z0-9]{25,}|-----BEGIN (?:RSA |OPENSSH )?PRIVATE KEY-----',text):errors.append(name+': credential-like material')
if errors:raise SystemExit('\n'.join(errors))
print('Release source check passed:',len(list(filter(None,names))),'tracked files; no runtime payloads')
