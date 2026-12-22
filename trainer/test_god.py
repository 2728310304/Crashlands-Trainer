# -*- coding: utf-8 -*-
"""Focused headless test for 无敌 (god mode) + old-config migration against the running game.
Safe: the real HP and invincible flag are restored when the test ends."""
import queue, sys, time, os, json, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cl_trainer
from cl_trainer import Worker, load_cfg, DEFAULT_CFG
from clmem import VAR, REAL

# ---- 1. config: old v1.6 file (hp_lock/invincible/hp_lock_value) migrates to one 'god' hotkey ----
tmpd = tempfile.mkdtemp()
old_cfg = os.path.join(tmpd, 'config.json')
with open(old_cfg, 'w', encoding='utf-8') as f:
    json.dump({'hotkeys': {'hp_lock': 'F2', 'invincible': 'F1', 'speed': 'F3', 'rapid': 'F4', 'day': 'F5',
                           'item_lock': 'F6', 'item_gain': 'F7', 'all_off': 'F8', 'gather_rate': 'F9', 'cooldown': 'F10'},
               'gather_mult': 7.0, 'rapid_mult': 3.0, 'hp_lock_value': 500, 'topmost': True}, f)
orig_path = cl_trainer.CONFIG_PATH
cl_trainer.CONFIG_PATH = old_cfg
try:
    cfg = load_cfg()
finally:
    cl_trainer.CONFIG_PATH = orig_path
print('migrated hotkeys:', cfg['hotkeys'])
assert cfg['hotkeys']['god'] == 'F2', 'god should inherit the old hp_lock key'
assert 'hp_lock' not in cfg['hotkeys'] and 'invincible' not in cfg['hotkeys']
assert 'hp_lock_value' not in cfg and 'hp_lock_value' not in DEFAULT_CFG
assert cfg['gather_mult'] == 7.0 and cfg['topmost'] is True
assert cfg['hotkeys']['gather_rate'] == 'F9' and cfg['hotkeys']['speed'] == 'F3'
assert 'rapid' not in cfg['hotkeys'] and 'rapid_mult' not in cfg, 'v1.6.4: rapid merged into cooldown'
fresh = json.loads(json.dumps(DEFAULT_CFG))
assert fresh['hotkeys']['god'] == 'F1' and 'invincible' not in fresh['hotkeys']
assert 'rapid' not in fresh['hotkeys'] and 'rapid_mult' not in fresh
print('config migration OK')

# ---- 2. live game ----
log_q, status_q, cmd_q = queue.Queue(), queue.Queue(), queue.Queue()
w = Worker(log_q, status_q, cmd_q, cfg)
w.start()
try:
    t0 = time.time()
    ready = False
    while time.time() - t0 < 30:
        try:
            kind, payload = status_q.get_nowait()
            if kind == 'status' and payload.get('player') and payload.get('hp') is not None:
                ready = True
        except queue.Empty:
            pass
        if ready:
            break
        time.sleep(0.1)
    if not ready:
        raise SystemExit('game not ready (player not found)')
    p = w.player
    time.sleep(0.4)
    base_hp = p.read_ptr(VAR['hp']).value
    print('base hp', base_hp, 'hp_max_seen', w.hp_max_seen)
    if base_hp > 1e9:
        raise SystemExit('hp already huge - abort')
    if w.flags['god']:
        raise SystemExit('god already on - abort')
    cmd_q.put(('flag', 'god', True)); time.sleep(0.5)
    hp = p.read_ptr(VAR['hp']); reg = p.read_ptr(VAR['hp_regentimer']); inv = p.read_ptr(VAR['invincible'])
    print('god on -> hp', hp.value, 'regen', reg.value, 'invincible', inv.value, 'god_hp', w.god_hp, 'hp_max_seen', w.hp_max_seen)
    assert w.flags['god'] and inv.value in (1, True) and hp.value > base_hp * 100 and reg.value > 5 and w.god_hp > 0
    assert w.hp_max_seen <= 1e9
    time.sleep(1.5)
    hp2 = p.read_ptr(VAR['hp']).value
    reg2 = p.read_ptr(VAR['hp_regentimer']).value
    print('after 1.5 s -> hp', hp2, 'regen', reg2)
    assert hp2 > base_hp * 100 and reg2 > 5, 'hp got clamped back'
    st = {}
    while True:
        try:
            kind, payload = status_q.get_nowait()
            if kind == 'status':
                st = payload
        except queue.Empty:
            break
    print('status: god', st.get('flags', {}).get('god'), 'hp', st.get('hp'), 'hp_max', st.get('hp_max'))
    assert st.get('flags', {}).get('god') and st.get('hp_max') == w.hp_max_seen
    # simulate a hit: the game subtracts 500 from the huge pool; the worker must top it up again
    p.write(VAR['hp'], hp2 - 500); time.sleep(0.35)
    hp3 = p.read_ptr(VAR['hp']).value
    print('after simulated hit ->', hp3)
    assert hp3 >= w.god_hp - 0.5, 'god hp not refilled after a hit'
    # simulate a smaller follow-up hit as well: still topped up
    p.write(VAR['hp'], hp3 - 1234); time.sleep(0.35)
    hp4 = p.read_ptr(VAR['hp']).value
    print('after simulated hit #2 ->', hp4)
    assert hp4 >= w.god_hp - 0.5
    cmd_q.put(('flag', 'god', False)); time.sleep(0.5)
    hp5 = p.read_ptr(VAR['hp']).value; inv5 = p.read_ptr(VAR['invincible']).value
    print('god off -> hp', hp5, 'invincible', inv5, 'god_hp', w.god_hp)
    assert inv5 in (0, False) and hp5 <= w.hp_max_seen + 1 and w.god_hp == 0.0
    time.sleep(1.0)
    print('after 1 s -> hp', p.read_ptr(VAR['hp']).value, 'regen', p.read_ptr(VAR['hp_regentimer']).value, 'invincible', p.read_ptr(VAR['invincible']).value)
    print('GOD TEST OK')
finally:
    try:
        while not log_q.empty():
            print('LOG', log_q.get_nowait()[1])
    except Exception:
        pass
    w.stop()
