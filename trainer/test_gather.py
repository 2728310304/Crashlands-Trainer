# -*- coding: utf-8 -*-
"""Mechanism test for 资源采集倍率: simulates a gather by steering the signal variable and bumping a stack.

The real gathering flag is not written (that could confuse the game); instead VAR['gathering'] is pointed at the
harmless pedometer_steps counter for the duration of the test and restored afterwards.
Run: python test_gather.py   (game must be running and a save loaded)"""
import copy
import queue
import sys
import time

import cl_trainer
import clmem
from cl_trainer import Worker, DEFAULT_CFG
from clmem import Game, Items, VAR, REAL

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


def drain(log_q):
    out = []
    while True:
        try:
            out.append(log_q.get_nowait()[1])
        except queue.Empty:
            return out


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
    p, g = w.player, w.game
    steps = p.read_ptr(VAR['pedometer_steps'])
    steps0 = steps.value if steps and steps.kind == REAL else 0.0
    it = Items(g)
    i = 0
    s0 = it.stack(i)
    print('using item index %d (id %s, stack %d); pedometer_steps=%s' % (i, it.ids[i], s0, steps0))

    real_gather_id = cl_trainer.VAR['gathering']
    cl_trainer.VAR['gathering'] = VAR['pedometer_steps']      # same dict object as clmem.VAR
    p.write(VAR['pedometer_steps'], 0.0)                      # "not gathering"
    try:
        cmd_q.put(('set_gather_mult', 2.0))
        cmd_q.put(('flag', 'gather_rate', True))
        time.sleep(0.5)
        check('gather_rate flag on', w.flags['gather_rate'])
        check('no bonus while idle', w.gr_bonus == 0, 'gr_bonus %d' % w.gr_bonus)
        p.write(VAR['pedometer_steps'], 1.0)                  # "gathering" = 1
        time.sleep(0.3)
        check('gathering detected', w._gr_last_active > 0 and time.time() - w._gr_last_active < 0.5)
        it.set_stack(i, s0 + 2)                                # a hit yields 2
        time.sleep(0.35)
        s1 = it.stack(i)
        check('gain during gather multiplied (2 -> 4 at 2x)', s1 == s0 + 4, 'stack %d' % s1)
        it.set_stack(i, s1 + 3)                                # another hit yields 3
        time.sleep(0.35)
        s2 = it.stack(i)
        check('second gain multiplied (3 -> 6)', s2 == s1 + 6, 'stack %d' % s2)
        p.write(VAR['pedometer_steps'], 0.0)                   # gathering ends
        time.sleep(1.4)                                        # leave the grace window
        it.set_stack(i, s2 + 5)                                # e.g. a quest reward: must NOT be multiplied
        time.sleep(0.35)
        s3 = it.stack(i)
        check('gain outside gather untouched', s3 == s2 + 5, 'stack %d' % s3)
        check('bonus total = 5 (2+3)', w.gr_bonus == 5, 'gr_bonus %d' % w.gr_bonus)
        # 1.5x fractional accumulation: 1 -> +0 (0.5), 1 -> +1 (0), 1 -> +0 (0.5), 1 -> +1 (0)
        cmd_q.put(('flag', 'gather_rate', False))
        time.sleep(0.1)
        cmd_q.put(('set_gather_mult', 1.5))
        cmd_q.put(('flag', 'gather_rate', True))              # fresh fractional state
        time.sleep(0.3)
        p.write(VAR['pedometer_steps'], 1.0)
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
        p.write(VAR['pedometer_steps'], 0.0)
        cmd_q.put(('flag', 'gather_rate', False))
        time.sleep(0.2)
        check('gather_rate flag off', not w.flags['gather_rate'])
    finally:
        cl_trainer.VAR['gathering'] = real_gather_id
        p.write(VAR['pedometer_steps'], steps0)
        it.set_stack(i, s0)
    for line in drain(log_q):
        if '采集' in line:
            print('   log:', line)
    check('restored stack', it.stack(i) == s0 and p.read_ptr(VAR['pedometer_steps']).value == steps0)
    w.stop()
    print('\n%d/%d checks passed' % (sum(results), len(results)))
    sys.exit(0 if all(results) else 1)


if __name__ == '__main__':
    main()
