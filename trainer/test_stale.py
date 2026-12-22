# -*- coding: utf-8 -*-
"""Headless check of the v1.6.5 fix: a trainer that connected while the game was still on its title
screen / loading holds the *pre-load* global variable table. Its ds_list handles then point at the wrong
objects (no items, F9 never fires) and the old player table keeps stale values so player_valid() stayed
True. The fix: validate the player table's entry count, and rebuild every global-derived cache whenever
the game's global variable table address changes.

No real reload is needed for the check: the stale state is simulated by swapping the Game's cached
global container for a fake one (same behaviour as the pre-load scope), then letting the worker tick.
"""
import os, sys, time, queue, struct
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cl_trainer import Worker, DEFAULT_CFG
from clmem import Container, VAR

log_q, status_q, cmd_q = queue.Queue(), queue.Queue(), queue.Queue()
w = Worker(log_q, status_q, cmd_q, DEFAULT_CFG)
w.start()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        time.sleep(0.02)


def fail(msg):
    print('FAIL:', msg)
    try:
        w.all_off()
    finally:
        w.stop()
    sys.exit(1)


try:
    pump(6)
    if not w.game or not w.player:
        fail('no game connection')
    g, p = w.game, w.player
    it = w.need_items()
    it.refresh()
    print('player table 0x%x, %d vars, %d items' % (p.base, len(p.index), it.count))

    # ---- 1) player_valid(): a stale table (fewer entries than the cached index) must be rejected
    if not g.player_valid():
        fail('player_valid() is False on the live player')
    fake = Container(g.proc, p.base, p.cap)
    fake.index = dict(list(p.index.items())[: max(1, len(p.index) - 8)])
    g.player = fake
    if g.player_valid():
        fail('player_valid() accepted a table whose entry count no longer matches the cached index')
    g.player = p
    if not g.player_valid():
        fail('player_valid() is False again after restoring the live player')
    print('player_valid(): live table OK, stale/truncated table rejected')

    # ---- 2) no global change -> _recheck_globals() is a no-op
    if w._recheck_globals():
        fail('_recheck_globals() reported a change although the global table did not move')
    items0 = w.items

    # ---- 3) the global table "moves" (as after loading a save): swap the cache for a fake stale one
    real_base = g.global_table()
    stale = Container(g.proc, real_base + 0x100000, 8)   # a container object with a bogus base
    g._global = stale
    changed = w._recheck_globals()
    if not changed:
        fail('_recheck_globals() did not detect that the cached global table was no longer the live one')
    if g._global is None or g._global.base != real_base:
        fail('global scope was not refreshed to the live table')
    if w.items is not None or w._totals is not None or w._gr_prev is not None:
        fail('caches derived from the old global table were not cleared')
    pump(1.0)
    it2 = w.need_items()
    it2.refresh()
    print('after rebuild: %d items (before %d), GR prev=%s' % (it2.count, it.count, type(w._gr_prev).__name__))
    if it2.count != it.count:
        fail('item list differs after rebuild')
    if not w._recheck_globals.__self__:
        fail('sanity')

    # ---- 4) a normal F9 bonus still applies after the rebuild (simulate a +1 gain by writing the stack)
    cmd_q.put(('flag', 'gather_rate', True))
    pump(0.4)
    iid = 857 if 857 in it2.id_to_idx else it2.ids[0]
    idx = it2.id_to_idx[iid]
    it2.refresh()
    s0 = it2.stack(idx)
    it2.set_stack(idx, s0 + 1)          # the game adds 1 ... (the worker's next tick sees the gain)
    pump(0.6)
    it2.refresh()
    s1 = it2.stack(idx)
    want = s0 + 1 + (int((1 * (w.gather_mult - 1)) + w._gr_frac) if w.gather_mult else 0)
    print('F9 after rebuild: item %d stack %s -> %s (want about %s, mult %.1f)' % (iid, s0, s1, want, w.gather_mult))
    if s1 < s0 + 2:
        fail('gather bonus was not applied after the global table rebuild')
    cmd_q.put(('flag', 'gather_rate', False))
    pump(0.2)
    it2.refresh()
    it2.set_stack(idx, s0)              # put the simulated gain back
    w.all_off()
finally:
    w.stop()
print('TEST OK')
