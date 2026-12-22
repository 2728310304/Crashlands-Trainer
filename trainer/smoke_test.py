# -*- coding: utf-8 -*-
"""Headless smoke test of the trainer Worker against the running game (safe: restores everything)."""
import queue, sys, time, os, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cl_trainer import Worker, load_cfg
from clmem import Game, Items, VAR, REAL, INT32

log_q, status_q, cmd_q = queue.Queue(), queue.Queue(), queue.Queue()
w = Worker(log_q, status_q, cmd_q, load_cfg())
w.start()
logs = []


def drain():
    while not log_q.empty():
        logs.append(log_q.get_nowait()[1])


def wait_for(pred, timeout=20):
    t0 = time.time()
    st = {}
    while time.time() - t0 < timeout:
        try:
            while True:
                kind, payload = status_q.get_nowait()
                st[kind] = payload
        except queue.Empty:
            pass
        drain()
        if pred(st):
            return st
        time.sleep(0.1)
    return st


def check(label, got, want):
    if isinstance(want, (list, tuple)):
        ok = len(got) == len(want) and all(abs(a - b) < 1e-6 if isinstance(b, float) else a == b for a, b in zip(got, want))
    else:
        ok = (abs(got - want) < 1e-6) if isinstance(want, float) else (got == want)
    print('%-34s %-28s %s' % (label, got, 'OK' if ok else 'MISMATCH (want %s)' % (want,)))


try:
    st = wait_for(lambda s: s.get('status', {}).get('player'), 30)
    print('status:', st.get('status'))
    g, p = w.game, w.player
    G = g.global_scope()
    base_ms = p.read_ptr(VAR['movespeed']).value
    check('hp', p.read_ptr(VAR['hp']).value, st['status']['hp'])

    cmd_q.put(('set_speed_mult', 3.0)); cmd_q.put(('flag', 'speed', True)); time.sleep(0.5)
    check('speed x3 movespeed', p.read_ptr(VAR['movespeed']).value, base_ms * 3)
    cmd_q.put(('flag', 'speed', False)); time.sleep(0.4)
    check('speed off movespeed', p.read_ptr(VAR['movespeed']).value, base_ms)

    SWING_VARS = ('swing_duration', 'swing_maxcool', 'gatherswing_duration', 'gatherswing_maxcool')
    b_swing = [p.read_ptr(VAR[n]).value for n in SWING_VARS]
    cmd_q.put(('set_cooldown_mult', 5.0)); cmd_q.put(('flag', 'cooldown', True)); time.sleep(0.5)
    check('cooldown x5 swings (4 vars)', [p.read_ptr(VAR[n]).value for n in SWING_VARS], [b / 5 for b in b_swing])
    cmd_q.put(('flag', 'cooldown', False)); time.sleep(0.4)
    check('cooldown off swings restored', [p.read_ptr(VAR[n]).value for n in SWING_VARS], b_swing)
    cmd_q.put(('set_cooldown_mult', 10.0))

    # 无敌 (god): hp held at 1000x the real max + regeneration countdown frozen at 10 s + invincible flag set
    base_hp = p.read_ptr(VAR['hp']).value
    cmd_q.put(('flag', 'god', True)); time.sleep(0.8)
    check('god invincible flag', p.read_ptr(VAR['invincible']).value, 1)
    check('god hp is huge', p.read_ptr(VAR['hp']).value > base_hp * 900, True)
    check('god regen frozen', p.read_ptr(VAR['hp_regentimer']).value > 5, True)
    time.sleep(1.5)
    check('god hp still huge after 1.5s', p.read_ptr(VAR['hp']).value > base_hp * 900, True)
    cmd_q.put(('flag', 'god', False)); time.sleep(0.4)
    check('god off invincible', p.read_ptr(VAR['invincible']).value, 0)
    check('god off hp restored', p.read_ptr(VAR['hp']).value <= base_hp * 2, True)

    cmd_q.put(('set_day', 'night')); time.sleep(0.4)
    check('perpetual night on', G.read_ptr(VAR['PERPETUAL_NIGHT']).value, 1)
    cmd_q.put(('set_day', 'day')); time.sleep(0.4)
    check('perpetual day (night off)', (G.read_ptr(VAR['PERPETUAL_DAY']).value, G.read_ptr(VAR['PERPETUAL_NIGHT']).value), (1, 0))
    cmd_q.put(('set_day', 'off')); time.sleep(0.4)
    check('perpetual off', (G.read_ptr(VAR['PERPETUAL_DAY']).value, G.read_ptr(VAR['PERPETUAL_NIGHT']).value), (0, 0))

    cmd_q.put(('flag', 'no_creature', True)); time.sleep(0.4)
    check('CREATURESPAWN_DISABLED on', G.read_ptr(VAR['CREATURESPAWN_DISABLED']).value, 1)
    cmd_q.put(('flag', 'no_creature', False)); time.sleep(0.4)
    check('CREATURESPAWN_DISABLED off', G.read_ptr(VAR['CREATURESPAWN_DISABLED']).value, 0)

    lvl = p.read_ptr(VAR['level']).value
    cmd_q.put(('set_level', lvl)); time.sleep(0.4)
    check('level (unchanged)', (p.read_ptr(VAR['level']).value, G.read_ptr(VAR['PLAYERLEVEL']).value), (lvl, lvl))

    # --- item lock: consume 5 of stack 0, expect restore ---
    cmd_q.put(('flag', 'item_lock', True)); time.sleep(0.6)
    it = Items(g)   # own instance: never share Items with the worker thread
    s0 = it.stack(0)
    it.set_stack(0, s0 - 5); time.sleep(0.5)
    check('item lock restores stack[0]', it.stack(0), s0)
    it.set_stack(0, s0 + 7); time.sleep(0.5)
    check('item lock keeps increases', it.stack(0), s0 + 7)
    it.set_stack(0, s0)
    cmd_q.put(('flag', 'item_lock', False)); time.sleep(0.4)

    # --- set_count via worker ---
    st = wait_for(lambda s: s.get('items'), 10)
    cmd_q.put(('get_items',)); st = wait_for(lambda s: s.get('items'), 10)
    triples, count, cap = st['items']
    idx = {iid: (i, c) for i, iid, c in triples}
    i1, c1 = idx[857]
    cmd_q.put(('set_count', i1, 99, 'test')); time.sleep(0.6)
    check('set_count 99', it.stack(i1), 99)
    cmd_q.put(('set_count', i1, c1, 'test')); time.sleep(0.6)
    check('set_count restore', it.stack(i1), c1)

    # --- add_item via worker (id 3 = Sawgrassaw, not owned), then remove it again ---
    assert 3 not in idx, 'id 3 already owned'
    inv_before = it.inventory()
    if -1 not in inv_before:
        print('NOTE: inventory has no free slot right now (%d slots used) - skipping add_item/remove checks' % len(inv_before))
    else:
        cmd_q.put(('add_item', 3, 1)); time.sleep(0.8)
        st = wait_for(lambda s: s.get('items'), 10)
        it.refresh()
        check('add_item count', it.count, count + 1)
        check('add_item last id', it.ids[-1], 3)
        check('add_item stack', it.stack(count), 1)
        inv_after = it.inventory()
        check('add_item inventory diff slots', [s for s in range(len(inv_after)) if inv_after[s] != inv_before[s]], [inv_before.index(-1)])
        time.sleep(1.5)   # let the game run with the new entry
        it.refresh()
        check('count after 1.5s', it.count, count + 1)
        print('remove_last ->', it.remove_last())
        check('after remove count', it.count, count)
        inv_restored = it.inventory()
        check('after remove inventory', [s for s in range(len(inv_restored)) if inv_restored[s] != inv_before[s]], [])

    # --- pointer stability monitor ---
    print('monitoring list data pointers for 20 s...')
    ptrs = None
    changes = 0
    t0 = time.time()
    while time.time() - t0 < 20:
        o, s, d = it.headers()
        cur = (o[2], s[2], d[2], o[0])
        if ptrs is None:
            ptrs = cur
            print('initial ptrs 0x%x 0x%x 0x%x count %d' % cur)
        elif cur != ptrs:
            changes += 1
            print('CHANGE t+%.1fs -> 0x%x 0x%x 0x%x count %d' % ((time.time() - t0,) + cur))
            ptrs = cur
        time.sleep(0.25)
    print('pointer changes in 20 s:', changes)
finally:
    drain()
    for m in logs:
        print('LOG', m)
    w.stop()
