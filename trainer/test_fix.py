# -*- coding: utf-8 -*-
"""Headless check of the item fixes against the running game: set_count / add_item sync TOTAL_OWNED,
item_lock restores TOTAL_OWNED, and the new 资源不减反增 flag makes consumption grow the count."""
import os, sys, time, queue
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cl_trainer import Worker, DEFAULT_CFG
from clmem import Items, ItemTotals

log_q, status_q, cmd_q = queue.Queue(), queue.Queue(), queue.Queue()
w = Worker(log_q, status_q, cmd_q, DEFAULT_CFG)
w.start()


def pump(sec):
    end = time.time() + sec
    while time.time() < end:
        time.sleep(0.02)


def fail(msg):
    print('FAIL:', msg)
    w.stop()
    sys.exit(1)


try:
    pump(4)
    print('connected', w.game is not None, 'player', w.player is not None)
    if not w.game or not w.player:
        fail('no game connection')
    g = w.game
    it = w.need_items()
    it.refresh()
    tot = ItemTotals(g)
    iid = 857 if 857 in it.id_to_idx else it.ids[0]
    i = it.id_to_idx[iid]
    old_s = it.stack(i)
    old_t, _ = tot.get(iid)
    print('item', iid, 'stack', old_s, 'total', old_t)
    if old_t is None:
        fail('pick another item: %d has no TOTAL_OWNED entry' % iid)

    # 1) set_count syncs TOTAL_OWNED
    new = old_s + 5
    cmd_q.put(('set_count', i, new, 'test'))
    pump(2.0)
    s1, t1 = it.stack(i), tot.get(iid)[0]
    print('set_count -> stack', s1, 'total', t1, '(want %d / %d)' % (new, old_t + 5))
    if s1 != new or t1 != old_t + 5:
        fail('set_count did not sync TOTAL_OWNED')
    cmd_q.put(('set_count', i, old_s, 'test'))
    pump(2.0)
    s1, t1 = it.stack(i), tot.get(iid)[0]
    print('set_count back -> stack', s1, 'total', t1)
    if s1 != old_s or t1 != old_t:
        fail('set_count restore mismatch')

    # 2) item_lock: simulate consumption of 3 (stack -3, TOTAL_OWNED -3) -> both restored
    cmd_q.put(('flag', 'item_lock', True))
    pump(0.6)
    it.set_stack(i, old_s - 3)
    tot.bump(iid, -3)
    pump(0.8)
    s2, t2 = it.stack(i), tot.get(iid)[0]
    print('item_lock -> stack', s2, 'total', t2, '(want %d / %d)' % (old_s, old_t))
    if s2 != old_s or t2 != old_t:
        fail('item_lock did not restore stack + TOTAL_OWNED')

    # 3) item_gain: consumption of 3 -> stack and TOTAL_OWNED grow by 3
    cmd_q.put(('flag', 'item_lock', False))
    cmd_q.put(('flag', 'item_gain', True))
    pump(0.8)
    print('snapshot has item:', iid in (w.lock_snapshot or {}))
    it.set_stack(i, old_s - 3)
    tot.bump(iid, -3)
    pump(0.8)
    s3, t3 = it.stack(i), tot.get(iid)[0]
    print('item_gain -> stack', s3, 'total', t3, '(want %d / %d)' % (old_s + 3, old_t + 3))
    if s3 != old_s + 3 or t3 != old_t + 3:
        fail('item_gain did not grow by the consumed amount')

    # 4) add_item for an owned item syncs TOTAL_OWNED (stack raised to old+7, total +7)
    cmd_q.put(('flag', 'item_gain', False))
    pump(0.5)
    it.set_stack(i, old_s)
    tot.set(iid, old_t)
    pump(0.3)
    cmd_q.put(('add_item', iid, old_s + 7))
    pump(2.0)
    s4, t4 = it.stack(i), tot.get(iid)[0]
    print('add_item -> stack', s4, 'total', t4, '(want %d / %d)' % (old_s + 7, old_t + 7))
    if s4 != old_s + 7 or t4 != old_t + 7:
        fail('add_item did not sync TOTAL_OWNED')

    # restore the item's original state
    cmd_q.put(('set_count', i, old_s, 'test'))
    pump(1.0)
    it.set_stack(i, old_s)
    tot.set(iid, old_t)
    pump(0.3)
    print('final -> stack', it.stack(i), 'total', tot.get(iid)[0])
finally:
    w.stop()
print('TEST OK')
