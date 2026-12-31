"""Real Qt -> command adapter -> backend -> temporary SQLite integration.

Only desktop/OS effects are replaced. Requests are queued, exactly as the child
process transport does, to exercise pending locks and acknowledgements.
"""
import os
os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
import unittest
from types import SimpleNamespace
from unittest.mock import patch
try:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication, QLineEdit
    from desktop_pet.qt_hub.window import HubWindow
except ModuleNotFoundError as exc:
    if exc.name and exc.name.startswith(('PySide6', 'shiboken6')):
        raise unittest.SkipTest('Optional PySide6 frontend is not installed') from exc
    raise
import test_hub_backend
from desktop_pet.actions import Action
from desktop_pet.storage import Store


class HubIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls): cls.qt=QApplication.instance() or QApplication([])

    def setUp(self):
        test_hub_backend.BackendTests.setUp(self)
        self.app.plugins.records=[]
        self.app.favorite_ids=lambda:self.store.get('navigation.favorites',[])
        self.app.pet_hidden=False
        self.app.history=[]
        self.app.renderer_mode=True
        self.app.renderer_scale=.8
        self.app.pet_width,self.app.pet_height=160,240
        self.app.pet_x,self.app.pet_y=100,100
        self.app.renderer_size=lambda scale:(int(200*scale),int(300*scale))
        self.app.root=SimpleNamespace(winfo_screenwidth=lambda:1920,winfo_screenheight=lambda:1080)
        self.app.renderer=None
        self.app.close_hub=lambda:None
        self.app.registry.add(Action('companion.greeting','companion','打招呼',lambda:None))
        self.app.registry.add(Action('companion.wave','companion','挥挥手',lambda:None))
        self.app.registry.add(Action('shortcuts.lock','shortcuts','锁定电脑',lambda:None))
        self.startup=patch('desktop_pet.platform_win.startup_enabled',return_value=False)
        self.startup.start()
        self.requests=[];self.sent=[]
        self.window=HubWindow(self.send)
        self.window.apply_snapshot(self.backend.snapshot())

    def tearDown(self):
        self.window.watchdog.stop()
        self.window.hide()
        self.window.deleteLater()
        self.qt.processEvents()
        self.startup.stop()
        test_hub_backend.BackendTests.tearDown(self)

    def send(self,message):
        self.sent.append(message.copy());self.requests.append(message.copy())

    def flush(self):
        while self.requests:
            message=self.requests.pop(0)
            try:
                value=self.backend.execute(message['action'],message['payload'])
                result={'id':message['id'],'ok':True,'result':value}
            except Exception as exc:
                result={'id':message['id'],'ok':False,'error':str(exc)}
            result['snapshot']=self.backend.snapshot()
            self.window.apply_result(result)
            self.assertTrue(result['ok'],result.get('error'))
        self.qt.processEvents()

    def page(self, name):
        self.window.select_page(name)
        return self.window.page_widgets[name]

    def actions(self,name): return [m for m in self.sent if m['action']==name]

    def test_workbench_constructs_panels_only_on_entry(self):
        w = self.window
        bench = w.page_widgets['workbench']
        self.assertFalse(any(bench.panels.values()))
        self.assertFalse(w.watchdog.isActive())
        self.page('workbench')
        self.assertEqual([k for k, panel in bench.panels.items() if panel], ['presence'])
        bench.open_metric('research')
        current = bench.panels['research']
        bench.select(0)
        bench.open_metric('research')
        self.assertIs(bench.panels['research'], current)
        key = w.dispatch('research.desktop', {'enabled': False})
        self.assertTrue(w.watchdog.isActive())
        w.apply_result(dict(id=key, ok=True))
        self.assertFalse(w.watchdog.isActive())

    def test_research_editor_survives_navigation_and_receives_new_keys(self):
        bench = self.page('workbench')
        snapshot = self.backend.snapshot()
        job = dict(id='log', filename='a.log', config={}, log={}, keys=['loss'])
        snapshot['research'] = dict(jobs=[job])
        self.window.apply_snapshot(snapshot)
        bench.open_metric('research')
        panel = bench.panels['research']
        panel.open_settings('log')
        editor = panel._editors[0]
        editor.name.setText('保留草稿')
        self.window.select_page('home')
        job['keys'] = ['loss', 'val/acc']
        self.window.apply_snapshot(snapshot)
        self.assertGreaterEqual(editor.metric_field.findText('val/acc'), 0)
        self.assertEqual(editor.name.text(), '保留草稿')
        snapshot['research']['jobs'] = []
        self.window.apply_snapshot(snapshot)
        self.assertFalse(panel._editors)

    def test_background_pages_refresh_on_entry(self):
        page = self.window.page_widgets['usage']
        snapshot = self.backend.snapshot()
        with patch.object(page, 'update_snapshot', wraps=page.update_snapshot) as update:
            self.window.apply_snapshot(snapshot)
            self.window.apply_snapshot(snapshot)
            update.assert_not_called()
            self.window.select_page('usage')
            update.assert_called_once_with(snapshot)
            self.window.select_page('home')
            self.window.apply_snapshot(snapshot)
            update.assert_called_once()

    def test_success_ack_without_state_does_not_revert_switch(self):
        page = self.page('settings')
        box = page.desktop_controls['snap']
        self.assertTrue(box.isChecked())
        box.click()
        request = self.requests.pop()
        self.window.apply_result({'id': request['id'], 'ok': True})
        self.assertFalse(box.isChecked())
        self.backend.execute(request['action'], request['payload'])
        self.window.apply_snapshot(self.backend.snapshot())
        self.assertFalse(box.isChecked())
        box.click()
        self.window.apply_result({'id': self.requests.pop()['id'], 'ok': False})
        self.assertFalse(box.isChecked())

    def test_ack_and_snapshot_share_one_packet_without_caching_the_snapshot(self):
        from desktop_pet.qt_hub_host import QtHubHost
        host = QtHubHost(self.app, self.fail)
        host.visible = host.ready = True
        page = self.page('settings')
        box = page.desktop_controls['snap']
        box.click()
        request = self.requests.pop()
        host.handle(request)
        response = host.outgoing.get_nowait()
        self.assertTrue(response['ok'])
        self.assertIn('snapshot', response)
        self.assertTrue(host.outgoing.empty())
        self.assertNotIn('snapshot', host.replies[request['id']])
        with patch.object(page, 'update_snapshot', wraps=page.update_snapshot) as update:
            self.window.apply_result(response)
            update.assert_called_once()
        self.assertFalse(box.isChecked())
        self.assertTrue(box.isEnabled())

    def test_desktop_controls_fit_narrow_window_and_keep_pending_value(self):
        self.window.resize(680, 460)
        self.window.show()
        self.window.select_page('settings')
        self.qt.processEvents()
        controls = self.window.page_widgets['settings'].desktop_controls
        self.assertEqual(set(controls), {'snap', 'fullscreen', 'smooth', 'passthrough'})
        for key, box in controls.items():
            self.assertGreaterEqual(box.width(), box.minimumSizeHint().width())
            self.assertTrue(box.isChecked())
            box.click()
            self.window.apply_snapshot(self.backend.snapshot())
            self.assertFalse(box.isChecked())
            self.assertFalse(box.isEnabled())
            self.flush()
            self.assertIs(self.store.get('pet.' + key), False)
            self.assertFalse(box.isChecked())
            self.assertTrue(box.isEnabled())
        self.assertEqual(len(self.actions('settings.desktop')), 4)

    def test_motion_switches_round_trip(self):
        page = self.page('settings')
        self.assertTrue(page.motion_controls['actions'].isChecked())
        page.motion_controls['actions'].click()
        self.flush()
        self.assertFalse(page.frequency.isEnabled())
        self.assertTrue(page.motion_controls['responses'].isChecked())
        page.motion_controls['actions'].click()
        self.flush()
        self.assertTrue(page.frequency.isEnabled())
        page.frequency.activated.emit(page.frequency.findData('high'))
        self.flush()
        self.assertEqual(page.frequency.currentData(), 'high')
        page.motion_controls['responses'].click()
        self.flush()
        self.assertEqual(self.store.get('pet.behavior'),
                         {'actions': True, 'responses': False, 'frequency': 'high'})

    def test_favorite_drag_order_is_saved(self):
        from PySide6.QtWidgets import QListWidget, QDialogButtonBox
        self.store.set('navigation.favorites',['shortcuts.lock','companion.greeting'])
        self.window.apply_snapshot(self.backend.snapshot());self.window.edit_favorites()
        dialog=self.window.dialogs[-1];box=dialog.findChild(QListWidget)
        self.assertEqual(box.item(0).data(Qt.ItemDataRole.UserRole),'shortcuts.lock')
        box.insertItem(1,box.takeItem(0))
        dialog.findChild(QDialogButtonBox).button(QDialogButtonBox.StandardButton.Save).click();self.flush()
        self.assertEqual(self.store.get('navigation.favorites'),['companion.greeting','shortcuts.lock'])

    def test_failed_inline_todo_toggle_restores_checkbox(self):
        self.backend.execute('todo.save',{'title':'保持真实状态'})
        self.window.apply_snapshot(self.backend.snapshot());page=self.page('focus')
        page.todo_table.item(0,1).setCheckState(Qt.CheckState.Checked)
        message=self.requests.pop()
        self.window.apply_result({'id':message['id'],'ok':False,'error':'保存失败','snapshot':self.backend.snapshot()})
        self.assertEqual(page.todo_table.item(0,1).checkState(),Qt.CheckState.Unchecked)

    def test_minimize_during_clip_does_not_restart_idle_until_restore(self):
        from PySide6.QtGui import QMovie
        seen = []
        w = self.window
        w.on_minimized = seen.append
        w.showMaximized()
        w.select_page('interaction')
        self.qt.processEvents()
        scene = w.page_widgets['interaction'].scene
        scene.play_clip('companion.nod')
        w.showMinimized()
        self.qt.processEvents()
        scene.clip_end.timeout.emit()
        self.qt.processEvents()
        self.assertEqual(seen, [True])
        self.assertNotEqual(scene.movie.state(), QMovie.MovieState.Running)
        w.restore()
        self.qt.processEvents()
        self.assertEqual(seen, [True, False])
        self.assertTrue(w.isMaximized())
        self.assertEqual(scene.movie.state(), QMovie.MovieState.Running)

    def test_minimize_keeps_window_and_timer_then_restore_preserves_page(self):
        self.backend.execute('timer.start', {'minutes':25})
        self.window.apply_snapshot(self.backend.snapshot())
        self.window.select_page('settings');self.window.show();self.qt.processEvents()
        self.window.minimize_button.click();self.qt.processEvents()
        self.assertTrue(self.window.isMinimized())
        self.assertTrue(self.window.isVisible())
        self.assertFalse(self.actions('window.close'))
        self.assertIsNotNone(self.productivity.timer.current)
        self.window.restore();self.qt.processEvents()
        self.assertFalse(self.window.isMinimized())
        self.assertEqual(self.window.stack.currentWidget(),self.window.scrolls['settings'])

    def test_snapshot_error_is_not_a_zero_state_and_recovers(self):
        w = self.window
        previous = w.snapshot
        w.apply_result({'event': 'result', 'id': 'snapshot', 'ok': False, 'error': '重试中'})
        self.assertIs(w.snapshot, previous)
        self.assertFalse(w.stack.isEnabled())
        self.assertIn('重试中', w.status.text())
        w.apply_snapshot(self.backend.snapshot())
        self.assertTrue(w.stack.isEnabled())
        self.assertIn('恢复', w.status.text())

    def test_unreadable_startup_is_disabled_and_recovers_without_writing(self):
        page = self.page('settings')
        with patch('desktop_pet.platform_win.startup_enabled', side_effect=PermissionError()):
            self.window.apply_snapshot(self.backend.snapshot())
        self.assertFalse(page.startup.isEnabled())
        self.assertIn('读取失败', page.startup.text())
        with patch('desktop_pet.platform_win.startup_enabled', return_value=True):
            self.window.apply_snapshot(self.backend.snapshot())
        self.assertTrue(page.startup.isEnabled())
        self.assertTrue(page.startup.isChecked())
        self.assertFalse(self.actions('settings.startup'))

    def test_partial_hotkey_conflict_visible_in_settings(self):
        self.app.hotkey = SimpleNamespace(registered=False, favorite_hotkeys=True,
                                           favorite_registered=[0, 2, 3])
        self.window.apply_snapshot(self.backend.snapshot())
        page = self.page('settings')
        self.assertIn('未注册成功', page.hotkey.text())
        self.assertIn('数字键 2', page.favorite_status.text())
        self.app.hotkey.favorite_registered.append(1)
        self.window.apply_snapshot(self.backend.snapshot())
        self.assertNotIn('未注册成功', page.favorite_status.text())

    def test_settings_contains_appearance_without_retired_entry(self):
        from PySide6.QtWidgets import QPushButton
        page=self.page('settings')
        texts=[b.text() for b in self.window.findChildren(QPushButton)]
        self.assertFalse(any('原设置' in t or '原形象' in t for t in texts))
        self.assertFalse(hasattr(page, 'image_options'))
        self.assertNotIn('选择 PNG', texts)
        self.assertNotIn('恢复默认外观', texts)
        self.assertTrue(page.scale.isEnabled())

    def test_confirmation_preserves_the_revision_that_was_on_screen(self):
        self.productivity.start_focus(25)
        self.window.apply_snapshot(self.backend.snapshot())
        page = self.page('focus')
        before = self.productivity.timer.revision
        def switch_while_confirming(*_):
            self.productivity.stop_focus()
            self.productivity.start_break()
            self.window.apply_snapshot(self.backend.snapshot())
            return True
        with patch('desktop_pet.qt_hub.productivity._confirm', side_effect=switch_while_confirming):
            page._stop()
        self.assertEqual(self.actions('timer.stop')[-1]['payload']['timer_revision'], before)
        request = self.actions('timer.stop')[-1]
        self.requests.remove(request)
        with self.assertRaisesRegex(ValueError, '计时已发生变化') as error:
            self.backend.execute(request['action'], request['payload'])
        self.window.apply_result({'id':request['id'], 'ok':False, 'error':str(error.exception)})
        self.assertIn('计时已发生变化', self.window.status.text())
        self.assertEqual(self.productivity.timer.current['kind'], '休息')

    def test_home_excludes_paused_and_done_reminders(self):
        data = self.backend.snapshot()
        data['reminders'] = [
            {'id':'r1','title':'暂停事项','due':'2027-01-01T08:00:00','paused':True},
            {'id':'r2','title':'已完成','due':'2027-01-01T09:00:00','done':True},
            {'id':'r3','title':'真正下一项','due':'2027-01-01T10:00:00'}]
        self.window.apply_snapshot(data)
        self.assertIn('真正下一项', self.window.page_widgets['home'].next_reminder.text())

    def test_drag_mode_survives_refresh(self):
        page = self.page('settings')
        self.assertEqual(page.drag_mode.currentData(), 'free')
        self.backend.execute('settings.drag_mode', {'mode': 'locked'})
        self.window.apply_snapshot(self.backend.snapshot())
        self.assertEqual(page.drag_mode.currentData(), 'locked')
        self.assertTrue(page.scale.isEnabled())

    def test_usage_has_current_controls_without_old_panel(self):
        from PySide6.QtWidgets import QPushButton
        page=self.page('usage')
        self.assertFalse(any('原统计' in b.text() for b in page.findChildren(QPushButton)))
        page.scope.setCurrentIndex(page.scope.findData('screen'))
        page.scope.activated.emit(page.scope.currentIndex())
        self.flush()
        self.assertEqual(self.store.get('usage.view'),'screen')
        page.scope.setCurrentIndex(page.scope.findData('all'))
        page.scope.activated.emit(page.scope.currentIndex())
        self.flush()
        self.assertEqual(self.store.get('usage.view'),'all')

    def test_editor_save_persists_and_poll_preserves_draft(self):
        page=self.page('focus')
        page._todo_editor(create=True)
        editor=page._editors[-1];title=editor.findChild(QLineEdit)
        title.setText('在小屋里完成的事项')
        self.window.apply_snapshot(self.backend.snapshot())
        self.assertEqual(title.text(),'在小屋里完成的事项')
        editor.save_button.click()
        self.assertFalse(editor.save_button.isEnabled())
        self.window.apply_snapshot(self.backend.snapshot())
        self.assertFalse(editor.save_button.isEnabled())
        self.flush()
        self.assertEqual(page.todo_table.rowCount(),1)
        reopened=Store(self.temp.name)
        try:self.assertEqual(reopened.get('plugin.productivity.todos')[0]['title'],'在小屋里完成的事项')
        finally:reopened.close()

    def test_timer_buttons_and_pending_lock_across_snapshot(self):
        page=self.page('focus');page.minutes.setValue(35)
        page.start_button.click();self.assertFalse(page.start_button.isEnabled())
        self.window.apply_snapshot(self.backend.snapshot())
        self.assertFalse(page.start_button.isEnabled())
        page.start_button.click();self.assertEqual(len(self.actions('timer.start')),1)
        self.flush()
        self.assertEqual(self.store.get('plugin.productivity.timer')['minutes'],35)
        self.assertTrue(page.pause_button.isEnabled())
        page.pause_button.click();self.flush()
        self.assertTrue(self.store.get('plugin.productivity.timer')['paused'])
        self.assertTrue(page.resume_button.isEnabled())

    def test_focus_true_false_true_each_emits_after_ack(self):
        control=self.page('settings').focused
        for desired in [True,False,True]:
            control.click();self.flush();self.assertEqual(self.app.focused,desired)
        self.assertEqual([m['payload']['enabled'] for m in self.actions('settings.focused')],[True,False,True])

    def test_double_click_selection_excludes_non_companion_actions(self):
        combo=self.page('settings').double
        self.assertEqual([combo.itemData(i) for i in range(combo.count())],['companion.greeting','companion.wave'])
        combo.setCurrentIndex(1);combo.activated.emit(1);self.flush()
        self.assertEqual(self.store.get('navigation.double_click'),'companion.wave')
        self.assertNotIn('shortcuts.lock',[combo.itemData(i) for i in range(combo.count())])

    def test_hub_theme_and_responsive_navigation(self):
        from desktop_pet.qt_hub.window import theme_style
        w = self.window
        w.preview = True
        w.show()
        for width, height, dark in [(1050, 750, False), (680, 460, True)]:
            w.dark = dark
            w.setStyleSheet(theme_style(dark))
            w.resize(width, height)
            for name in w.page_names:
                w.select_page(name)
                self.qt.processEvents()
                self.assertEqual(w.scrolls[name].horizontalScrollBar().maximum(), 0, name)
            self.assertEqual(w.brand.isVisible(), width >= 830)
            self.assertTrue(w.nav_buttons['workbench'].isChecked())

    def test_scale_presets_pending_refresh_and_recall(self):
        page = self.page('settings')
        self.assertTrue(page.scale_presets[80].isChecked())
        QTest.keyClick(page.scale, Qt.Key.Key_Right)
        page.scale_presets[60].click()
        self.assertFalse(page.scale_commit.isActive())
        self.window.apply_snapshot(self.backend.snapshot())
        self.assertFalse(page.scale.isEnabled())
        self.assertFalse(page.scale_presets[100].isEnabled())
        self.assertEqual(page.scale_value.text(), '60%')
        self.flush()
        self.assertEqual(self.app.renderer_scale, .6)
        self.assertTrue(page.scale.isEnabled())
        self.assertTrue(page.scale_presets[60].isChecked())
        self.app.recall_pet = lambda: setattr(self.app, 'pet_hidden', False)
        self.app.pet_hidden = True
        self.window.apply_snapshot(self.backend.snapshot())
        page.recall.click()
        self.assertFalse(page.recall.isEnabled())
        self.flush()
        self.assertTrue(page.visible.isChecked())
        self.assertTrue(page.recall.isEnabled())

    def test_slider_keyboard_commits_to_real_backend(self):
        page=self.page('settings');slider=page.scale
        self.assertTrue(slider.isEnabled());self.assertEqual(slider.value(),80)
        QTest.keyClick(slider,Qt.Key.Key_Right)
        # Timer debounce protects keyboard-driven value from polling overwrites.
        self.window.apply_snapshot(self.backend.snapshot())
        self.assertEqual(slider.value(),81)
        # A busy event loop may deliver the timer after the first wait.
        self.assertLessEqual(page.scale_commit.interval(), 200)
        for _ in range(40):
            if self.actions('settings.scale'):
                break
            QTest.qWait(25)
        QTest.qWait(200)
        self.assertEqual(len(self.actions('settings.scale')),1)
        self.flush()
        self.assertAlmostEqual(self.store.get('live2d.scale'),.81)
        self.assertEqual(self.app.renderer_scale,.81)
        self.assertEqual((self.app.pet_width, self.app.pet_height), (162, 243))
        self.assertEqual(self.store.get('pet_position'), [99, 97])

if __name__=='__main__':unittest.main()
