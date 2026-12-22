# -*- coding: utf-8 -*-
"""Mechanism self-test for 资源获取倍率 (F9).
v1.6: the multiplier applies to ANY item gain (gathering plants/trees, loot dropped by monsters, rewards, ...),
it is no longer tied to the "gathering" flag. The test only writes stack counts of an item already owned and
restores it afterwards.
Run: python test_gather.py   (game must be running and a save loaded)"""
import copy
import queue
import sys
import time

import cl_trainer
from cl_trainer import Worker, DEFAULT_CFG
from clmem import Items, VAR, REAL

results = []


def check(name, cond, detail=''):
    results.append(cond)
    print('%s %s %s' % ('OK  ' if cond else 'FAIL', name, detail))


def wait_status(status_q, pred, timeout=15):
    t0 = time.time()
    while time.time() - t0 < timeout:
        try:
            kind, st = status_q.get(timeout=0.5)
        except queue.Empty:
            continue
        if kind == 'status' and pred(st):
            return st
    return None


def main():
    log_q, status_q, cmd_q = queue.Queue(), queue.Queue(), queue.Queue()
    cfg = copy.deepcopy(DEFAULT_CFG)
    w = Worker(log_q, status_q, cmd_q, cfg)
    w.start()
    st = wait_status(status_q, lambda s: s.get('player'))
    check('worker connected & player found', st is not None, str(st and st.get('msg', '')))
    if st is None:
        w.stop()
        return
    g = w.game
    it = Items(g)
    i = next((k for k, x in enumerate(it.ids) if x >= 0), 0)
    s0 = it.stack(i)
    print('using item index %d (id %s, stack %d)' % (i, it.ids[i], s0))
    try:
        cmd_q.put(('set_gather_mult', 2.0))
        cmd_q.put(('flag', 'gather_rate', True))
        time.sleep(0.5)
        check('gather_rate flag on', w.flags['gather_rate'])
        check('no bonus without a gain', w.gr_bonus == 0, 'gr_bonus %d' % w.gr_bonus)
        # 1) an "idle" gain (not gathering at all, e.g. loot from a defeated creature) must be multiplied
        it.set_stack(i, s0 + 2)
        time.sleep(0.35)
        s1 = it.stack(i)
        check('idle gain multiplied (2 -> 4 at 2x, covers monster drops)', s1 == s0 + 4, 'stack %d' % s1)
        # 2) our own bonus write must not be counted as another gain next tick
        time.sleep(0.4)
        check('bonus not double counted on following ticks', it.stack(i) == s1 and w.gr_bonus == 2, 'stack %d gr_bonus %d' % (it.stack(i), w.gr_bonus))
        # 3) a second gain while "not gathering" is multiplied again
        it.set_stack(i, s1 + 3)
        time.sleep(0.35)
        s2 = it.stack(i)
        check('second gain multiplied (3 -> 6)', s2 == s1 + 6, 'stack %d' % s2)
        check('bonus total = 5 (2+3)', w.gr_bonus == 5, 'gr_bonus %d' % w.gr_bonus)
        # 4) 1.5x fractional accumulation: 1 -> +0 (0.5), 1 -> +1 (0), 1 -> +0 (0.5), 1 -> +1 (0)
        cmd_q.put(('flag', 'gather_rate', False))
        time.sleep(0.1)
        cmd_q.put(('set_gather_mult', 1.5))
        cmd_q.put(('flag', 'gather_rate', True))              # fresh fractional state
        time.sleep(0.3)
        seq = []
        cur = it.stack(i)
        for k in range(4):
            it.set_stack(i, cur + 1)
            time.sleep(0.25)
            new = it.stack(i)
            seq.append(new - cur)
            cur = new
        check('1.5x rounding pattern 1,2,1,2', seq == [1, 2, 1, 2], str(seq))
        cmd_q.put(('flag', 'gather_rate', False))
        time.sleep(0.2)
        check('gather_rate flag off', not w.flags['gather_rate'])
        # 5) while off, gains are untouched
        s_off = it.stack(i)
        it.set_stack(i, s_off + 4)
        time.sleep(0.3)
        check('gain untouched while off', it.stack(i) == s_off + 4, 'stack %d' % it.stack(i))
    finally:
        cmd_q.put(('flag', 'gather_rate', False))
        time.sleep(0.1)
        it.set_stack(i, s0)
    time.sleep(0.1)
    check('restored stack', it.stack(i) == s0, 'stack %d' % it.stack(i))
    w.stop()
    print('\n%d/%d checks passed' % (sum(results), len(results)))
    sys.exit(0 if all(results) else 1)


if __name__ == '__main__':
    main()
