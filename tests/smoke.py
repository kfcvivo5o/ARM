"""No real desktop, ADB, ports or log files. Run on Windows."""
import os,sys,tempfile,shutil
from pathlib import Path
os.environ["QT_QPA_PLATFORM"]="offscreen"
root=Path(__file__).resolve().parents[1]
with tempfile.TemporaryDirectory(dir=root) as tmp:
    tmp=Path(tmp)
    for f in ('run.py','config.example.json'):shutil.copyfile(root/f,tmp/f)
    for d in ('collector','ui'):shutil.copytree(root/d,tmp/d,ignore=shutil.ignore_patterns('__pycache__'))
    sys.path.insert(0,str(tmp))
    import run
    from unittest.mock import patch
    app=run.QApplication([])
    app.setQuitOnLastWindowClosed(False)
    with patch.object(run.screen_reader,'capture_raw',side_effect=AssertionError('unexpected ADB')) as cap:
        a=run.App()
        assert not a.updates.timer.isActive()
        a.updates.open()
        assert a.settings_win.tabs.currentIndex()==2
        assert '未绑定' in a.settings_win.update_status.text()
        a.settings_win.reject()
        a.tick()
        a.on_toggle()
        app.processEvents()
        assert a.pet.isVisible() and a.bubble.isVisible()
        assert a.pet.windowFlags() & run.Qt.WindowDoesNotAcceptFocus
        a.on_toggle()
        # Keep the pet clickable when the bubble flips, follows or changes height.
        area = app.primaryScreen().availableGeometry()
        a.pet.move(area.topLeft())
        a.pet.clicked.emit()
        app.processEvents()
        assert a.bubble.isVisible() and a.bubble.geometry().top() > a.pet.geometry().bottom()
        a.pet.move(area.right() - a.pet.width(), area.bottom() - a.pet.height())
        a.pet.dragging.emit(a.pet.x(), a.pet.y())
        a.bubble.set_data([{"text": "123"}] * 6, "test")
        app.processEvents()
        assert area.contains(a.bubble.geometry())
        assert a.bubble.geometry().bottom() < a.pet.geometry().top()
        a.pet.clicked.emit()
        assert not a.bubble.isVisible()
        # Explorer can refuse registration. A minimized taskbar button must remain.
        assert not a.tray.ready
        assert a.action_pet.text()=='最小化到任务栏'
        a.toggle_pet_visible()
        app.processEvents()
        assert a.pet_hidden and not a.pet.isVisible() and not a.bubble.isVisible()
        assert a.tray.recovery.isVisible() and a.tray.recovery.isMinimized()
        a.tray.recovery.showNormal()
        for _ in range(3):app.processEvents()
        assert a.pet.isVisible() and not a.pet_hidden and not a.tray.recovery.isVisible()
        a.tray.ready=True
        a.tray.send=lambda op:True
        a.sync_entry()
        assert a.action_pet.text()=='最小化到托盘'
        a.toggle_pet_visible()
        assert not a.pet.isVisible() and not a.tray.recovery.isVisible()
        a.tray.ready=False
        a.tray.availability.emit(False)
        assert a.tray.recovery.isMinimized()
        a.tray.ready=True
        a.tray.availability.emit(True)
        assert not a.tray.recovery.isVisible()
        a.tray.toggled.emit()
        assert a.pet.isVisible() and not a.pet_hidden
        a.pet.move(-30000,-30000)
        a.show_pet()
        assert app.primaryScreen().availableGeometry().contains(a.pet.geometry().center())
        import json
        from PySide6.QtGui import QImage,QColor
        from PySide6.QtWidgets import QTabWidget
        from ui import appearance
        from ui.settings_dialog import SettingsDialog
        assert not any(act.text() in ('动态壁纸','托盘图标') for act in a.menu.actions())
        assert not hasattr(a,'wallpaper_mode')
        original=(tmp/'config.json').read_bytes()
        a.on_settings()
        d=a.settings_win
        d.findChild(QTabWidget).setCurrentIndex(1)
        app.processEvents()
        if os.environ.get("ARM_PREVIEW"):
            d.grab().save(os.environ["ARM_PREVIEW"])
        assert d.images.isVisible()
        for k,color in zip(appearance.DEFAULT,('red','blue','green')):
            src=tmp/(k+'.png')
            im=QImage(48,48,QImage.Format_ARGB32)
            im.fill(QColor(color))
            assert im.save(str(src))
            d.images.choose(k,src)
            src.rename(tmp/(k+'-moved.png'))
        with patch('ui.settings_dialog.QMessageBox.warning',side_effect=AssertionError('unexpected save warning')):
            d.save()
        assert (tmp/'data/settings-backup/config.previous.json').read_bytes()==original
        keys=run.load_cfg()['appearance']
        assert a.appearance==keys and all(x.startswith('data/appearance/') and (tmp/x).is_file() for x in keys.values())
        assert run.custom_image(str(tmp/keys['tray_icon'])) is not None
        assert a.pet._normal.toImage().pixelColor(2,2)==QColor('blue')
        assert a.pet._active.toImage().pixelColor(2,2)==QColor('green')
        a.on_settings()
        d=a.settings_win
        d.images.reset('pet_normal')
        d.reject()
        a.on_settings()
        d=a.settings_win
        assert d.images.values==keys
        bad=tmp/'bad.png'
        bad.write_bytes(b'not an image')
        try:d.images.choose('pet_normal',bad)
        except ValueError:pass
        else:raise AssertionError('damaged image')
        before=(tmp/'config.json').read_bytes()
        d.images.reset('pet_normal')
        with patch('ui.appearance.atomic_save',side_effect=OSError('disk full')),patch('ui.settings_dialog.QMessageBox.warning') as warn:
            d.save()
            assert warn.called
        assert (tmp/'config.json').read_bytes()==before
        for k in appearance.DEFAULT:d.images.reset(k)
        d.save()
        assert all(not x for x in run.load_cfg()['appearance'].values())
        assert all((tmp/x).is_file() for x in keys.values())
        assert (tmp/'data/settings-backup/config.previous.json').read_bytes()==before
        with patch.object(run.fullscreen,'detect_fullscreen',side_effect=[1,None]):
            a.check_fullscreen()
            assert not a.pet.isVisible()
            a.check_fullscreen()
            assert a.pet.isVisible()

        assert not a.tray.set_image('missing.ico')
        a.tray.ready=False
        a._stop_watch=True
        a.watch_thread.join(timeout=2)
        cap.assert_not_called()
        assert (tmp/'config.json').is_file()
        assert (tmp/'assets/pet/pet_normal.png').is_file()
        a.pet.hide()
        a.tray.dispose()
        print('First run and resource bubble OK')

