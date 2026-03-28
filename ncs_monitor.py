#!/usr/bin/env python3
"""
NCS Optical Network Monitor  v2.0
Standalone Python / Tkinter  —  direct SSH via Paramiko, no proxy.

Requirements:   pip install paramiko
Build .exe:     pip install pyinstaller
                pyinstaller --onefile --windowed --name NCS_Monitor ncs_monitor.py
"""

import sys, re, time, threading, queue, random, json, os
from datetime import datetime
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple
import tkinter as tk
from tkinter import ttk

try:
    import paramiko
    _SSH = True
except ImportError:
    _SSH = False

# ─────────────────────────────────────────────────────────────────────
#  THEME  PALETTES  (dark default + light/stealth mode)
# ─────────────────────────────────────────────────────────────────────
_DARK = dict(
    BG         = '#0d1117',
    PNL        = '#161b24',
    PNL2       = '#1e2535',
    BDR        = '#2e3a50',
    TXT        = '#dde4ee',
    DIM        = '#6a7a94',
    GRN        = '#3ddd84',
    RED        = '#ff5f5f',
    AMB        = '#ffb030',
    BLU        = '#5b9bf5',
    CYN        = '#38d8c8',
    SITE_A_HDR = '#0e2860',
    SITE_B_HDR = '#083828',
    SEL        = '#263352',
    TBKG       = '#080c12',
    F1C        = '#e05050',
    F2C        = '#38c8b8',
    F3C        = '#4888e8',
)
_LIGHT = dict(
    BG         = '#f0f2f5',
    PNL        = '#ffffff',
    PNL2       = '#e8ecf2',
    BDR        = '#c0c8d8',
    TXT        = '#1a2030',
    DIM        = '#6070888',   # placeholder — corrected below
    GRN        = '#1a9950',
    RED        = '#cc2222',
    AMB        = '#b06000',
    BLU        = '#1a4fcc',
    CYN        = '#0a8888',
    SITE_A_HDR = '#1a3f9a',
    SITE_B_HDR = '#1a6c38',
    SEL        = '#d0d8f0',
    TBKG       = '#e4e8f0',
    F1C        = '#cc2020',
    F2C        = '#0a8888',
    F3C        = '#1a4fcc',
)
_LIGHT['DIM'] = '#607088'   # fix the placeholder

# Active theme (mutable dict — theme_apply() updates module globals)
_THEME_NAME = 'dark'

def _apply_theme_globals(name):
    """Copy theme palette into module-level colour globals."""
    global BG,PNL,PNL2,BDR,TXT,DIM,GRN,RED,AMB,BLU,CYN
    global SITE_A_HDR,SITE_B_HDR,SEL,TBKG,F1C,F2C,F3C,_THEME_NAME
    _THEME_NAME = name
    pal = _DARK if name == 'dark' else _LIGHT
    BG=pal['BG']; PNL=pal['PNL']; PNL2=pal['PNL2']; BDR=pal['BDR']
    TXT=pal['TXT']; DIM=pal['DIM']; GRN=pal['GRN']; RED=pal['RED']
    AMB=pal['AMB']; BLU=pal['BLU']; CYN=pal['CYN']
    SITE_A_HDR=pal['SITE_A_HDR']; SITE_B_HDR=pal['SITE_B_HDR']
    SEL=pal['SEL']; TBKG=pal['TBKG']
    F1C=pal['F1C']; F2C=pal['F2C']; F3C=pal['F3C']

# Initialise dark theme globals
_apply_theme_globals('dark')

# Path colours always pulled from current globals via helper
def path_clr(slot):
    return {1: F1C, 2: F2C, 3: F3C}.get(slot, F1C)

BG    = _DARK['BG']
PNL   = _DARK['PNL']
PNL2  = _DARK['PNL2']
BDR   = _DARK['BDR']
TXT   = _DARK['TXT']
DIM   = _DARK['DIM']
GRN   = _DARK['GRN']
RED   = _DARK['RED']
AMB   = _DARK['AMB']
BLU   = _DARK['BLU']
CYN   = _DARK['CYN']
SITE_A_HDR = _DARK['SITE_A_HDR']
SITE_B_HDR = _DARK['SITE_B_HDR']
SEL   = _DARK['SEL']
TBKG  = _DARK['TBKG']

F1C   = _DARK['F1C']   # PATH-1  orange-red
F2C   = _DARK['F2C']   # PATH-2  teal
F3C   = _DARK['F3C']   # PATH-3  blue

MONO  = 'Consolas'
SANS  = 'Segoe UI'
def MN(s=9, bold=False): return (MONO, s, 'bold') if bold else (MONO, s)
def SN(s=9, bold=False): return (SANS, s, 'bold') if bold else (SANS, s)

CONFIG_FILE = 'ncs_monitor.json'

# ─────────────────────────────────────────────────────────────────────
#  DEVICE REGISTRY
# ─────────────────────────────────────────────────────────────────────
DEVS = {
    'a1001': dict(site='A', hw='NCS1001', defip='10.89.204.187'),
    'a1014': dict(site='A', hw='NCS1014', defip='10.89.204.24'),
    'b1001': dict(site='B', hw='NCS1001', defip='10.89.204.155'),
    'b1014': dict(site='B', hw='NCS1014', defip='10.89.204.25'),
}
SLOTS     = [1, 2, 3]   # NCS1014 slots
# Per-slot credential overrides  {(dev_id, slot): (ip, user, pw)}
SLOT_DEFAULTS = {
    ('b1014', 2): ('10.87.250.84', 'CISCO15', 'otbu+1'),
}
PSM_SLOTS = [1, 3]       # NCS1001 active PSM slots (slot 2 empty)
PATH_CLR  = {1: F1C, 2: F2C, 3: F3C}
PATH_LBL  = {1:'PATH-1', 2:'PATH-2', 3:'PATH-3'}
POLL_OPTS = ['Manual','15 s','30 s','1 min','5 min']
POLL_SECS = {'Manual':0,'15 s':15,'30 s':30,'1 min':60,'5 min':300}

# ─────────────────────────────────────────────────────────────────────
#  DATA STRUCTURES
# ─────────────────────────────────────────────────────────────────────
@dataclass
class OTSRow:
    port:       str='—'; ptype:  str='—'; status:     str='—'
    tx_pwr:     str='—'; tx_tot: str='—'   # TX Power, TX Total Power
    rx_pwr:     str='—'; rx_tot: str='—'   # RX Power, RX Total Power
    rx_voa:     str='—'; tx_voa: str='—'   # RX/TX VOA
    ampli_gain: str='—'; ampli_tilt: str='—'

@dataclass
class SpanData:
    slot:    int=0
    rx:      str='—'; rx_osc: str='—'; rx_sig: str='—'
    tx:      str='—'; tx_osc: str='—'; tx_sig: str='—'

@dataclass
class PortData:
    params: Dict[str,str] = field(default_factory=dict)
    def get(self, key, default='—'):
        kl = key.lower()
        for k,v in self.params.items():
            if kl in k.lower(): return v
        return default

@dataclass
class DevData:
    dev_id: str=''; state: str='off'; msg: str=''; ts: str=''
    ots:    List[OTSRow]               = field(default_factory=list)
    ports:  Dict[Tuple[int,int],PortData] = field(default_factory=dict)
    span:   List[SpanData]             = field(default_factory=list)

# ─────────────────────────────────────────────────────────────────────
#  SSH  +  PARSERS
# ─────────────────────────────────────────────────────────────────────
class PersistentSSH:
    """One invoke_shell() session per device.

    exec_command() opens a fresh channel for every call — terminal settings
    (terminal length 0) only apply to that one channel and are lost immediately.
    invoke_shell() gives a real interactive TTY where 'terminal length 0'
    persists for the entire session, matching what you see in a CLI window.
    """

    # Characters that mark end-of-prompt on IOS-XR exec mode
    _PROMPT_END = ('#', '>')
    # How long to wait for the initial banner + prompt after login
    _BANNER_TIMEOUT = 30

    def __init__(self):
        self._lock      = threading.Lock()
        self._sessions  = {}   # dev_id → {'client', 'shell', 'prompt'}
        self._cmd_locks = {}   # dev_id → threading.Lock  (serialise per device)

    # ── public API ─────────────────────────────────────────────────────

    def connect(self, dev_id, ip, user, pw, timeout=20):
        """Open connection + interactive shell. Returns (True,'') or (False,err)."""
        if not _SSH:
            return False, 'paramiko not installed — run: pip install paramiko'
        try:
            c = paramiko.SSHClient()
            c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
            c.connect(ip, port=22, username=user, password=pw,
                      timeout=timeout, look_for_keys=False, allow_agent=False)

            shell = c.invoke_shell(width=512, height=512)

            # Drain the login banner and detect the prompt string
            prompt = self._drain_banner(shell)
            if not prompt:
                c.close()
                return False, 'Device prompt not detected'

            # Disable pager for this shell — persists for every subsequent command
            self._send(shell, 'terminal length 0', prompt, timeout=10)
            self._send(shell, 'terminal width 512', prompt, timeout=10)

            key = (dev_id, ip)   # session key — must be defined before _lock block
            with self._lock:
                old = self._sessions.pop(key, None)
                if old:
                    try: old['client'].close()
                    except: pass
                self._sessions[key] = {'client': c, 'shell': shell, 'prompt': prompt}
                self._cmd_locks.setdefault(key, threading.Lock())
            return True, ''
        except Exception as exc:
            return False, str(exc)

    def disconnect(self, dev_id, ip=None):
        """Disconnect one IP session (if ip given) or all sessions for dev_id."""
        with self._lock:
            if ip is not None:
                keys = [(dev_id, ip)]
            else:
                keys = [k for k in list(self._sessions) if k[0] == dev_id]
            to_close = [self._sessions.pop(k) for k in keys if k in self._sessions]
        for sess in to_close:
            try: sess['client'].close()
            except: pass

    def is_connected(self, dev_id, ip=None):
        """True if any session (or a specific ip session) is active."""
        with self._lock:
            if ip is not None:
                sessions = [self._sessions.get((dev_id, ip))]
            else:
                sessions = [v for k, v in self._sessions.items() if k[0] == dev_id]
        for sess in sessions:
            if sess is None: continue
            try:
                t = sess['client'].get_transport()
                if t is not None and t.is_active():
                    return True
            except: pass
        return False

    def connected_ips(self, dev_id):
        """Return list of IPs with active sessions for dev_id."""
        with self._lock:
            keys = [k for k in self._sessions if k[0] == dev_id]
        return [ip for _, ip in keys if self.is_connected(dev_id, ip)]

    def run(self, dev_id, cmd, timeout=45, ip=None):
        """Send command to the correct session for (dev_id, ip).
        If ip is None, uses the first active session found for dev_id.
        Serialised per session so concurrent pollers never interleave.
        """
        with self._lock:
            if ip is not None:
                key  = (dev_id, ip)
                sess = self._sessions.get(key)
                lock = self._cmd_locks.get(key)
            else:
                key, sess, lock = None, None, None
                for k, v in self._sessions.items():
                    if k[0] == dev_id:
                        key  = k
                        sess = v
                        lock = self._cmd_locks.get(k)
                        break
        if not sess or not lock:
            return False, 'Not connected'
        with lock:
            try:
                out = self._send(sess['shell'], cmd, sess['prompt'], timeout)
                return True, out
            except Exception as exc:
                return False, str(exc)

    # ── internals ──────────────────────────────────────────────────────

    def _read_until_prompt(self, shell, prompt, timeout):
        """Read from shell until the prompt re-appears. Returns raw text."""
        buf = ''
        deadline = time.time() + timeout
        while time.time() < deadline:
            remaining = deadline - time.time()
            if remaining <= 0:
                break
            shell.settimeout(min(1.0, remaining))
            try:
                chunk = shell.recv(65536)
                if not chunk:
                    time.sleep(0.05)
                    continue
                buf += chunk.decode('utf-8', errors='replace')
                # Strip ANSI escape codes before checking for the prompt
                clean = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', buf)
                # Prompt is on its own line ending with '#' or '>'
                for line in reversed(clean.splitlines()):
                    stripped = line.strip()
                    if stripped and stripped[-1] in self._PROMPT_END:
                        return buf
            except Exception:
                break
        return buf

    def _drain_banner(self, shell):
        """Wait for the initial login banner to finish and return the prompt string."""
        raw = self._read_until_prompt(shell, None, self._BANNER_TIMEOUT)
        return self._extract_prompt(raw)

    def _extract_prompt(self, raw):
        """Find the last line that looks like a CLI prompt (ends with # or >)."""
        clean = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', raw)
        for line in reversed(clean.splitlines()):
            stripped = line.strip()
            if stripped and stripped[-1] in self._PROMPT_END:
                # Use only the last ~40 chars to avoid matching mid-output lines
                return stripped[-40:]
        return '#'   # safe fallback — every IOS-XR prompt ends in #

    def _send(self, shell, cmd, prompt, timeout=45):
        """Send one command and return the output between the echo and next prompt."""
        shell.send(cmd + '\n')
        raw = self._read_until_prompt(shell, prompt, timeout)
        # Strip ANSI, split lines, drop the echoed command (first) and prompt (last)
        clean = re.sub(r'\x1b\[[0-9;]*[A-Za-z]', '', raw)
        lines = clean.splitlines()
        # Drop leading blank lines and the command echo
        start = 0
        for i, ln in enumerate(lines):
            if cmd.strip() in ln:
                start = i + 1
                break
        # Drop trailing prompt line(s)
        end = len(lines)
        for i in range(len(lines) - 1, start - 1, -1):
            if lines[i].strip() and lines[i].strip()[-1] in self._PROMPT_END:
                end = i
                break
        return '\n'.join(lines[start:end])

# Global session manager (shared by App + Poller threads)
_SSH_MGR = PersistentSSH()

def ssh_run(ip, user, pw, cmd, timeout=20):
    """Legacy one-shot helper (used only in demo-less direct calls)."""
    if not _SSH:
        return False,'paramiko not installed — run: pip install paramiko'
    try:
        c = paramiko.SSHClient()
        c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
        c.connect(ip, port=22, username=user, password=pw, timeout=timeout,
                  look_for_keys=False, allow_agent=False)
        _,o,_ = c.exec_command(cmd, timeout=timeout)
        out = o.read().decode('utf-8', errors='replace')
        c.close()
        return True, out
    except Exception as e:
        return False, str(e)

# Field whitelists — only these keys are shown in the EDFA tables
BST_FIELDS = [
    'Transport Admin State', 'LED State', 'Detected Alarms',
    'Total Rx Power', 'Total Tx Power', 'Egress Ampli Input Power',
    'Rx Signal Power', 'Tx Signal Power', 'Tx Voa Attenuation', 'Egress Ampli Gain',
]
PRE_FIELDS = [
    'Transport Admin State', 'LED State', 'Detected Alarms',
    'Total Rx Power', 'Total Tx Power', 'Tx Voa Attenuation',
    'Ingress Ampli Mode', 'Ingress Ampli Gain', 'Egress Ampli Gain', 'Egress Ampli Tilt',
]
# All slots use the same PRE field list
PRE_S3_FIELDS = PRE_FIELDS   # alias kept for compatibility

def _norm(v):
    """Normalise 'Unavailable' and 'N/A' variants to '—'."""
    return '—' if str(v).strip().lower() in ('unavailable','n/a','na','') else str(v).strip()

def parse_ots_summary(raw):
    """Parse 'show controllers ots 0/N/0/* summary' output.
    Uses dash-line column positions when available for robustness against
    varying column spacing between IOS-XR builds.
    Port names may use slashes (Ots0/1/0/0) or underscores (Ots0_1_0_0).
    """
    # Detect column start positions from the dashes separator line
    col_pos = []
    for line in raw.splitlines():
        if re.match(r'\s*-{3,}', line):
            for m in re.finditer(r'-+', line):
                col_pos.append(m.start())
            break

    rows = []
    for line in raw.splitlines():
        s = line.strip()
        if not re.match(r'^Ots', s, re.IGNORECASE): continue

        if col_pos and len(col_pos) >= 3:
            # Fixed-position extraction using dash-header columns
            def _col(i):
                start = col_pos[i]
                end   = col_pos[i+1] if i+1 < len(col_pos) else len(line)
                return line[start:end].strip()
            p = [_col(i) for i in range(len(col_pos))]
        else:
            # Fallback: 2+-space split then single-space
            p = re.split(r'\s{2,}', s)
            if len(p) < 4:
                p = s.split()

        if len(p) < 3: continue
        port = re.sub(r'[_]', '/', p[0].strip())
        rows.append(OTSRow(
            port       = port,
            ptype      = _norm(p[1])  if len(p) > 1  else '—',
            status     = _norm(p[2])  if len(p) > 2  else '—',
            tx_pwr     = _norm(p[3])  if len(p) > 3  else '—',
            tx_tot     = _norm(p[4])  if len(p) > 4  else '—',
            rx_pwr     = _norm(p[5])  if len(p) > 5  else '—',
            rx_tot     = _norm(p[6])  if len(p) > 6  else '—',
            rx_voa     = _norm(p[7])  if len(p) > 7  else '—',
            tx_voa     = _norm(p[8])  if len(p) > 8  else '—',
            ampli_gain = _norm(p[9])  if len(p) > 9  else '—',
            ampli_tilt = _norm(p[10]) if len(p) > 10 else '—',
        ))
    return rows

def parse_kv(raw, whitelist=None):
    """Parse IOS-XR 'show controllers' output.
    Lines may be:  * Key = Value   (starred style from older code)
                     Key = Value   (plain equals)
                     Key : Value   (colon style)
    Leading * and whitespace are stripped before parsing.
    If whitelist is provided the result is ordered to match it;
    keys are matched case-insensitively (exact match).
    """
    raw_dict = {}
    for line in raw.splitlines():
        s = line.strip().lstrip('*').strip()
        if not s:
            continue
        # Try = first, then :
        if '=' in s:
            k, _, v = s.partition('=')
        elif ':' in s:
            k, _, v = s.partition(':')
        else:
            continue
        k, v = k.strip(), _norm(v.strip())
        if k and v and v != '—' or (k and whitelist):
            raw_dict[k] = _norm(v)
    if not whitelist:
        return raw_dict
    # Return ordered dict matching whitelist via exact case-insensitive key match
    out = {}
    for wk in whitelist:
        wkl = wk.lower()
        match = next((rv for rk, rv in raw_dict.items() if rk.lower() == wkl), None)
        if match is not None:
            out[wk] = match
    return out

# Keep old name as alias so demo path still works
def parse_starred(raw, whitelist=None):
    return parse_kv(raw, whitelist)

def parse_span_loss(raw):
    result = []
    cur = None
    def _v(l): return l.split(':',1)[1].strip() if ':' in l else '—'
    for line in raw.splitlines():
        m = re.search(r'Ots0[/_](\d+)[/_]0[/_]0', line)
        if m:
            if cur: result.append(cur)
            cur = SpanData(slot=int(m.group(1))); continue
        if not cur: continue
        if re.search(r'\bRx Span Loss\b',line) and 'OSC' not in line and 'Signal' not in line:
            cur.rx = _v(line)
        elif 'Rx OSC Span Loss' in line:    cur.rx_osc = _v(line)
        elif 'Rx Signal Span Loss' in line: cur.rx_sig = _v(line)
        elif re.search(r'\bTx Span Loss\b',line) and 'OSC' not in line and 'Signal' not in line:
            cur.tx = _v(line)
        elif 'Tx OSC Span Loss' in line:    cur.tx_osc = _v(line)
        elif 'Tx Signal Span Loss' in line: cur.tx_sig = _v(line)
    if cur: result.append(cur)
    return result

# ─────────────────────────────────────────────────────────────────────
#  DEMO  DATA
# ─────────────────────────────────────────────────────────────────────
def _j(v, p=0.012):
    return round(v + random.uniform(-abs(v or 1)*p, abs(v or 1)*p), 2)

# Demo values match real CLI output from the lab document
# OTSRow: port, ptype, status, tx_pwr, tx_tot, rx_pwr, rx_tot, rx_voa, tx_voa, ampli_gain, ampli_tilt
_DEMO_OTS = {
    'A': [
        OTSRow('Ots0/1/0/0','Com',      'N/A',     '5.30', '—','-2.70','—','—',  '—',  '—','—'),
        OTSRow('Ots0/1/0/1','Working',  'Active',  '-7.00','—','6.90', '—','0.10','0.10','—','—'),
        OTSRow('Ots0/1/0/2','Protected','Standby', '-6.90','—','-0.40','—','0.10','0.20','—','—'),
        OTSRow('Ots0/3/0/0','Com',      'N/A',     '-0.30','—','-6.80','—','—',  '—',  '—','—'),
        OTSRow('Ots0/3/0/1','Working',  'Standby', '-11.10','—','0.00','—','0.10','0.10','—','—'),
        OTSRow('Ots0/3/0/2','Protected','Active',  '-11.20','—','1.10','—','0.10','0.10','—','—'),
    ],
    'B': [
        OTSRow('Ots0/1/0/0','Com',      'N/A',     '5.10', '—','-2.90','—','—',  '—',  '—','—'),
        OTSRow('Ots0/1/0/1','Working',  'Active',  '-7.10','—','6.70', '—','0.10','0.10','—','—'),
        OTSRow('Ots0/1/0/2','Protected','Standby', '-7.00','—','-0.60','—','0.10','0.20','—','—'),
        OTSRow('Ots0/3/0/0','Com',      'N/A',     '-0.40','—','-6.90','—','—',  '—',  '—','—'),
        OTSRow('Ots0/3/0/1','Working',  'Standby', '-11.20','—','0.10','—','0.10','0.10','—','—'),
        OTSRow('Ots0/3/0/2','Protected','Active',  '-11.30','—','1.00','—','0.10','0.10','—','—'),
    ],
}
# Demo port data keyed (site, slot, port_num)
# BST=port0, PRE=port1. Values based on lab spec document.
_DEMO_PORT = {
    # ── Site A ──────────────────────────────────────────────────────
    # Slot 1 BST
    ('A',1,0): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-12.14 dBm','Total Tx Power':'12.66 dBm',
                'Egress Ampli Input Power':'-3.65 dBm','Rx Signal Power':'-12.38 dBm',
                'Tx Signal Power':'12.35 dBm','Tx Voa Attenuation':'1.0 dB',
                'Egress Ampli Gain':'17.0 dB'},
    # Slot 1 PRE
    ('A',1,1): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-8.77 dBm','Total Tx Power':'11.87 dBm',
                'Tx Voa Attenuation':'0.1 dB','Ingress Ampli Mode':'Gain',
                'Ingress Ampli Gain':'18.5 dB','Egress Ampli Gain':'24.2 dB',
                'Egress Ampli Tilt':'0.0 dB'},
    # Slot 2 BST
    ('A',2,0): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-11.90 dBm','Total Tx Power':'1.80 dBm',
                'Egress Ampli Input Power':'-4.10 dBm','Rx Signal Power':'-11.95 dBm',
                'Tx Signal Power':'1.75 dBm','Tx Voa Attenuation':'1.0 dB',
                'Egress Ampli Gain':'14.0 dB'},
    # Slot 2 PRE
    ('A',2,1): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-14.30 dBm','Total Tx Power':'1.60 dBm',
                'Tx Voa Attenuation':'0.1 dB','Ingress Ampli Mode':'Gain',
                'Ingress Ampli Gain':'10.0 dB','Egress Ampli Gain':'12.0 dB',
                'Egress Ampli Tilt':'0.0 dB'},
    # Slot 3 BST
    ('A',3,0): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-11.80 dBm','Total Tx Power':'1.70 dBm',
                'Egress Ampli Input Power':'-4.20 dBm','Rx Signal Power':'-11.85 dBm',
                'Tx Signal Power':'1.65 dBm','Tx Voa Attenuation':'1.0 dB',
                'Egress Ampli Gain':'14.0 dB'},
    # Slot 3 PRE — same fields as all other PRE ports
    ('A',3,1): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-14.80 dBm','Total Tx Power':'1.50 dBm',
                'Tx Voa Attenuation':'0.1 dB','Ingress Ampli Mode':'Gain',
                'Ingress Ampli Gain':'10.0 dB','Egress Ampli Gain':'12.0 dB',
                'Egress Ampli Tilt':'0.0 dB'},
    # ── Site B ──────────────────────────────────────────────────────
    ('B',1,0): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-24.38 dBm','Total Tx Power':'4.09 dBm',
                'Egress Ampli Input Power':'-24.50 dBm','Rx Signal Power':'-24.42 dBm',
                'Tx Signal Power':'4.05 dBm','Tx Voa Attenuation':'0.0 dB',
                'Egress Ampli Gain':'23.0 dB'},
    ('B',1,1): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-21.60 dBm','Total Tx Power':'2.09 dBm',
                'Tx Voa Attenuation':'0.1 dB','Ingress Ampli Mode':'Gain',
                'Ingress Ampli Gain':'20.0 dB','Egress Ampli Gain':'23.0 dB',
                'Egress Ampli Tilt':'0.0 dB'},
    ('B',2,0): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-14.50 dBm','Total Tx Power':'1.80 dBm',
                'Egress Ampli Input Power':'-14.60 dBm','Rx Signal Power':'-14.55 dBm',
                'Tx Signal Power':'1.75 dBm','Tx Voa Attenuation':'1.0 dB',
                'Egress Ampli Gain':'14.0 dB'},
    ('B',2,1): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-14.10 dBm','Total Tx Power':'1.60 dBm',
                'Tx Voa Attenuation':'0.1 dB','Ingress Ampli Mode':'Gain',
                'Ingress Ampli Gain':'10.0 dB','Egress Ampli Gain':'12.0 dB',
                'Egress Ampli Tilt':'0.0 dB'},
    ('B',3,0): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-14.30 dBm','Total Tx Power':'1.70 dBm',
                'Egress Ampli Input Power':'-14.40 dBm','Rx Signal Power':'-14.35 dBm',
                'Tx Signal Power':'1.65 dBm','Tx Voa Attenuation':'1.0 dB',
                'Egress Ampli Gain':'14.0 dB'},
    ('B',3,1): {'Controller State':'Up','Transport Admin State':'In Service',
                'LED State':'Green','Detected Alarms':'None',
                'Total Rx Power':'-14.60 dBm','Total Tx Power':'1.50 dBm',
                'Tx Voa Attenuation':'0.1 dB','Ingress Ampli Mode':'Gain',
                'Ingress Ampli Gain':'10.0 dB','Egress Ampli Gain':'12.0 dB',
                'Egress Ampli Tilt':'0.0 dB'},
}
_DEMO_SPAN = {
    ('A',1):(25.76,25.87,25.79,20.97,21.82,20.91),
    ('A',2):(10.15,10.23,10.18,10.05,10.12,10.08),
    ('A',3):(10.22,10.31,10.25,10.11,10.19,10.14),
    ('B',1):(27.37,27.37,27.56,28.95,29.58,28.65),
    ('B',2):(10.08,10.15,10.10,10.18,10.25,10.20),
    ('B',3):(10.14,10.22,10.16,10.24,10.32,10.26),
}
def _jit(d):
    out={}
    for k,v in d.items():
        m=re.match(r'^(-?\d+\.?\d*)\s*(.*)',str(v))
        if m:
            try: out[k]=f'{_j(float(m.group(1)))} {m.group(2)}'.strip(); continue
            except: pass
        out[k]=v
    return out

def make_demo(dev_id):
    cfg=DEVS[dev_id]; site,hw=cfg['site'],cfg['hw']
    d=DevData(dev_id=dev_id,state='ok',ts=datetime.now().strftime('%H:%M:%S'))
    if hw=='NCS1001':
        for r in _DEMO_OTS[site]:
            row=OTSRow(port=r.port,ptype=r.ptype,status=r.status,
                       tx_tot=r.tx_tot,rx_tot=r.rx_tot,
                       rx_voa=r.rx_voa,tx_voa=r.tx_voa,
                       ampli_gain=r.ampli_gain,ampli_tilt=r.ampli_tilt)
            try: row.tx_pwr=str(_j(float(r.tx_pwr)))
            except: row.tx_pwr=r.tx_pwr
            try: row.rx_pwr=str(_j(float(r.rx_pwr)))
            except: row.rx_pwr=r.rx_pwr
            d.ots.append(row)
    else:
        dev_slots = DEVS[dev_id].get('slots', SLOTS)
        for s in dev_slots:
            for p in [0,1]:
                base=_DEMO_PORT.get((site,s,p),{})
                if not base: continue
                wl = BST_FIELDS if p==0 else PRE_FIELDS
                filtered = {k:v for k,v in base.items()
                            if any(k.lower()==w.lower() for w in wl)}
                d.ports[(s,p)]=PortData(params=_jit(filtered))
        for s in dev_slots:
            b=_DEMO_SPAN.get((site,s))
            if b:
                d.span.append(SpanData(slot=s,
                    rx=f'{_j(b[0])} dB',rx_osc=f'{_j(b[1])} dB',rx_sig=f'{_j(b[2])} dB',
                    tx=f'{_j(b[3])} dB',tx_osc=f'{_j(b[4])} dB',tx_sig=f'{_j(b[5])} dB'))
    return d

# ─────────────────────────────────────────────────────────────────────
#  POLLER  WORKER  THREAD
# ─────────────────────────────────────────────────────────────────────
class Poller:
    def __init__(self, dev_id, ip, user, pw, q, demo=False, slot_ips=None):
        self.dev_id   = dev_id
        self.ip       = ip; self.user = user; self.pw = pw
        self.q        = q; self.demo  = demo
        # slot_ips: {slot: ip} — routes each slot to the right SSH session
        self.slot_ips = slot_ips or {}
        self._t = threading.Thread(target=self._run, daemon=True)

    def start(self): self._t.start()

    def _run(self):
        if self.demo:
            time.sleep(0.2+random.random()*0.3)
            self.q.put(make_demo(self.dev_id)); return
        d=DevData(dev_id=self.dev_id)
        if not _SSH_MGR.is_connected(self.dev_id):
            d.state,d.msg='error','Not connected'; self.q.put(d); return
        # Put a 'refreshing' sentinel so UI shows spinner without clearing data
        d.state='refreshing'; self.q.put(d)
        hw=DEVS[self.dev_id]['hw']
        if hw=='NCS1001':
            self._poll_1001(d)
        else:
            self._poll_1014(d)

    def _poll_1001(self,d):
        """Try broad wildcard first, then per-slot, then per-port."""
        all_rows = []
        ok, raw = _SSH_MGR.run(self.dev_id, 'show controllers ots * summary')
        if ok:
            all_rows = parse_ots_summary(raw)
        if not all_rows:
            for slot in PSM_SLOTS:
                ok2, raw2 = _SSH_MGR.run(self.dev_id,
                    f'show controllers ots 0/{slot}/0/* summary')
                if ok2:
                    all_rows.extend(parse_ots_summary(raw2))
        if not all_rows:
            for slot in PSM_SLOTS:
                for port in [0, 1, 2]:
                    ok3, raw3 = _SSH_MGR.run(self.dev_id,
                        f'show controllers ots 0/{slot}/0/{port} summary')
                    if ok3:
                        all_rows.extend(parse_ots_summary(raw3))
        # Last-resort: per-port without 'summary' keyword → parse_kv → OTSRow
        if not all_rows:
            for slot in PSM_SLOTS:
                for port in [0, 1, 2]:
                    ok5, raw5 = _SSH_MGR.run(self.dev_id,
                        f'show controllers ots 0/{slot}/0/{port}')
                    if not ok5: continue
                    kv = parse_kv(raw5)
                    if not kv: continue
                    def _g(kv=kv, *keys):
                        for k in keys:
                            v = next((v for rk,v in kv.items()
                                      if rk.strip().lower() == k.lower()), None)
                            if v and v != '—': return v
                        return '—'
                    all_rows.append(OTSRow(
                        port   = f'Ots0/{slot}/0/{port}',
                        ptype  = _g('Port Type', 'Type'),
                        status = _g('Controller State', 'Port State', 'Status'),
                        tx_pwr = _g('Total Tx Power', 'TX Power', 'Tx Power'),
                        rx_pwr = _g('Total Rx Power', 'RX Power', 'Rx Power'),
                        rx_voa = _g('RX Voa Attenuation', 'Rx Voa Attenuation', 'RX VOA'),
                        tx_voa = _g('TX Voa Attenuation', 'Tx Voa Attenuation', 'TX VOA'),
                    ))
        if not all_rows:
            d.state,d.msg='error','No OTS data returned'; self.q.put(d); return
        d.ots=all_rows
        d.state='ok'; d.ts=datetime.now().strftime('%H:%M:%S')
        self.q.put(d)

    def _poll_1014(self, d):
        dev_slots = DEVS[self.dev_id].get('slots', SLOTS)

        # Group slots by their SSH session IP.
        # slot_ips is pre-resolved in _refresh_device so child slots already
        # carry their parent's connected IP.
        ip_groups = {}   # ip → [slots]
        for slot in dev_slots:
            ip = self.slot_ips.get(slot, self.ip)
            ip_groups.setdefault(ip, []).append(slot)

        any_ok = False
        for ip, slots in ip_groups.items():
            # span loss — blanket first, then per-slot fallback
            ok, span_raw = _SSH_MGR.run(self.dev_id, 'show olc span-loss', ip=ip)
            if ok:
                for sd in parse_span_loss(span_raw):
                    if sd.slot in slots:
                        d.span = [s for s in d.span if s.slot != sd.slot]
                        d.span.append(sd)
                        any_ok = True
            have = {s.slot for s in d.span}
            for slot in slots:
                if slot not in have:
                    ok2, raw2 = _SSH_MGR.run(self.dev_id,
                        f'show olc span-loss Ots0/{slot}/0/0', ip=ip)
                    if ok2:
                        for sd in parse_span_loss(raw2):
                            d.span = [s for s in d.span if s.slot != sd.slot]
                            d.span.append(sd)
                            any_ok = True
            # port data
            for slot in slots:
                for pn in [0, 1]:
                    ok2, raw2 = _SSH_MGR.run(self.dev_id,
                        f'show controllers Ots 0/{slot}/0/{pn}', ip=ip)
                    if ok2:
                        wl = BST_FIELDS if pn == 0 else PRE_FIELDS
                        d.ports[(slot, pn)] = PortData(params=parse_kv(raw2, wl))
                        any_ok = True

        if not any_ok and not d.span:
            d.state, d.msg = 'error', 'No data returned from device'
            self.q.put(d); return

        d.state = 'ok'; d.ts = datetime.now().strftime('%H:%M:%S')
        self.q.put(d)



# ─────────────────────────────────────────────────────────────────────
#  TOPOLOGY  CANVAS
# ─────────────────────────────────────────────────────────────────────
class TopologyCanvas(tk.Canvas):
    def __init__(self, parent, **kw):
        kw.setdefault('bg', TBKG)
        kw.setdefault('highlightthickness', 0)
        super().__init__(parent, **kw)
        self._d: Dict[str, DevData] = {}
        self.bind('<Configure>', lambda _: self.after_idle(self._draw))

    def update_data(self, data):
        self._d = data
        self.after_idle(self._draw)

    # ── primitives ───────────────────────────────────────────────────
    def _rr(self, x, y, w, h, fill, outline='', r=5, lw=1):
        pts = [x+r,y, x+w-r,y, x+w,y+r, x+w,y+h-r,
               x+w-r,y+h, x+r,y+h, x,y+h-r, x,y+r]
        self.create_polygon(pts, fill=fill, outline=outline, smooth=True, width=lw)

    def _box(self, x, y, w, h, title, lines=(),
             hdr_fg='#ffffff', hdr_bg='#1a3060',
             body='#111828', bdr='#2e4880', body_font=None):
        self._rr(x, y, w, h, body, bdr, r=4, lw=1.5)
        self._rr(x, y, w, 20, hdr_bg, bdr, r=4, lw=0)
        self.create_text(x+w//2, y+10, text=title, fill=hdr_fg,
                         font=(MONO,9,'bold'), anchor='center')
        bf = body_font or (MONO, 10)
        body_h = h - 20
        line_y = y + 20 + body_h // 2
        for i, ln in enumerate(lines):
            self.create_text(x+w//2, line_y + i*15, text=ln, fill=TXT,
                             font=bf, anchor='center')

    def _tri(self, cx, cy, sz, direction, color):
        s = sz
        pts = ([cx,cy-s, cx,cy+s, cx+int(s*1.8),cy] if direction=='R' else
               [cx+int(s*1.8),cy-s, cx+int(s*1.8),cy+s, cx,cy])
        self.create_polygon(pts, fill=color, outline='#20303a', width=1)

    def _dot(self, x, y, ok):
        c = GRN if ok else RED
        self.create_oval(x-5, y-5, x+5, y+5, fill=c, outline='')

    def _line(self, x1, y1, x2, y2, col, w=2, dash=None):
        kw2 = dict(fill=col, width=w)
        if dash: kw2['dash'] = dash
        self.create_line(x1, y1, x2, y2, **kw2)

    def _psm_box(self, x, y, w, h, slotnum, ots_rows):
        sp = f'0/{slotnum}/0'
        w_row = next((r for r in ots_rows if sp+'/1' in r.port), None)
        p_row = next((r for r in ots_rows if sp+'/2' in r.port), None)
        w_act = bool(w_row and w_row.status == 'Active')
        p_act = bool(p_row and p_row.status == 'Active')
        gc  = GRN if w_act else (AMB if p_act else '#283a5a')
        self.create_polygon(
            [x-3,y+6, x-3,y+h-6, x+5,y+h+2, x+w-5,y+h+2,
             x+w+3,y+h-6, x+w+3,y+6, x+w-5,y-2, x+5,y-2],
            fill='', outline=gc, width=1, smooth=True)
        bg  = '#0d2218' if w_act else ('#180e28' if p_act else '#0b1428')
        bdr = GRN       if w_act else (AMB       if p_act else '#253860')
        self._rr(x, y, w, h, bg, bdr, r=4, lw=1.5)
        hc = '#0a3820' if w_act else ('#200a38' if p_act else '#0d2248')
        self._rr(x, y, w, 20, hc, bdr, r=4, lw=0)
        badge = 'W-ACT' if w_act else ('P-ACT' if p_act else ' — ')
        bc    = GRN     if w_act else (AMB     if p_act else DIM)
        self._rr(x+w-52, y+4, 49, 15, bc, '', r=3)
        self.create_text(x+w-27, y+12, text=badge, fill=BG,
                         font=(MONO,9,'bold'), anchor='center')
        self.create_text(x+6, y+12, text=f'PSM  Slot {slotnum}',
                         fill='#b8d0f8', font=(SANS,9,'bold'), anchor='w')
        wt  = w_row.tx_pwr if w_row else '—'
        wr  = w_row.rx_pwr if w_row else '—'
        pt  = p_row.tx_pwr if p_row else '—'
        pr  = p_row.rx_pwr if p_row else '—'
        wc  = GRN if w_act else DIM
        pc  = AMB if p_act else DIM
        y0  = y + 28
        for dy, lbl, val, clr in [
                (0,  'W Tx', wt, wc), (14, '  Rx', wr, wc),
                (34, 'P Tx', pt, pc), (48, '  Rx', pr, pc)]:
            self.create_text(x+6, y0+dy, text=lbl,
                             fill=clr, font=(MONO,8,'bold'), anchor='w')
            self.create_text(x+w-6, y0+dy, text=f'{val} dBm',
                             fill=clr, font=(MONO,8), anchor='e')
        self.create_line(x+6, y0+24, x+w-6, y0+24, fill='#1a3050', width=1)

    def _edfa_box(self, x, y, w, h, slot, bst_tx, bst_gn, pre_rx, pre_gn, col, conn=None):
        self.create_oval(x-4, y-4, x+w+4, y+h+4, fill='', outline=col, width=1)
        self._rr(x, y, w, h, '#07141c', col, r=4, lw=1.5)
        self._rr(x, y, w, 19, '#0a2232', col, r=4, lw=0)
        if conn is not None:
            dc = GRN if conn else RED
            self.create_oval(x+w-11, y+4, x+w-3, y+12, fill=dc, outline='')
        self.create_text(x+w//2, y+10, text=f'EDFA2  Slot {slot}',
                         fill=col, font=(MONO,9,'bold'), anchor='center')
        self.create_line(x+5, y+21, x+w-5, y+21, fill='#1a3050', width=1)
        self.create_text(x+6,   y+31, text='BST', fill='#4888c8',
                         font=(MONO,8,'bold'), anchor='w')
        self.create_text(x+w-6, y+31, text=f'Tx {bst_tx}',
                         fill=TXT, font=(MONO,8), anchor='e')
        self.create_text(x+w-6, y+44, text=f'Gn {bst_gn}',
                         fill=DIM, font=(MONO,8), anchor='e')
        self.create_line(x+5, y+55, x+w-5, y+55, fill='#1a3050', width=1)
        self.create_text(x+6,   y+65, text='PRE', fill='#38c8a8',
                         font=(MONO,8,'bold'), anchor='w')
        self.create_text(x+w-6, y+65, text=f'Rx {pre_rx}',
                         fill=TXT, font=(MONO,8), anchor='e')
        self.create_text(x+w-6, y+78, text=f'Gn {pre_gn}',
                         fill=DIM, font=(MONO,8), anchor='e')

    def _span_pill(self, cx, fy, path_lbl, col, tx_a='—', tx_b='—'):
        """Pill centred on the fibre line.
        Shows PATH-# label top-centre; Site-A TX span left, Site-B TX span right.
        """
        bw, bh = 160, 34
        bx = cx - bw//2
        by = fy - bh//2 - 2
        self._rr(bx, by, bw, bh, TBKG, col, r=4, lw=1)
        # PATH label centred
        self.create_text(cx, by+10, text=path_lbl, fill=col,
                         font=(MONO,9,'bold'), anchor='center')
        # Site A TX left-anchored  |  Site B TX right-anchored
        self.create_text(bx+8,    by+24, text=f'A: {tx_a} dB',
                         fill=TXT, font=(MONO,8), anchor='w')
        self.create_text(bx+bw-8, by+24, text=f'{tx_b} dB :B',
                         fill=TXT, font=(MONO,8), anchor='e')

    # ── main draw ────────────────────────────────────────────────────
    def _draw(self):
        self.delete('all')
        W = self.winfo_width()
        H = self.winfo_height()
        if W < 300 or H < 80:
            return
        d = self._d

        for gx in range(0, W, 22):
            for gy in range(0, H, 22):
                self.create_oval(gx-1,gy-1,gx+1,gy+1, fill='#131c2a', outline='')

        CX = W // 2
        self.create_rectangle(0, 0, CX-4, H, fill='#050910', outline='')
        self.create_rectangle(CX+4, 0, W, H, fill='#04100c', outline='')
        self.create_line(CX, 0, CX, H, fill='#182438', width=1, dash=(3,9))
        self.create_text(14, 10, text='◈  SITE  A', fill='#2060cc',
                         font=(SANS,11,'bold'), anchor='nw')
        self.create_text(W-14, 10, text='SITE  B  ◈', fill='#1a9044',
                         font=(SANS,11,'bold'), anchor='ne')

        PAD_T = 64; PAD_B = 32; usable = H - PAD_T - PAD_B
        y1 = PAD_T + int(usable * 0.92)
        y3 = PAD_T + int(usable * 0.06)
        y2 = PAD_T + int(usable * 0.50)
        yc = H // 2

        AW  = 60;  AH  = 70
        MDW = 44;  MDH = 86
        PSW = 140; PSH = 92
        GAP = 20
        EW  = 120; EH  = 96

        ax_aw  = 8
        ax_md  = ax_aw + AW + 7
        ax_ps1 = ax_md + MDW + 10
        ax_ps3 = ax_ps1 + PSW + GAP
        ax_e   = ax_ps3 + PSW + 14

        bx_e   = W - ax_e - EW
        bx_ps3 = W - ax_ps3 - PSW
        bx_ps1 = W - ax_ps1 - PSW
        bx_md  = W - ax_md - MDW
        bx_aw  = W - ax_aw - AW

        fx_a = ax_e + EW + 6
        fx_b = bx_e - 6
        fib_cx = (fx_a + fx_b) // 2

        # fibre lines
        for fy, slot, lw in [(y3,3,2),(y2,2,2),(y1,1,3)]:
            col = F1C if slot==1 else (F2C if slot==2 else F3C)
            self._line(fx_a, fy, fx_b, fy, col, lw)
            self._line(fx_b, fy+lw+3, fx_a, fy+lw+3, col, lw, dash=(8,5))

        # span-loss pills — fetch both sites before loop
        a14 = d.get('a1014', DevData())
        b14 = d.get('b1014', DevData())
        def _sv(span_list, slot, attr):
            sp = next((s for s in span_list if s.slot == slot), None)
            v  = getattr(sp, attr, '—') if sp else '—'
            return v.split()[0] if (v and v != '—') else '—'

        for fy, slot, pth_lbl in [(y3,3,'PATH-3'),(y2,2,'PATH-2'),(y1,1,'PATH-1')]:
            col = F1C if slot==1 else (F2C if slot==2 else F3C)
            self._span_pill(fib_cx, fy, pth_lbl, col,
                            tx_a=_sv(a14.span, slot, 'tx'),
                            tx_b=_sv(b14.span, slot, 'tx'))

        # ═══ SITE A ═══
        a1001   = d.get('a1001', DevData())
        conn1a  = a1001.state in ('ok','refreshing')
        conn14a = a14.state   in ('ok','refreshing')

        ps1y = yc - PSH - GAP//2
        ps3y = yc + GAP//2

        # wires under boxes
        WIRE = '#4488ff'; WLW = 2; WD = (6, 5)
        self._line(ax_aw+AW, yc, ax_md, yc, WIRE, WLW, WD)
        self._line(ax_md+MDW, yc, ax_ps1, ps1y+PSH//2, WIRE, WLW, WD)
        self._line(ax_md+MDW, yc, ax_ps3, ps3y+PSH//2, WIRE, WLW, WD)
        self._line(bx_aw, yc, bx_md+MDW, yc, WIRE, WLW, WD)
        self._line(bx_md, yc, bx_ps1+PSW, ps1y+PSH//2, WIRE, WLW, WD)
        self._line(bx_md, yc, bx_ps3+PSW, ps3y+PSH//2, WIRE, WLW, WD)

        self._box(ax_aw, yc-AH//2, AW, AH, '400G ZRP',
                  ('AWS',), hdr_bg='#4a1a8a', body='#1a0a2e',
                  body_font=(SANS, 16, 'bold'))
        self._rr(ax_md, yc-MDH//2, MDW, MDH, '#0c1820', '#204060', r=6, lw=1.5)
        self.create_text(ax_md+MDW//2, yc-8, text='MD32', fill='#4888c8',
                         font=(SANS,10,'bold'), anchor='center')
        self.create_text(ax_md+MDW//2, yc+9, text='O/E', fill=DIM,
                         font=(SANS,9), anchor='center')

        self._psm_box(ax_ps1, ps1y, PSW, PSH, 1, a1001.ots)
        self._dot(ax_ps1+PSW-8, ps1y+8, conn1a)
        self._psm_box(ax_ps3, ps3y, PSW, PSH, 3, a1001.ots)
        self._dot(ax_ps3+PSW-8, ps3y+8, conn1a)

        y_etop = min(y1,y2,y3) - EH//2 - 12
        y_ebot = max(y1,y2,y3) + EH//2 + 12
        self._rr(ax_e-5, y_etop, EW+10, y_ebot-y_etop, '#08141a', '#1a5060', r=5, lw=1.5)
        self.create_text(ax_e+EW//2, y_etop-14, text='NCS1014  ·  Site A',
                         fill='#38a8c8', font=(SANS,10,'bold'), anchor='center')
        self._dot(ax_e+EW+5, y_etop, conn14a)

        for slot, fy in [(3,y3),(2,y2),(1,y1)]:
            col = F1C if slot==1 else (F2C if slot==2 else F3C)
            pd0 = a14.ports.get((slot,0), PortData())
            pd1 = a14.ports.get((slot,1), PortData())
            def _fmt(v, fmt='+.1f'):
                try: return f'{float(v.split()[0]):{fmt}}'
                except: return v.split()[0] if (v and v!='—') else '—'
            self._edfa_box(ax_e, fy-EH//2, EW, EH, slot,
                           _fmt(pd0.get('Total Tx Power')),
                           _fmt(pd0.get('Egress Ampli Gain'), '.1f'),
                           _fmt(pd1.get('Total Rx Power')),
                           _fmt(pd1.get('Egress Ampli Gain'), '.1f'),
                           col, conn=conn14a)
            self._tri(ax_e+EW, fy-5, 6, 'R', col)

        self._line(ax_ps1+PSW, ps1y+PSH//2, ax_e, y1, F1C, 1, (4,4))
        self._line(ax_ps3+PSW, ps3y+PSH//4, ax_e, y3, F3C, 1, (4,4))
        self._line(ax_ps3+PSW, ps3y+3*PSH//4, ax_e, y2, F2C, 1, (4,4))

        # ═══ SITE B ═══
        b1001   = d.get('b1001', DevData())
        conn1b  = b1001.state in ('ok','refreshing')
        conn14b = b14.state   in ('ok','refreshing')

        self._rr(bx_e-5, y_etop, EW+10, y_ebot-y_etop, '#08141a', '#1a6040', r=5, lw=1.5)
        self.create_text(bx_e+EW//2, y_etop-14, text='NCS1014  ·  Site B',
                         fill='#38c888', font=(SANS,10,'bold'), anchor='center')
        self._dot(bx_e-5, y_etop, conn14b)

        for slot, fy in [(3,y3),(2,y2),(1,y1)]:
            col = F1C if slot==1 else (F2C if slot==2 else F3C)
            pd0 = b14.ports.get((slot,0), PortData())
            pd1 = b14.ports.get((slot,1), PortData())
            def _fmt(v, fmt='+.1f'):
                try: return f'{float(v.split()[0]):{fmt}}'
                except: return v.split()[0] if (v and v!='—') else '—'
            self._edfa_box(bx_e, fy-EH//2, EW, EH, slot,
                           _fmt(pd0.get('Total Tx Power')),
                           _fmt(pd0.get('Egress Ampli Gain'), '.1f'),
                           _fmt(pd1.get('Total Rx Power')),
                           _fmt(pd1.get('Egress Ampli Gain'), '.1f'),
                           col, conn=conn14b)
            self._tri(bx_e-10, fy-5, 6, 'L', col)

        self._psm_box(bx_ps3, ps3y, PSW, PSH, 3, b1001.ots)
        self._dot(bx_ps3+8, ps3y+8, conn1b)
        self._psm_box(bx_ps1, ps1y, PSW, PSH, 1, b1001.ots)
        self._dot(bx_ps1+8, ps1y+8, conn1b)

        self._line(bx_e, y1, bx_ps1, ps1y+PSH//2, F1C, 1, (4,4))
        self._line(bx_e, y3, bx_ps3, ps3y+PSH//4, F3C, 1, (4,4))
        self._line(bx_e, y2, bx_ps3, ps3y+3*PSH//4, F2C, 1, (4,4))

        self._rr(bx_md, yc-MDH//2, MDW, MDH, '#0c1820', '#204060', r=6, lw=1.5)
        self.create_text(bx_md+MDW//2, yc-8, text='MD32', fill='#4888c8',
                         font=(SANS,10,'bold'), anchor='center')
        self.create_text(bx_md+MDW//2, yc+9, text='O/E', fill=DIM,
                         font=(SANS,9), anchor='center')
        self._box(bx_aw, yc-AH//2, AW, AH, '400G ZRP',
                  ('AWS',), hdr_bg='#4a1a8a', body='#1a0a2e',
                  body_font=(SANS, 16, 'bold'))

        # legend
        lx, ly = 10, H-12
        for sym, col, txt in [('━',F3C,'PATH-3'),('━',F2C,'PATH-2'),
                               ('━',F1C,'PATH-1'),('●',GRN,'Connected'),('●',RED,'Disconnected')]:
            self.create_text(lx, ly, text=sym, fill=col, font=(MONO,10,'bold'), anchor='w')
            self.create_text(lx+15, ly, text=txt, fill=DIM, font=(SANS,9), anchor='w')
            lx += len(txt)*5 + 22

# ─────────────────────────────────────────────────────────────────────
# ─────────────────────────────────────────────────────────────────────
#  STYLED  TREEVIEW  HELPER
# ─────────────────────────────────────────────────────────────────────
_style_counter=0
def _make_tv(parent, cols, widths, height=8, anchors=None):
    global _style_counter
    _style_counter+=1
    sid=f'TV{_style_counter}.Treeview'
    st=ttk.Style()
    st.configure(sid,background=PNL2,foreground=TXT,fieldbackground=PNL2,
                 rowheight=18,font=MN(8))
    st.configure(f'{sid}.Heading',background=PNL,foreground=DIM,
                 font=SN(8,True),relief='flat')
    st.map(sid,background=[('selected',SEL)],foreground=[('selected',TXT)])
    tv=ttk.Treeview(parent,columns=cols,show='headings',height=height,style=sid)
    for i,(col,w) in enumerate(zip(cols,widths)):
        anc=anchors[i] if anchors else 'w'
        tv.heading(col,text=col,anchor=anc)
        tv.column(col,width=w,anchor=anc,minwidth=50,stretch=True)
    tv.tag_configure('act',  foreground=GRN)
    tv.tag_configure('stdby',foreground=DIM)
    tv.tag_configure('na',   foreground=AMB)
    tv.tag_configure('err',  foreground=RED)
    tv.tag_configure('warn', foreground=AMB)
    return tv

# ─────────────────────────────────────────────────────────────────────
#  DEVICE  PANEL  (NCS1001 or NCS1014)
# ─────────────────────────────────────────────────────────────────────
class DevicePanel(tk.Frame):
    def __init__(self,parent,dev_id,on_refresh,on_connect,on_disconnect,**kw):
        super().__init__(parent,bg=PNL,**kw)
        self.dev_id=dev_id
        cfg=DEVS[dev_id]
        self.hw=cfg['hw']
        self._on_refresh=on_refresh
        self._on_connect=on_connect
        self._on_disconnect=on_disconnect
        self._refreshing=False

        self._build_header(cfg)
        if self.hw=='NCS1001':
            self._build_psm_panels()
        else:
            self._build_edfa_nb()

    # ── HEADER (shared) ──────────────────────────────────────────
    def _build_header(self,cfg):
        self._connected = False
        hdr=tk.Frame(self,bg=PNL2)
        hdr.pack(fill='x',padx=2,pady=(2,0))

        # Coloured left accent bar
        accent='#1a3f9a' if cfg['site']=='A' else '#1a6c38'
        tk.Frame(hdr,bg=accent,width=4).pack(side='left',fill='y')

        inner=tk.Frame(hdr,bg=PNL2)
        inner.pack(side='left',fill='both',expand=True,padx=6,pady=4)

        # title + status row
        row1=tk.Frame(inner,bg=PNL2)
        row1.pack(fill='x')
        title='NCS 1001  ·  PSMs' if self.hw=='NCS1001' else 'NCS 1014  ·  EDFA2'
        tk.Label(row1,text=title,bg=PNL2,fg=TXT,
                 font=SN(10,True)).pack(side='left')
        self._dot=tk.Label(row1,text='●',bg=PNL2,fg=DIM,font=SN(11))
        self._state_lbl=tk.Label(row1,text='Disconnected',bg=PNL2,fg=DIM,
                                  font=SN(8),width=16,anchor='w')
        # NCS1014: status is shown per-slot — hide the panel-level indicators
        if self.hw == 'NCS1001':
            self._dot.pack(side='left',padx=(8,2))
            self._state_lbl.pack(side='left')
        self._ts_lbl=tk.Label(row1,text='',bg=PNL2,fg=DIM,
                               font=MN(7),anchor='w')
        self._ts_lbl.pack(side='left',padx=(6,0))
        self._spin_lbl=tk.Label(row1,text='',bg=PNL2,fg=AMB,font=SN(8))
        self._spin_lbl.pack(side='left',padx=4)

        # For NCS1001: credentials + buttons go here.
        # For NCS1014: creds live per-slot; only buttons appear here.
        self._ip   = tk.StringVar(value=cfg['defip'])
        self._user = tk.StringVar(value='cisco')
        self._pw   = tk.StringVar()

        row2 = tk.Frame(inner, bg=PNL2)
        row2.pack(fill='x', pady=(3,0))

        if self.hw == 'NCS1001':
            for lbl,var,w,show in [('IP:',self._ip,14,''),
                                     ('User:',self._user,9,''),
                                     ('Pass:',self._pw,10,'*')]:
                tk.Label(row2,text=lbl,bg=PNL2,fg=DIM,font=SN(8)).pack(side='left',padx=(0,2))
                e=tk.Entry(row2,textvariable=var,width=w,show=show,
                           bg=TBKG,fg=TXT,insertbackground=TXT,
                           relief='solid',bd=1,highlightthickness=1,
                           highlightbackground=BDR,highlightcolor=BLU,
                           font=MN(8))
                e.pack(side='left',padx=(0,6))

        # NCS1001: Connect/Refresh live here in the header.
        # NCS1014: buttons are per-slot inside _build_edfa_nb; create dummy
        #          attributes here so set_connection_state() never crashes.
        if self.hw == 'NCS1001':
            self._conn_btn=tk.Button(row2,text='⏻ Connect',
                                      bg='#183818',fg='#50e878',
                                      font=SN(8,True),relief='flat',padx=8,pady=1,
                                      cursor='hand2',activebackground='#204820',
                                      command=self._on_conn_toggle)
            self._conn_btn.pack(side='left',padx=(0,4))
            self._ref_btn=tk.Button(row2,text='↻ Refresh',
                                     bg='#1a3f9a',fg='white',
                                     font=SN(8,True),relief='flat',padx=8,pady=1,
                                     cursor='hand2',activebackground='#2050c0',
                                     state='disabled',
                                     command=lambda:self._on_refresh(self.dev_id))
            self._ref_btn.pack(side='left',padx=(0,4))
        else:
            # Dummy refs — real buttons are per-slot
            self._conn_btn = None
            self._ref_btn  = None

    def _on_conn_toggle(self):
        if self._connected:
            self._on_disconnect(self.dev_id)
        else:
            self._on_connect(self.dev_id)

    def slot_creds(self, slot):
        """Return (ip, user, pw) for a specific slot, or panel-level creds."""
        if self.hw == 'NCS1014' and hasattr(self, '_slot_ip'):
            return (self._slot_ip.get(slot, self._ip).get().strip(),
                    self._slot_user.get(slot, self._user).get().strip(),
                    self._slot_pw.get(slot, self._pw).get())
        return (self._ip.get().strip(), self._user.get().strip(), self._pw.get())

    def set_connection_state(self, connected: bool, status_msg=''):
        """Update button states and dot colour to reflect connection."""
        self._connected = connected
        if connected:
            if self._conn_btn: self._conn_btn.config(text='⏏ Disconnect',
                                                      bg='#381818',fg='#ff7070')
            if self._ref_btn:  self._ref_btn.config(state='normal')
            if self.hw == 'NCS1001':
                self._dot.config(fg=GRN)
                self._state_lbl.config(text=status_msg or 'Connected',fg=GRN)
            # Enable per-slot Refresh buttons (NCS1014) only for
            # slots whose "same as" is unchecked (independent connection)
            for sl, btn in getattr(self,'_slot_ref_btns',{}).items():
                if btn and btn.winfo_exists():
                    same_var = getattr(self,'_slot_same',{}).get(sl)
                    is_same = same_var.get() if same_var else False
                    if not is_same:
                        btn.config(state='normal')
        else:
            if self._conn_btn: self._conn_btn.config(text='⏻ Connect',
                                                      bg='#183818',fg='#50e878')
            if self._ref_btn:  self._ref_btn.config(state='disabled')
            if self.hw == 'NCS1001':
                self._dot.config(fg=DIM)
                self._state_lbl.config(text=status_msg or 'Disconnected',fg=DIM)
            # Disable per-slot Refresh buttons (NCS1014)
            for btn in getattr(self,'_slot_ref_btns',{}).values():
                if btn and btn.winfo_exists():
                    btn.config(state='disabled')

    @property
    def ip(self):
        # NCS1014: primary creds come from Slot 1's fields
        if self.hw == 'NCS1014':
            dev_slots = DEVS[self.dev_id].get('slots', SLOTS)
            s1 = dev_slots[0]
            return self._slot_ip.get(s1, self._ip).get().strip()
        return self._ip.get().strip()
    @property
    def user(self):
        if self.hw == 'NCS1014':
            dev_slots = DEVS[self.dev_id].get('slots', SLOTS)
            s1 = dev_slots[0]
            return self._slot_user.get(s1, self._user).get().strip()
        return self._user.get().strip()
    @property
    def pw(self):
        if self.hw == 'NCS1014':
            dev_slots = DEVS[self.dev_id].get('slots', SLOTS)
            s1 = dev_slots[0]
            return self._slot_pw.get(s1, self._pw).get()
        return self._pw.get()

    def set_sibling_panel(self, sibling):
        self._sibling_panel = sibling
        # If "same as" checkbox is already ticked (default for cross-device),
        # pull the sibling's credentials immediately so they're correct at
        # connect-time, without requiring the user to click the checkbox.
        for slot, sv in self._slot_same.items():
            if sv.get():
                self._apply_sibling_creds(slot)

    def _apply_sibling_creds(self, slot):
        sib = getattr(self, '_sibling_panel', None)
        if sib is None: return
        ss = DEVS[sib.dev_id].get('slots', SLOTS)[0]
        self._slot_ip[slot].set(sib._slot_ip[ss].get())
        self._slot_user[slot].set(sib._slot_user[ss].get())
        self._slot_pw[slot].set(sib._slot_pw[ss].get())

    def set_creds(self, ip, user, pw=''):
        self._ip.set(ip); self._user.set(user); self._pw.set(pw)
        # Also push to slot dicts if they exist
        if hasattr(self, '_slot_ip'):
            for sv in self._slot_ip.values():  sv.set(ip)
            for sv in self._slot_user.values(): sv.set(user)
            for sv in self._slot_pw.values():   sv.set(pw)

    # ── NCS1001 — two separate PSM panels ────────────────────────
    def _build_psm_panels(self):
        # Cascade label
        casc=tk.Frame(self,bg=PNL)
        casc.pack(fill='x',padx=4,pady=(2,0))
        tk.Label(casc,text='  ⬛ PSM Slot 1  ↓ cascaded to  ⬛ PSM Slot 3  (Revertive · WTR 120s)',
                 bg=PNL,fg=DIM,font=SN(8)).pack(side='left',padx=4)

        # Build ONE table per PSM slot (side by side)
        frame=tk.Frame(self,bg=PNL)
        frame.pack(fill='x',padx=4,pady=(4,4))
        frame.columnconfigure(0,weight=1); frame.columnconfigure(1,weight=1)
        self._psm_tvs={}
        for ci,slot in enumerate(PSM_SLOTS):
            lf=tk.LabelFrame(frame,text=f'  PSM  Slot {slot}  ',
                             bg=PNL,fg=BLU,font=SN(9,True),
                             relief='groove',bd=1)
            lf.grid(row=0,column=ci,sticky='nsew',padx=(3 if ci else 0,0 if ci else 3),pady=2)
            cols=('Port','Type','Status','TX Pwr','TX Total','RX Pwr','RX Total','RX VOA','TX VOA','Gain','Tilt')
            wids=[125,75,68,68,68,68,68,62,62,52,48]
            tv=_make_tv(lf,cols,wids,height=5,
                        anchors=['w','w','w','e','e','e','e','e','e','e','e'])
            tv.pack(fill='x',padx=2,pady=2)
            self._psm_tvs[slot]=tv

    # ── NCS1014 — stacked slot layout (outer site scroll handles scrolling) ──
    def _build_edfa_nb(self):
        """Build a stacked layout: one section per EDFA slot.
        No inner scrollbar — content packs directly so the outer site
        scrollable canvas handles all vertical scrolling.
        """
        self._slot_ip   = {}   # slot → StringVar
        self._slot_user = {}
        self._slot_pw   = {}
        self._slot_same = {}   # slot → BooleanVar  (slots 2+ only)
        self._slot_entries = {}  # slot → list of Entry widgets (for en/disable)
        self._slot_tabs = {}
        self._slot_status_dots = {}   # slot → Label (● indicator)
        self._slot_status_lbls = {}   # slot → Label (text)
        self._slot_connected   = {}   # slot → bool

        inner = self   # pack directly into the DevicePanel frame

        dev_slots = DEVS[self.dev_id].get('slots', SLOTS)
        defip = DEVS[self.dev_id]['defip']

        for slot in dev_slots:
            slc = PATH_CLR[slot]
            path_lbl = PATH_LBL.get(slot, f'Slot {slot}')

            # ── slot credential vars ─────────────────────────────────
            _sd = SLOT_DEFAULTS.get((self.dev_id, slot), ())
            sv_ip   = tk.StringVar(value=_sd[0] if _sd else defip)
            sv_user = tk.StringVar(value=_sd[1] if _sd else 'cisco')
            sv_pw   = tk.StringVar(value=_sd[2] if _sd else '')
            self._slot_ip[slot]   = sv_ip
            self._slot_user[slot] = sv_user
            self._slot_pw[slot]   = sv_pw

            # ── section frame ────────────────────────────────────────
            sf = tk.LabelFrame(inner,
                               text=f'  {path_lbl}  ·  Slot {slot}  EDFA2  ',
                               bg=PNL, fg=slc, font=SN(9, True),
                               relief='groove', bd=1)
            sf.pack(fill='x', padx=4, pady=(4,0))

            # ── credential row ───────────────────────────────────────
            cr = tk.Frame(sf, bg=PNL)
            cr.pack(fill='x', padx=4, pady=(3,2))
            entries = []

            # Checkbox for non-first slots, OR devices with same_as_dev
            _same_as_dev = DEVS[self.dev_id].get('same_as_dev')
            is_secondary = (slot != dev_slots[0]) or (_same_as_dev is not None)
            if is_secondary:
                sv_same = tk.BooleanVar(value=True)
                self._slot_same[slot] = sv_same
                _same_as_dev = DEVS[self.dev_id].get('same_as_dev')
                if slot != dev_slots[0]:
                    prev_slot = dev_slots[dev_slots.index(slot) - 1]
                    prev_slot_lbl = 'Slot ' + str(prev_slot)
                else:
                    sib_s = DEVS.get(_same_as_dev or '', {}).get('slots', SLOTS)
                    prev_slot = (sib_s or [1])[0]
                    prev_slot_lbl = (_same_as_dev or '') + ' Slot ' + str(prev_slot)

                def _make_toggle(sl, psl, _sv_ip, _sv_user, _sv_pw,
                                 _prev_ip, _prev_user, _prev_pw, _entries):
                    def _toggle(*_):
                        if self._slot_same[sl].get():
                            # inherit from prev slot
                            _sv_ip.set(_prev_ip.get())
                            _sv_user.set(_prev_user.get())
                            _sv_pw.set(_prev_pw.get())
                            for e in _entries: e.config(state='disabled')
                            # trace prev slot so changes propagate
                            _prev_ip.trace_add('write',
                                lambda *a: _sv_ip.set(_prev_ip.get()) if self._slot_same.get(sl, tk.BooleanVar()).get() else None)
                        else:
                            for e in _entries: e.config(state='normal')
                    return _toggle

                # For cross-device "same as" (e.g. b1014b→b1014), the prev
                # slot lives on a different panel set later via set_sibling_panel.
                # Use sv_* as placeholders — _make_cb calls _apply_sibling_creds.
                _use_sib = (slot == dev_slots[0] and DEVS[self.dev_id].get('same_as_dev'))
                if _use_sib:
                    prev_ip   = sv_ip    # safe placeholder
                    prev_user = sv_user
                    prev_pw   = sv_pw
                else:
                    prev_ip   = self._slot_ip[prev_slot]
                    prev_user = self._slot_user[prev_slot]
                    prev_pw   = self._slot_pw[prev_slot]

                def _make_cb(sl, _pip, _pu, _pp, _us):
                    def _cmd():
                        chk = self._slot_same[sl].get()
                        if chk:
                            if _us:
                                self._apply_sibling_creds(sl)
                            else:
                                self._slot_ip[sl].set(_pip.get())
                                self._slot_user[sl].set(_pu.get())
                                self._slot_pw[sl].set(_pp.get())
                        # Grey/ungrey credential fields
                        for e in self._slot_entries.get(sl, []):
                            e.config(state='disabled' if chk else 'normal')
                        # Grey/ungrey per-slot Connect/Refresh buttons
                        cb_state = 'disabled' if chk else 'normal'
                        cb_btn = getattr(self,'_slot_conn_btns',{}).get(sl)
                        rb_btn = getattr(self,'_slot_ref_btns', {}).get(sl)
                        if cb_btn: cb_btn.config(state=cb_state)
                        if rb_btn: rb_btn.config(state='disabled' if chk else
                                                  ('normal' if self._connected else 'disabled'))
                    return _cmd

                cb = tk.Checkbutton(cr,
                                    text='Same as ' + prev_slot_lbl,
                                    variable=sv_same,
                                    bg=PNL, fg=DIM, selectcolor=PNL2,
                                    activebackground=PNL, font=SN(8),
                                    command=_make_cb(
                                        slot,
                                        self._slot_ip.get(prev_slot, sv_ip),
                                        self._slot_user.get(prev_slot, sv_user),
                                        self._slot_pw.get(prev_slot, sv_pw),
                                        _use_sib))
                cb.pack(side='left', padx=(0,8))

            for lbl,var,w,show in [('IP:',sv_ip,13,''),
                                    ('User:',sv_user,8,''),
                                    ('Pass:',sv_pw,9,'*')]:
                tk.Label(cr, text=lbl, bg=PNL, fg=DIM,
                         font=SN(8)).pack(side='left', padx=(0,2))
                e = tk.Entry(cr, textvariable=var, width=w, show=show,
                             bg=TBKG, fg=TXT, insertbackground=TXT,
                             relief='solid', bd=1, highlightthickness=1,
                             highlightbackground=BDR, highlightcolor=BLU,
                             font=MN(8))
                e.pack(side='left', padx=(0,5))
                entries.append(e)

            self._slot_entries[slot] = entries

            # ── per-slot Connect / Refresh buttons ──────────────────────────
            if not hasattr(self, '_slot_conn_btns'): self._slot_conn_btns = {}
            if not hasattr(self, '_slot_ref_btns'):  self._slot_ref_btns  = {}
            is_same_checked = is_secondary and True   # default: same-as ticked

            def _make_slot_toggle(sl):
                def _toggle():
                    # Read button text to determine current state — avoids
                    # stale _slot_connected values causing reconnect instead of disconnect
                    btn = self._slot_conn_btns.get(sl)
                    txt = btn.cget('text') if btn else ''
                    if 'Disconnect' in txt:
                        self._on_disconnect(self.dev_id)
                    else:
                        self._on_connect(self.dev_id, sl)
                return _toggle
            conn_btn = tk.Button(cr, text='⏻ Connect',
                                  bg='#183818', fg='#50e878',
                                  font=SN(8,True), relief='flat', padx=6, pady=1,
                                  cursor='hand2', activebackground='#204820',
                                  state='disabled' if is_same_checked else 'normal',
                                  command=_make_slot_toggle(slot))
            conn_btn.pack(side='left', padx=(4,0))
            ref_btn  = tk.Button(cr, text='↻',
                                  bg='#1a3f9a', fg='white',
                                  font=SN(8,True), relief='flat', padx=6, pady=1,
                                  cursor='hand2', activebackground='#2050c0',
                                  state='disabled',
                                  command=lambda did=self.dev_id: self._on_refresh(did))
            ref_btn.pack(side='left', padx=(2,0))
            self._slot_conn_btns[slot] = conn_btn
            self._slot_ref_btns[slot]  = ref_btn
            self._slot_connected[slot] = False

            # Per-slot connection status indicator (dot + label)
            slot_dot = tk.Label(cr, text='●', bg=PNL, fg=DIM, font=SN(10))
            slot_dot.pack(side='left', padx=(6, 2))
            slot_lbl = tk.Label(cr, text='Disconnected', bg=PNL, fg=DIM,
                                font=SN(8), width=13, anchor='w')
            slot_lbl.pack(side='left')
            self._slot_status_dots[slot] = slot_dot
            self._slot_status_lbls[slot] = slot_lbl

            # Apply initial disabled state if "same as" is checked.
            # Use is_secondary (covers both slot-within-device and cross-device cases).
            if is_secondary and self._slot_same.get(slot, tk.BooleanVar()).get():
                # Only copy parent creds if this slot has no explicit SLOT_DEFAULTS override
                has_override = (self.dev_id, slot) in SLOT_DEFAULTS
                if not _use_sib and not has_override:
                    sv_ip.set(self._slot_ip.get(prev_slot, sv_ip).get())
                    sv_user.set(self._slot_user.get(prev_slot, sv_user).get())
                    sv_pw.set(self._slot_pw.get(prev_slot, sv_pw).get())
                # always grey the fields
                for e in entries: e.config(state='disabled')

            # ── BST + PRE tables side by side ───────────────────────
            row_f = tk.Frame(sf, bg=PNL)
            row_f.pack(fill='x', padx=2, pady=(0,2))
            row_f.columnconfigure(0, weight=1)
            row_f.columnconfigure(1, weight=1)

            for ci, (pname, pcolor) in enumerate([
                    (f'Port 0  (Line · BST)  —  Tx / Boost', slc),
                    ('Port 1  (Com  · PRE)  —  Rx / Pre-Amp', CYN)]):
                lf = tk.LabelFrame(row_f, text=f'  {pname}  ',
                                   bg=PNL, fg=pcolor, font=SN(8),
                                   relief='groove', bd=1)
                lf.grid(row=0, column=ci, sticky='nsew',
                        padx=(0 if ci else 2, 2 if ci else 0), pady=2)
                tv = _make_tv(lf, ('Parameter','Value'), (185,115),
                              height=10, anchors=['w','e'])
                tv.pack(fill='both', expand=True, padx=1, pady=1)
                if ci==0: tv0=tv
                else:     tv1=tv

            # ── Span loss row ────────────────────────────────────────
            slf = tk.LabelFrame(sf, text=f'  Span Loss — Slot {slot}  ',
                                bg=PNL, fg=slc, font=SN(8),
                                relief='groove', bd=1)
            slf.pack(fill='x', padx=2, pady=(0,4))
            sl_cols = ('Rx Span','Rx OSC','Rx Signal','Tx Span','Tx OSC','Tx Signal')
            sl_tv = _make_tv(slf, sl_cols, [80]*6, height=2,
                             anchors=['center']*6)
            sl_tv.pack(fill='x', padx=1, pady=1)

            self._slot_tabs[slot] = {'tv0':tv0, 'tv1':tv1, 'sl_tv':sl_tv}

    # ── DATA UPDATE (static — never clears old data unless new data arrives) ──
    def update(self,d:DevData):
        if d.state=='refreshing':
            self._spin_lbl.config(text='⟳  Retrieving…')
            return  # keep old data visible — do NOT change connection state

        self._spin_lbl.config(text='')
        if d.ts: self._ts_lbl.config(text=d.ts,fg=DIM)

        if d.state=='error':
            self._state_lbl.config(text=d.msg[:28] if d.msg else 'Error',fg=RED)
            self._dot.config(fg=RED)
            return

        if d.state=='ok':
            if self.hw=='NCS1001':
                self._update_psm(d)
            else:
                self._update_edfa(d)

    def _update_psm(self,d:DevData):
        for slot,tv in self._psm_tvs.items():
            if not d.ots: return
            tv.delete(*tv.get_children())
            # Match both slash and underscore formats
            slot_prefix=f'0/{slot}/0/'
            rows=[r for r in d.ots
                  if slot_prefix in r.port or f'0_{slot}_0_' in r.port]
            for r in rows:
                if   r.status=='Active':  tag='act'
                elif r.status=='Standby': tag='stdby'
                elif r.status=='N/A':     tag='na'
                else: tag=''
                tv.insert('','end',
                           values=(r.port, r.ptype, r.status,
                                   r.tx_pwr, r.tx_tot, r.rx_pwr, r.rx_tot,
                                   r.rx_voa, r.tx_voa, r.ampli_gain, r.ampli_tilt),
                           tags=(tag,))

    def _update_edfa(self,d:DevData):
        def _color(k,v):
            try:
                fv=float(re.split(r'[\s,]',v)[0])
                kl=k.lower()
                if 'rx power' in kl or 'rx signal' in kl:
                    return 'err' if fv<-28 else ('warn' if fv<-26 else 'act')
                if 'tx power' in kl or 'tx signal' in kl:
                    return 'warn' if fv<-2 else 'act'
                if 'gain' in kl: return 'warn' if fv<5 else 'act'
            except: pass
            v2=v.lower()
            if 'up' in v2 or 'green' in v2 or 'in service' in v2 or 'none' in v2: return 'act'
            if 'down' in v2 or 'out' in v2 or 'alarm' in v2: return 'err'
            return ''
        for slot,tabs in self._slot_tabs.items():
            for pn,tvk in [(0,'tv0'),(1,'tv1')]:
                pd=d.ports.get((slot,pn),None)
                if pd is None or not pd.params: continue
                tv=tabs[tvk]; tv.delete(*tv.get_children())
                for k,v in pd.params.items():
                    tv.insert('','end',values=(k,v),tags=(_color(k,v),))
            # Only update span table if this poll actually returned span for this slot
            sl=next((s for s in d.span if s.slot==slot),None)
            if sl is not None:
                sl_tv=tabs['sl_tv']; sl_tv.delete(*sl_tv.get_children())
                sl_tv.insert('','end',
                         values=(sl.rx, sl.rx_osc, sl.rx_sig,
                                 sl.tx, sl.tx_osc, sl.tx_sig))

    def set_slot_connection_state(self, slot, state, msg=''):
        """Update the per-slot ● dot and status label.
        state: 'connecting' | 'connected' | 'disconnected' | 'error'
        """
        dot = self._slot_status_dots.get(slot)
        lbl = self._slot_status_lbls.get(slot)
        btn = getattr(self, '_slot_conn_btns', {}).get(slot)
        ref = getattr(self, '_slot_ref_btns',  {}).get(slot)

        color_map = {'connecting': AMB, 'connected': GRN,
                     'disconnected': DIM, 'error': RED}
        text_map  = {'connecting': 'Connecting…', 'connected': 'Connected',
                     'disconnected': 'Disconnected', 'error': msg or 'Error'}
        col  = color_map.get(state, DIM)
        text = text_map.get(state, state)

        if dot and dot.winfo_exists(): dot.config(fg=col)
        if lbl and lbl.winfo_exists(): lbl.config(text=text[:16], fg=col)

        connected = (state == 'connected')
        self._slot_connected[slot] = connected

        # Re-enable/update connect button
        if btn and btn.winfo_exists():
            if state == 'connecting':
                btn.config(state='disabled')
            else:
                btn.config(state='normal',
                           text='⏏ Disconnect' if connected else '⏻ Connect',
                           bg='#381818' if connected else '#183818',
                           fg='#ff7070' if connected else '#50e878')
        # Enable refresh only when connected
        if ref and ref.winfo_exists():
            ref.config(state='normal' if connected else 'disabled')

        # Enable refresh for any slot that shares this session via "same as"
        if connected:
            for sl, sv in self._slot_same.items():
                if sv.get():   # this slot is "same as" some other slot
                    ref = self._slot_ref_btns.get(sl)
                    if ref and ref.winfo_exists():
                        ref.config(state='normal')
                    # mirror status to sibling slots for visual clarity
                    d2 = self._slot_status_dots.get(sl)
                    l2 = self._slot_status_lbls.get(sl)
                    if d2 and d2.winfo_exists(): d2.config(fg=GRN)
                    if l2 and l2.winfo_exists(): l2.config(text='Shared', fg=GRN)
                    self._slot_connected[sl] = True

        # Mirror into the panel-level header: connected if ANY slot is connected
        any_conn = any(self._slot_connected.values())
        self.set_connection_state(any_conn)

    def clear(self):
        """Zero out all table data, leave connection state intact."""
        self._spin_lbl.config(text='')
        self._ts_lbl.config(text='')
        if self.hw=='NCS1001':
            for tv in self._psm_tvs.values():
                tv.delete(*tv.get_children())
        else:
            for tabs in self._slot_tabs.values():
                for tvk in ('tv0','tv1','sl_tv'):
                    tabs[tvk].delete(*tabs[tvk].get_children())

# ─────────────────────────────────────────────────────────────────────
#  CONFIG  PERSISTENCE
# ─────────────────────────────────────────────────────────────────────
def load_config():
    try:
        if os.path.exists(CONFIG_FILE):
            return json.load(open(CONFIG_FILE))
    except: pass
    return {}

def save_config(panels):
    cfg={}
    for dev_id,panel in panels.items():
        cfg[dev_id]={'ip':panel.ip,'user':panel.user,'pw':panel.pw}
    try: json.dump(cfg,open(CONFIG_FILE,'w'),indent=2)
    except: pass

# ─────────────────────────────────────────────────────────────────────
#  INTER-THREAD  MESSAGE  TYPES
# ─────────────────────────────────────────────────────────────────────
@dataclass
class _ConnResult:
    """Sent by _connect_device worker thread back to UI queue."""
    dev_id: str
    ok:     bool
    err:    str = ''
    slot:   int = 0   # which slot's button triggered the connect (0 = panel-level)

# ─────────────────────────────────────────────────────────────────────
#  MAIN  APPLICATION
# ─────────────────────────────────────────────────────────────────────
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('NCS Optical Network Monitor  v2.0')
        self.configure(bg=BG)
        self.minsize(1100,720)
        self.geometry('1520x980')
        self._demo    =tk.BooleanVar(value=False)
        self._poll_var=tk.StringVar(value='Manual')
        self._poll_job=None
        self._data:Dict[str,DevData]={k:DevData(dev_id=k) for k in DEVS}
        self._q:queue.Queue=queue.Queue()
        self._cfg=load_config()

        self._polling = {k: False for k in DEVS}  # dev_id → currently polling
        self._apply_style()
        self._build_ui()
        self._check_queue()
        self._load_saved_creds()

    def _apply_style(self):
        s=ttk.Style(self)
        try: s.theme_use('clam')
        except: pass
        s.configure('TNotebook',background=PNL,borderwidth=0,tabmargins=[2,4,2,0])
        s.configure('TNotebook.Tab',background=PNL2,foreground=DIM,
                    padding=[12,4],font=SN(8))
        s.map('TNotebook.Tab',background=[('selected',PNL)],
              foreground=[('selected',TXT)],expand=[('selected',[1,1,1,0])])
        s.configure('TScrollbar',background=PNL2,troughcolor=TBKG,
                    arrowcolor=DIM,borderwidth=0,relief='flat')
        s.configure('TPanedwindow',background=BDR)
        s.configure('TCombobox',fieldbackground=TBKG,background=PNL2,
                    foreground=TXT,selectbackground=SEL,
                    insertcolor=TXT,font=MN(8))
        s.map('TCombobox',fieldbackground=[('readonly',TBKG)],
              foreground=[('readonly',TXT)])
        # Re-style all Treeview instances with current theme colours
        for sid_suffix in ['OTS','KV','SP']:
            for sid in [n for n in s.theme_names() or [] if sid_suffix in n]:
                try:
                    s.configure(f'{sid}.Treeview',background=PNL2,foreground=TXT,
                                fieldbackground=PNL2)
                    s.configure(f'{sid}.Treeview.Heading',background=PNL,
                                foreground=DIM)
                    s.map(f'{sid}.Treeview',background=[('selected',SEL)],
                          foreground=[('selected',TXT)])
                except Exception:
                    pass
        # Blanket restyle all Treeview styles
        for sid in list(s.element_options('.')):
            pass
        try:
            # Update every TV* style created by _make_tv
            import re as _re
            for sname in s.theme_names():
                pass
            # Walk all style names and update any TV*.Treeview
            for sname in [f'TV{i}.Treeview' for i in range(1, _style_counter+1)]:
                try:
                    s.configure(sname, background=PNL2, foreground=TXT,
                                fieldbackground=PNL2)
                    s.configure(f'{sname}.Heading', background=PNL, foreground=DIM)
                    s.map(sname, background=[('selected', SEL)],
                          foreground=[('selected', TXT)])
                except Exception:
                    pass
        except Exception:
            pass

    def _build_ui(self):
        # ── toolbar ──────────────────────────────────────────────
        tb=tk.Frame(self,bg=PNL2,pady=5)
        tb.pack(fill='x')
        tk.Frame(tb,bg='#1a3f9a',width=4).pack(side='left',fill='y')
        tk.Label(tb,text='  ◈  NCS OPTICAL NETWORK MONITOR  v2',
                 bg=PNL2,fg=BLU,font=SN(12,True),padx=6).pack(side='left')

        # right-side controls
        rc=tk.Frame(tb,bg=PNL2)
        rc.pack(side='right',padx=10)

        def _btn(txt,bg,fg,cmd,abg=None):
            return tk.Button(rc,text=txt,bg=bg,fg=fg,font=SN(9,True),
                             relief='flat',padx=10,pady=3,cursor='hand2',
                             activebackground=abg or bg,command=cmd)

        _btn('  ↻  Refresh All  ','#1a3f9a','white',self._refresh_all).pack(side='right',padx=4)
        self._stop_btn=_btn('■ Stop','#883333','white',self._stop_polling)
        _btn('  ⊘  Clear All  ','#383020','#e0c060',self._clear_all).pack(side='right',padx=4)
        self._connall_btn=_btn('  ⏻  Connect All  ','#183818','#50e878',self._connect_all)
        self._connall_btn.pack(side='right',padx=4)
        tk.Label(rc,text='Auto-poll:',bg=PNL2,fg=DIM,
                 font=SN(8)).pack(side='right',padx=(12,3))
        cb=ttk.Combobox(rc,textvariable=self._poll_var,values=POLL_OPTS,
                        width=8,state='readonly',font=SN(8))
        cb.pack(side='right')
        cb.bind('<<ComboboxSelected>>',self._on_poll)

        self._demo_btn=tk.Button(rc,text=' DEMO ',
                                  bg='#3a2800',fg='#ffb030',
                                  font=SN(9,True),relief='solid',bd=1,
                                  padx=6,pady=2,cursor='hand2',
                                  activebackground='#503800',
                                  command=self._on_demo)
        self._demo_btn.pack(side='right',padx=8)
        self._update_demo_btn()

        self._theme_btn = tk.Button(rc, text='☀ Light',
                                    bg='#1e1e2e', fg='#aabbcc',
                                    font=SN(9, True), relief='flat',
                                    padx=8, pady=2, cursor='hand2',
                                    activebackground='#2a2a3e',
                                    command=self._toggle_theme)
        self._theme_btn.pack(side='right', padx=4)

        if not _SSH:
            tk.Label(rc,text='⚠ paramiko not installed',bg=PNL2,
                     fg=AMB,font=SN(8)).pack(side='right',padx=8)

        # ── status bar (bottom) ───────────────────────────────────
        self._status=tk.Label(self,text='  ◈  Ready',
                              bg=PNL2,fg=DIM,font=SN(8),anchor='w',pady=3)
        self._status.pack(fill='x',side='bottom')

        # ── vertical split: topology top, panels below ──────────
        vp = tk.PanedWindow(self, orient='vertical', bg='#1a2535',
                            sashwidth=6, sashrelief='flat', sashpad=2)
        vp.pack(fill='both', expand=True)

        tf = tk.Frame(vp, bg=TBKG)
        vp.add(tf, minsize=180)
        self._topo = TopologyCanvas(tf)
        self._topo.pack(fill='both', expand=True, padx=2, pady=2)

        # ── single scrollable area (bottom pane) ─────────────────
        scroll_outer = tk.Frame(vp, bg=BG)
        vp.add(scroll_outer, minsize=300)

        self._main_cv  = tk.Canvas(scroll_outer, bg=BG, highlightthickness=0)
        self._main_vsb = ttk.Scrollbar(scroll_outer, orient='vertical',
                                       command=self._main_cv.yview)
        self._main_cv.configure(yscrollcommand=self._main_vsb.set)
        self._main_vsb.pack(side='right', fill='y')
        self._main_cv.pack(side='left', fill='both', expand=True)

        inner = tk.Frame(self._main_cv, bg=BG)
        win   = self._main_cv.create_window((0,0), window=inner, anchor='nw')
        self._main_cv.bind('<Configure>',
            lambda e, c=self._main_cv, w=win: c.itemconfig(w, width=c.winfo_width()))
        inner.bind('<Configure>',
            lambda e, c=self._main_cv: c.configure(scrollregion=c.bbox('all')))
        self._main_cv.bind_all('<MouseWheel>',
            lambda e, c=self._main_cv: c.yview_scroll(int(-1*(e.delta/120)),'units'))

        # two columns inside inner frame (Site A | Site B)
        inner.columnconfigure(0, weight=1)
        inner.columnconfigure(1, weight=1)

        self._panels_a = self._build_site(inner, 'A', col=0)
        self._panels_b = self._build_site(inner, 'B', col=1)

    def _build_site(self, parent, site, col):
        outer = tk.Frame(parent, bg=BG)
        outer.grid(row=0, column=col, sticky='nsew', padx=(0, 3 if col==0 else 0))

        hdr_bg = SITE_A_HDR if site=='A' else SITE_B_HDR
        hdr = tk.Frame(outer, bg=hdr_bg)
        hdr.pack(fill='x')
        tk.Frame(hdr, bg=GRN if site=='B' else BLU, width=4).pack(side='left', fill='y')
        tk.Label(hdr, text=f'  ◈  SITE  {site}', bg=hdr_bg, fg='white',
                 font=SN(11,True), pady=5, padx=8).pack(side='left')

        panels = {}
        for dev_id, cfg in DEVS.items():
            if cfg['site'] != site: continue
            p = DevicePanel(outer, dev_id,
                            on_refresh=self._refresh_device,
                            on_connect=self._connect_device,
                            on_disconnect=self._disconnect_device)
            p.pack(fill='x', padx=6, pady=5)
            tk.Frame(outer, bg=BDR, height=1).pack(fill='x', padx=10)
            panels[dev_id] = p
        for dev_id, panel in panels.items():
            sib_id = DEVS[dev_id].get('same_as_dev')
            if sib_id and sib_id in panels:
                panel.set_sibling_panel(panels[sib_id])
        return panels

    @property
    def _all_panels(self): return {**self._panels_a,**self._panels_b}

    def _load_saved_creds(self):
        for dev_id,panel in self._all_panels.items():
            c=self._cfg.get(dev_id,{})
            if c.get('ip'):   panel._ip.set(c['ip'])
            if c.get('user'): panel._user.set(c['user'])
            if c.get('pw'):   panel._pw.set(c['pw'])
            # Also populate slot dicts for NCS1014 panels
            if panel.hw == 'NCS1014' and hasattr(panel, '_slot_ip'):
                for sl, sv in panel._slot_ip.items():
                    # Only set unchecked (independent) slots, or slot 1
                    is_same = panel._slot_same.get(sl, tk.BooleanVar(value=False)).get()
                    if not is_same:
                        if c.get('ip'):   sv.set(c['ip'])
                        if c.get('user'): panel._slot_user[sl].set(c.get('user','cisco'))
                        if c.get('pw'):   panel._slot_pw[sl].set(c.get('pw',''))

    # ── demo button appearance ────────────────────────────────────
    def _update_demo_btn(self):
        if self._demo.get():
            self._demo_btn.config(bg='#503800',fg='#ffb030',
                                   relief='solid',text=' DEMO  ON ')
        else:
            self._demo_btn.config(bg='#1e1e1e',fg='#555555',
                                   relief='flat',text=' DEMO  OFF ')

    # ── theme toggle ──────────────────────────────────────────────
    def _toggle_theme(self):
        name = 'light' if _THEME_NAME == 'dark' else 'dark'
        _apply_theme_globals(name)

        if name == 'light':
            self._theme_btn.config(text='🌙 Dark',  bg='#d8dce8', fg='#1a2030',
                                   activebackground='#c8ccd8')
        else:
            self._theme_btn.config(text='☀ Light', bg='#1e1e2e', fg='#aabbcc',
                                   activebackground='#2a2a3e')
        self._restyle(self)
        self._apply_style()          # re-apply ttk styles

        self._update_status()

    def _restyle(self, widget):
        """Recursively re-apply current theme colours to all tk widgets."""
        wtype = widget.winfo_class()
        try:
            if wtype in ('Frame', 'Labelframe'):
                widget.configure(bg=BG if widget.master and
                                 widget.master.winfo_class() == 'Canvas' else PNL)
            elif wtype == 'Label':
                widget.configure(bg=widget.master.cget('bg') if hasattr(widget.master,'cget') else PNL2,
                                 fg=TXT)
            elif wtype == 'Entry':
                widget.configure(bg=TBKG, fg=TXT, insertbackground=TXT,
                                 highlightbackground=BDR, highlightcolor=BLU)
            elif wtype == 'Canvas':
                widget.configure(bg=TBKG)
            elif wtype == 'Button':
                # Leave accent buttons (Refresh, Connect, etc.) alone — only restyle
                # structural frames inside panels
                pass
        except Exception:
            pass
        for child in widget.winfo_children():
            self._restyle(child)
        # Special case: re-tint the main window and scrollable canvases
        try:
            if wtype == 'Tk':
                widget.configure(bg=BG)
        except Exception:
            pass

    # ── connect / disconnect (persistent SSH) ─────────────────────
    def _connect_device(self, dev_id, slot=None):
        panel = self._all_panels[dev_id]
        save_config(self._all_panels)
        # Use slot-specific credentials if a slot was specified (per-slot buttons)
        # otherwise fall back to Slot 1 / panel-level creds
        if slot is not None:
            ip, user, pw = panel.slot_creds(slot)
            # Update per-slot status → Connecting
            panel.set_slot_connection_state(slot, 'connecting')
        else:
            ip, user, pw = panel.ip, panel.user, panel.pw
            panel._state_lbl.config(text='Connecting…', fg=AMB)
            panel._dot.config(fg=AMB)
            if panel._conn_btn: panel._conn_btn.config(state='disabled')
        def _work():
            ok, err = _SSH_MGR.connect(dev_id, ip, user, pw)
            self._q.put(_ConnResult(dev_id=dev_id, ok=ok, err=err,
                                    slot=slot or 0))
        threading.Thread(target=_work, daemon=True).start()

    def _disconnect_device(self, dev_id):
        _SSH_MGR.disconnect(dev_id)
        panel = self._all_panels[dev_id]
        if panel.hw == 'NCS1014':
            # Reset all per-slot statuses (including shared-session siblings)
            for sl in list(getattr(panel, '_slot_connected', {}).keys()):
                panel.set_slot_connection_state(sl, 'disconnected')
                # also reset "Shared" label siblings
                d2 = panel._slot_status_dots.get(sl)
                l2 = panel._slot_status_lbls.get(sl)
                if d2 and d2.winfo_exists(): d2.config(fg=DIM)
                if l2 and l2.winfo_exists(): l2.config(text='Disconnected', fg=DIM)
                panel._slot_connected[sl] = False
        else:
            panel.set_connection_state(False)
            if panel._conn_btn: panel._conn_btn.config(state='normal')
        # Keep data tables intact
        self._update_status()

    # ── refresh (uses existing session) ───────────────────────────
    def _refresh_device(self, dev_id):
        panel = self._all_panels[dev_id]
        demo  = self._demo.get()
        if not demo and not _SSH_MGR.is_connected(dev_id):
            return
        if self._polling.get(dev_id):
            return
        self._polling[dev_id] = True
        d = DevData(dev_id=dev_id, state='refreshing')
        panel.update(d)
        # Build per-slot IP map so the poller uses the right session per slot.
        # For "same as" slots the StringVar may be stale if the user typed a new
        # IP into the parent field after the checkbox was last toggled.
        # Re-resolve at refresh time by following the same-as chain so child
        # slots always use the parent's current effective IP.
        slot_ips = {}
        if panel.hw == 'NCS1014' and hasattr(panel, '_slot_ip'):
            dev_slots = DEVS[dev_id].get('slots', SLOTS)
            # First pass: collect IPs for independent slots (same-as unchecked)
            for sl in dev_slots:
                sv_same = panel._slot_same.get(sl)
                if sv_same and sv_same.get():
                    pass  # handled below
                else:
                    sv = panel._slot_ip.get(sl)
                    if sv:
                        ip_val = sv.get().strip()
                        if ip_val:
                            slot_ips[sl] = ip_val
            # Second pass: "same as" slots inherit parent's resolved IP.
            # Iterate in order so parent is always resolved before child.
            for sl in dev_slots:
                sv_same = panel._slot_same.get(sl)
                if not (sv_same and sv_same.get()):
                    continue
                # Walk up the chain until we reach an independent slot
                src = sl
                for _ in range(len(dev_slots)):
                    idx = dev_slots.index(src)
                    if idx == 0:
                        break
                    parent = dev_slots[idx - 1]
                    ps = panel._slot_same.get(parent)
                    src = parent
                    if not (ps and ps.get()):
                        break  # parent is independent — use its IP
                slot_ips[sl] = slot_ips.get(src) or slot_ips.get(sl, '')
        Poller(dev_id, panel.ip, panel.user, panel.pw,
               self._q, demo=demo, slot_ips=slot_ips).start()
        self._update_status()

    def _refresh_all(self):
        demo = self._demo.get()
        for dev_id in DEVS:
            panel = self._all_panels[dev_id]
            if demo or _SSH_MGR.is_connected(dev_id):
                self._refresh_device(dev_id)

    def _connect_all(self):
        """Connect (or disconnect) every independent slot — i.e. those without
        a Same-as checkbox, or where the checkbox is unchecked.
        Button label toggles between Connect All and Disconnect All based on
        whether any qualifying session is currently connected.
        """
        # Gather all "independent" (ip, user, pw) entries across all NCS1014 panels
        # plus each NCS1001 panel.  A slot is independent when it has no same-as
        # checkbox OR its checkbox is unchecked.
        any_connected = False
        targets = []   # list of (dev_id, slot_or_None)
        for dev_id, panel in self._all_panels.items():
            if panel.hw == 'NCS1014':
                dev_slots = DEVS[dev_id].get('slots', SLOTS)
                for sl in dev_slots:
                    same_var = panel._slot_same.get(sl)
                    if same_var is None or not same_var.get():
                        # Independent slot
                        targets.append((dev_id, sl))
                        if panel._slot_connected.get(sl):
                            any_connected = True
            else:
                targets.append((dev_id, None))
                if _SSH_MGR.is_connected(dev_id):
                    any_connected = True

        if any_connected:
            # Disconnect all
            for dev_id, slot in targets:
                self._disconnect_device(dev_id)
            self._connall_btn.config(text='  ⏻  Connect All  ',
                                     bg='#183818', fg='#50e878')
        else:
            # Connect all
            for dev_id, slot in targets:
                self._connect_device(dev_id, slot)
            self._connall_btn.config(text='  ⏏  Disconnect All  ',
                                     bg='#381818', fg='#ff7070')

    # ── clear all table data ──────────────────────────────────────
    def _clear_all(self):
        for dev_id, panel in self._all_panels.items():
            panel.clear()
            self._data[dev_id] = DevData(dev_id=dev_id)
        self._update_status()

    # ── demo toggle ───────────────────────────────────────────────
    def _on_demo(self):
        self._demo.set(not self._demo.get())
        self._update_demo_btn()
        self._topo.update_data(self._data)
        self._update_status()

    # ── auto-poll (does NOT trigger immediate refresh on selection) ─
    def _on_poll(self, _=None):
        if self._poll_job:
            self.after_cancel(self._poll_job); self._poll_job=None
        secs = POLL_SECS.get(self._poll_var.get(), 0)
        if secs > 0:
            self._stop_btn.pack(side='right', padx=4)
            # Schedule first tick after the interval (not immediately)
            self._poll_job = self.after(secs*1000, lambda: self._sched(secs*1000))
        else:
            self._stop_btn.pack_forget()
        self._update_status()

    def _sched(self, ms):
        self._refresh_all()
        self._poll_job = self.after(ms, lambda: self._sched(ms))

    def _stop_polling(self):
        if self._poll_job:
            self.after_cancel(self._poll_job); self._poll_job=None
        self._poll_var.set('Manual'); self._stop_btn.pack_forget()
        self._update_status()

    # ── queue consumer ────────────────────────────────────────────
    def _check_queue(self):
        try:
            while True:
                item = self._q.get_nowait()
                panel = self._all_panels[item.dev_id]
                if isinstance(item, _ConnResult):
                    slot = item.slot
                    if slot and panel.hw == 'NCS1014':
                        # Per-slot connect result
                        panel.set_slot_connection_state(
                            slot,
                            'connected' if item.ok else 'error',
                            item.err[:24])
                    else:
                        # Panel-level connect result (NCS1001 or slot=0)
                        if panel._conn_btn: panel._conn_btn.config(state='normal')
                        if item.ok:
                            panel.set_connection_state(True)
                        else:
                            panel.set_connection_state(False, item.err[:24])
                    if item.ok:
                        # Auto-refresh so tables populate immediately after connect
                        self._refresh_device(item.dev_id)
                        # Auto-connect any dependent device (e.g. b1014b when b1014 connects)
                        for dep_id, dep_cfg in DEVS.items():
                            if dep_cfg.get('same_as_dev') == item.dev_id:
                                dep_panel = self._all_panels.get(dep_id)
                                if dep_panel:
                                    chk = dep_panel._slot_same.get(
                                        DEVS[dep_id].get('slots',[1])[0],
                                        tk.BooleanVar(value=False))
                                    if chk.get():
                                        self._connect_device(dep_id)
                else:
                    d: DevData = item
                    if d.state == 'refreshing':
                        panel.update(d)
                    else:
                        self._polling[d.dev_id] = False  # poll finished
                        # Merge into existing data so a partial poll
                        # (one IP group) never wipes another group's data
                        existing = self._data.get(d.dev_id)
                        if existing and existing.state == 'ok' and d.state == 'ok':
                            new_slots = {s.slot for s in d.span}
                            merged_span = ([s for s in existing.span
                                            if s.slot not in new_slots] + d.span)
                            merged_ports = {k: v for k, v in existing.ports.items()
                                            if k not in d.ports}
                            merged_ports.update(d.ports)
                            d.span  = merged_span
                            d.ports = merged_ports
                        self._data[d.dev_id] = d
                        panel.update(d)
                        self._topo.update_data(self._data)
                self._update_status()
        except queue.Empty:
            pass
        self.after(100, self._check_queue)

    # ── status bar ────────────────────────────────────────────────
    def _update_status(self):
        parts=[]
        if self._demo.get(): parts.append('⬛ DEMO')
        conn = sum(1 for d in DEVS if _SSH_MGR.is_connected(d))
        ref  = sum(1 for d in self._data.values() if d.state=='refreshing')
        err  = sum(1 for d in self._data.values() if d.state=='error')
        if conn: parts.append(f'{conn}/4 connected')
        if ref:  parts.append(f'{ref} retrieving')
        if err:  parts.append(f'{err} error')
        if self._poll_job: parts.append(f'auto-poll {self._poll_var.get()}')
        if not parts: parts.append('No connections')
        self._status.config(text='  ◈  '+'  |  '.join(parts))

# ─────────────────────────────────────────────────────────────────────
#  ENTRY  POINT
# ─────────────────────────────────────────────────────────────────────
def main():
    app=App()
    app.update_idletasks()
    sw=app.winfo_screenwidth(); sh=app.winfo_screenheight()
    w=app.winfo_width();        h=app.winfo_height()
    app.geometry(f'{w}x{h}+{(sw-w)//2}+{(sh-h)//2}')
    app.mainloop()

if __name__=='__main__':
    main()
