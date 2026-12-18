# -*- coding: utf-8 -*-
"""Crashlands 修改器 (Steam 版) — 主程序。运行: pythonw cl_trainer.py"""
import ctypes
import json
import os
import queue
import struct
import sys
import threading
import time
import traceback
import tkinter as tk
from tkinter import ttk, messagebox

from clmem import Game, GameError, Items, ItemTotals, VAR, REAL, INT32, BOOL, HANDLE, find_cooldown_node, cooldown_node_valid

if getattr(sys, 'frozen', False):                       # PyInstaller build: config.json goes next to the exe,
    APP_DIR = os.path.dirname(os.path.abspath(sys.executable))   # bundled data (item_names.json) is in _MEIPASS
    DATA_DIR = getattr(sys, '_MEIPASS', APP_DIR)
else:
    APP_DIR = DATA_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, 'config.json')
NAMES_PATH = os.path.join(APP_DIR, 'item_names.json')
if not os.path.exists(NAMES_PATH):                       # a copy next to the exe overrides the bundled one
    NAMES_PATH = os.path.join(DATA_DIR, 'item_names.json')
TICK = 0.05      # poll interval; gather swings with 快速采集 on last only ~0.05 s, so the gathering flag needs 20 Hz

APP_TITLE = 'Crashlands 修改器 v1.5  —  Steam 版'
APP_VERSION = 'v1.5'
AUTHOR = '莫吸哥鸡肉卷'
HEYBOX_ID = '43794195'
GROUP_NO = '1042115039'

DEFAULT_CFG = {
    'hotkeys': {'hp_lock': 'F1', 'invincible': 'F2', 'speed': 'F3', 'rapid': 'F4', 'day': 'F5',
                'item_lock': 'F6', 'item_gain': 'F7', 'all_off': 'F8', 'gather_rate': 'F9', 'cooldown': 'F10'},
    'speed_mult': 2.0, 'rapid_mult': 3.0, 'gather_mult': 2.0, 'cooldown_mult': 10.0, 'hp_lock_value': 0, 'topmost': False, 'geometry': '',
}

VK = {'SPACE': 0x20, 'TAB': 0x09, 'INSERT': 0x2D, 'DELETE': 0x2E, 'HOME': 0x24, 'END': 0x23,
      'PAGEUP': 0x21, 'PAGEDOWN': 0x22, 'NUM0': 0x60, 'NUM1': 0x61, 'NUM2': 0x62, 'NUM3': 0x63, 'NUM4': 0x64,
      'NUM5': 0x65, 'NUM6': 0x66, 'NUM7': 0x67, 'NUM8': 0x68, 'NUM9': 0x69, 'NUMADD': 0x6B, 'NUMSUB': 0x6D,
      'NUMMUL': 0x6A, 'NUMDIV': 0x6F, 'LBRACKET': 0xDB, 'RBRACKET': 0xDD, 'SEMICOLON': 0xBA, 'QUOTE': 0xDE,
      'COMMA': 0xBC, 'PERIOD': 0xBE, 'SLASH': 0xBF, 'BACKSLASH': 0xDC, 'MINUS': 0xBD, 'EQUAL': 0xBB}
for _i in range(1, 25):
    VK['F%d' % _i] = 0x6F + _i
for _c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
    VK[_c] = ord(_c)
    VK['NUM' + _c] = 0x41 + 13 + (ord(_c) - 65)  # not real numpad letters; removed below
for _c in 'ABCDEFGHIJKLMNOPQRSTUVWXYZ':
    VK.pop('NUM' + _c)
for _c in '0123456789':
    VK[_c] = ord(_c)

user32 = ctypes.WinDLL('user32')


def key_down(vk):
    return (user32.GetAsyncKeyState(vk) & 0x8000) != 0


def vk_of(name):
    name = (name or '').strip().upper()
    return VK.get(name)


def load_cfg():
    cfg = json.loads(json.dumps(DEFAULT_CFG))
    try:
        with open(CONFIG_PATH, 'r', encoding='utf-8') as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    except Exception:
        pass
    return cfg


def save_cfg(cfg):
    try:
        with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def load_names():
    with open(NAMES_PATH, 'r', encoding='utf-8') as f:
        raw = json.load(f)
    return {int(k): v for k, v in raw.items()}


FEATURE_LABELS = [  # key, label, hotkey key
    ('hp_lock', '锁定生命 (锁血)', 'hp_lock'),
    ('invincible', '无敌 (免受伤害)', 'invincible'),
    ('speed', '移动速度倍率', 'speed'),
    ('rapid', '快速攻击 / 采集', 'rapid'),
    ('gather_rate', '资源采集倍率', 'gather_rate'),
    ('cooldown', '装备冷却加速', 'cooldown'),
    ('item_lock', '物品数量锁定 (消耗品不减)', 'item_lock'),
    ('item_gain', '资源不减反增 (消耗反增)', 'item_gain'),
]
SPAWN_LABELS = [('no_creature', '禁止生物刷新', 'CREATURESPAWN_DISABLED'),
                ('no_resource', '禁止资源刷新', 'RESOURCESPAWN_DISABLED'),
                ('no_drops', '禁止物品掉落', 'ITEMDROPS_DISABLED')]


class Worker(threading.Thread):
    """All game memory access happens here; the GUI only passes commands and receives status/log."""

    def __init__(self, log_q, status_q, cmd_q, cfg):
        super().__init__(daemon=True)
        self.log_q, self.status_q, self.cmd_q = log_q, status_q, cmd_q
        self.cfg = cfg
        self.flags = {k: False for k, _, _ in FEATURE_LABELS}
        self.flags.update({k: False for k, _, _ in SPAWN_LABELS})
        self.day = 'off'          # off | day | night
        self.speed_mult = float(cfg.get('speed_mult', 2.0))
        self.rapid_mult = float(cfg.get('rapid_mult', 3.0))
        self.gather_mult = float(cfg.get('gather_mult', 2.0))
        self.cooldown_mult = min(100.0, max(1.0, float(cfg.get('cooldown_mult', 10.0))))
        self.hp_lock_value = int(cfg.get('hp_lock_value', 0))
        self.game = None
        self.player = None
        self.items = None
        self.base = {}
        self.lock_snapshot = None
        self._lock_slots = None
        self.hp_max_seen = 0.0
        self.running = True
        self._keys = {}
        self._last_connect_try = 0
        self._last_status = 0
        self._last_item_refresh = 0
        self._rapid_targets = {}
        self._mspd_target = 0.0
        self._off_since = {}
        self._prev = {}
        self._gr_prev = None        # {index: stack} last seen by the gather multiplier (after its own bonus)
        self._gr_ids = None
        self._gr_last_active = 0.0  # when the player was last seen gathering
        self._gr_frac = 0.0         # fractional remainder of the bonus, so 1.5x gives 1,2,1,2...
        self.gr_bonus = 0           # total bonus items granted since the feature was switched on
        self._totals = None         # ItemTotals: the game's "total ever obtained" map (source of the "+item (N)" toast)
        self._tot_q = queue.Queue()  # (item id, delta) waiting to be added to TOTAL_OWNED by the background thread
        self._tot_thread = None
        self._tot_lock = threading.Lock()   # serialises TOTAL_OWNED read-modify-write between tick and worker
        self._tot_warm_game = None          # the Game object whose TOTAL_OWNED map was already pre-scanned
        self.last_added = None  # (item_id, index) of the last item appended to the lists, for 撤销添加
        self._cd_nodes = {}         # {item id: address of the key RValue of its cooldown node}
        self._cd_scanning = set()   # item ids whose node is being heap-scanned right now
        self._cd_lock = threading.Lock()
        self._cd_since = {}         # {item id: time the id first appeared in ITEMS_COOLING}
        self._cd_caught = set()     # item ids whose catch-up subtraction was already applied
        self._cd_hints = []         # node addresses seen in this game process (same slab is reused)
        self.cd_active = 0          # cooldowns currently being accelerated (for the status line)
        self._logfile = None

    # ---- helpers ----
    def log(self, msg):
        self.log_q.put((time.time(), msg))
        self.log_file(msg)

    def log_file(self, msg):
        """Append to trainer_log.txt next to the script (kept to 200 KB) so problems can be diagnosed afterwards."""
        try:
            if self._logfile is None:
                path = os.path.join(APP_DIR, 'trainer_log.txt')
                try:
                    if os.path.exists(path) and os.path.getsize(path) > 200000:
                        os.replace(path, path + '.old')
                except OSError:
                    pass
                self._logfile = open(path, 'a', encoding='utf-8')
            self._logfile.write('%s %s\n' % (time.strftime('%Y-%m-%d %H:%M:%S'), msg))
            self._logfile.flush()
        except Exception:
            self._logfile = None

    def set_flag(self, key, value):
        if key not in self.flags:
            return
        if self.flags[key] == value:
            return
        self.flags[key] = value
        self._off_since[key] = time.time()
        labels = dict((k, lbl) for k, lbl, _ in FEATURE_LABELS + SPAWN_LABELS)
        self.log('%s %s' % (labels[key], '开启' if value else '关闭'))
        if key in ('item_lock', 'item_gain'):
            if not (self.flags['item_lock'] or self.flags['item_gain']):
                self.lock_snapshot = None
                self._lock_slots = None
            elif self.lock_snapshot is None:
                self.lock_snapshot = {}
                self._lock_slots = None
                self._gr_prev = None
        if key == 'gather_rate':
            self._gr_prev, self._gr_frac, self.gr_bonus = None, 0.0, 0
            self._gr_last_active = 0.0
        if key == 'cooldown' and not value:
            self._cd_nodes = {}
        if key == 'invincible' and not value and self.player and self.game and self.game.player_valid():
            self.player.write(VAR['invincible'], 0)
        if key in ('speed', 'rapid') and not value:
            self.restore_base(key)

    def all_off(self):
        for k in list(self.flags):
            self.set_flag(k, False)
        self.day = 'off'
        self.log('已关闭全部功能')

    def restore_base(self, key):
        p = self.player
        if not p or not self.game.player_valid():
            return
        names = ('movespeed', 'mspd') if key == 'speed' else ('swing_duration', 'swing_maxcool', 'gatherswing_duration', 'gatherswing_maxcool')
        for n in names:
            if n in self.base and self.base[n] > 0:
                p.write(VAR[n], self.base[n])
        self._mspd_target = 0.0
        if key == 'rapid':
            self._rapid_targets = {}

    def disconnect(self):
        if self.game:
            try:
                self.game.close()
            except Exception:
                pass
        self.game, self.player, self.items = None, None, None
        self.lock_snapshot = None
        self._lock_slots = None
        self._totals = None
        self._tot_warm_game = None
        self.base = {}
        self._gr_prev = None

    def stop(self):
        self.running = False
        if self.player:
            try:
                self.restore_base('speed')
                self.restore_base('rapid')
            except Exception:
                pass
        self.disconnect()

    # ---- commands from GUI ----
    def handle_commands(self):
        while True:
            try:
                cmd = self.cmd_q.get_nowait()
            except queue.Empty:
                return
            op = cmd[0]
            try:
                self.do_command(op, cmd[1:])
            except GameError as e:
                self.log('错误: %s' % e)
            except Exception as e:
                self.log('错误: %s' % e)

    def need_items(self):
        if self.game is None:
            raise GameError('尚未连接游戏')
        if self.items is None:
            self.items = Items(self.game)
        return self.items

    def do_command(self, op, args):
        if op == 'connect':
            self.disconnect()
            self._last_connect_try = 0
        elif op == 'set_level':
            n = int(args[0])
            p = self.player
            if not p:
                raise GameError('未找到玩家')
            p.write(VAR['level'], n)
            self.game.global_scope().write(VAR['PLAYERLEVEL'], n)
            self.log('等级已设为 %d' % n)
        elif op == 'set_count':
            idx, n = int(args[0]), int(args[1])
            it = self.need_items()
            old = it.stack(idx)
            iid = it.ids[idx] if 0 <= idx < it.count else -1
            it.set_stack(idx, n)
            # keep TOTAL_OWNED in step: the crafting screen and the "have/need" numbers read it, not ITEMSTACKS
            if iid >= 0 and n != old:
                self._queue_total_bump(iid, n - old)
            if self.lock_snapshot is not None and iid >= 0:
                self.lock_snapshot[iid] = n
            self._gr_prev = None
            self.log('物品 [%d] %s 数量设为 %d' % (idx, args[2] if len(args) > 2 else '', n))
            self.cmd_q.put(('get_items',))
        elif op == 'add_item':
            iid, n = int(args[0]), int(args[1])
            it = self.need_items()
            it.refresh()
            was_owned = iid in it.id_to_idx
            old = it.stack(it.id_to_idx[iid]) if was_owned else 0
            ok, msg = it.add_item(iid, n)
            self.log(msg)
            self._gr_prev = None
            if ok:
                new = max(old, n) if was_owned else n
                delta = new - old
                if delta > 0:
                    self._queue_total_bump(iid, delta)
                if self.lock_snapshot is not None:
                    self.lock_snapshot[iid] = new          # so the lock does not pull the new count back down
                self.last_added = None if was_owned else (iid, it.count - 1, delta)
                self.cmd_q.put(('get_items',))
        elif op == 'undo_add':
            it = self.need_items()
            it.refresh()
            n = it.count - 1
            if self.last_added is None or self.last_added[1] != n or it.ids[n] != self.last_added[0]:
                raise GameError('最后一次添加的物品已不在列表末尾（游戏可能又新增了物品），无法撤销，请在游戏里丢弃它')
            iid = self.last_added[0]
            delta = self.last_added[2] if len(self.last_added) > 2 else 0
            if not it.remove_last():
                raise GameError('撤销失败：物品列表为空')
            if delta:
                self._queue_total_bump(iid, -delta)
            if self.lock_snapshot is not None:
                self.lock_snapshot.pop(iid, None)
            self.last_added = None
            self._gr_prev = None
            self.log('已撤销添加物品 %d（索引 %d）' % (iid, n))
            self.cmd_q.put(('get_items',))
        elif op == 'get_items':
            it = self.need_items()
            it.refresh()
            stacks = it.all_stacks()
            self.status_q.put(('items', (list(zip(range(it.count), it.ids, stacks)), it.count, it.headers()[1][1])))
        elif op == 'set_day':
            self.day = args[0]
        elif op == 'set_speed_mult':
            self.speed_mult = max(0.1, float(args[0]))
            self.cfg['speed_mult'] = self.speed_mult
        elif op == 'set_rapid_mult':
            self.rapid_mult = max(0.1, float(args[0]))
            self.cfg['rapid_mult'] = self.rapid_mult
        elif op == 'set_gather_mult':
            self.gather_mult = min(100.0, max(1.0, float(args[0])))
            self.cfg['gather_mult'] = self.gather_mult
        elif op == 'set_cooldown_mult':
            self.cooldown_mult = min(100.0, max(1.0, float(args[0])))
            self.cfg['cooldown_mult'] = self.cooldown_mult
        elif op == 'set_hp_lock_value':
            self.hp_lock_value = max(0, int(args[0]))
            self.cfg['hp_lock_value'] = self.hp_lock_value
        elif op == 'flag':
            self.set_flag(args[0], bool(args[1]))
        elif op == 'all_off':
            self.all_off()

    # ---- main loop ----
    def run(self):
        while self.running:
            t0 = time.time()
            try:
                self.handle_commands()
                self.tick()
            except GameError as e:
                self.log(str(e))
                self.disconnect()
            except Exception as e:
                self.log('内部错误: %s' % e)
                self.log(traceback.format_exc().strip().splitlines()[-1])
                time.sleep(0.5)
            dt = TICK - (time.time() - t0)
            time.sleep(max(0.01, dt))
        self.disconnect()

    def tick(self):
        now = time.time()
        if self.game is None:
            if now - self._last_connect_try >= 3.0:
                self._last_connect_try = now
                try:
                    g = Game()
                    self.game = g
                    self.game.global_scope()
                    self.log('已连接 Crashlands.exe (pid %d)' % g.pid)
                    self.cmd_q.put(('get_items',))
                except GameError as e:
                    self.status_q.put(('status', {'connected': False, 'msg': str(e)}))
            return
        g = self.game
        if self.player is None or not g.player_valid():
            if now - getattr(self, '_last_find', 0) < 2.0:
                return
            self._last_find = now
            self.player = g.find_player()
            if self.player is None:
                self.status_q.put(('status', {'connected': True, 'player': False, 'msg': '未找到玩家实例（是否在主菜单/加载中？）'}))
                return
            self.log('已找到玩家实例 (变量表 0x%x, %d 个变量)' % (self.player.base, len(self.player.index)))
            self._warm_totals()
            self.hp_max_seen = 0.0
            self.base = {}
            self.lock_snapshot = None
            self._lock_slots = None
            self._gr_prev = None
            if self.flags['item_lock'] or self.flags['item_gain']:
                self.lock_snapshot = {}
        p = self.player
        self.check_hotkeys()
        self.apply_features()
        if now - self._last_status >= 0.5:
            self._last_status = now
            hp = p.read_ptr(VAR['hp'])
            lvl = p.read_ptr(VAR['level'])
            ms = p.read_ptr(VAR['movespeed'])
            self.status_q.put(('status', {
                'connected': True, 'player': True, 'pid': g.pid,
                'hp': hp.value if hp and hp.kind == REAL else None,
                'level': lvl.value if lvl else None,
                'movespeed': ms.value if ms and ms.kind == REAL else None,
                'hp_lock': self.hp_lock_value or self.hp_max_seen,
                'flags': dict(self.flags), 'day': self.day,
                'gathering': bool(p.read_ptr(VAR['gathering']) is not None and p.read_ptr(VAR['gathering']).value),
                'gr_bonus': self.gr_bonus,
                'cd_active': self.cd_active,
            }))

    def check_hotkeys(self):
        hk = self.cfg.get('hotkeys', {})
        actions = {'hp_lock': lambda: self.set_flag('hp_lock', not self.flags['hp_lock']),
                   'invincible': lambda: self.set_flag('invincible', not self.flags['invincible']),
                   'speed': lambda: self.set_flag('speed', not self.flags['speed']),
                   'rapid': lambda: self.set_flag('rapid', not self.flags['rapid']),
                   'gather_rate': lambda: self.set_flag('gather_rate', not self.flags['gather_rate']),
                   'cooldown': lambda: self.set_flag('cooldown', not self.flags['cooldown']),
                   'item_lock': lambda: self.set_flag('item_lock', not self.flags['item_lock']),
                   'item_gain': lambda: self.set_flag('item_gain', not self.flags['item_gain']),
                   'day': self.cycle_day, 'all_off': self.all_off}
        for name, act in actions.items():
            vk = vk_of(hk.get(name))
            if not vk:
                continue
            down = key_down(vk)
            was = self._keys.get(name, False)
            self._keys[name] = down
            if down and not was:
                try:
                    act()
                except Exception as e:
                    self.log('快捷键 %s 失败: %s' % (name, e))

    def _capture_base(self, names):
        """Remember the game's own value of each variable, but only once it has been identical on two consecutive ticks."""
        for n in names:
            r = self.player.read_ptr(VAR[n])
            if r is None or r.kind != REAL or r.value <= 0:
                self._prev.pop(n, None)
                continue
            if self._prev.get(n) == r.value:
                self.base[n] = r.value
            self._prev[n] = r.value

    def cycle_day(self):
        self.day = {'off': 'day', 'day': 'night', 'night': 'off'}[self.day]
        self.log('昼夜: %s' % {'off': '正常', 'day': '永昼', 'night': '永夜'}[self.day])

    def apply_features(self):
        g, p = self.game, self.player
        V = VAR
        # --- capture baselines while features are off (stable values only, ≥0.3 s after switching off) ---
        now = time.time()
        if not self.flags['speed'] and now - self._off_since.get('speed', 0) > 0.3:
            self._capture_base(('movespeed', 'mspd'))
        if not self.flags['rapid'] and now - self._off_since.get('rapid', 0) > 0.3:
            self._capture_base(('swing_duration', 'swing_maxcool', 'gatherswing_duration', 'gatherswing_maxcool'))
        # --- HP lock ---
        hp = p.read_ptr(V['hp'])
        if hp and hp.kind == REAL:
            if hp.value > self.hp_max_seen:
                self.hp_max_seen = hp.value
            if self.flags['hp_lock']:
                target = float(max(self.hp_lock_value, self.hp_max_seen))
                if hp.value < target - 0.5:
                    p.write(V['hp'], target)
        if self.flags['invincible']:
            inv = p.read_ptr(V['invincible'])
            if inv is None or not inv.value:
                p.write(V['invincible'], 1)
        # --- speed: movespeed = base*mult every tick. mspd (per-frame speed) is derived from movespeed by the game;
        #     only compensate if the game clearly does NOT derive it (ratio deviates > 5% from movespeed/60). ---
        if self.flags['speed'] and 'movespeed' in self.base:
            m = self.speed_mult
            ms = p.read_ptr(V['movespeed'])
            want = self.base['movespeed'] * m
            if ms is None or abs(ms.value - want) > 0.01:
                p.write(V['movespeed'], want)
            r = p.read_ptr(V['mspd'])
            if r and r.kind == REAL and r.value > 0 and ms and abs(r.value * 60.0 / ms.value - 1.0) > 0.05:
                if abs(r.value - self._mspd_target) > 1e-6:
                    self._mspd_target = r.value * m
                    p.write(V['mspd'], self._mspd_target)
        # --- rapid attack/gather: keep durations at base/mult; follow base changes from weapon swaps ---
        if self.flags['rapid']:
            m = self.rapid_mult
            for n in ('swing_duration', 'swing_maxcool', 'gatherswing_duration', 'gatherswing_maxcool'):
                r = p.read_ptr(V[n])
                if r is None or r.kind != REAL:
                    continue
                base = self.base.get(n, r.value)
                target = self._rapid_targets.get(n, base / m)
                if r.value > target * 1.5:        # game reset to a (possibly new) base
                    base = r.value
                    self.base[n] = base
                    target = base / m
                self._rapid_targets[n] = target
                if abs(r.value - target) > 1e-6:
                    p.write(V[n], target)
        # --- day/night & spawn toggles (globals, enforced while on, cleared when off) ---
        G = g.global_scope()
        wanted = {'PERPETUAL_DAY': self.day == 'day', 'PERPETUAL_NIGHT': self.day == 'night'}
        wanted.update({varname: self.flags[key] for key, _, varname in SPAWN_LABELS})
        for varname, want in wanted.items():
            cur = G.read_ptr(V[varname])
            if cur is not None and bool(cur.value) != want:
                G.write(V[varname], 1 if want else 0)
        # --- item lock ---
        if self.flags['item_lock'] or self.flags['item_gain']:
            self.apply_item_lock()
        # --- gather rate: items gained while gathering are topped up to mult x ---
        if self.flags['gather_rate']:
            self.apply_gather_rate()
        # --- equipment cooldowns run mult x faster ---
        if self.flags['cooldown'] and self.cooldown_mult > 1.0:
            self.apply_cooldown()

    def apply_cooldown(self):
        """Every tick the countdown of each item in ITEMS_COOLING is lowered by an extra (mult-1)*TICK seconds on
        top of the game's own per-frame decrement, so the cooldown ends after 1/mult of the time. The countdown
        is the value of a hash-map node {INT32 item id -> REAL seconds} that the game frees after the cooldown;
        a node is first looked up among the addresses seen before (same slab is reused -> instant), otherwise
        heap-scanned in a helper thread. Whatever time the lookup took is subtracted afterwards (catch-up), so the
        cooldown always ends after 1/mult of its length."""
        g = self.game
        ids = g.list_ints(VAR['ITEMS_COOLING'])
        nodes = self._cd_nodes
        now = time.time()
        for iid in list(nodes):
            if iid not in ids:
                del nodes[iid]
        for iid in list(self._cd_since):
            if iid not in ids:
                del self._cd_since[iid]
        extra = (self.cooldown_mult - 1.0) * TICK
        active = 0
        for iid in ids:
            since = self._cd_since.setdefault(iid, now)
            addr = nodes.get(iid)
            if not addr or not cooldown_node_valid(g.proc, addr, iid):
                nodes.pop(iid, None)
                # instant path: a node address seen before that now holds this item's countdown
                for h in self._cd_hints:
                    if h != addr and cooldown_node_valid(g.proc, h, iid):
                        addr = nodes[iid] = h
                        self.log('冷却计时器（物品 %d）复用已知节点 0x%x' % (iid, h))
                        break
            if not addr or not cooldown_node_valid(g.proc, addr, iid):
                with self._cd_lock:
                    busy = iid in self._cd_scanning
                    if not busy:
                        self._cd_scanning.add(iid)
                if not busy:
                    threading.Thread(target=self._scan_cooldown, args=(iid,), daemon=True).start()
                continue
            b = g.proc.read(addr + 16, 8)
            if not b or len(b) < 8:
                continue
            v = struct.unpack('<d', b)[0]
            if v > 0.0:
                # catch-up for the time the game ran at 1x while the node was being located
                catchup = (now - since) * (self.cooldown_mult - 1.0) if iid not in self._cd_caught else extra
                self._cd_caught.add(iid)
                v -= catchup
                g.proc.write(addr + 16, struct.pack('<d', v if v > 0.0 else 0.0))
            active += 1
        for iid in list(self._cd_caught):
            if iid not in ids:
                self._cd_caught.discard(iid)
        self.cd_active = active

    def _scan_cooldown(self, iid):
        try:
            g = self.game
            hints = list(self._cd_hints)
            t = time.time()
            addr = find_cooldown_node(g.proc, iid, hints=hints) if g else 0
            with self._cd_lock:
                self._cd_scanning.discard(iid)
            if addr:
                if addr not in self._cd_hints:
                    self._cd_hints.append(addr)
                    del self._cd_hints[:-8]
                if g is self.game and self.flags['cooldown'] and cooldown_node_valid(g.proc, addr, iid):
                    self._cd_nodes[iid] = addr
                    self.log('已定位物品 %d 的冷却计时器 (0x%x，%.2f 秒)，冷却加速生效' % (iid, addr, time.time() - t))
            else:
                self.log('未找到物品 %d 的冷却计时器（%.2f 秒）' % (iid, time.time() - t))
        except Exception as e:
            with self._cd_lock:
                self._cd_scanning.discard(iid)
            self.log('冷却计时器搜索失败: %s' % e)

    def apply_item_lock(self):
        """Keep every stackable item at (at least) the count it had when the lock was switched on.
        The snapshot is keyed by item id, not list index: when the game consumes the last piece of a stack it
        DELETES the entry (all later entries shift down), which an index-based snapshot cannot follow.
        Equipment (several entries with the same id, stack 1 each) is left alone except for new single
        instances; a deleted single-entry item is re-added with append_item()."""
        g = self.game
        it = self.need_items()
        hdr = g.list_by_index(g.global_scope().handle(VAR['ITEMSTACKS']))
        if hdr and hdr[0] != it.count:
            it.refresh()
        ids, stacks, data = it.ids, it.all_stacks(), it.all_data()
        inv = it.inventory()
        snap = self.lock_snapshot
        if snap is None:
            self.lock_snapshot = snap = {}
        multiplicity = {}
        for iid in ids:
            if iid >= 0:
                multiplicity[iid] = multiplicity.get(iid, 0) + 1
        # lock ids that appeared after the lock was switched on (picked up / crafted)
        for i, iid in enumerate(ids):
            if iid >= 0 and iid not in snap and multiplicity[iid] == 1:
                snap[iid] = stacks[i]
        present = {}
        for i, iid in enumerate(ids):
            if iid >= 0:
                present.setdefault(iid, []).append(i)
        slots_of = self._lock_slots
        if slots_of is None:
            self._lock_slots = slots_of = {}
        for i, iid in enumerate(ids):
            if iid >= 0 and len(present[iid]) == 1:
                slots_of[iid] = [s for s, v in enumerate(inv) if v == i]
        restored, readded, failed = [], [], []
        for iid, want in list(snap.items()):
            if want <= 0:
                continue
            idxs = present.get(iid)
            if not idxs:
                # deleted by the game: put it back, preferably into the slot it was shown in before
                amount = want * 2 if self.flags['item_gain'] else want
                new_idx, msg = it.append_item(iid, amount, 0.0, prefer_slots=slots_of.get(iid, []))
                if new_idx >= 0:
                    readded.append('%s×%d' % (iid, amount))
                    self._queue_total_bump(iid, amount)   # the game also lowered TOTAL_OWNED (or removed its entry)
                    if self.lock_snapshot is not None:
                        self.lock_snapshot[iid] = amount
                    it.refresh()
                    ids, stacks, data = it.ids, it.all_stacks(), it.all_data()
                    inv = it.inventory()
                    present = {}
                    for i, x in enumerate(ids):
                        if x >= 0:
                            present.setdefault(x, []).append(i)
                else:
                    failed.append('%s (%s)' % (iid, msg))
                continue
            if len(idxs) > 1:
                continue                              # equipment: one entry per instance, nothing to lock
            i = idxs[0]
            if stacks[i] < want:
                d = want - stacks[i]                  # amount the game just took away
                if self.flags['item_gain']:
                    # 资源不减反增: spending d makes the stack grow by d instead of shrinking,
                    # so the net change is +d.  TOTAL_OWNED dropped by d when the game consumed;
                    # adding 2d keeps it in step with the new stack (the crafting screen reads it).
                    new = want + d
                    it.set_stack(i, new)
                    snap[iid] = new                   # the new, higher baseline (so it never falls back)
                    restored.append('%s %d→%d' % (iid, stacks[i], new))
                    self._queue_total_bump(iid, 2 * d)
                else:
                    it.set_stack(i, want)
                    restored.append('%s %d→%d' % (iid, stacks[i], want))
                    self._queue_total_bump(iid, d)    # restore TOTAL_OWNED too (the crafting screen reads it)
        if restored or readded or failed:
            self.log('数量锁定: 恢复 %s%s%s' % (', '.join(restored + readded) or '无',
                                            ('；失败 ' + ', '.join(failed)) if failed else '', ''))

    def _warm_totals(self):
        """Pre-scan the heap for the TOTAL_OWNED map right after the player is found. The first
        ItemTotals.find() walks the heap (~1 s); doing it lazily would delay the first gather bonus by up to
        one hit, and the "+item (N)" toast of the first hits would still show the bonus-less total."""
        g = self.game
        if g is None or self._tot_warm_game is g:
            return
        self._tot_warm_game = g

        def work():
            try:
                with self._tot_lock:
                    t = self._totals
                    if t is None or t.g is not g:
                        t = self._totals = ItemTotals(g)
                iid = 0
                for _ in range(40):              # the item list is fetched right after connecting; give it a moment
                    if self.game is not g:
                        return
                    it = self.items
                    if it is not None and it.ids:
                        for x in it.ids:
                            if x and x > 0:
                                iid = x
                                break
                        if iid:
                            break
                    time.sleep(0.2)
                if iid:
                    t.find(iid)                  # scans once, caches the whole node slab (all item ids)
            except Exception as e:
                self.log_file('预扫描累计获得数失败: %s' % e)

        threading.Thread(target=work, daemon=True).start()

    def _queue_total_bump(self, item_id, delta):
        """Add delta to TOTAL_OWNED (the game's "total ever obtained" map, which the craft screen and the
        "+item (N)" toast read). Fast path: when the map was pre-scanned the node is cached, so write right
        away in the tick and the very next toast already includes the bonus. Only when the node is not
        cached fall back to the background thread (its heap search can take ~1 s)."""
        g = self.game
        t = self._totals
        if g is not None and t is not None and t.g is g and item_id in t.nodes:
            try:
                with self._tot_lock:
                    if t.bump(item_id, delta):
                        return
            except Exception as e:
                self.log_file('同步累计获得数失败: %s' % e)
        self._tot_q.put((item_id, delta))
        if self._tot_thread is None or not self._tot_thread.is_alive():
            self._tot_thread = threading.Thread(target=self._total_worker, daemon=True)
            self._tot_thread.start()

    def _total_worker(self):
        while self.running:
            try:
                item_id, delta = self._tot_q.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                g = self.game
                if g is None:
                    continue
                t = self._totals
                if t is None or t.g is not g:
                    with self._tot_lock:
                        t = self._totals
                        if t is None or t.g is not g:
                            t = self._totals = ItemTotals(g)
                if item_id not in t.nodes:
                    t.find(item_id)              # slow scan, done here so the feature loop keeps running
                with self._tot_lock:
                    t.bump(item_id, delta)
            except Exception as e:
                self.log_file('同步累计获得数失败: %s' % e)

    def apply_gather_rate(self):
        """The game has no yield variable we could set, so the bonus is applied from outside: the stack list is
        polled every tick; any increase seen while the player is gathering (or within a second afterwards, the last
        hit may land as the swing ends) is topped up by (mult - 1) x increase."""
        g, p = self.game, self.player
        it = self.need_items()
        m = self.gather_mult
        gr = p.read_ptr(VAR['gathering'])
        active = gr is not None and gr.value not in (0.0, -4.0) and gr.value is not False
        now = time.time()
        if active:
            if now - self._gr_last_active > 1.0:
                gt = p.read_ptr(VAR['gathertarget'])
                self.log('检测到采集 (目标 %s)' % (int(gt.value) if gt and gt.kind == REAL else '?'))
            self._gr_last_active = now
        hdr = g.list_by_index(g.global_scope().handle(VAR['ITEMSTACKS']))
        if hdr and hdr[0] != it.count:
            it.refresh()
        stacks = it.all_stacks()
        ids = it.ids
        prev, prev_ids = self._gr_prev, self._gr_ids
        self._gr_prev, self._gr_ids = dict(enumerate(stacks)), list(ids)
        if prev is None:
            return
        in_window = active or (now - self._gr_last_active) < 1.0
        if not in_window:
            return
        same_prefix = prev_ids is not None and prev_ids[:len(prev)] == ids[:len(prev)]
        bonus = 0
        gained = []
        for i, s in enumerate(stacks):
            if i >= len(ids) or ids[i] < 0:
                continue                                   # the game's placeholder rows (id -1) are not items
            if i < len(prev):
                d = s - prev[i] if same_prefix else 0        # index shifted (list rewritten) -> not a gain
            else:
                d = s                                      # entry appended during the gather counts as gained
            if d <= 0:
                continue
            extra = d * (m - 1.0) + self._gr_frac
            n = int(extra)
            self._gr_frac = extra - n
            if n > 0:
                new = s + n
                it.set_stack(i, new)
                stacks[i] = new
                self._gr_prev[i] = new
                if self.lock_snapshot is not None and ids[i] in self.lock_snapshot:
                    self.lock_snapshot[ids[i]] = max(self.lock_snapshot[ids[i]], new)
                # keep the game's "total ever obtained" count in step with the bonus, so the "+item (N)"
                # toast counts the earlier bonuses too (the toast of the current hit is a snapshot taken
                # before this write, so it lags behind by one hit — see README). Done in the background:
                # the first heap search for a node takes up to a second.
                self._queue_total_bump(ids[i], n)
                bonus += n
                gained.append('%d×物品%d' % (n, ids[i] if i < len(ids) else -1))
        if bonus:
            self.gr_bonus += bonus
            self.log('采集加成 +%d 件 (%s)，倍率 %.1f，累计 %d' % (bonus, ', '.join(gained), m, self.gr_bonus))


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(APP_TITLE)
        self.cfg = load_cfg()
        self.names = load_names()
        self.log_q, self.status_q, self.cmd_q = queue.Queue(), queue.Queue(), queue.Queue()
        self.worker = Worker(self.log_q, self.status_q, self.cmd_q, self.cfg)
        self.worker.start()
        self.item_rows = {}
        self.owned = {}
        self.vars = {}
        self._building = False
        self.build_ui()
        if self.cfg.get('geometry'):
            try:
                self.geometry(self.cfg['geometry'])
            except Exception:
                pass
        self.attributes('-topmost', bool(self.cfg.get('topmost')))
        self.protocol('WM_DELETE_WINDOW', self.on_close)
        self.after(100, self.poll)
        self.log('修改器已启动。请先运行游戏并读档，修改器会自动连接。')
        self.cmd_q.put(('get_items',))
        self._welcome = None
        if not os.environ.get('CL_NO_WELCOME'):
            self.after(250, self.show_welcome)

    # ---------------- UI ----------------
    def build_ui(self):
        self.option_add('*Font', ('Microsoft YaHei UI', 10))
        style = ttk.Style(self)
        try:
            style.theme_use('vista')
        except Exception:
            pass
        top = ttk.Frame(self, padding=(8, 6))
        top.pack(fill='x')
        self.status_var = tk.StringVar(value='● 未连接 — 等待游戏启动…')
        ttk.Label(top, textvariable=self.status_var, foreground='#0a0').pack(side='left')
        ttk.Button(top, text='重新连接', command=lambda: self.cmd_q.put(('connect',))).pack(side='right')
        self.topmost_var = tk.BooleanVar(value=bool(self.cfg.get('topmost')))
        ttk.Checkbutton(top, text='窗口置顶', variable=self.topmost_var, command=self.toggle_topmost).pack(side='right', padx=6)

        body = ttk.Frame(self, padding=(8, 0))
        body.pack(fill='both', expand=True)
        left = ttk.LabelFrame(body, text=' 功能 (快捷键全局有效) ', padding=8)
        left.pack(side='left', fill='y', padx=(0, 8))
        right = ttk.LabelFrame(body, text=' 物品编辑器 ', padding=(8, 8, 0, 8))   # no right padding: the list's scrollbar sits flush with the edge
        right.pack(side='left', fill='both', expand=True)

        hk = self.cfg['hotkeys']
        for key, label, hkey in FEATURE_LABELS:
            var = tk.BooleanVar(value=False)
            self.vars[key] = var
            row = ttk.Frame(left)
            row.pack(fill='x', pady=2)
            ttk.Checkbutton(row, text=label, variable=var, command=lambda k=key: self.cmd_q.put(('flag', k, self.vars[k].get()))).pack(side='left')
            ttk.Label(row, text=hk.get(hkey, ''), foreground='#555', width=5, anchor='e').pack(side='right')
            if key == 'speed':
                self.speed_var = tk.DoubleVar(value=self.cfg['speed_mult'])
                sp = ttk.Spinbox(row, from_=1.0, to=10.0, increment=0.5, width=5, textvariable=self.speed_var)
                sp.pack(side='right', padx=2)
                sp.configure(command=lambda: self.cmd_q.put(('set_speed_mult', self.speed_var.get())))
                self.speed_var.trace_add('write', lambda *a: self.cmd_q.put(('set_speed_mult', self.speed_var.get())))
                ttk.Label(row, text='×').pack(side='right')
            if key == 'rapid':
                self.rapid_var = tk.DoubleVar(value=self.cfg['rapid_mult'])
                sp = ttk.Spinbox(row, from_=1.0, to=10.0, increment=1.0, width=5, textvariable=self.rapid_var)
                sp.pack(side='right', padx=2)
                self.rapid_var.trace_add('write', lambda *a: self.cmd_q.put(('set_rapid_mult', self.rapid_var.get())))
                ttk.Label(row, text='倍速').pack(side='right')
            if key == 'gather_rate':
                self.gather_var = tk.DoubleVar(value=self.cfg['gather_mult'])
                sp = ttk.Spinbox(row, from_=1.0, to=10.0, increment=0.5, width=5, textvariable=self.gather_var)
                sp.pack(side='right', padx=2)
                self.gather_var.trace_add('write', lambda *a: self.cmd_q.put(('set_gather_mult', self.gather_var.get())))
                ttk.Label(row, text='×').pack(side='right')
            if key == 'cooldown':
                self.cooldown_var = tk.DoubleVar(value=self.cfg['cooldown_mult'])
                sp = ttk.Spinbox(row, from_=1.0, to=100.0, increment=1.0, width=5, textvariable=self.cooldown_var)
                sp.pack(side='right', padx=2)
                self.cooldown_var.trace_add('write', lambda *a: self.cmd_q.put(('set_cooldown_mult', self.cooldown_var.get())))
                ttk.Label(row, text='×').pack(side='right')

        # HP lock value
        row = ttk.Frame(left)
        row.pack(fill='x', pady=2)
        ttk.Label(row, text='锁血数值 (0 = 自动取最大生命)').pack(side='left')
        self.hplVar = tk.IntVar(value=int(self.cfg.get('hp_lock_value', 0)))
        ttk.Entry(row, textvariable=self.hplVar, width=9).pack(side='right')
        self.hplVar.trace_add('write', lambda *a: self.cmd_q.put(('set_hp_lock_value', self.hplVar.get() if str(self.hplVar.get()) else 0)))

        # day / night
        row = ttk.Frame(left)
        row.pack(fill='x', pady=(8, 2))
        ttk.Label(row, text='昼夜循环 [F5]:').pack(side='left')
        self.day_var = tk.StringVar(value='off')
        for text, val in (('正常', 'off'), ('永昼', 'day'), ('永夜', 'night')):
            ttk.Radiobutton(row, text=text, value=val, variable=self.day_var, command=lambda: self.cmd_q.put(('set_day', self.day_var.get()))).pack(side='left', padx=2)
        for key, label, _ in SPAWN_LABELS:
            var = tk.BooleanVar(value=False)
            self.vars[key] = var
            ttk.Checkbutton(left, text=label, variable=var, command=lambda k=key: self.cmd_q.put(('flag', k, self.vars[k].get()))).pack(anchor='w', pady=1)

        # level
        row = ttk.Frame(left)
        row.pack(fill='x', pady=(8, 2))
        ttk.Label(row, text='等级设置:').pack(side='left')
        self.level_var = tk.IntVar(value=1)
        self.level_spin = ttk.Spinbox(row, from_=1, to=99, textvariable=self.level_var, width=5)
        self.level_spin.pack(side='left', padx=4)
        ttk.Button(row, text='设置等级', command=lambda: self.cmd_q.put(('set_level', self.level_var.get()))).pack(side='left')
        ttk.Button(left, text='全部关闭 [F8]', command=lambda: self.cmd_q.put(('all_off',))).pack(fill='x', pady=(10, 2))
        self.info_var = tk.StringVar(value='')
        ttk.Label(left, textvariable=self.info_var, foreground='#036').pack(anchor='w', pady=(6, 0))
        ttk.Label(left, text='快捷键可在 config.json 中修改\n(设置 → 修改 hotkeys 后重启)', foreground='#777', justify='left').pack(anchor='w', pady=(8, 0))

        # ---- item editor ----
        bar = ttk.Frame(right)
        bar.pack(fill='x', padx=(0, 8))
        ttk.Label(bar, text='搜索:').pack(side='left')
        self.search_var = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.search_var, width=24)
        e.pack(side='left', padx=4)
        self.search_var.trace_add('write', lambda *a: self.refresh_tree())
        self.owned_only = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='仅显示已拥有', variable=self.owned_only, command=self.refresh_tree).pack(side='left', padx=4)
        ttk.Button(bar, text='刷新', command=lambda: self.cmd_q.put(('get_items',))).pack(side='right')

        cols = ('name', 'id', 'count')
        listf = ttk.Frame(right)
        listf.pack(fill='both', expand=True, pady=4)
        # scrollbar first, so it gets the right edge; the tree takes what is left of the row
        vsb = ttk.Scrollbar(listf, orient='vertical')
        self.tree = ttk.Treeview(listf, columns=cols, show='headings', height=18, yscrollcommand=vsb.set)
        vsb.configure(command=self.tree.yview)
        vsb.pack(side='right', fill='y')
        for c, w, t in (('name', 230, '名称'), ('id', 60, 'ID'), ('count', 70, '数量')):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor='w' if c == 'name' else 'center', stretch=c == 'name')
        self.tree.pack(side='left', fill='both', expand=True)
        self.tree.bind('<<TreeviewSelect>>', self.on_select)
        self.tree.bind('<Double-1>', self.on_double)

        self.desc_var = tk.StringVar(value='选择物品查看说明；双击填入当前数量。')
        self.desc_lbl = ttk.Label(right, textvariable=self.desc_var, wraplength=440, foreground='#444', justify='left')
        self.desc_lbl.pack(fill='x', padx=(0, 8))
        self.desc_lbl.bind('<Configure>', lambda e: self.desc_lbl.configure(wraplength=max(200, e.width)))

        row = ttk.Frame(right)
        row.pack(fill='x', pady=4, padx=(0, 8))
        ttk.Label(row, text='数量:').pack(side='left')
        self.count_var = tk.StringVar(value='99')
        ttk.Entry(row, textvariable=self.count_var, width=8).pack(side='left', padx=4)
        ttk.Button(row, text='设置数量', command=self.set_count).pack(side='left', padx=4)
        ttk.Button(row, text='添加物品 (未拥有时)', command=self.add_item).pack(side='left', padx=4)
        ttk.Button(row, text='撤销添加', command=lambda: self.cmd_q.put(('undo_add',))).pack(side='left', padx=4)
        self.selected = None

        # ---- log ----
        logf = ttk.LabelFrame(self, text=' 日志 ', padding=(6, 2))
        logf.pack(fill='both', expand=False, padx=8, pady=(4, 6))
        self.log_text = tk.Text(logf, height=7, wrap='word', state='disabled', font=('Microsoft YaHei UI', 9))
        self.log_text.pack(fill='both', expand=True)

    def toggle_topmost(self):
        self.cfg['topmost'] = bool(self.topmost_var.get())
        self.attributes('-topmost', self.cfg['topmost'])

    # ---- item editor ----
    def refresh_tree(self):
        if self._building:
            return
        q = self.search_var.get().strip().lower()
        owned_only = self.owned_only.get()
        self._building = True
        try:
            self.tree.delete(*self.tree.get_children())
            ids = set(self.owned) | set(range(0, max(self.names) + 1)) if not owned_only else set(self.owned)
            rows = []
            for iid in sorted(ids):
                info = self.names.get(iid, {})
                zh, en = info.get('zh') or info.get('en', ''), info.get('en', '')
                cnt = self.owned[iid][1] if iid in self.owned else None
                if owned_only and cnt is None:
                    continue
                if q and q not in zh.lower() and q not in en.lower() and q != str(iid):
                    continue
                rows.append((iid, zh, en, cnt))
            for iid, zh, en, cnt in rows:
                label = zh if zh and zh != en else en
                if zh and en and zh != en:
                    label = '%s  (%s)' % (zh, en)
                self.tree.insert('', 'end', iid=str(iid), values=(label, str(iid), '无' if cnt is None else str(cnt)))
            self.item_rows = {r[0]: r for r in rows}
        finally:
            self._building = False

    def on_select(self, _evt):
        sel = self.tree.selection()
        if not sel:
            return
        iid = int(sel[0])
        self.selected = iid
        info = self.names.get(iid, {})
        self.desc_var.set('%s  [ID %d]%s%s' % (info.get('zh') or info.get('en', '?'), iid, '  —  ' if info.get('desc_zh') else '', info.get('desc_zh') or info.get('desc_en', '')))
        self.count_var.set(str(self.owned[iid][1]) if iid in self.owned else '99')

    def on_double(self, _evt):
        """Double-click: put the item's CURRENT count back into the 数量 box (after the game changed it)."""
        sel = self.tree.selection()
        if sel and int(sel[0]) in self.owned:
            self.count_var.set(str(self.owned[int(sel[0])][1]))

    def _count(self):
        try:
            return max(0, int(self.count_var.get()))
        except ValueError:
            messagebox.showwarning('提示', '数量必须是整数')
            return None

    def set_count(self):
        if self.selected is None:
            return messagebox.showinfo('提示', '请先在列表中选择物品')
        n = self._count()
        if n is None:
            return
        if self.selected not in self.owned:
            return messagebox.showinfo('提示', '该物品尚未拥有，请用「添加物品」')
        idx = self.owned[self.selected][0]
        name = (self.names.get(self.selected, {}).get('zh') or str(self.selected))
        self.cmd_q.put(('set_count', idx, n, name))

    def add_item(self):
        if self.selected is None:
            return messagebox.showinfo('提示', '请先在列表中选择物品')
        n = self._count()
        if n is None:
            return
        self.cmd_q.put(('add_item', self.selected, n))

    # ---- polling ----
    def poll(self):
        try:
            while True:
                kind, payload = self.status_q.get_nowait()
                if kind == 'status':
                    self.update_status(payload)
                elif kind == 'items':
                    self.update_items(*payload)  # payload = (triples, count, capacity)
        except queue.Empty:
            pass
        try:
            n = 0
            while n < 50:
                ts, msg = self.log_q.get_nowait()
                self.append_log(time.strftime('%H:%M:%S', time.localtime(ts)), msg)
                n += 1
        except queue.Empty:
            pass
        self.after(100, self.poll)

    def log(self, msg):
        self.append_log(time.strftime('%H:%M:%S'), msg)

    def append_log(self, ts, msg):
        t = self.log_text
        t.configure(state='normal')
        t.insert('end', '[%s] %s\n' % (ts, msg))
        if int(t.index('end-1c').split('.')[0]) > 300:
            t.delete('1.0', '2.0')
        t.see('end')
        t.configure(state='disabled')

    def update_status(self, st):
        if not st.get('connected'):
            self.status_var.set('● 未连接 — %s' % st.get('msg', ''))
            self.info_var.set('')
            return
        if not st.get('player'):
            self.status_var.set('● 已连接 (pid %d) — %s' % (st.get('pid', 0), st.get('msg', '')))
            return
        self.status_var.set('● 已连接 Crashlands.exe (pid %d)  —  运行中' % st.get('pid', 0))
        hp = st.get('hp')
        info = '生命: %s / 锁定 %s    等级: %s    移速: %s' % (
            '' if hp is None else '%d' % hp, '' if not st.get('hp_lock') else '%d' % st['hp_lock'],
            st.get('level', ''), '' if st.get('movespeed') is None else '%.1f' % st['movespeed'])
        if st.get('flags', {}).get('gather_rate'):
            info += '\n采集: %s    采集加成累计: +%d 件' % ('进行中' if st.get('gathering') else '未采集', st.get('gr_bonus', 0))
        if st.get('flags', {}).get('cooldown'):
            info += '\n冷却加速: %s' % ('%d 件装备计时中' % st['cd_active'] if st.get('cd_active') else '等待装备使用…')
        self.info_var.set(info)
        for k, v in st.get('flags', {}).items():
            if k in self.vars and self.vars[k].get() != v:
                self.vars[k].set(v)
        if st.get('day') and self.day_var.get() != st['day']:
            self.day_var.set(st['day'])
        # keep the level spinbox on the real level unless the user is typing in it
        if st.get('level') and self.focus_get() is not self.level_spin:
            try:
                if int(self.level_var.get()) != int(st['level']):
                    self.level_var.set(int(st['level']))
            except (tk.TclError, ValueError):
                self.level_var.set(int(st['level']))

    def update_items(self, triples, count, capacity):
        # entries with a negative id are the game's own placeholders (an empty/tombstone row) - not editable items
        self.owned = {iid: (idx, cnt) for idx, iid, cnt in triples if iid >= 0}
        self.refresh_tree()

    # ---------------- welcome popup ----------------
    def show_welcome(self):
        """启动时弹出的欢迎 / 声明窗口（非阻塞；关闭后即可使用）。"""
        if self._welcome is not None:
            return
        dlg = tk.Toplevel(self)
        self._welcome = dlg
        dlg.title('欢迎使用')
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.configure(bg='#ffffff')

        banner = tk.Frame(dlg, bg='#223147')
        banner.pack(fill='x')
        tk.Label(banner, text='CRASHLANDS 修改器', font=('Microsoft YaHei UI', 17, 'bold'),
                 fg='#ffffff', bg='#223147').pack(anchor='w', padx=22, pady=(16, 0))
        tk.Label(banner, text='Steam 版  ·  %s  ·  免费分享' % APP_VERSION, font=('Microsoft YaHei UI', 9),
                 fg='#aebdd2', bg='#223147').pack(anchor='w', padx=22, pady=(3, 14))

        body = tk.Frame(dlg, bg='#ffffff')
        body.pack(fill='both', expand=True, padx=22, pady=14)

        warn = tk.Frame(body, bg='#fff4e6', highlightbackground='#e8a33d', highlightthickness=1)
        warn.pack(fill='x')
        tk.Label(warn, text='免费分享，禁止倒卖', font=('Microsoft YaHei UI', 14, 'bold'),
                 fg='#c0392b', bg='#fff4e6').pack(pady=(10, 2))
        tk.Label(warn, text='本软件永久免费。如果你是在闲鱼、淘宝等付费渠道买到的，\n说明有人拿免费的作品在倒卖——请立刻申请退款并举报卖家。',
                 font=('Microsoft YaHei UI', 9), fg='#7a5a2a', bg='#fff4e6', justify='center').pack(padx=14, pady=(0, 10))

        grid = tk.Frame(body, bg='#ffffff')
        grid.pack(fill='x', pady=(14, 0))
        grid.columnconfigure(1, weight=1)

        def add_row(r, label, value, copy_text=None):
            tk.Label(grid, text=label, font=('Microsoft YaHei UI', 10), fg='#666666',
                     bg='#ffffff', width=9, anchor='w').grid(row=r, column=0, sticky='w', pady=5)
            tk.Label(grid, text=value, font=('Microsoft YaHei UI', 11, 'bold'), fg='#1f2937',
                     bg='#ffffff', anchor='w').grid(row=r, column=1, sticky='w', pady=5)
            if copy_text is not None:
                btn = ttk.Button(grid, text='复制', width=5, command=lambda: self._copy_text(btn, copy_text))
                btn.grid(row=r, column=2, sticky='e', padx=(8, 0), pady=5)

        add_row(0, '作    者', AUTHOR)
        add_row(1, '小黑盒 ID', HEYBOX_ID, HEYBOX_ID)
        add_row(2, '更新交流群', GROUP_NO, GROUP_NO)

        def close(_event=None):
            try:
                dlg.grab_release()
            except Exception:
                pass
            self._welcome = None
            dlg.destroy()

        foot = tk.Frame(body, bg='#ffffff')
        foot.pack(fill='x', pady=(16, 0))
        tk.Label(foot, text='按 F1–F10 切换功能，F8 一键全部关闭', font=('Microsoft YaHei UI', 9),
                 fg='#888888', bg='#ffffff').pack(side='left')
        ttk.Button(foot, text='开始使用', width=10, command=close).pack(side='right')

        dlg.protocol('WM_DELETE_WINDOW', close)
        dlg.bind('<Return>', close)
        dlg.bind('<Escape>', close)

        try:
            self.update_idletasks()
            w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
            x = self.winfo_rootx() + max((self.winfo_width() - w) // 2, 0)
            y = self.winfo_rooty() + max((self.winfo_height() - h) // 2, 0)
            dlg.geometry('%dx%d+%d+%d' % (w, h, max(x, 0), max(y, 0)))
        except Exception:
            pass
        try:
            dlg.wait_visibility()
            dlg.grab_set()
        except tk.TclError:
            pass
        dlg.focus_force()

    def _copy_text(self, btn, text):
        try:
            self.clipboard_clear()
            self.clipboard_append(text)
            self.update()
        except Exception:
            pass
        try:
            btn.configure(text='已复制')
            btn.after(1200, lambda: btn.winfo_exists() and btn.configure(text='复制'))
        except Exception:
            pass

    def on_close(self):
        try:
            self.cfg['geometry'] = self.geometry()
            save_cfg(self.cfg)
        except Exception:
            pass
        self.worker.stop()
        self.after(50, self.destroy)


if __name__ == '__main__':
    if sys.platform == 'win32':
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    App().mainloop()
