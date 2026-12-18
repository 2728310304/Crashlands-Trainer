# -*- coding: utf-8 -*-
"""Live test for 装备冷却加速: switch the feature on, wait for the player to use an item with a cooldown,
then follow the countdown node and measure how long the cooldown really takes.

Run: python test_cooldown.py [mult]   (game must be running and a save loaded; use an equipment item when told to)"""
import copy
import queue
import sys
import time

import cl_trainer
import clmem
from cl_trainer import Worker, DEFAULT_CFG
from clmem import Game, VAR, REAL, find_cooldown_node, cooldown_node_valid

results = []


def check(name, cond, detail=''):
    results.append(cond)
    print('%s %s %s' % ('OK  ' if cond else 'FAIL', name, detail), flush=True)


def drain(log_q):
    out = []
    while True:
        try:
            out.append(log_q.get_nowait()[1])
        except queue.Empty:
            return out


def main():
    mult = float(sys.argv[1]) if len(sys.argv) > 1 else 10.0
    log_q, status_q, cmd_q = queue.Queue(), queue.Queue(), queue.Queue()
    cfg = copy.deepcopy(DEFAULT_CFG)
    cfg['cooldown_mult'] = mult
    w = Worker(log_q, status_q, cmd_q, cfg)
    w.start()
    t0 = time.time()
    st = None
    while time.time() - t0 < 20 and st is None:
        try:
            kind, s = status_q.get(timeout=0.5)
            if kind == 'status' and s.get('player'):
                st = s
        except queue.Empty:
            pass
    check('worker connected & player found', st is not None)
    if st is None:
        w.stop()
        return
    g = w.game
    t = time.time()
    bogus = find_cooldown_node(g.proc, 0x7ffffff0)
    dt = time.time() - t
    check('heap scan for an unknown id returns nothing', bogus == 0, '(%.2f s)' % dt)
    print('scan time %.2f s' % dt, flush=True)
    cmd_q.put(('flag', 'cooldown', True))
    print('>>> 请现在使用一件有冷却的装备 (最多等待 3 分钟) ...', flush=True)
    t0 = time.time()
    ids = []
    while time.time() - t0 < 180 and not ids:
        ids = g.list_ints(VAR['ITEMS_COOLING'])
        time.sleep(0.02)
    if not ids:
        check('item use detected (ITEMS_COOLING non-empty)', False)
        w.stop()
        return
    iid = ids[0]
    t_use = time.time()
    check('item use detected (ITEMS_COOLING non-empty)', True, 'id %d' % iid)
    # the worker scans in a helper thread; wait for the node to be cached
    while time.time() - t_use < 10 and iid not in w._cd_nodes:
        time.sleep(0.05)
    addr = w._cd_nodes.get(iid, 0)
    check('node located by the worker', bool(addr), 'addr %#x after %.2f s' % (addr, time.time() - t_use))
    samples = []
    while time.time() - t_use < 60:
        ids = g.list_ints(VAR['ITEMS_COOLING'])
        a = w._cd_nodes.get(iid, 0)
        v = None
        if a and cooldown_node_valid(g.proc, a, iid):
            v = clmem.struct.unpack('<d', g.proc.read(a + 16, 8))[0]
        samples.append((round(time.time() - t_use, 2), iid in ids, None if v is None else round(v, 3)))
        if iid not in ids and time.time() - t_use > 1.0:
            break
        time.sleep(0.25)
    for s in samples:
        print('   t=%.2f cooling=%s value=%s' % s, flush=True)
    total = samples[-1][0] if samples else -1
    vals = [s[2] for s in samples if s[2] is not None]
    check('countdown accelerated', bool(vals) and max(vals) > 1.0 and total < 12.0,
          'peak %.2f s, cooldown ended after %.1f s (mult %.0f)' % (max(vals) if vals else -1, total, mult))
    print('\n'.join(drain(log_q)), flush=True)
    cmd_q.put(('flag', 'cooldown', False))
    time.sleep(0.3)
    w.stop()
    print('RESULT: %d/%d passed' % (sum(results), len(results)), flush=True)


if __name__ == '__main__':
    main()
