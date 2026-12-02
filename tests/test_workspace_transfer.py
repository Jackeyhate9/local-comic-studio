import json,zipfile
import pytest
from services.api.workspace_transfer import export_workspace,restore_workspace
from test_production import studio,prepare_page

def test_workspace_roundtrip_preserves_ids_assets_and_disables_production(studio,tmp_path_factory):
 tmp_path=tmp_path_factory.mktemp('transfer-target')
 c,p,story=studio;prod,*_=prepare_page(c,p,story);archive=tmp_path/'backup.comicstudio';manifest=export_workspace(prod.store.root,archive)
 assert manifest['files']['studio.sqlite3']['sha256']
 restored=tmp_path/'restored';restore_workspace(archive,restored)
 import sqlite3
 with sqlite3.connect(restored/'studio.sqlite3') as db:assert db.execute('select id from entities where id=?',(p,)).fetchone()[0]==p
 assert (restored/'.information-only').is_file()
 assert list((restored/'assets').glob('*.png'))
 with pytest.raises(ValueError):restore_workspace(archive,restored)

def test_workspace_rejects_tampering_and_archive_path_escape(studio,tmp_path_factory):
 tmp_path=tmp_path_factory.mktemp('unsafe-transfer-target')
 c,p,story=studio;prod,*_=prepare_page(c,p,story);archive=tmp_path/'backup.comicstudio';export_workspace(prod.store.root,archive)
 bad=tmp_path/'bad.zip'
 with zipfile.ZipFile(archive) as z,zipfile.ZipFile(bad,'w') as out:
  for name in z.namelist():out.writestr(name,b'bad' if name=='studio.sqlite3' else z.read(name))
 with pytest.raises(ValueError):restore_workspace(bad,tmp_path/'bad-target')
 assert not (tmp_path/'bad-target').exists()
 with zipfile.ZipFile(bad,'w') as z:
  z.writestr('manifest.json',json.dumps({'format':'local-comic-workspace','version':1,'files':{'../escape.txt':{'bytes':1,'sha256':'0'*64},'studio.sqlite3':{'bytes':1,'sha256':'0'*64}}}));z.writestr('../escape.txt',b'x');z.writestr('studio.sqlite3',b'x')
 with pytest.raises(ValueError):restore_workspace(bad,tmp_path/'escape-target')
 assert not (tmp_path/'escape.txt').exists()
