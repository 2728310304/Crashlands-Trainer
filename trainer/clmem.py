"""clmem.py — Crashlands (GameMaker YYC, Steam build) memory layer for the trainer.

Self-contained: ctypes only (no numpy). All addresses are resolved dynamically from static
pointers inside Crashlands.exe plus heap scans, so nothing hard-codes this session's heap.

Layout facts (reverse engineered, see analysis/notes):
  RValue          = {int64/double value; int32 flags; int32 kind}  (16 bytes)
                    kind: 0 REAL, 1 STRING, 2 REF(struct/instance ptr), 5 UNDEFINED, 6 METHOD/asset,
                          7 INT32, 13 BOOL, 15 HANDLE(ds_list/ds_map/instance id)
  Variable table  = cap * {RValue* ptr; uint32 varId; uint32 varId+1}; slot = ((varId & (cap-1)) + 1) mod cap,
                    linear probing.  Allocation header {uint32 size; 0xDEADC0DE; 0xBAADB00B; 0} at table-0x18.
  CInstance       = {vtable; ...; +0x60 RValue object_index; +0x70 RValue instance id; +0xA0 {cap, used, mask, flags};
                    +0xB0 RValue** table}
  Global scope    = [exe+0x2695a18] -> object; [obj+0x50] -> global variable table (cap 8192)
  ds_list registry= [exe+0x247b730] -> CDS_List* array; index = handle & 0xffffffff;
                    handle format 0x02000001000000NN (ds list), 0x02000002.. ds map
  CDS_List        = {vtable(exe+0x1d7eff8); uint64 count; uint64 capacity; RValue* data}
"""
import ctypes
import struct
import sys
import time
from ctypes import wintypes

k32 = ctypes.WinDLL('kernel32', use_last_error=True)
psapi = ctypes.WinDLL('psapi', use_last_error=True)

PROCESS_QUERY_INFORMATION, PROCESS_VM_READ, PROCESS_VM_WRITE, PROCESS_VM_OPERATION = 0x400, 0x10, 0x20, 0x8
MEM_COMMIT, MEM_IMAGE = 0x1000, 0x1000000
PAGE_NOACCESS, PAGE_GUARD = 0x01, 0x100
PAGE_WRITABLE = 0x0CC  # READWRITE|WRITECOPY|EXECUTE_READWRITE|EXECUTE_WRITECOPY

k32.OpenProcess.restype = wintypes.HANDLE
k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
k32.VirtualQueryEx.restype = ctypes.c_size_t
k32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t]
k32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.WriteProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
k32.CloseHandle.argtypes = [wintypes.HANDLE]
psapi.EnumProcessModulesEx.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.HMODULE), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD), wintypes.DWORD]
psapi.GetModuleInformation.argtypes = [wintypes.HANDLE, wintypes.HMODULE, ctypes.c_void_p, wintypes.DWORD]
psapi.GetModuleBaseNameW.argtypes = [wintypes.HANDLE, wintypes.HMODULE, wintypes.LPWSTR, wintypes.DWORD]
k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE


class MEMORY_BASIC_INFORMATION(ctypes.Structure):
    _fields_ = [('BaseAddress', ctypes.c_void_p), ('AllocationBase', ctypes.c_void_p), ('AllocationProtect', wintypes.DWORD),
                ('PartitionId', wintypes.WORD), ('RegionSize', ctypes.c_size_t), ('State', wintypes.DWORD),
                ('Protect', wintypes.DWORD), ('Type', wintypes.DWORD)]


class MODULEINFO(ctypes.Structure):
    _fields_ = [('lpBaseOfDll', ctypes.c_void_p), ('SizeOfImage', wintypes.DWORD), ('EntryPoint', ctypes.c_void_p)]


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [('dwSize', wintypes.DWORD), ('cntUsage', wintypes.DWORD), ('th32ProcessID', wintypes.DWORD),
                ('th32DefaultHeapID', ctypes.c_size_t), ('th32ModuleID', wintypes.DWORD), ('cntThreads', wintypes.DWORD),
                ('th32ParentProcessID', wintypes.DWORD), ('pcPriClassBase', wintypes.LONG), ('dwFlags', wintypes.DWORD),
                ('szExeFile', wintypes.WCHAR * 260)]


PROCESS_NAME = 'Crashlands.exe'

# ---- exe static offsets (Crashlands.exe, Steam, build analysed 2026-12) ----
RVA_GLOBAL_OBJ = 0x2695a18      # -> object whose +0x50 is the global variable table pointer
RVA_LIST_REGISTRY = 0x247b730   # -> CDS_List* registry array
RVA_VT_LIST = 0x1d7eff8         # CDS_List vtable

# ---- variable ids (runtime symbol table, fixed for this build) ----
VAR = dict(
    hp=103865, hp_regentimer=103873, invincible=104219, level=104577, movespeed=104913, mspd=104921, spdmod=107007,
    swing_duration=107402, swing_maxcool=107404, swing_timer=107405, swingdist=107407,
    gatherswing_duration=103356, gatherswing_maxcool=103357, pedometer_steps=105401, wielditem=108144,
    gathering=103354, gathertarget=103358, gather_event=103352, attacking=101159,
    ITEMS_OWNED=104308, ITEMSTACKS=104314, ITEMDATA=104287, INVENTORY=104213, EQUIPINV=102950, ITEMS_COOLING=104305,
    PLAYERLEVEL=105528, PERPETUAL_DAY=105419, PERPETUAL_NIGHT=105420,
    CREATURESPAWN_DISABLED=102236, RESOURCESPAWN_DISABLED=105950, ITEMDROPS_DISABLED=104291,
    DEVELOPER_FUNCTIONS_ENABLED=102510,
)

REAL, STRING, REF, UNDEFINED, INT32, BOOL, HANDLE = 0, 1, 2, 5, 7, 13, 15
MAGIC = struct.pack('<II', 0xDEADC0DE, 0xBAADB00B)


class GameError(Exception):
    pass


def find_processes(name=PROCESS_NAME):
    snap = k32.CreateToolhelp32Snapshot(2, 0)
    pe = PROCESSENTRY32W()
    pe.dwSize = ctypes.sizeof(pe)
    out = []
    ok = k32.Process32FirstW(snap, ctypes.byref(pe))
    while ok:
        if name.lower() in pe.szExeFile.lower():
            out.append((pe.th32ProcessID, pe.szExeFile))
        ok = k32.Process32NextW(snap, ctypes.byref(pe))
    k32.CloseHandle(snap)
    return out


class Process:
    def __init__(self, pid):
        self.pid = pid
        self.h = k32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION, False, pid)
        if not self.h:
            raise GameError('OpenProcess 失败 (pid %d): %d — 请以管理员身份运行' % (pid, ctypes.get_last_error()))
        self.exe_base, self.exe_size = self._find_exe()
        if not self.exe_base:
            self.close()
            raise GameError('找不到 Crashlands.exe 模块')

    def _find_exe(self):
        arr = (wintypes.HMODULE * 2048)()
        needed = wintypes.DWORD()
        if psapi.EnumProcessModulesEx(self.h, arr, ctypes.sizeof(arr), ctypes.byref(needed), 0x03):
            for i in range(needed.value // ctypes.sizeof(wintypes.HMODULE)):
                mi = MODULEINFO()
                name = ctypes.create_unicode_buffer(260)
                if psapi.GetModuleInformation(self.h, arr[i], ctypes.byref(mi), ctypes.sizeof(mi)):
                    psapi.GetModuleBaseNameW(self.h, arr[i], name, 260)
                    if name.value.lower() == PROCESS_NAME.lower():
                        return mi.lpBaseOfDll, mi.SizeOfImage
        return 0, 0

    def close(self):
        if self.h:
            k32.CloseHandle(self.h)
            self.h = None

    def read(self, addr, size):
        buf = ctypes.create_string_buffer(size)
        got = ctypes.c_size_t(0)
        if not k32.ReadProcessMemory(self.h, addr, buf, size, ctypes.byref(got)) or got.value != size:
            return None
        return buf.raw

    def write(self, addr, data):
        got = ctypes.c_size_t(0)
        buf = ctypes.create_string_buffer(data, len(data))
        ok = k32.WriteProcessMemory(self.h, addr, buf, len(data), ctypes.byref(got))
        return bool(ok) and got.value == len(data)

    def q(self, addr, default=0):
        b = self.read(addr, 8)
        return struct.unpack('<Q', b)[0] if b else default

    def regions(self, writable=False, max_size=0x8000000):
        mbi = MEMORY_BASIC_INFORMATION()
        addr, out = 0, []
        while True:
            r = k32.VirtualQueryEx(self.h, addr, ctypes.byref(mbi), ctypes.sizeof(mbi))
            if not r:
                break
            base, prot, typ = mbi.BaseAddress or 0, mbi.Protect, mbi.Type
            if mbi.State == MEM_COMMIT and not (prot & (PAGE_NOACCESS | PAGE_GUARD)) and typ != MEM_IMAGE \
                    and mbi.RegionSize <= max_size and (not writable or (prot & PAGE_WRITABLE)):
                out.append((base, mbi.RegionSize))
            addr = base + mbi.RegionSize
            if addr >= 0x7FFFFFFF0000:
                break
        return out


# ---------------- variable containers ----------------

class RValue:
    __slots__ = ('addr', 'value', 'kind')

    def __init__(self, addr, value, kind):
        self.addr, self.value, self.kind = addr, value, kind

    def __repr__(self):
        return 'RValue(0x%x, %r, kind=%d)' % (self.addr, self.value, self.kind)


class Container:
    """Variable table of one YYObjectBase / CInstance (or the global scope)."""

    def __init__(self, proc, base, cap):
        self.proc, self.base, self.cap = proc, base, cap
        self.index = {}
        self.refresh()

    def refresh(self):
        raw = self.proc.read(self.base, self.cap * 16)
        if raw is None:
            raise GameError('读取变量表失败 0x%x' % self.base)
        idx = {}
        for ptr, vid, _ in struct.iter_unpack('<QII', raw):
            if ptr:
                idx[vid] = ptr
        self.index = idx
        return idx

    def ptr(self, vid):
        return self.index.get(vid, 0)

    def read(self, vid):
        p = self.index.get(vid)
        if not p:
            return None
        b = self.proc.read(p, 16)
        if b is None:
            return None
        v, flags, kind = struct.unpack('<qii', b)
        if kind == REAL:
            v = struct.unpack('<d', b[:8])[0]
        elif kind == INT32:
            v = struct.unpack('<i', b[:4])[0]
        elif kind == BOOL:
            v = struct.unpack('<i', b[:4])[0] != 0
        return RValue(p, v, kind)

    def read_ptr(self, vid):
        """Read the RValue at a cached address (fast path); None if unreadable."""
        p = self.index.get(vid)
        if not p:
            return None
        b = self.proc.read(p, 16)
        if b is None:
            return None
        kind = struct.unpack_from('<i', b, 12)[0]
        if kind == REAL:
            return RValue(p, struct.unpack('<d', b[:8])[0], kind)
        if kind == INT32:
            return RValue(p, struct.unpack('<i', b[:4])[0], kind)
        if kind == BOOL:
            return RValue(p, struct.unpack('<i', b[:4])[0] != 0, kind)
        return RValue(p, struct.unpack('<q', b[:8])[0], kind)

    @staticmethod
    def write_rvalue(proc, addr, value):
        """Write value into the RValue at addr, keeping its kind."""
        b = proc.read(addr, 16)
        if b is None:
            return False
        kind = struct.unpack_from('<i', b, 12)[0]
        if kind == INT32:
            return proc.write(addr, struct.pack('<i', int(value)) + b[4:16])
        if kind == BOOL:
            return proc.write(addr, struct.pack('<i', 1 if value else 0) + b[4:16])
        return proc.write(addr, struct.pack('<d', float(value)) + b[8:16])

    def write(self, vid, value):
        p = self.index.get(vid)
        return Container.write_rvalue(self.proc, p, value) if p else False

    def handle(self, vid):
        r = self.read(vid)
        return (r.value & 0xffffffff) if r is not None and r.kind == HANDLE else -1


def table_from_entry(proc, entry, vid):
    """Given the address of a table entry for variable vid, return (base, cap) using the allocation header."""
    for cap in (0x200, 0x100, 0x80, 0x40, 0x20, 0x10, 0x400, 0x800, 0x1000, 0x2000):
        b0 = ((vid & (cap - 1)) + 1) & (cap - 1)
        for p in range(cap):
            slot = (b0 + p) & (cap - 1)
            base = entry - 16 * slot
            if base <= 0:
                continue
            hdr = proc.read(base - 0x18, 16)
            if hdr and hdr[4:12] == MAGIC and struct.unpack_from('<I', hdr, 0)[0] == cap * 16:
                return base, cap
    return 0, 0


def scan_qword_pattern(proc, pattern, writable=True, align=8, regions=None):
    """Yield addresses (aligned) where the byte pattern occurs."""
    regions = regions or proc.regions(writable=writable)
    for base, size in regions:
        data = proc.read(base, size)
        if not data:
            continue
        pos = data.find(pattern)
        while pos != -1:
            if (base + pos) % align == 0:
                yield base + pos
            pos = data.find(pattern, pos + 1)


# ---------------- equipment cooldowns ----------------
# The per-item cooldown countdowns (ITEMS_COOLING holds the item ids) are values of a hash map keyed by the item id.
# Its entries are 64-byte nodes {next, prev, hash, ptr, key RValue, value RValue} on a shared slab that the game
# frees and reuses after the cooldown, so there is no stable pointer to follow: a node is recognised by its pattern —
# key RValue {item_id, 0, 0, INT32} immediately followed by a REAL RValue in (0, 600].

def cooldown_node_valid(proc, addr, item_id):
    """True if addr still holds the key RValue of item_id followed by a REAL countdown."""
    b = proc.read(addr, 32)
    if not b or len(b) < 32:
        return False
    k_id, _, _, k_kind, val, _, v_kind = struct.unpack('<IiiIdii', b)
    return k_id == (item_id & 0xffffffff) and k_kind == INT32 and v_kind == REAL and 0.0 <= val <= 600.0


def find_cooldown_node(proc, item_id, regions=None, hints=()):
    """Heap-scan for the cooldown node of item_id; returns the key RValue address or 0.
    Hints are node addresses seen earlier: the allocator reuses the same slabs, so the regions within
    HINT_RADIUS of a hint are searched first (milliseconds); the rest of the heap is searched only if that fails
    (~1 s)."""
    pat = struct.pack('<IIII', item_id & 0xffffffff, 0, 0, INT32)
    all_regions = regions or proc.regions(writable=True, max_size=0x7fffffffffff)
    order = []
    if hints:
        near = [r for r in all_regions if any(r[0] < h + HINT_RADIUS and r[0] + r[1] > h - HINT_RADIUS for h in hints)]
        rest = [r for r in all_regions if r not in near]
        order = near + rest
    else:
        order = all_regions
    for base, size in order:
        data = proc.read(base, size)
        if not data:
            continue
        pos = data.find(pat)
        while pos != -1:
            if (base + pos) % 8 == 0 and pos + 32 <= len(data):
                kind = struct.unpack_from('<i', data, pos + 28)[0]
                if kind == REAL:
                    v = struct.unpack_from('<d', data, pos + 16)[0]
                    if 0.0 < v <= 600.0:
                        return base + pos
            pos = data.find(pat, pos + 1)
    return 0


HINT_RADIUS = 0x4000000


# ---------------- "total ever obtained" map (the number shown in the "+item (N)" toast) ----------------
# The game keeps a hash map item id -> total count (global variable TOTAL_OWNED). Its nodes are 64-byte
# self-referential entries on a shared slab: {key RValue(INT32 id); value RValue; zero RValue; uint32 hash; uint64 self}.
# Nothing points at the slab (only the nodes point at themselves), so nodes are found by scanning for a key RValue
# and checking the self pointer; the pool is then collected around that node.

class ItemTotals:
    RANGE = 0x40000

    def __init__(self, game):
        self.g = game
        self.nodes = {}        # item id -> node address (key RValue)
        self.missing = {}      # item id -> time the full scan found no node (retried later: the node may be added by the game)
        self._regions = None
        self.lo, self.hi = 0, 0    # address span of the slab seen so far (cheap re-scan first)

    @staticmethod
    def _check(b, addr):
        """Return the item id if the 64 bytes b (at address addr) are a valid TOTAL_OWNED node, else 0."""
        if len(b) < 0x40:
            return 0
        key = struct.unpack_from('<i', b, 0)[0]
        k_kind = struct.unpack_from('<i', b, 12)[0]
        v_kind = struct.unpack_from('<i', b, 0x1c)[0]
        selfp = struct.unpack_from('<Q', b, 0x38)[0]
        if k_kind != INT32 or v_kind not in (REAL, INT32) or selfp != addr or not (0 < key < 100000):
            return 0
        return key

    @staticmethod
    def _valid(proc, addr, item_id=None):
        b = proc.read(addr, 0x40)
        if not b:
            return 0
        key = ItemTotals._check(b, addr)
        if item_id is not None and key != item_id:
            return 0
        return key

    def _regions_list(self):
        if self._regions is None:
            self._regions = self.g.proc.regions(writable=True, max_size=0x7fffffffffff)
        return self._regions

    def _collect_around(self, addr):
        """Add to self.nodes every valid node in the 0x40 grid around addr (same slab)."""
        proc = self.g.proc
        lo, hi = addr - self.RANGE, addr + self.RANGE
        for base, size in self._regions_list():
            a, b = max(base, lo), min(base + size, hi)
            if a >= b:
                continue
            data = proc.read(a, b - a)
            if not data:
                continue
            i = (addr - a) % 0x40
            while i + 0x40 <= len(data):
                cur = a + i
                key = self._check(data[i:i + 0x40], cur)
                if key:
                    self.nodes[key] = cur
                    self.lo = min(self.lo, cur) if self.lo else cur
                    self.hi = max(self.hi, cur)
                i += 0x40

    def _search(self, item_id, regions):
        proc = self.g.proc
        pat = struct.pack('<QII', item_id & 0xffffffff, 0, INT32)
        for base, size in regions:
            data = proc.read(base, size)
            if not data:
                continue
            pos = data.find(pat)
            while pos != -1:
                if (base + pos) % 8 == 0 and pos + 0x40 <= len(data):
                    addr = base + pos
                    if self._check(data[pos:pos + 0x40], addr) == item_id:
                        return addr
                pos = data.find(pat, pos + 1)
        return 0

    def find(self, item_id, force=False):
        proc = self.g.proc
        addr = self.nodes.get(item_id)
        if addr and self._valid(proc, addr, item_id):
            return addr
        self.nodes.pop(item_id, None)
        if not force:
            t = self.missing.get(item_id)
            if t is not None and time.time() - t < 15.0:
                return 0
        addr = 0
        if self.lo and self.hi:
            # the slab is usually not far away: look there first (one small read)
            near = [r for r in self._regions_list() if r[0] < self.hi + 0x1000 and r[0] + r[1] > self.lo - 0x1000]
            addr = self._search(item_id, near)
        if not addr:
            self._regions = None
            addr = self._search(item_id, self._regions_list())
        if addr:
            self._collect_around(addr)
            self.nodes[item_id] = addr
            self.missing.pop(item_id, None)
            return addr
        self.missing[item_id] = time.time()
        return 0

    def get(self, item_id):
        """Return (value, kind) of the TOTAL_OWNED entry, or (None, None) when the item has no entry (never owned)."""
        addr = self.find(item_id)
        if not addr:
            return None, None
        b = self.g.proc.read(addr + 0x10, 16)
        if not b:
            return None, None
        kind = struct.unpack_from('<i', b, 12)[0]
        if kind == INT32:
            return struct.unpack_from('<i', b, 0)[0], INT32
        if kind == REAL:
            return struct.unpack_from('<d', b, 0)[0], REAL
        return None, kind

    def set(self, item_id, value):
        """Overwrite the TOTAL_OWNED value, keeping the RValue's kind. False when the item has no entry."""
        addr = self.find(item_id)
        if not addr:
            return False
        proc = self.g.proc
        b = proc.read(addr + 0x10, 16)
        if not b:
            return False
        kind = struct.unpack_from('<i', b, 12)[0]
        if kind == INT32:
            return proc.write(addr + 0x10, struct.pack('<i', int(value)) + b[4:16])
        if kind == REAL:
            return proc.write(addr + 0x10, struct.pack('<d', float(value)) + b[8:16])
        return False

    def bump(self, item_id, delta):
        """Add delta to the stored count of item_id (keeps the RValue's kind). False when the item has no entry."""
        cur, _kind = self.get(item_id)
        if cur is None:
            return False
        return self.set(item_id, cur + delta)


# ---------------- game ----------------

class Game:
    def __init__(self, pid=None):
        procs = find_processes()
        if not procs:
            raise GameError('未找到正在运行的 Crashlands.exe，请先启动游戏')
        pid = pid or procs[0][0]
        self.proc = Process(pid)
        self.pid = pid
        self._global = None
        self.player = None          # Container
        self.player_addr = 0        # CInstance base
        self.registry = 0
        self.last_global_refresh = 0

    def close(self):
        self.proc.close()

    # ---- global scope ----
    def global_scope(self, refresh=False):
        if self._global is None or refresh:
            p = self.proc
            base, cap = 0, 0
            obj = p.q(p.exe_base + RVA_GLOBAL_OBJ)
            if obj:
                tbl = p.q(obj + 0x50)
                hdr = p.read(tbl - 0x18, 16) if tbl else None
                if hdr and hdr[4:12] == MAGIC:
                    base, cap = tbl, struct.unpack_from('<I', hdr, 0)[0] // 16
            if not base:
                base, cap = self._scan_table(VAR['INVENTORY'])
            if not base:
                raise GameError('无法定位全局变量表')
            self._global = Container(p, base, cap)
        return self._global

    def _scan_table(self, vid):
        pat = struct.pack('<II', vid, vid + 1)
        for hit in scan_qword_pattern(self.proc, pat, writable=True, align=8):
            entry = hit - 8
            base, cap = table_from_entry(self.proc, entry, vid)
            if base:
                c = Container(self.proc, base, cap)
                if VAR['ITEMSTACKS'] in c.index and VAR['PERPETUAL_DAY'] in c.index:
                    return base, cap
        return 0, 0

    # ---- player ----
    def find_player(self):
        """Locate the player instance's variable table via its pedometer_steps/hp/gatherswing variables."""
        key = VAR['pedometer_steps']
        pat = struct.pack('<II', key, key + 1)
        best = None
        for hit in scan_qword_pattern(self.proc, pat, writable=True, align=8):
            entry = hit - 8
            base, cap = table_from_entry(self.proc, entry, key)
            if not base:
                continue
            try:
                c = Container(self.proc, base, cap)
            except GameError:
                continue
            hp = c.read(VAR['hp'])
            if hp is None or hp.kind != REAL:
                continue
            if not all(v in c.index for v in (VAR['movespeed'], VAR['gatherswing_duration'], VAR['swing_duration'], VAR['invincible'])):
                continue
            if best is None or len(c.index) > len(best.index):
                best = c
        if best is None:
            return None
        self.player = best
        self.player_addr = self._instance_of_table(best.base)
        return best

    def _instance_of_table(self, table):
        p = self.proc
        pat = struct.pack('<Q', table)
        for hit in scan_qword_pattern(p, pat, writable=True, align=8):
            addr = hit - 0xB0
            b = p.read(addr + 0x60, 0x20)
            if b and struct.unpack_from('<i', b, 12)[0] == INT32 and struct.unpack_from('<i', b, 12 + 16)[0] == HANDLE:
                return addr
        return 0

    def global_table(self):
        """The global variable table the game is currently using (its address changes when the global scope is
        rebuilt, e.g. when a save finishes loading / another save is loaded)."""
        p = self.proc
        obj = p.q(p.exe_base + RVA_GLOBAL_OBJ)
        return p.q(obj + 0x50) if obj else 0

    def player_valid(self):
        c = self.player
        if c is None:
            return False
        hdr = self.proc.read(c.base - 0x18, 16)
        if not hdr or hdr[4:12] != MAGIC:
            return False
        b = self.proc.read(c.index.get(VAR['hp'], 0), 16)
        if not b or struct.unpack_from('<i', b, 12)[0] != REAL:
            return False
        # v1.6.5: the table must still hold exactly the entries we cached. When the game adds new instance
        # variables it rehashes: the old table is emptied (all slots zero) and a new one is used. The old
        # RValues then keep their stale values (e.g. hp = 50.0, kind REAL) so the checks above still pass
        # and the trainer would keep writing to dead numbers forever ("connected but nothing happens").
        raw = self.proc.read(c.base, c.cap * 16)
        if raw is None:
            return False
        n = 0
        for ptr, _vid, _hi in struct.iter_unpack('<QII', raw):
            if ptr:
                n += 1
        return n == len(c.index)

    # ---- ds_list registry ----
    def list_registry(self):
        p = self.proc
        if not self.registry:
            reg = p.q(p.exe_base + RVA_LIST_REGISTRY)
            if reg and self._is_list(p.q(reg + 8 * 0x232)):
                self.registry = reg
            else:
                self.registry = self._scan_registry()
        return self.registry

    def _is_list(self, addr):
        return bool(addr) and self.proc.q(addr) == self.proc.exe_base + RVA_VT_LIST

    def _scan_registry(self):
        """Fallback: the heap region with the densest run of consecutive pointers to CDS_List objects."""
        p = self.proc
        vt = struct.pack('<Q', p.exe_base + RVA_VT_LIST)
        lists = set()
        regions = p.regions(writable=True)
        for base, size in regions:
            data = p.read(base, size)
            if not data:
                continue
            pos = data.find(vt)
            while pos != -1:
                if (base + pos) % 8 == 0:
                    lists.add(base + pos)
                pos = data.find(vt, pos + 1)
        if not lists:
            return 0
        best, best_len = 0, 0
        for base, size in regions:
            if size < 0x1000:
                continue
            data = p.read(base, size)
            if not data:
                continue
            # sample: fraction of qwords that are list pointers
            n = len(data) // 8
            sample = [struct.unpack_from('<Q', data, (i * 7919 % n) * 8)[0] for i in range(min(n, 512))]
            if sum(1 for v in sample if v in lists) < 0.3 * len(sample):
                continue
            run, run_start = 0, 0
            for off in range(0, len(data) - 8, 8):
                if struct.unpack_from('<Q', data, off)[0] in lists:
                    if run == 0:
                        run_start = base + off
                    run += 1
                else:
                    if run > best_len:
                        best, best_len = run_start, run
                    run = 0
            if run > best_len:
                best, best_len = run_start, run
        return best if best_len > 100 else 0

    def ds_list(self, vid):
        """Return (count, capacity, data_ptr, list_obj) for the ds_list stored in global variable vid."""
        g = self.global_scope()
        idx = g.handle(vid)
        if idx < 0:
            return None
        return self.list_by_index(idx)

    def list_by_index(self, idx):
        p = self.proc
        reg = self.list_registry()
        if not reg:
            return None
        obj = p.q(reg + 8 * idx)
        if not self._is_list(obj):
            return None
        b = p.read(obj, 0x20)
        if not b:
            return None
        _, count, cap, data = struct.unpack('<QQQQ', b)
        if count > 100000 or cap < count or (count and not data):
            return None
        return count, cap, data, obj

    def list_ints(self, vid):
        """INT32 contents of the ds_list stored in global variable vid ([] if it is not a list)."""
        t = self.ds_list(vid)
        if not t:
            return []
        raw = self.proc.read(t[2], t[0] * 16)
        out = []
        if raw:
            for i in range(min(t[0], len(raw) // 16)):
                if struct.unpack_from('<i', raw, i * 16 + 12)[0] == INT32:
                    out.append(struct.unpack_from('<i', raw, i * 16)[0])
        return out


class Items:
    """Item model: ITEMS_OWNED ids, ITEMSTACKS counts, ITEMDATA, INVENTORY slots — all parallel ds_lists.
    The game re-allocates the list buffers at times, so every access re-reads the list header through the registry."""
    H_OWNED, H_STACKS, H_DATA, H_INV = 'ITEMS_OWNED', 'ITEMSTACKS', 'ITEMDATA', 'INVENTORY'

    def __init__(self, game):
        self.g = game
        self.count = 0
        self.ids = []
        self.id_to_idx = {}
        self.refresh()

    def _list(self, name):
        return self.g.ds_list(VAR[name])

    def refresh(self):
        o, s, d = self._list('ITEMS_OWNED'), self._list('ITEMSTACKS'), self._list('ITEMDATA')
        if not (o and s and d):
            raise GameError('无法读取物品列表（游戏可能还在加载）')
        self.count = min(o[0], s[0], d[0])
        raw = self.g.proc.read(o[2], self.count * 16)
        if not raw and self.count:
            raise GameError('无法读取物品列表数据')
        self.ids = []
        for i in range(self.count):
            if struct.unpack_from('<i', raw, i * 16 + 12)[0] == INT32:
                self.ids.append(struct.unpack_from('<i', raw, i * 16)[0])
            else:
                self.ids.append(int(struct.unpack_from('<d', raw, i * 16)[0]))
        self.id_to_idx = {}
        for i, iid in enumerate(self.ids):
            if iid >= 0:
                self.id_to_idx.setdefault(iid, i)
        return self.count

    def headers(self):
        o, s, d = self._list('ITEMS_OWNED'), self._list('ITEMSTACKS'), self._list('ITEMDATA')
        if not (o and s and d):
            raise GameError('无法读取物品列表（游戏可能还在加载）')
        return o, s, d

    def stack(self, i):
        s = self._list('ITEMSTACKS')
        if not s or i >= s[0]:
            return 0
        b = self.g.proc.read(s[2] + 16 * i, 16)
        if not b:
            return 0
        kind = struct.unpack_from('<i', b, 12)[0]
        return struct.unpack_from('<i', b)[0] if kind == INT32 else int(struct.unpack_from('<d', b)[0])

    def set_stack(self, i, n):
        s = self._list('ITEMSTACKS')
        if not s or i >= s[0]:
            return False
        addr = s[2] + 16 * i
        b = self.g.proc.read(addr, 16)
        if not b:
            return False
        kind = struct.unpack_from('<i', b, 12)[0]
        if kind == INT32:
            # 16 bytes exactly: int32 value + 4 zero bytes + flags(4) + kind(4). (An earlier version used
            # '<ii4x' here, which wrote 20 bytes: it turned the RValue's own kind into 0 (REAL) and zeroed the
            # low 4 bytes of the NEXT stack entry — every INT32 stack write was lost and damaged its neighbour.)
            return self.g.proc.write(addr, struct.pack('<ii', int(n), 0) + b[8:16])
        return self.g.proc.write(addr, struct.pack('<d', float(n)) + b[8:16])

    def all_stacks(self):
        s = self._list('ITEMSTACKS')
        if not s:
            return []
        raw = self.g.proc.read(s[2], s[0] * 16)
        out = []
        if raw:
            for i in range(s[0]):
                kind = struct.unpack_from('<i', raw, i * 16 + 12)[0]
                out.append(struct.unpack_from('<i', raw, i * 16)[0] if kind == INT32 else int(struct.unpack_from('<d', raw, i * 16)[0]))
        return out

    def all_data(self):
        d = self._list('ITEMDATA')
        if not d:
            return []
        raw = self.g.proc.read(d[2], d[0] * 16)
        out = []
        if raw:
            for i in range(d[0]):
                kind = struct.unpack_from('<i', raw, i * 16 + 12)[0]
                if kind == REAL:
                    out.append(struct.unpack_from('<d', raw, i * 16)[0])
                elif kind == INT32:
                    out.append(float(struct.unpack_from('<i', raw, i * 16)[0]))
                else:
                    out.append(None)
        return out or [None] * d[0]

    def inventory(self):
        inv = self._list('INVENTORY')
        if not inv:
            return []
        raw = self.g.proc.read(inv[2], inv[0] * 16)
        return [struct.unpack_from('<i', raw, i * 16)[0] for i in range(inv[0])] if raw else []

    def set_inventory_slot(self, slot, idx):
        inv = self._list('INVENTORY')
        if not inv or slot >= inv[0]:
            return False
        addr = inv[2] + 16 * slot
        b = self.g.proc.read(addr, 16)
        if not b or struct.unpack_from('<i', b, 12)[0] != INT32:
            return False
        return self.g.proc.write(addr, struct.pack('<i', int(idx)) + b[4:16])

    def append_item(self, item_id, count=1, data=0.0, prefer_slots=None):
        """Append a new entry to the three parallel lists (even if the id already exists) and put its index
        into an empty inventory slot — the first of prefer_slots that is empty, else the first empty slot.
        Returns (index or -1, message)."""
        p = self.g.proc
        o, s, d = self.headers()
        if not (o[0] == s[0] == d[0]):
            return -1, '物品列表长度不一致，放弃添加'
        if o[0] >= o[1] or s[0] >= s[1] or d[0] >= d[1]:
            return -1, '物品列表容量已满，无法追加'
        inv_hdr = self._list('INVENTORY')
        inv = self.inventory()
        slot = -1
        extend = False
        for cand in (prefer_slots or []):
            if 0 <= cand < len(inv) and inv[cand] == -1:
                slot = cand
                break
        if slot < 0 and -1 in inv:
            slot = inv.index(-1)
        if slot < 0:
            # bag is full (every slot is occupied). The INVENTORY ds_list still has spare capacity, so grow it by
            # one slot at the end and point that slot at the new item.
            if not inv_hdr or inv_hdr[0] >= inv_hdr[1] or inv_hdr[0] != len(inv):
                return -1, '背包没有空位，无法添加'
            slot = inv_hdr[0]
            extend = True
        n = o[0]
        p.write(d[2] + 16 * n, struct.pack('<dii', float(data), 0, REAL))
        p.write(s[2] + 16 * n, struct.pack('<dii', float(count), 0, REAL))
        # RValue layout is {value(8), flags(4), kind(4)}; an INT32 keeps its value in the low 4 bytes
        p.write(o[2] + 16 * n, struct.pack('<iiii', item_id, 0, 0, INT32))
        if extend:
            p.write(inv_hdr[2] + 16 * slot, struct.pack('<iiii', n, 0, 0, INT32))
            p.write(inv_hdr[3] + 8, struct.pack('<Q', slot + 1))
        elif slot >= 0:
            self.set_inventory_slot(slot, n)
        p.write(o[3] + 8, struct.pack('<Q', n + 1))
        p.write(s[3] + 8, struct.pack('<Q', n + 1))
        p.write(d[3] + 8, struct.pack('<Q', n + 1))
        self.refresh()
        return n, '已添加物品 %d x%d（索引 %d，背包格 %d%s）' % (item_id, count, n, slot, '，背包已满，新增一格' if extend else '')

    def add_item(self, item_id, count=1, data=0.0):
        """Append a new item to the three parallel lists and expose it in the first empty inventory slot.
        Returns (ok, message)."""
        self.refresh()
        if item_id in self.id_to_idx:
            i = self.id_to_idx[item_id]
            cur = self.stack(i)
            self.set_stack(i, max(cur, count))
            return True, '已拥有 %s，数量 %d → %d' % (item_id, cur, max(cur, count))
        idx, msg = self.append_item(item_id, count, data)
        return idx >= 0, msg

    def remove_last(self):
        """Undo an add_item: drop the last entry of the three lists and clear inventory slots pointing at it."""
        o, s, d = self.headers()
        n = o[0] - 1
        if n < 0 or not (o[0] == s[0] == d[0]):
            return False
        for slot, v in enumerate(self.inventory()):
            if v == n:
                self.set_inventory_slot(slot, -1)
        for t in (o, s, d):
            self.g.proc.write(t[3] + 8, struct.pack('<Q', n))
        self.refresh()
        return True
