"""Portable workspace backups, without models, secrets or executable archive entries."""
import argparse,hashlib,json,sqlite3,tempfile,zipfile,stat,os
from pathlib import Path
from contextlib import closing

def sha(path):
 h=hashlib.sha256()
 with path.open('rb') as stream:
  for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
 return h.hexdigest()

def export_workspace(root,target):
 root=Path(root).resolve();target=Path(target).resolve()
 if target.exists():raise ValueError('Backup target already exists')
 if target.is_relative_to(root):raise ValueError('Save backups outside the live data directory')
 target.parent.mkdir(parents=True,exist_ok=True)
 with tempfile.TemporaryDirectory(dir=target.parent,prefix='.comic-backup-') as tmp:
  snap=Path(tmp)/'studio.sqlite3'
  with closing(sqlite3.connect('file:'+str(root/'studio.sqlite3')+'?mode=ro',uri=True)) as source,closing(sqlite3.connect(snap)) as dest:source.backup(dest)
  files={'studio.sqlite3':snap}
  with closing(sqlite3.connect(snap)) as db:
   for name,expected in db.execute('SELECT filename,sha256 FROM assets'):
    path=(root/'assets'/name).resolve()
    if path.parent!=(root/'assets').resolve() or path.suffix!='.png' or not path.is_file() or sha(path)!=expected:raise ValueError('Missing or changed asset: '+name)
    files['assets/'+name]=path
  fonts=root/'fonts'
  if fonts.exists():
   for p in fonts.iterdir():
    if p.is_file() and not p.is_symlink() and p.suffix in ('.ttf','.otf','.json','.txt'):files['fonts/'+p.name]=p
  manifest={'format':'local-comic-workspace','version':1,'application':'0.1.0','scope':'entire workspace; contains private project data','files':{n:{'sha256':sha(p),'bytes':p.stat().st_size} for n,p in files.items()}}
  temporary=Path(tmp)/'backup.zip'
  with zipfile.ZipFile(temporary,'w',zipfile.ZIP_DEFLATED) as z:
   z.writestr('manifest.json',json.dumps(manifest,ensure_ascii=False))
   for name,path in files.items():
    z.write(path,name)
    if sha(path)!=manifest['files'][name]['sha256']:raise ValueError('File changed during backup')
  # Same-volume hard link publishes atomically without overwriting a concurrent backup.
  os.link(temporary,target)
 return manifest

def restore_workspace(archive,target,max_bytes=8*1024**3):
 target=Path(target).resolve()
 if target.exists() and (not target.is_dir() or any(target.iterdir())):raise ValueError('Restore requires a new or empty directory; existing data is never overwritten')
 target.parent.mkdir(parents=True,exist_ok=True)
 with zipfile.ZipFile(archive) as z,tempfile.TemporaryDirectory(dir=target.parent,prefix='.comic-restore-') as tmp:
  names=z.namelist()
  if len(names)!=len({n.casefold() for n in names}) or len(names)>50000 or 'manifest.json' not in names:raise ValueError('Invalid archive entries')
  if z.getinfo('manifest.json').file_size>8*1024**2:raise ValueError('Manifest too large')
  manifest=json.loads(z.read('manifest.json'))
  if manifest.get('format')!='local-comic-workspace' or manifest.get('version')!=1:raise ValueError('Unsupported backup format')
  files=manifest['files']
  if set(names)!=set(files)|{'manifest.json'} or 'studio.sqlite3' not in files:raise ValueError('Archive manifest mismatch')
  if sum(x.file_size for x in z.infolist())>max_bytes:raise ValueError('Archive exceeds restore size limit')
  staging=Path(tmp)/'data';staging.mkdir()
  for name,meta in files.items():
   relative=Path(name);info=z.getinfo(name)
   allowed=name=='studio.sqlite3' or (len(relative.parts)==2 and relative.parts[0] in ('assets','fonts') and relative.suffix in ('.png','.ttf','.otf','.json','.txt'))
   reserved={'CON','PRN','AUX','NUL',*[f'COM{i}' for i in range(1,10)],*[f'LPT{i}' for i in range(1,10)]}
   if '\\' in name or ':' in name or relative.name.split('.')[0].upper() in reserved or relative.is_absolute() or '..' in relative.parts or not allowed or stat.S_ISLNK(info.external_attr>>16):raise ValueError('Unsafe archive entry')
   if info.file_size!=meta['bytes']:raise ValueError('Size mismatch')
   path=(staging/relative).resolve()
   if not path.is_relative_to(staging.resolve()):raise ValueError('Unsafe archive path')
   path.parent.mkdir(parents=True,exist_ok=True)
   with z.open(name) as source,path.open('wb') as dest:
    for block in iter(lambda:source.read(1024*1024),b''):dest.write(block)
   if sha(path)!=meta['sha256']:raise ValueError('Checksum mismatch')
  with closing(sqlite3.connect(staging/'studio.sqlite3')) as db:
   db.execute('PRAGMA trusted_schema=OFF')
   if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok':raise ValueError('Database integrity check failed')
   # Never resume imported jobs without a deliberate review.
   db.execute("UPDATE jobs SET status='paused',error='Restored backup; review before resuming' WHERE status IN ('running','queued','waiting_resource','waiting_dependencies','interrupted')")
   db.commit()
  (staging/'.information-only').write_text('Restored workspace: production disabled until explicitly enabled.',encoding='utf-8')
  if target.exists():target.rmdir()
  staging.rename(target)
 return manifest

def main():
 p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['export','restore']);p.add_argument('source');p.add_argument('target');a=p.parse_args()
 result=(export_workspace if a.action=='export' else restore_workspace)(a.source,a.target);print(json.dumps({'format':result['format'],'files':len(result['files'])}))
if __name__=='__main__':main()
