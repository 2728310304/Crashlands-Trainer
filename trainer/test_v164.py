# -*- coding: utf-8 -*-
"""v1.6.4 regression test (headless, live game required):
  1. INT32 stack writes (new saves use INT32 stacks) keep their kind and do not touch the neighbour entry;
  2. F9 gain multiplier works on an INT32 stack: +1 -> mult x (+bonus), kind stays INT32;
  3. 冷却加速 (F10) now also speeds up attack/gather swings (swing_duration / swing_maxcool / ...),
     and switching it off restores the original values;
  4. config migration: old 'rapid' hotkey / 'rapid_mult' are dropped.
Run:  python test_v164.py   (game running, a save loaded)
"""
import os, sys, time, queue, json, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cl_trainer
from cl_trainer import Worker, DEFAULT_CFG, load_cfg
from clmem import Items, VAR, INT32, REAL

# ---- 1. config migration ----
tmpd = tempfile.mkdtemp()
p = os.path.join(tmpd, 'config.json')
with open(p, 'w', encoding='utf-8') as f:
    json.dump({'hotkeys': {'god': 'F1', 'speed': 'F3', 'rapid': 'F4', 'day': 'F5', 'item_lock': 'F6', 'item_gain': 'F7',
                           'all_off': 'F8', 'gather_rate': 'F9', 'cooldown': 'F10'},
               'rapid_mult': 3.0, 'cooldown_mult': 12.0}, f)
orig = cl_trainer.CONFIG_PATH
cl_trainer.CONFIG_PATH = p
try:
    cfg = load_cfg()
finally:
    cl_trainer.CONFIG_PATH = orig
assert 'rapid' not in cfg['hotkeys'] and 'rapid_mult' not in cfg, cfg
assert cfg['cooldown_mult'] == 12.0 and cfg['hotkeys']['cooldown'] == 'F10'
print('config migration OK')

log_q, status_q, cmd_q = queue.Queue(), queue.Queue(), queue.Queue()
w = Worker(log_q, status_q, cmd_q, cfg)
w.start()
ok = True


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        time.sleep(0.02)


def check(name, got, want):
    global ok
    good = (abs(got - want) < 1e-4) if isinstance(want, float) else (got == want)
    print('%-40s got %-24s want %-24s %s' % (name, got, want, 'OK' if good else 'FAIL'))
    if not good:
        ok = False


try:
    pump(6)
    while w.player is None and time.time() < 40:
        pump(0.2)
    assert w.player is not None, 'player not found'
    g = w.game
    it = Items(g)                 # own instance, never share Items with the worker
    it.refresh()
    print('items:', it.count)
    idx = it.id_to_idx[857]

    # ---- 2. INT32 set_stack ----
    s = it.stack(idx)
    kind = it.kind(idx) if hasattr(it, 'kind') else None
    raw = g.proc.read(it.headers()[1][2] + 16 * idx, 16)
    import struct
    k0 = struct.unpack_from('<i', raw, 12)[0]
    print('857 stack', s, 'kind', k0)
    nxt0 = it.stack(idx + 1) if idx + 1 < it.count else None
    nkind0 = struct.unpack_from('<i', g.proc.read(it.headers()[1][2] + 16 * (idx + 1), 16), 12)[0] if idx + 1 < it.count else None
    it.set_stack(idx, s + 1); pump(0.1)
    check('set_stack INT32 readback', it.stack(idx), s + 1)
    check('set_stack INT32 kind stays 7', struct.unpack_from('<i', g.proc.read(it.headers()[1][2] + 16 * idx, 16), 12)[0], 7)
    if nxt0 is not None:
        check('neighbour stack untouched', it.stack(idx + 1), nxt0)
        check('neighbour kind untouched', struct.unpack_from('<i', g.proc.read(it.headers()[1][2] + 16 * (idx + 1), 16), 12)[0], nkind0)
    it.set_stack(idx, s); pump(0.1)

    # ---- 3. F9 on an INT32 stack ----
    cmd_q.put(('set_gather_mult', 5.0))
    cmd_q.put(('flag', 'gather_rate', True))
    pump(0.6)
    it.refresh()
    s = it.stack(idx)
    it.set_stack(idx, s + 1)        # simulate "the game gave +1"
    pump(0.6)
    check('F9 x5: +1 INT32 -> +5 total', it.stack(idx), s + 5)
    check('F9 x5: kind still INT32', struct.unpack_from('<i', g.proc.read(it.headers()[1][2] + 16 * idx, 16), 12)[0], 7)
    it.set_stack(idx, s)            # back: the trainer treats a decrease as the game consuming
    pump(0.4)
    cmd_q.put(('flag', 'gather_rate', False))
    cmd_q.put(('set_gather_mult', 2.0))
    pump(0.3)

    # ---- 4. cooldown also speeds up swings ----
    VARS = ('swing_duration', 'swing_maxcool', 'gatherswing_duration', 'gatherswing_maxcool')
    base = {n: w.player.read_ptr(VAR[n]).value for n in VARS}
    print('swing base', base)
    cmd_q.put(('set_cooldown_mult', 5.0))
    cmd_q.put(('flag', 'cooldown', True))
    pump(0.8)
    for n in VARS:
        check('cooldown x5 ' + n, w.player.read_ptr(VAR[n]).value, base[n] / 5.0)
    pump(1.0)
    for n in VARS:
        check('cooldown x5 holds ' + n, w.player.read_ptr(VAR[n]).value, base[n] / 5.0)
    cmd_q.put(('flag', 'cooldown', False))
    pump(0.5)
    for n in VARS:
        check('cooldown off restores ' + n, w.player.read_ptr(VAR[n]).value, base[n])
    cmd_q.put(('set_cooldown_mult', 10.0))
    pump(0.2)
finally:
    try:
        w.stop()
    except Exception:
        pass
print('TEST_V164', 'OK' if ok else 'FAILED')
sys.exit(0 if ok else 1)
