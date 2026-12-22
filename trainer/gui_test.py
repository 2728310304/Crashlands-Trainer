# -*- coding: utf-8 -*-
"""Drive the real GUI headlessly (no user clicks): item editor filtering, selection, set_count, hotkeys reflection."""
import sys, os, time, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cl_trainer import App
from clmem import Items, VAR

here = os.path.dirname(os.path.abspath(__file__))
os.environ['CL_NO_WELCOME'] = '1'
app = App()
app.geometry('819x752+0+0')


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.update()
        time.sleep(0.02)


def fail(msg):
    print('FAIL:', msg)
    app.on_close()
    sys.exit(1)


try:
    pump(6)
    print('status:', app.status_var.get())
    if '运行中' not in app.status_var.get():
        fail('not connected: ' + app.status_var.get())
    g = app.worker.game
    it = Items(g)
    n_owned = len(app.owned)
    rows = app.tree.get_children()
    print('owned', n_owned, 'rows (owned only)', len(rows))
    if len(rows) != n_owned:
        fail('row count mismatch')
    vals = app.tree.item(rows[0], 'values')
    print('first row', vals)
    if vals[0].startswith('Unchecked') or vals[2] == '—':
        fail('owned row shows no count')
    app.search_var.set('太空鸭')
    pump(0.5)
    rows = app.tree.get_children()
    print('search 太空鸭 ->', [(app.tree.item(r, 'values')[0], app.tree.item(r, 'values')[2]) for r in rows])
    if '857' not in rows:
        fail('search did not find id 857')
    app.search_var.set('')
    app.owned_only.set(False); pump(0.2)
    app.search_var.set('733')
    pump(0.5)
    rows = app.tree.get_children()
    print('search 733 ->', [app.tree.item(r, 'values') for r in rows])
    app.search_var.set('')
    app.owned_only.set(True); pump(0.5)
    app.tree.selection_set('857'); pump(0.3)
    print('selected', app.selected, 'desc:', app.desc_var.get()[:60], 'count_var', app.count_var.get())
    idx, cur = app.owned[857]
    app.count_var.set('77'); app.set_count(); pump(0.6)
    got = it.stack(idx)
    print('set_count via GUI ->', got)
    if got != 77:
        fail('set_count via GUI failed')
    app.count_var.set(str(cur)); app.set_count(); pump(0.6)
    print('restored ->', it.stack(idx))
    # toggle speed through the command queue exactly like the checkbox/hotkey path (worker thread)
    app.cmd_q.put(('flag', 'speed', True)); pump(1.0)
    ms = app.worker.player.read_ptr(VAR['movespeed']).value
    print('speed checkbox after hotkey:', app.vars['speed'].get(), 'movespeed', ms)
    if not app.vars['speed'].get():
        fail('checkbox did not follow hotkey toggle')
    base_ms = app.worker.base.get('movespeed')
    app.cmd_q.put(('flag', 'speed', False)); pump(0.6)
    ms2 = app.worker.player.read_ptr(VAR['movespeed']).value
    print('speed off -> movespeed', ms2, 'base', base_ms)
    if abs(ms2 - (base_ms or 160.5)) > 0.01:
        fail('movespeed not restored after speed off: %r' % ms2)
    # 无敌 (god): one switch; hp is held at ~1000x the real max, the regeneration countdown is frozen at 10 s
    # (otherwise the game clamps hp back to its max when it fires) and the invincible flag is set as well.
    app.vars['god'].set(True)
    app.cmd_q.put(('flag', 'god', app.vars['god'].get())); pump(0.5)
    wh = app.worker
    hp = wh.player.read_ptr(VAR['hp']).value
    inv = wh.player.read_ptr(VAR['invincible']).value
    reg = wh.player.read_ptr(VAR['hp_regentimer']).value
    print('god on -> hp', hp, 'invincible', inv, 'regen', reg, 'hp_max_seen', wh.hp_max_seen)
    if inv != 1 or not (wh.hp_max_seen > 0 and hp > wh.hp_max_seen * 100):
        fail('god mode not applied')
    if reg < 1.0:
        fail('regen countdown was not frozen')
    pump(2.0)
    hp2 = wh.player.read_ptr(VAR['hp']).value
    print('god still on after 2 s -> hp', hp2, 'regen', wh.player.read_ptr(VAR['hp_regentimer']).value)
    if hp2 < wh.hp_max_seen * 100:
        fail('god hp was clamped back: %r' % hp2)
    print('info line (god on):', app.info_var.get().replace('\n', ' | '))
    if '无敌' not in app.info_var.get():
        fail('info line does not show god state')
    app.vars['god'].set(False); app.cmd_q.put(('flag', 'god', False)); pump(0.5)
    hp3 = wh.player.read_ptr(VAR['hp']).value
    inv3 = wh.player.read_ptr(VAR['invincible']).value
    print('god off -> hp', hp3, 'invincible', inv3)
    if inv3 != 0 or hp3 > wh.hp_max_seen * 2:
        fail('god mode not reverted on disable')
    if hasattr(app, 'hplVar'):
        fail('old hp lock value input still present')
    if 'god' not in app.cfg['hotkeys'] or 'hp_lock' in app.cfg['hotkeys'] or 'invincible' in app.cfg['hotkeys']:
        fail('hotkey config not migrated to god')
    # gather multiplier: spinbox feeds the worker, the checkbox follows a flag toggle, the info line reports it
    app.gather_var.set(2.5); pump(0.4)
    print('gather_mult via spinbox ->', app.worker.gather_mult, 'cfg', app.cfg.get('gather_mult'))
    if abs(app.worker.gather_mult - 2.5) > 1e-6 or abs(float(app.cfg.get('gather_mult', 0)) - 2.5) > 1e-6:
        fail('gather multiplier spinbox not applied')
    app.gather_var.set(2.0); pump(0.3)
    app.cmd_q.put(('flag', 'gather_rate', True)); pump(0.6)
    if not app.vars['gather_rate'].get() or not app.worker.flags['gather_rate']:
        fail('gather_rate checkbox did not follow the flag')
    pump(0.6)
    print('info line (gather on):', app.info_var.get().replace('\n', ' | '))
    if '采集' not in app.info_var.get():
        fail('info line does not show the gather state')
    app.cmd_q.put(('flag', 'gather_rate', False)); pump(0.9)   # status (checkbox sync) is sent every 0.5 s
    if app.vars['gather_rate'].get():
        fail('gather_rate checkbox not cleared')
    if app.cfg['hotkeys'].get('gather_rate') != 'F9':
        fail('gather_rate hotkey default missing')
    lvl = app.worker.player.read_ptr(VAR['level']).value
    pump(0.5)
    print('level spinbox', app.level_var.get(), 'real level', lvl)
    if int(app.level_var.get()) != int(lvl):
        fail('level spinbox does not follow the real level')
    app.cmd_q.put(('set_level', int(lvl))); pump(0.5)
    print('info line:', app.info_var.get())
    # add an unowned item through the GUI button, then undo it
    app.owned_only.set(False); app.refresh_tree(); pump(0.5)
    app.tree.selection_set('3'); pump(0.3)
    if app.selected != 3:
        fail('could not select unowned id 3')
    cnt_before = it.refresh()
    if 3 in it.id_to_idx:
        fail('id 3 is owned now; pick another unowned id for the test')
    if -1 not in it.inventory():
        print('NOTE: inventory has no free slot right now (all %d slots used) - skipping add/undo check' % len(it.inventory()))
    else:
        app.count_var.set('1'); app.add_item(); pump(0.8)
        it.refresh()
        print('add via GUI -> count %d -> %d, last id %d stack %s' % (cnt_before, it.count, it.ids[-1], it.stack(it.count - 1)))
        if it.count != cnt_before + 1 or it.ids[-1] != 3 or it.stack(it.count - 1) != 1:
            fail('add_item via GUI failed')
        app.cmd_q.put(('undo_add',)); pump(0.8)
        it.refresh()
        print('undo -> count', it.count, 'slot0', it.inventory()[0])
        if it.count != cnt_before:
            fail('undo_add failed')
    app.owned_only.set(True); app.refresh_tree(); pump(0.3)
    app.tree.selection_set('857'); app.update()
    print(subprocess.run([sys.executable, os.path.join(here, '..', 'tools', 'shot.py'), 'Crashlands 修改器', os.path.join(here, '..', 'analysis', 'shot2.png')], capture_output=True, text=True, encoding='utf-8', errors='replace').stdout)
finally:
    app.on_close()
print('GUI TEST OK')
