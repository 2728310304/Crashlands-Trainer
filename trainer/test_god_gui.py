# -*- coding: utf-8 -*-
"""Headless GUI check for v1.6.1: the old 锁血数值 input row is gone, the single F1 无敌 switch shows its state."""
import sys, os, time, subprocess
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['CL_NO_WELCOME'] = '1'
from cl_trainer import App
from clmem import VAR

here = os.path.dirname(os.path.abspath(__file__))
app = App()
app.geometry('+0+0')


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        app.update()
        time.sleep(0.02)


def texts(w):
    out = []
    try:
        out.append(str(w.cget('text')))
    except Exception:
        pass
    for c in w.winfo_children():
        out.extend(texts(c))
    return out


try:
    pump(5)
    print('status:', app.status_var.get())
    assert '运行中' in app.status_var.get()
    all_texts = texts(app)
    assert not any('锁血数值' in t for t in all_texts), 'old hp-lock value row still in GUI'
    assert not hasattr(app, 'hplVar')
    print('old 锁血数值 row: removed')
    labels = [t for t in all_texts if '无敌' in t]
    print('god label(s):', labels)
    if len(labels) != 1:
        raise AssertionError('expected exactly one 无敌 checkbox, got %r' % labels)
    assert all_texts.count('F2') == 0, 'F2 should no longer be bound to any feature'
    print('F2 references:', all_texts.count('F2'))
    w = app.worker
    app.vars['god'].set(True)
    app.cmd_q.put(('flag', 'god', True)); pump(0.8)
    hp = w.player.read_ptr(VAR['hp']).value
    info = app.info_var.get().replace('\n', ' | ')
    print('god on: hp', hp, 'info:', info)
    assert hp > 1e7 and '无敌生效中' in info
    subprocess.run([sys.executable, os.path.join(here, '..', 'tools', 'shot.py'), 'Crashlands 修改器', os.path.join(here, '..', 'analysis', 'shot_god.png')])
    app.vars['god'].set(False)
    app.cmd_q.put(('flag', 'god', False)); pump(0.7)
    hp2 = w.player.read_ptr(VAR['hp']).value
    info2 = app.info_var.get().replace('\n', ' | ')
    print('god off: hp', hp2, 'info:', info2)
    assert hp2 <= w.hp_max_seen + 1 and '无敌生效中' not in info2
    print('GOD GUI TEST OK')
finally:
    try:
        print('--- GUI LOG ---')
        print(app.log_text.get('1.0', 'end').strip()[-1500:])
    except Exception as e:
        print('log dump failed:', e)
    app.on_close()
