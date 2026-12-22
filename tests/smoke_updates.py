"""Exercise the real GUI with a temporary signed source, no network or game."""
import os,sys,shutil,tempfile,time,json
from pathlib import Path
from unittest.mock import patch
os.environ['QT_QPA_PLATFORM']='offscreen'
root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory() as td:
    tmp=Path(td)
    for d in ('ui','collector','tools'):shutil.copytree(root/d,tmp/d,ignore=shutil.ignore_patterns('__pycache__'))
    for f in ('run.py','config.example.json'):shutil.copyfile(root/f,tmp/f)
    sys.path.insert(0,str(tmp))
    import run
    from collector import updates as u,screen
    from tools.release import publish
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    key=Ed25519PrivateKey.generate()
    publish(tmp,key,'Example/ARM')
    with patch.object(u,'VERSION','1.1.0'):
        publish(tmp,key,app='1.1.0',pt=2,box=[1072,103,1211,136],summary='活动')
    app=run.QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with patch.object(run.screen_reader,'capture_raw',side_effect=AssertionError('ADB')),patch.object(u,'fetch',return_value=((tmp/'arm-feed.json').read_bytes(),'v1')) as get:
        a=run.App()
        try:
            manager=a.updates
            def check():
                manager.check()
                for _ in range(150):
                    app.processEvents()
                    if not manager.running:return
                    time.sleep(.01)
                raise TimeoutError()
            check()
            assert manager.timer.interval()==300000
            assert screen._pt_box[0]==1072
            assert a.pet.update_available and '1.1.0' in a.bubble.notice
            a.bubble.update_clicked.emit()
            d=a.settings_win
            assert d.tabs.currentIndex()==2 and d.btn_release.isVisible()
            d.btn_skip_ver.click()
            assert not a.pet.update_available and not a.bubble.notice
            with patch('ui.settings_dialog.QMessageBox.question',return_value=run.QtWidgets.QMessageBox.Yes if hasattr(run,'QtWidgets') else 16384):
                d.btn_rollback_pt.click()
            assert screen._pt_box==u.DEFAULT
            check()
            assert screen._pt_box==u.DEFAULT
            d.btn_apply_pt.click()
            assert screen._pt_box[0]==1072
            get.return_value=(b'{}',None)
            check()
            assert manager.timer.interval()==600000 and screen._pt_box[0]==1072
            d.update_enabled.setChecked(False)
            d.update_auto_pt.setChecked(False)
            d.save()
            assert not manager.timer.isActive()
            assert run.load_cfg()['updates']=={'enabled':False,'auto_pt':False}
            assert (tmp/'data/settings-backup/config.previous.json').is_file()
            print('Signed source, PT, update badge, skip, rollback, settings and retry OK')
        finally:
            a._stop_watch=True
            a.watch_thread.join(timeout=2)
            a.tray.dispose()

