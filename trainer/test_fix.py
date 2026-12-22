# -*- coding: utf-8 -*-
"""Headless check of the item fixes against the running game: set_count / add_item sync TOTAL_OWNED,
item_lock restores TOTAL_OWNED, and the new 资源不减反增 flag makes consumption grow the count.
On a brand-new save the game has no TOTAL_OWNED entries yet (the map is empty), so the total
checks are skipped there and only the stack behaviour is verified."""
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
    has_total = old_t is not None
    print('item', iid, 'stack', old_s, 'total', old_t, 'has_total', has_total)
    if not has_total:
        print('(new save: no TOTAL_OWNED entries yet - only stack checks are verified)')

    def tv():
        return tot.get(iid)[0]

    def check_total(want, what):
        if has_total and tv() != want:
            fail(what)

    # 1) set_count syncs TOTAL_OWNED
    new = old_s + 5
    cmd_q.put(('set_count', i, new, 'test'))
    pump(2.0)
    s1, t1 = it.stack(i), tv()
    print('set_count -> stack', s1, 'total', t1, '(want %d / %s)' % (new, (old_t + 5) if has_total else '-'))
    if s1 != new:
        fail('set_count did not change the stack')
    has_total and check_total(old_t + 5, 'set_count did not sync TOTAL_OWNED')
    cmd_q.put(('set_count', i, old_s, 'test'))
    pump(2.0)
    s1, t1 = it.stack(i), tv()
    print('set_count back -> stack', s1, 'total', t1)
    if s1 != old_s:
        fail('set_count restore mismatch')
    has_total and check_total(old_t, 'set_count restore mismatch (total)')

    # 2) item_lock: simulate consumption of 3 (stack -3, TOTAL_OWNED -3) -> both restored
    cmd_q.put(('flag', 'item_lock', True))
    pump(0.6)
    it.set_stack(i, old_s - 3)
    tot.bump(iid, -3)
    pump(0.8)
    s2, t2 = it.stack(i), tv()
    print('item_lock -> stack', s2, 'total', t2, '(want %d / %s)' % (old_s, old_t if has_total else '-'))
    if s2 != old_s:
        fail('item_lock did not restore the stack')
    has_total and check_total(old_t, 'item_lock did not restore TOTAL_OWNED')

    # 3) item_gain: consumption of 3 -> stack and TOTAL_OWNED grow by 3
    cmd_q.put(('flag', 'item_lock', False))
    cmd_q.put(('flag', 'item_gain', True))
    pump(0.8)
    print('snapshot has item:', iid in (w.lock_snapshot or {}))
    it.set_stack(i, old_s - 3)
    tot.bump(iid, -3)
    pump(0.8)
    s3, t3 = it.stack(i), tv()
    print('item_gain -> stack', s3, 'total', t3, '(want %d / %s)' % (old_s + 3, (old_t + 3) if has_total else '-'))
    if s3 != old_s + 3:
        fail('item_gain did not grow by the consumed amount')
    has_total and check_total(old_t + 3, 'item_gain did not grow TOTAL_OWNED by the consumed amount')

    # 4) add_item for an owned item syncs TOTAL_OWNED (stack raised to old+7, total +7)
    cmd_q.put(('flag', 'item_gain', False))
    pump(0.5)
    it.set_stack(i, old_s)
    if has_total:
        tot.set(iid, old_t)
    pump(0.3)
    cmd_q.put(('add_item', iid, old_s + 7))
    pump(2.0)
    s4, t4 = it.stack(i), tv()
    print('add_item -> stack', s4, 'total', t4, '(want %d / %s)' % (old_s + 7, (old_t + 7) if has_total else '-'))
    if s4 != old_s + 7:
        fail('add_item did not raise the stack')
    has_total and check_total(old_t + 7, 'add_item did not sync TOTAL_OWNED')

    # restore the item's original state
    cmd_q.put(('set_count', i, old_s, 'test'))
    pump(1.0)
    it.set_stack(i, old_s)
    if has_total:
        tot.set(iid, old_t)
    pump(0.3)
    print('final -> stack', it.stack(i), 'total', tv())
    if it.stack(i) != old_s:
        fail('final restore mismatch')
finally:
    w.stop()
print('TEST OK')
