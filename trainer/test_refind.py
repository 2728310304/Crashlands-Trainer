# -*- coding: utf-8 -*-
"""Headless check of the v1.6.3 fix: when the player instance is replaced while features stay ON
(new game / load save), the trainer must re-learn the baselines (speed, cooldown/swing) and re-locate the
TOTAL_OWNED map instead of writing to the dead instance / the old save's map.

The "new instance" is simulated by putting the player's own values back into the live instance
(as a freshly loaded instance would have) and clearing w.player so tick() runs its re-find block.
"""
import os, sys, time, queue
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cl_trainer import Worker, DEFAULT_CFG
from clmem import ItemTotals, VAR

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
    pump(5)
    if not w.game or not w.player:
        fail('no game connection')
    g, p = w.game, w.player
    it = w.need_items()
    it.refresh()
    print('player table 0x%x' % p.base)

    # 1) learn the real baselines with the switches off
    pump(0.6)
    base_ms = w.base.get('movespeed')
    base_sd = w.base.get('swing_duration')
    print('learned base movespeed', base_ms, 'swing_duration', base_sd)
    if not base_ms or not base_sd:
        fail('baselines were not learned while off')

    # 2) switch speed + cooldown (swings) ON
    cmd_q.put(('flag', 'speed', True))
    cmd_q.put(('flag', 'cooldown', True))
    pump(0.8)
    ms_on = p.read_ptr(VAR['movespeed']).value
    sd_on = p.read_ptr(VAR['swing_duration']).value
    print('on: movespeed', ms_on, '(want %.1f) swing_duration %.5f (want %.5f)' % (
        base_ms * w.speed_mult, sd_on, base_sd / w.cooldown_mult))
    if abs(ms_on - base_ms * w.speed_mult) > 0.01:
        fail('speed not applied before re-find')

    # 3) simulate the player instance being replaced: the fresh instance carries the game's own values
    p.write(VAR['movespeed'], base_ms)
    p.write(VAR['mspd'], base_ms / 60.0)
    p.write(VAR['swing_duration'], base_sd)
    p.write(VAR['swing_maxcool'], w.base.get('swing_maxcool', base_sd))
    p.write(VAR['gatherswing_duration'], w.base.get('gatherswing_duration', base_sd))
    p.write(VAR['gatherswing_maxcool'], w.base.get('gatherswing_maxcool', base_sd))
    w._last_find = 0.0
    w.player = None
    t0 = time.time()
    while time.time() - t0 < 25.0 and (w.player is None or not w.base):
        time.sleep(0.05)
    pump(0.5)                      # tick re-finds, learns the baselines from the fresh values and applies again
    print('re-find took %.1f s' % (time.time() - t0))
    if w.player is None:
        fail('player not re-found')
    ms2 = w.player.read_ptr(VAR['movespeed']).value
    sd2 = w.player.read_ptr(VAR['swing_duration']).value
    print('after re-find (switches still ON): movespeed', ms2, 'swing_duration', sd2,
          'base', w.base.get('movespeed'))
    if abs(ms2 - base_ms * w.speed_mult) > 0.01:
        fail('speed not re-applied after the player instance was replaced')
    if abs(sd2 - base_sd / w.cooldown_mult) > 1e-4:
        fail('cooldown (swing) not re-applied after the player instance was replaced')

    # 4) TOTAL_OWNED cache was dropped and is being re-built for the new instance.
    #    Note: in a fresh save the game's TOTAL_OWNED map can be completely empty (no nodes yet) —
    #    that is fine; what matters is that the trainer rebuilt its cache for this Game object and
    #    a bump does not crash or hit the previous save's map.
    t0 = time.time()
    while time.time() - t0 < 40.0:
        t = w._totals
        if t is not None and t.g is g:
            break
        time.sleep(0.05)
    t = w._totals
    n = len(t.nodes) if t is not None and t.g is g else -1
    print('totals cache after re-find: object', t is not None, 'nodes', n, '(waited %.1f s)' % (time.time() - t0))
    if t is None or t.g is not g:
        fail('TOTAL_OWNED map was not re-located after the player instance was replaced')
    iid = 857 if 857 in it.id_to_idx else it.ids[0]
    fresh = ItemTotals(g)
    fresh.find(iid)
    v0, _ = fresh.get(iid)
    w._queue_total_bump(iid, 5)
    pump(0.5)
    v1, _ = fresh.get(iid)
    print('bump item', iid, 'on the fresh map: value', v0, '->', v1)
    if n > 0 and v0 is not None and v1 != v0 + 5:
        fail('TOTAL_OWNED bump went to the wrong (stale) map')
    w._queue_total_bump(iid, -5)

    # 5) all off restores the real values
    pump(0.3)
    w.all_off()
    pump(0.8)
    ms_off = p.read_ptr(VAR['movespeed']).value
    sd_off = p.read_ptr(VAR['swing_duration']).value
    print('off: movespeed', ms_off, '(want %.1f) swing_duration %.5f' % (base_ms, sd_off))
    if abs(ms_off - base_ms) > 0.01:
        fail('movespeed not restored after all_off')
    if abs(sd_off - base_sd) > 1e-4:
        fail('swing_duration not restored after all_off')
finally:
    w.stop()
print('TEST OK')
