# SPDX-License-Identifier: GPL-3.0-only
# Copyright (C) 2026 pigmanbm
"""
fs04 MCP - ponte entre o Claude e o Flight Simulator 2004 via FSUIPC3.

Fala direto com o FSUIPC pelo protocolo IPC dele (memoria compartilhada +
mensagem de janela), sem DLL externa. So precisa do pacote `mcp`.

Uso:
  python fs04_mcp.py           -> roda como servidor MCP (stdio), pro Claude
  python fs04_mcp.py --teste   -> le o estado do aviao uma vez e imprime
"""
import ctypes
import heapq
import json
import os
import math
import re
import struct
import sys
import threading
import time
import unicodedata
from ctypes import wintypes

# --------------------------------------------------------------------------
# Win32
# --------------------------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
user32.RegisterWindowMessageW.restype = wintypes.UINT
user32.SendMessageTimeoutW.argtypes = [
    wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
    wintypes.UINT, wintypes.UINT, ctypes.POINTER(ctypes.c_size_t),
]
user32.SendMessageTimeoutW.restype = ctypes.c_ssize_t

kernel32.GlobalAddAtomW.argtypes = [wintypes.LPCWSTR]
kernel32.GlobalAddAtomW.restype = wintypes.ATOM
kernel32.GlobalDeleteAtom.argtypes = [wintypes.ATOM]
kernel32.GlobalDeleteAtom.restype = wintypes.ATOM
kernel32.CreateFileMappingW.argtypes = [
    wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
    wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
]
kernel32.CreateFileMappingW.restype = wintypes.HANDLE
kernel32.MapViewOfFile.argtypes = [
    wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.c_size_t,
]
kernel32.MapViewOfFile.restype = ctypes.c_void_p
kernel32.UnmapViewOfFile.argtypes = [ctypes.c_void_p]
kernel32.CloseHandle.argtypes = [wintypes.HANDLE]

kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
kernel32.OpenProcess.restype = wintypes.HANDLE
kernel32.ReadProcessMemory.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t,
                                       ctypes.POINTER(ctypes.c_size_t)]


kernel32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
                                                ctypes.POINTER(wintypes.DWORD)]


class RegiaoMemoria(ctypes.Structure):       # MEMORY_BASIC_INFORMATION
    _fields_ = [("base", ctypes.c_void_p), ("base_aloc", ctypes.c_void_p), ("prot_aloc", wintypes.DWORD),
                ("tamanho", ctypes.c_size_t), ("estado", wintypes.DWORD), ("prot", wintypes.DWORD),
                ("tipo", wintypes.DWORD)]


kernel32.VirtualQueryEx.argtypes = [wintypes.HANDLE, ctypes.c_void_p, ctypes.POINTER(RegiaoMemoria), ctypes.c_size_t]
kernel32.VirtualQueryEx.restype = ctypes.c_size_t


class MemoriaFS:
    """So LE a memoria do fs9.exe: o FSUIPC nao entrega o texto da janela do controle (ATC)."""

    def __enter__(self):
        hwnd = user32.FindWindowW("FS98MAIN", None) or user32.FindWindowW("UIPCMAIN", None)
        pid = wintypes.DWORD(0)
        if hwnd:
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        # 0x0400 = consultar, 0x0010 = ler; nunca pede permissao de escrita
        self.h = kernel32.OpenProcess(0x0410, False, pid.value) if pid.value else None
        if not self.h:
            raise RuntimeError("Nao consegui abrir o FS2004 pra leitura (erro %d)" % ctypes.get_last_error())
        return self

    def __exit__(self, *_):
        kernel32.CloseHandle(self.h)

    def ler(self, end, n):
        buf, lidos = ctypes.create_string_buffer(n), ctypes.c_size_t(0)
        kernel32.ReadProcessMemory(self.h, end, buf, n, ctypes.byref(lidos))
        return buf.raw[:lidos.value]

    def regioes(self):
        """(endereco, tamanho) do que e dado gravavel e presente (heap, pilha, .data)."""
        end, m = 0, RegiaoMemoria()
        while end < 0xFFFF0000 and kernel32.VirtualQueryEx(self.h, end, ctypes.byref(m), ctypes.sizeof(m)):
            base = m.base or 0
            if m.estado == 0x1000 and m.prot in (0x04, 0x08, 0x40) and m.tamanho < 0x10000000:
                yield base, m.tamanho
            end = base + m.tamanho

    def pedacos(self):
        """(endereco, bytes) de tudo, com 1 KB repetido na emenda."""
        for base, tam in self.regioes():
            for ini in range(0, tam, 0x400000):
                yield base + ini, self.ler(base + ini, min(0x400000 + 1024, tam - ini))

    def procura(self, padroes, maximo):
        achados = []
        for base, tam in self.regioes():
            for ini in range(0, tam, 0x400000):
                b = self.ler(base + ini, min(0x400000 + 512, tam - ini))
                for p in padroes:
                    k = b.find(p)
                    while k >= 0 and len(achados) < maximo:
                        if not (achados and achados[-1] == (base + ini + k, p)):
                            achados.append((base + ini + k, p))
                        k = b.find(p, k + 1)
                if len(achados) >= maximo:
                    return achados
        return achados


def _pasta_fs():
    """Pasta do fs9.exe, de onde saem os csv do MakeRunways. FS04_PASTA_FS manda, se existir."""
    if os.environ.get("FS04_PASTA_FS"):
        return os.environ["FS04_PASTA_FS"]
    with MemoriaFS() as mem:
        buf, n = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(mem.h, 0, buf, ctypes.byref(n)):
            raise RuntimeError("nao achei a pasta do FS2004 (erro %d)" % ctypes.get_last_error())
    return os.path.dirname(buf.value)


INVALID_HANDLE_VALUE = ctypes.c_void_p(-1).value
PAGE_READWRITE = 0x04
FILE_MAP_WRITE = 0x02
SMTO_BLOCK = 0x01
MAX_SIZE = 0x7F00

FS6IPC_READ = 1
FS6IPC_WRITE = 2
FS6IPC_SUCCESS = 1


class FSUIPC:
    """Cliente minimo do protocolo IPC do FSUIPC (o mesmo do SDK em C)."""

    _counter = 0

    def __init__(self):
        self.hwnd = None
        self.hmap = None
        self.view = None
        self.atom = 0
        self.msg = 0
        self.lock = threading.Lock()

    def _open(self):
        if self.hwnd:
            return
        hwnd = user32.FindWindowW("UIPCMAIN", None) or user32.FindWindowW("FS98MAIN", None)
        if not hwnd:
            raise RuntimeError("FS2004/FSUIPC nao encontrado. O simulador esta aberto com um voo carregado?")
        self.msg = user32.RegisterWindowMessageW("FsasmLib:IPC")
        FSUIPC._counter += 1
        name = "FsasmLib:IPC:%X:%X" % (os.getpid(), FSUIPC._counter)
        self.atom = kernel32.GlobalAddAtomW(name)
        self.hmap = kernel32.CreateFileMappingW(INVALID_HANDLE_VALUE, None, PAGE_READWRITE, 0, MAX_SIZE + 256, name)
        if not self.hmap:
            self._close()
            raise RuntimeError("Falha ao criar memoria compartilhada (erro %d)" % ctypes.get_last_error())
        self.view = kernel32.MapViewOfFile(self.hmap, FILE_MAP_WRITE, 0, 0, 0)
        if not self.view:
            self._close()
            raise RuntimeError("Falha ao mapear memoria compartilhada (erro %d)" % ctypes.get_last_error())
        self.hwnd = hwnd

    def _close(self):
        if self.view:
            kernel32.UnmapViewOfFile(self.view)
        if self.hmap:
            kernel32.CloseHandle(self.hmap)
        if self.atom:
            kernel32.GlobalDeleteAtom(self.atom)
        self.hwnd = self.hmap = self.view = None
        self.atom = 0

    def process(self, reads=(), writes=()):
        """reads: [(offset, tamanho)], writes: [(offset, bytes)]. Devolve lista de bytes lidos."""
        with self.lock:
            self._open()
            buf = bytearray()
            for off, data in writes:
                buf += struct.pack("<III", FS6IPC_WRITE, off, len(data)) + bytes(data)
            positions = []
            for off, size in reads:
                buf += struct.pack("<IIII", FS6IPC_READ, off, size, 0)
                positions.append((len(buf), size))
                buf += bytes(size)
            buf += struct.pack("<I", 0)
            if len(buf) > MAX_SIZE:
                raise RuntimeError("Pedido grande demais para o FSUIPC")
            ctypes.memmove(self.view, bytes(buf), len(buf))
            res = ctypes.c_size_t(0)
            ok = user32.SendMessageTimeoutW(self.hwnd, self.msg, self.atom, 0, SMTO_BLOCK, 2000, ctypes.byref(res))
            if not ok or res.value != FS6IPC_SUCCESS:
                self._close()
                raise RuntimeError("FSUIPC nao respondeu (simulador fechado, travado ou em menu?)")
            out = ctypes.string_at(self.view, len(buf))
            return [out[p:p + s] for p, s in positions]


fs = FSUIPC()

# --------------------------------------------------------------------------
# Offsets (FSUIPC Programmer's Guide, FS2004)
# --------------------------------------------------------------------------
STATE_OFFSETS = [
    ("lat", 0x0560, "<q"), ("lon", 0x0568, "<q"), ("alt", 0x0570, "<q"),
    ("pitch", 0x0578, "<i"), ("bank", 0x057C, "<i"), ("hdg", 0x0580, "<I"),
    ("magvar", 0x02A0, "<h"), ("gs", 0x02B4, "<i"), ("tas", 0x02B8, "<i"),
    ("ias", 0x02BC, "<i"), ("vs", 0x02C8, "<i"), ("ground", 0x0020, "<i"),
    ("onground", 0x0366, "<H"), ("stall", 0x036C, "<B"), ("overspeed", 0x036D, "<B"),
    ("paused", 0x0264, "<H"), ("crashed", 0x0840, "<H"),
    ("throttle", 0x088C, "<h"), ("flaps", 0x0BDC, "<I"), ("gear", 0x0BE8, "<I"),
    ("pbrake", 0x0BC8, "<H"), ("elev", 0x0BB2, "<h"), ("ail", 0x0BB6, "<h"),
    ("rud", 0x0BBA, "<h"), ("trim", 0x0BC0, "<h"),
    ("ap_master", 0x07BC, "<I"), ("ap_nav", 0x07C4, "<I"), ("ap_hdg", 0x07C8, "<I"),
    ("ap_hdg_val", 0x07CC, "<H"), ("ap_alt", 0x07D0, "<I"), ("ap_alt_val", 0x07D4, "<I"),
    ("ap_spd", 0x07DC, "<I"), ("ap_spd_val", 0x07E2, "<H"), ("ap_vs_val", 0x07F2, "<h"),
    ("ap_apr", 0x0800, "<I"), ("ap_yd", 0x0808, "<I"), ("ap_fd", 0x2EE0, "<I"), ("spoiler", 0x0BD0, "<I"),
    ("trim_ail", 0x2EB0, "<d"), ("trim_leme", 0x2EC0, "<d"),
    ("com1", 0x034E, "<H"), ("nav1", 0x0350, "<H"), ("xpdr", 0x0354, "<H"),
    ("wind_kt", 0x0E90, "<H"), ("wind_dir", 0x0E92, "<H"), ("qnh", 0x0330, "<H"),
]
TITLE_OFFSET = (0x3D00, 256)

# Sinais dos comandos de voo - CALIBRAR no primeiro teste (podem estar invertidos)
ELEVATOR_SIGN = 1    # +1 no tool = puxar (calibrado no 1o voo)
AILERON_SIGN = 1     # +1 no tool = rolar pra direita
RUDDER_SIGN = 1      # +1 no tool = pedal direito

M2FT = 3.280839895
MS2KT = 1.943844492


def bcd_to_freq(v):
    return round(100 + int("%04X" % v) / 100, 2)


def freq_to_bcd(f):
    d = round((f - 100) * 100)
    if not 0 <= d <= 9999:
        raise ValueError("Frequencia fora da faixa 100.00-199.99")
    return int("%04d" % d, 16)


def _w(off, fmt, value):
    return (off, struct.pack(fmt, value))


def _zera_compensadores():
    """Compensadores de aileron e de leme no meio. Um aileron esquecido em -17% tombou o
    Learjet 72 graus na decolagem de Florianopolis (25/12/2026)."""
    return [_w(0x2EB0, "<d", 0.0), _w(0x2EC0, "<d", 0.0)]


def _clamp(x, lo=-1.0, hi=1.0):
    return max(lo, min(hi, float(x)))


def read_state():
    reads = [(off, struct.calcsize(fmt)) for _, off, fmt in STATE_OFFSETS] + [TITLE_OFFSET]
    raw = fs.process(reads=reads)
    v = {name: struct.unpack(fmt, raw[i])[0] for i, (name, _, fmt) in enumerate(STATE_OFFSETS)}
    title = raw[-1].split(b"\0", 1)[0].decode("latin-1", "replace")

    alt_m = v["alt"] / 2**32
    ground_m = v["ground"] / 256
    hdg_true = v["hdg"] * 360 / 2**32
    magvar = v["magvar"] * 360 / 65536
    return {
        "aviao": title,
        "pausado": bool(v["paused"]),
        "no_chao": bool(v["onground"]),
        "crash": bool(v["crashed"]),
        "posicao": {
            "lat": round(v["lat"] * 90 / (10001750 * 2**32), 6),
            "lon": round(v["lon"] * 360 / 2**64, 6),
        },
        "altitude_ft": round(alt_m * M2FT),
        "altura_agl_ft": round((alt_m - ground_m) * M2FT),
        "proa_mag": round((hdg_true - magvar) % 360, 1),
        "proa_verdadeira": round(hdg_true % 360, 1),
        "arfagem_graus": round(-v["pitch"] * 360 / 2**32, 1),   # + nariz pra cima
        "inclinacao_graus": round(-v["bank"] * 360 / 2**32, 1),  # + asa direita baixa
        "ias_kt": round(v["ias"] / 128, 1),
        "tas_kt": round(v["tas"] / 128, 1),
        "gs_kt": round(v["gs"] / 65536 * MS2KT, 1),
        "vs_fpm": round(v["vs"] / 256 * M2FT * 60),
        "alarmes": {
            "estol": bool(v["stall"]),
            "sobrevelocidade": bool(v["overspeed"]),
            # 4800 = armado; acima disso ja esta abrindo
            "spoiler_aberto_no_ar": v["spoiler"] > 5000 and not v["onground"],
            # com o AP ligado ninguem percebe; ao desligar, o aviao tomba sozinho
            "compensador_lateral_torto": abs(v["trim_ail"]) > 0.02 or abs(v["trim_leme"]) > 0.02,
            # idem: resto da rotacao segurado pelo compensador; ao desligar o AP, o nariz pula
            "profundor_preso_com_ap": bool(v["ap_master"]) and abs(v["elev"]) > 1600,
        },
        "comandos": {
            "manete": round(v["throttle"] / 16384, 2),
            "flaps": round(v["flaps"] / 16383, 2),
            "trem": "baixado" if v["gear"] > 8000 else "recolhido",
            "freio_estacionamento": v["pbrake"] > 0,
            "profundor": round(ELEVATOR_SIGN * v["elev"] / 16383, 2),
            "aileron": round(AILERON_SIGN * v["ail"] / 16383, 2),
            "leme": round(RUDDER_SIGN * v["rud"] / 16383, 2),
            "compensador": round(v["trim"] / 16383, 2),
            "compensador_aileron": round(v["trim_ail"], 3),
            "compensador_leme": round(v["trim_leme"], 3),
            "spoiler": round(v["spoiler"] / 16383, 2),
        },
        "piloto_automatico": {
            "master": bool(v["ap_master"]),
            "hdg_hold": bool(v["ap_hdg"]),
            "alt_hold": bool(v["ap_alt"]),
            "spd_hold": bool(v["ap_spd"]),
            "nav_hold": bool(v["ap_nav"]),
            "apr_hold": bool(v["ap_apr"]),
            "yaw_damper": bool(v["ap_yd"]),
            "flight_director": bool(v["ap_fd"]),   # o FS liga junto com o AP
            "proa": round(v["ap_hdg_val"] * 360 / 65536),
            "altitude_ft": round(v["ap_alt_val"] / 65536 * M2FT),
            "vs_fpm": v["ap_vs_val"],
            "velocidade_kt": v["ap_spd_val"],
        },
        "radios": {
            "com1": bcd_to_freq(v["com1"]),
            "nav1": bcd_to_freq(v["nav1"]),
            "xpdr": "%04X" % v["xpdr"],
        },
        "meteo": {
            "vento_dir": round(v["wind_dir"] * 360 / 65536),
            "vento_kt": v["wind_kt"],
            "qnh_hpa": round(v["qnh"] / 16, 1),
        },
    }


# --------------------------------------------------------------------------
# Combustivel, navegacao e cronometro da perna
# --------------------------------------------------------------------------
# (nome, deslocamento dentro do bloco 0x0B74): nivel (100% = 8388608) e capacidade em galoes
TANQUES = (("central", 0), ("esq", 8), ("esq_aux", 16), ("esq_ponta", 24),
           ("dir", 32), ("dir_aux", 40), ("dir_ponta", 48))
CHEIO = 8388608
GAL_FIXO, GAL_POR_NM, TAS_CRUZEIRO = 35, 0.37, 430


def gasto_previsto(nm, vento_proa_kt=0):
    """Learjet 45 a 30.000 ft e 280 kt, ajustado nas 7 pernas de 26/12/2026 (301 a 909 nm): 35 gal
    de subida, aproximacao e solo mais 0,37 por milha DE AR. O real nunca passou do previsto + 10%."""
    return GAL_FIXO + GAL_POR_NM * nm * TAS_CRUZEIRO / (TAS_CRUZEIRO - vento_proa_kt)
LIMITE_PERNA_MIN = 120


def _tanques():
    b = fs.process(reads=[(0x0B74, 56)])[0]
    t = {}
    for nome, d in TANQUES:
        nivel, cap = struct.unpack_from("<iI", b, d)
        if 0 < cap < 100000:
            t[nome] = {"off": 0x0B74 + d, "cap": cap, "gal": max(0, nivel) / CHEIO * cap}
    return t


# os titulos que o ATC.DLL usa no alto da janela
TITULOS_ATC = ("Choose an option for ", "Select an airport from the following list", "Select a Runway from the List",
               "No messages to transmit to ")


def _pagina_atc(b):
    """Le uma pagina do menu do ATC. b comeca 64 bytes ANTES do titulo ("Choose an option for ...").
    44 bytes antes do titulo vem quantas opcoes ha, depois 10 enderecos (os que sobram nao valem); os textos
    das opcoes comecam 0x100 depois do titulo, um a cada 0x80. Pagina velha tem isso apagado: None."""
    if len(b) < 64 + 0x100 + 0x80:
        return None
    n, *enderecos = struct.unpack_from("<11I", b, 20)
    if not 1 <= n <= 10 or not all(enderecos[:n]):      # os que sobram podem ter resto do menu anterior (Lisboa)
        return None

    def texto(i):
        t = b[i:i + 0x80].split(b"\0")[0]
        return t.decode("latin1") if t and all(32 <= c < 127 or c > 160 for c in t) else None
    titulo, opcoes = texto(64), [texto(64 + 0x100 + 0x80 * i) for i in range(n)]
    if not titulo or not titulo.startswith(TITULOS_ATC) or None in opcoes:
        return None
    # a decima opcao e a tecla 0
    com = titulo[21:] if titulo.startswith(TITULOS_ATC[0]) else titulo[26:] if titulo.startswith(TITULOS_ATC[3]) else titulo
    return {"com": com.strip().rstrip(":. "), "opcoes": {str((i + 1) % 10): t for i, t in enumerate(opcoes)}}


def _mensagens_do_voo(texto):
    """As ultimas falas do controle, gravadas num .FLT (RadioMsg0 e a mais nova)."""
    r = []
    for linha in texto.splitlines():
        if linha.startswith("RadioMsg"):
            r.append(linha.partition("=")[2].strip().strip('"').replace("<P>", "").replace("</P>", "").strip())
    return r


def _distribui(t, total):
    """Reparte `total` galoes: asas primeiro, por igual dos dois lados; o que sobrar, no central."""
    novo = {n: 0.0 for n in t}
    resta = total
    for grupo in (("esq", "dir"), ("esq_aux", "dir_aux"), ("esq_ponta", "dir_ponta"), ("central",)):
        g = [n for n in grupo if n in t]
        if not g:
            continue
        cada = min(resta / len(g), min(t[n]["cap"] for n in g))
        for n in g:
            novo[n] = cada
        resta -= cada * len(g)
    return novo


def _dist_rumo(la1, lo1, la2, lo2):
    """(nm, rumo verdadeiro) pelo circulo maximo."""
    p, q, dl = math.radians(la1), math.radians(la2), math.radians(lo2 - lo1)
    h = math.sin((q - p) / 2) ** 2 + math.cos(p) * math.cos(q) * math.sin(dl / 2) ** 2
    rumo = math.atan2(math.sin(dl) * math.cos(q),
                      math.cos(p) * math.sin(q) - math.sin(p) * math.cos(q) * math.cos(dl))
    return 3440.065 * 2 * math.asin(min(1, math.sqrt(h))), math.degrees(rumo) % 360


def _dif(a, b):
    return (a - b + 540) % 360 - 180


class Perna:
    """Conta o tempo de voo pelo relogio do simulador (vale em 1x ou 16x) e o combustivel gasto.
    Comeca sozinha quando o aviao sai do chao, seja quem for que decolou, e fecha no pouso.
    Soma os avancos do relogio UTC em vez de subtrair horas: acertar o relogio no meio do voo
    nao estraga a conta (em 26/12/2026 ele pulou de 8h pra 12h55 no meio da subida)."""

    def __init__(self, arquivo=None):
        self.arquivo = arquivo
        self.d = {"voando": False}
        self.ant = None          # (relogio real, segundos UTC do simulador)
        self.gal_chao = None
        self.primeiro = True

    def _salva(self):
        if self.arquivo:
            try:
                with open(self.arquivo, "w", encoding="utf-8") as f:
                    json.dump(self.d, f)
            except OSError:
                pass

    def tick(self):
        agora = time.time()
        rel, taxa, pausa, chao, gs = fs.process(
            reads=[(0x023A, 3), (0x0C1A, 2), (0x0264, 2), (0x0366, 2), (0x02B4, 4)])
        seg, hora, minuto = rel[0], rel[1], rel[2]
        z = hora * 3600 + minuto * 60 + seg
        taxa = struct.unpack("<H", taxa)[0] / 256
        chao = struct.unpack("<H", chao)[0] != 0
        gs = struct.unpack("<i", gs)[0] / 65536 * MS2KT
        gal = sum(t["gal"] for t in _tanques().values())
        d = self.d
        if self.primeiro:
            self.primeiro = False
            if not chao:                       # a ponte reiniciou no meio do voo: retoma
                try:
                    with open(self.arquivo, encoding="utf-8") as f:
                        velho = json.load(f)
                    if velho.get("voando") and agora - velho.get("visto", 0) < 900:
                        self.d = d = velho
                except (OSError, TypeError, ValueError):
                    pass
                if not d["voando"]:
                    self.d = d = {"voando": True, "seg": 0.0, "gal_saida": gal, "parcial": True}
        if self.ant and d["voando"]:
            real = max(0.0, agora - self.ant[0])
            passo = (z - self.ant[1]) % 86400
            if passo <= taxa * real * 2 + 10:
                d["seg"] += passo
            elif not struct.unpack("<H", pausa)[0]:
                d["seg"] += taxa * real        # alguem mexeu no relogio: estima esse pedaco
        self.ant = (agora, z)
        if chao and gs < 30:
            if d["voando"]:
                d.update(voando=False, gal_chegada=gal)
                self._salva()
            self.gal_chao = gal
        elif not chao and gs > 60 and not d["voando"]:
            self.d = d = {"voando": True, "seg": 0.0, "gal_saida": self.gal_chao or gal}
        if d["voando"]:
            d.update(gal_agora=gal, visto=agora)
            self._salva()

    def resumo(self):
        d = self.d
        if "seg" not in d:
            return {"situacao": "no chao, nenhuma perna contada ainda"}
        m = d["seg"] / 60
        gal = d["gal_agora"] if d["voando"] else d.get("gal_chegada", d.get("gal_agora", 0))
        gasto = d["gal_saida"] - gal
        r = {"situacao": "voando" if d["voando"] else "perna encerrada",
             "tempo": "%dh%02d" % divmod(int(m), 60), "horas": round(m / 60, 1),
             "gal_saida": round(d["gal_saida"]), "gal_agora": round(gal), "gal_gastos": round(gasto)}
        if d.get("parcial"):
            r["aviso_conta"] = "a ponte ligou com o aviao ja no ar: so conta dali pra frente"
        if d["voando"]:
            falta = LIMITE_PERNA_MIN - m
            r["faltam_min_pras_2h"] = round(falta)
            if falta <= 0:
                r["aviso"] = "PASSOU DAS 2H: pousar no proximo aeroporto"
            elif falta <= 25:
                r["aviso"] = "faltam %d min pras 2h" % falta
        return r

    def vigia(self):
        while True:
            try:
                self.tick()
                time.sleep(2)
            except Exception:                  # simulador fechado ou em menu
                self.ant = None
                time.sleep(10)


class Pistas:
    """Altura em que o cenario carregou a pista, medida embaixo do aviao. So pra segunda tentativa.

    Cuiaba, 26/12/2026: o aeroporto (614 ft no r5.csv) chegou carregado 141 ft afundado e o toque
    saiu 740 m alem da mira. Parado no mesmo lugar, recarregar o cenario devolveu os 614 ft. O
    arquivo estava certo e o defeito e passageiro: por isso a medida vence em 20 min e nunca vai
    pro disco. Guardar pra sempre faria o proximo pouso mirar 141 ft abaixo da pista."""

    VALE_S = 1200

    def __init__(self):
        self.l = []

    def busca(self, lat, lon):
        perto = [(_dist_rumo(lat, lon, a, o)[0], ft) for a, o, ft, t in self.l if time.time() - t < self.VALE_S]
        perto = [x for x in perto if x[0] < 1.6]
        return min(perto)[1] if perto else None

    def aprende(self, lat, lon, ft):
        self.l = [p for p in self.l if _dist_rumo(lat, lon, p[0], p[1])[0] >= 1.6]
        self.l.append((lat, lon, ft, time.time()))

    def esquece(self):
        self.l = []


PISTAS = Pistas()
VIGIAS = []                # linhas de execucao que so rodam no servidor de verdade
PERNA = Perna(os.path.join(os.path.dirname(os.path.abspath(__file__)), "perna.json"))


# --------------------------------------------------------------------------
# Mapa do aeroporto: pistas, taxiways e frequencias que o MakeRunways tirou do cenario
# --------------------------------------------------------------------------
CORRE_M = 920          # do toque ate parar, Learjet 45 com reverso (904 a 931 m em 3 pousos, 29/12/2026)
SUFIXO = {"0": "", "1": "L", "2": "R", "3": "C"}


def _angulo(a, b):
    """Rumo de a pra b, os dois em metros (leste, norte)."""
    return math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) % 360


def _nome_pista(x):
    """'7', '07', 'RWY 36l' -> '07', '36L'."""
    m = re.search(r"(\d{1,2})\s*([LRC]?)", x.upper())
    if not m or not 1 <= int(m[1]) <= 36:
        raise ValueError("pista esquisita: %r" % x)
    return "%02d%s" % (int(m[1]), m[2])


class Aeroporto:
    """Pistas e linhas de taxi de um aeroporto. Tudo em metros a partir do centro dele."""

    def __init__(self, icao, r5, t5, f5):
        self.icao = icao
        self.pistas = {}
        self.la0, self.lo0 = float(r5[0][10]), float(r5[0][11])
        self.cl = math.cos(math.radians(self.la0))
        for c in r5:
            nome = _nome_pista(c[1][1:3]) + SUFIXO.get(c[1][3], "")
            var = float(c[9])
            self.pistas[nome] = {
                "nome": nome, "lat": float(c[2]), "lon": float(c[3]), "elev": float(c[4]), "mag": float(c[5]) % 360,
                "rumo": (float(c[5]) + var) % 360, "ft": int(c[6]), "m": int(c[6]) * 0.3048,
                "ils": float(re.match(r"[\d.]+", c[7])[0]) if c[7] not in ("0", "") else None,
                "recuo_m": round(float(c[12] or 0) * 0.3048), "xy": self.xy(float(c[2]), float(c[3]))}
        self.nos, self.tipo, self.arestas = [], [], {}       # arestas: no -> [(no, nome, m)]
        idx = {}

        def no(la, lo, tipo):
            k = (round(la, 6), round(lo, 6))
            if k not in idx:
                idx[k] = len(self.nos)
                self.nos.append(self.xy(la, lo))
                self.tipo.append(tipo)
                self.arestas[idx[k]] = []
            elif tipo != 1:
                self.tipo[idx[k]] = tipo
            return idx[k]
        for c in t5:
            pts, i = [], 2
            while i + 3 < len(c):
                pts.append(no(float(c[i + 1]), float(c[i + 2]), int(c[i + 3])))
                i += 4
            for a, b in zip(pts, pts[1:]):
                if a != b:
                    d = math.dist(self.nos[a], self.nos[b])
                    self.arestas[a].append((b, c[1], d))
                    self.arestas[b].append((a, c[1], d))
        self.na_pista = {}                                    # no -> pistas em cujo eixo ele esta
        for n, p in enumerate(self.nos):
            em = [q["nome"] for q in self.pistas.values() if abs(self.no_eixo(q, p)[1]) < 12
                  and -40 < self.no_eixo(q, p)[0] < q["m"] + 40]
            if em:
                self.na_pista[n] = em
        for q in self.pistas.values():                        # a propria pista liga as saidas dela
            l = sorted((self.no_eixo(q, self.nos[n])[0], n) for n, em in self.na_pista.items() if q["nome"] in em)
            for (_, a), (_, b) in zip(l, l[1:]):
                if not any(x[0] == b for x in self.arestas[a]):
                    d = math.dist(self.nos[a], self.nos[b])
                    self.arestas[a].append((b, "PISTA", d))
                    self.arestas[b].append((a, "PISTA", d))
        self.freq = {}
        for c in f5:
            if len(c) > 2 and c[1] in ("1", "5", "6", "7", "8"):
                self.freq.setdefault({"1": "atis", "5": "solo", "6": "torre", "7": "autorizacao", "8": "aproximacao"}[c[1]],
                                     []).append(float(c[2]))

    def xy(self, la, lo):
        return (lo - self.lo0) * 60 * 1852 * self.cl, (la - self.la0) * 60 * 1852

    def geo(self, p):
        return self.la0 + p[1] / 111120, self.lo0 + p[0] / 111120 / self.cl

    def pista(self, nome):
        n = _nome_pista(nome)
        if n in self.pistas:
            return self.pistas[n]
        iguais = [p for k, p in self.pistas.items() if k[:2] == n[:2]]
        if len(iguais) == 1:
            return iguais[0]
        raise ValueError("%s nao tem a pista %s: tem %s" % (self.icao, n, ", ".join(sorted(self.pistas))))

    @staticmethod
    def no_eixo(pista, p):
        """(m depois da cabeceira, m a direita do eixo)."""
        r = math.radians(pista["rumo"])
        dx, dy = p[0] - pista["xy"][0], p[1] - pista["xy"][1]
        return dx * math.sin(r) + dy * math.cos(r), dx * math.cos(r) - dy * math.sin(r)

    @staticmethod
    def ponto(pista, ao, lado=0.0):
        """O contrario de no_eixo."""
        r = math.radians(pista["rumo"])
        return (pista["xy"][0] + ao * math.sin(r) + lado * math.cos(r),
                pista["xy"][1] + ao * math.cos(r) - lado * math.sin(r))

    def perto(self, p):
        """O trecho de taxiway mais perto: (metros, no a, no b, nome, ponto na linha)."""
        melhor = None
        for a, l in self.arestas.items():
            for b, nome, d in l:
                if a < b and not (a in self.na_pista and b in self.na_pista) and d > 0:
                    (ax, ay), (bx, by) = self.nos[a], self.nos[b]
                    u = _clamp(((p[0] - ax) * (bx - ax) + (p[1] - ay) * (by - ay)) / d / d, 0, 1)
                    q = (ax + u * (bx - ax), ay + u * (by - ay))
                    if melhor is None or math.dist(p, q) < melhor[0]:
                        melhor = (math.dist(p, q), a, b, nome, q)
        return melhor

    def caminho(self, p, proa, chegou, via=(), evitar=()):
        """Menor caminho pelas linhas a partir do ponto p, com o nariz em proa. chegou(no) diz se o no
        serve (devolve metros de castigo) ou None. via: taxiways que o solo mandou. evitar: pontos com aviao
        parado. Devolve [(nome da taxiway, no)] ou None. Curva de mais de 100 graus custa caro, andar por
        cima de pista tambem, e vaga de patio (tipo 5) so serve de fim."""
        via = {v.upper() for v in via}

        def custo(a, b, nome, d, de=None):
            c = d * (1 if not via or nome in via else 6)
            if a in self.na_pista and b in self.na_pista:
                c += 3000 + d * 10
            (ax, ay), (bx, by) = de or self.nos[a], self.nos[b]
            for q in evitar:
                u = _clamp(((q[0] - ax) * (bx - ax) + (q[1] - ay) * (by - ay)) / max(d, 1) ** 2, 0, 1)
                if math.dist(q, (ax + u * (bx - ax), ay + u * (by - ay))) < 40:
                    c += 6000
            return c

        def curva(r1, r2):
            v = abs(_dif(r1, r2))
            return 0 if v < 100 else 500 if v < 150 else 1500
        em = next((n for n, q in self.pistas.items() if abs(self.no_eixo(q, p)[1]) < 25
                   and -40 < self.no_eixo(q, p)[0] < q["m"] + 40 and abs(_dif(q["rumo"], proa)) < 90), None)
        fila, visto, n = [], {}, 0
        if em:                                   # em cima da pista: os nos do eixo que estao pela frente
            q = self.pistas[em]
            ao = self.no_eixo(q, p)[0]
            for k, l in self.na_pista.items():
                falta = self.no_eixo(q, self.nos[k])[0] - ao
                if em in l and falta > 25:
                    fila.append((falta, n, k, q["rumo"], (("PISTA", k), None)))
                    n += 1
        else:
            r = self.perto(p)
            if r is None:
                return None
            longe, a, b, nome, q = r
            for ini, fim in ((a, b), (b, a)):
                rumo = _angulo(self.nos[ini], self.nos[fim])
                d = math.dist(q, self.nos[fim])
                if d < 1:                        # em cima do no: sai por qualquer lado
                    rumo = proa
                fila.append((custo(ini, fim, nome, d, q) + longe + curva(proa, rumo), n, fim, rumo, ((nome, fim), None)))
                n += 1
        heapq.heapify(fila)
        while fila:
            c, _, k, rumo, traj = heapq.heappop(fila)
            if k == -1:
                r = []
                while traj:
                    r.append(traj[0])
                    traj = traj[1]
                return r[::-1]
            chave = (k, round(rumo / 10))
            if chave in visto:
                continue
            visto[chave] = c
            extra = chegou(k)
            if extra is not None:
                heapq.heappush(fila, (c + extra, n, -1, rumo, traj))
                n += 1
            if self.tipo[k] == 5:
                continue
            for b, nome, d in self.arestas[k]:
                if d > 0:
                    r2 = _angulo(self.nos[k], self.nos[b])
                    if abs(_dif(rumo, r2)) < 170:
                        heapq.heappush(fila, (c + custo(k, b, nome, d) + curva(rumo, r2), n, b, r2, ((nome, b), traj)))
                        n += 1
        return None

    def ate_a_pista(self, p, proa, nome, via=(), evitar=()):
        """Taxi ate a ESPERA da pista. {'pontos', 'espera', 'entrada', 'taxiways', 'metros', ...}"""
        q = self.pista(nome)

        def chegou(k):
            if q["nome"] not in self.na_pista.get(k, ()):
                return None
            ao = self.no_eixo(q, self.nos[k])[0]
            return None if q["m"] - ao < min(1800, 0.7 * q["m"]) else max(0, ao) * 4
        r = self.caminho(p, proa, chegou, via, evitar)
        if r is None:
            return None
        fim = len(r) - 1                          # onde ele entra nela de vez (antes pode ter cruzado)
        while fim and q["nome"] in self.na_pista.get(r[fim - 1][1], ()):
            fim -= 1
        volta = len(r) - 1 - fim                  # a saida cai longe da cabeceira: volta por cima da pista
        r = r[:fim + 1]
        cruza = sorted({x for _, k in r[:-1] for x in self.na_pista.get(k, ())})
        # para antes da linha de espera; sem ela no arquivo, a 60 m do eixo
        pts = [("", p)] + [(n, self.nos[k]) for n, k in r]
        esperas = [i for i, (_, k) in enumerate(r[:-1]) if self.tipo[k] in (2, 4)
                   and abs(self.no_eixo(q, self.nos[k])[1]) < 160]
        if esperas:
            i = esperas[-1]
            while i - 1 in esperas and math.dist(self.nos[r[i][1]], self.nos[r[i - 1][1]]) < 25:
                i -= 1
            corta, espera = i + 1, self.nos[r[i][1]]
        else:
            corta = len(pts) - 1
            while corta > 1 and abs(self.no_eixo(q, pts[corta - 1][1])[1]) < 60:
                corta -= 1
            (ax, ay), (bx, by) = pts[corta - 1][1], pts[corta][1]
            la, lb = (abs(self.no_eixo(q, z)[1]) for z in ((ax, ay), (bx, by)))
            u = _clamp((la - 60) / (la - lb), 0, 1) if la > lb else 0
            espera = (ax + u * (bx - ax), ay + u * (by - ay))
        lista = pts[1:corta] + [(pts[corta][0] or "ESPERA", espera)]
        eixo = self.no_eixo(q, pts[-1][1])[0]
        resto = [z for z in pts[corta + (1 if esperas else 0):-1]]
        entra = [(n, z) for n, z in resto if math.dist(z, espera) > 8]
        s = -1 if volta else 1
        # Recife e Salvador, 29/12/2026: com 40 m de reta parou 8 e 5 graus torto, e a decolagem recusou
        reto = 110 if q["m"] - max(eixo, 0) > 1800 and not volta else 50
        entra += [("EIXO", self.ponto(q, max(eixo, 0) + 10 * s)), ("ALINHA", self.ponto(q, max(eixo, 0) + reto * s))]
        tudo = [p] + [z for _, z in lista]
        nomes = []
        for n, _ in lista:
            if n and (not nomes or nomes[-1] != n):
                nomes.append(n)
        return {"pista": q["nome"], "pontos": lista, "entrada": entra, "taxiways": " ".join(nomes),
                "metros": round(sum(math.dist(a, b) for a, b in zip(tudo, tudo[1:]))),
                "pista_pela_frente_m": round(q["m"] - max(eixo, 0) - reto),
                "cruza": [c for c in cruza if c != q["nome"]],
                "voltar_pela_pista": bool(volta)}

    def sem_patio(self, q):
        """O lado da pista (-1 esquerda, 1 direita) que quase nao tem vaga, ou 0. Cidade do Cabo, 29/12/2026: as
        12 vagas ficam a direita da 19 e o aviao livrou pra esquerda, pro mato."""
        v = [self.no_eixo(q, self.nos[k])[1] for k, t in enumerate(self.tipo) if t == 5]
        dir_ = sum(x > 0 for x in v)
        return 0 if len(v) < 3 else 1 if dir_ < 0.1 * len(v) else -1 if dir_ > 0.9 * len(v) else 0

    def saidas(self, nome):
        """Saidas de quem pousa nessa pista: [{'m', 'angulo', 'lado', 'taxiway'}], da primeira pra ultima."""
        q, r = self.pista(nome), {}
        vazio = self.sem_patio(q)
        for k, l in self.na_pista.items():
            if q["nome"] in l:
                ao = self.no_eixo(q, self.nos[k])[0]
                for b, t, _ in self.arestas[k]:           # (as ligacoes "PISTA" caem fora: o outro no e do eixo)
                    if b not in self.na_pista and self.tipo[b] != 5:
                        a = _dif(_angulo(self.nos[k], self.nos[b]), q["rumo"])
                        if abs(a) <= (130 if vazio else 105):     # com patio de um lado so, vale dobrar mais
                            r[(k, b)] = {"m": round(ao), "angulo": round(abs(a)), "lado": "direita" if a > 0 else "esquerda",
                                         "taxiway": t, **({"sem_patio": True} if a * vazio > 0 else {})}
        return sorted(r.values(), key=lambda s: s["m"])

    def mira(self, nome):
        """(mira em m, saida escolhida): toca de um jeito que o aviao pare pouco antes da saida, mas nunca a mais
        de 1000 m (o comandante levou um susto com 1700 em Madrid)."""
        q = self.pista(nome)
        base = q["recuo_m"] + 200
        boas = [s for s in self.saidas(nome) if s["m"] > base + CORRE_M + 60]
        s = min(boas, key=lambda s: s["m"] + (0 if s["angulo"] <= 60 else 250 if s["angulo"] <= 105 else 500)
                + (1500 if s.get("sem_patio") else 0)) if boas else None
        teto = min(base + 800, max(base, q["m"] - CORRE_M - 500))
        return round(_clamp((s["m"] if s else 0) - CORRE_M - 180, base, teto)), s

    def livrar(self, p, proa):
        """Da pista ate um ponto parado fora dela, na saida que vem pela frente."""
        em = next((x for x in self.pistas.values() if abs(self.no_eixo(x, p)[1]) < 25
                   and -40 < self.no_eixo(x, p)[0] < x["m"] + 40 and abs(_dif(x["rumo"], proa)) < 90), None)
        vazio = self.sem_patio(em) if em else 0

        def fora(k):
            if k in self.na_pista or self.tipo[k] != 1:
                return None
            longe = min(abs(self.no_eixo(q, self.nos[k])[1]) for q in self.pistas.values()
                        if -150 < self.no_eixo(q, self.nos[k])[0] < q["m"] + 150) if self.pistas else 999
            errado = em and self.no_eixo(em, self.nos[k])[1] * vazio > 0
            return None if longe < 85 else 1500 if errado else 0
        r = self.caminho(p, proa, fora)
        return r and [(n, self.nos[k]) for n, k in r]

    def circuito(self, nome, entrada, p):
        """Pontos ate a final, do jeito que a torre pediu. entrada: 'reto', 'vento esquerda', 'vento direita',
        'base esquerda', 'base direita'. p: onde o aviao esta."""
        q = self.pista(nome)
        ao, lado = (v / 1852 for v in self.no_eixo(q, p))
        s = -1 if "esquerda" in entrada else 1

        def g(nome, a, b):
            return (nome, *(round(v, 4) for v in self.geo(self.ponto(q, a * 1852, b * 1852))))
        if entrada.startswith("vento"):
            pts = [g("VENTO1", _clamp(ao, -9, 6), 4.5 * s), g("VENTO2", -11, 4.5 * s), g("BASE", -13, 2.5 * s)]
        elif entrada.startswith("base"):
            pts = [g("BASE", -12.5, 3.0 * s)]
        elif ao > -14 and abs(lado) > 1.5 or ao > -7:
            pts = [g("ENTRADA", -17, _clamp(lado, -4, 4))]        # ja passou do ponto: abre pra tras
        elif math.hypot(ao, lado) > 24:
            pts = [g("ENTRADA", -20, 0)]
        else:
            pts = []
        return pts + [g("FINAL", -10.5, 0)]


class Mapa:
    """Procura os aeroportos nos arquivos do MakeRunways, na pasta do simulador."""

    def __init__(self, pasta=None):
        self.pasta, self.r5, self.prontos = pasta, None, {}

    def _linhas(self, arq, icao=None):
        ini = icao + "," if icao else ""
        with open(os.path.join(self.pasta or _pasta_fs(), arq), encoding="latin1") as f:
            return [x.rstrip("\r\n").split(",") for x in f if x.startswith(ini)]

    def _pistas(self):
        if self.r5 is None:
            r = {}
            for c in self._linhas("r5.csv"):
                if len(c) > 12:
                    r.setdefault(c[0], []).append(c)
            self.r5 = r
        return self.r5

    def aeroporto(self, icao=None, lat=None, lon=None):
        r5 = self._pistas()
        if not icao:
            icao = min(r5, key=lambda k: (float(r5[k][0][10]) - lat) ** 2
                       + ((float(r5[k][0][11]) - lon) * math.cos(math.radians(lat))) ** 2)
        icao = icao.upper()
        if icao not in self.prontos:
            if icao not in r5:
                raise ValueError("nao achei %s no r5.csv" % icao)
            self.prontos[icao] = Aeroporto(icao, r5[icao], self._linhas("t5.csv", icao), self._linhas("f5.csv", icao))
        return self.prontos[icao]

    def relevo(self, lat, lon, nm=25):
        """O aeroporto mais alto em volta: pista fraca de que ha morro (os arquivos nao tem relevo)."""
        r = [(float(l[0][4]), k) for k, l in self._pistas().items() if abs(float(l[0][10]) - lat) < nm / 60
             and _dist_rumo(lat, lon, float(l[0][10]), float(l[0][11]))[0] < nm]
        return max(r) if r else (0.0, "")


# --------------------------------------------------------------------------
# O que o controle fala
# --------------------------------------------------------------------------
LADO = {"left": "esquerda", "right": "direita"}


def entende(fala):
    """Tira de uma fala do controle o que o aviao tem que fazer. {} se nao ha ordem nenhuma."""
    f, r = " ".join(fala.split()), {}
    b = f.lower()
    m = re.search(r"runway (\d{1,2}) ?([lrc]?)\b", b)
    if m:
        r["pista"] = _nome_pista(m[1] + m[2])
    if "go around" in b:
        r["arremeter"] = True
    m = re.search(r"\b(left|right) (downwind|base|traffic|closed traffic)\b", b)
    if m:
        r["entrada"] = ("base " if m[2] == "base" else "vento ") + LADO[m[1]]
    elif "straight in" in b:
        r["entrada"] = "reto"
    if re.search(r"cleared to land|cleared (for )?(the )?(option|touch and go)", b) and "not cleared" not in b:
        r["autorizado"] = "pouso"
    elif "cleared for takeoff" in b:
        r["autorizado"] = "decolagem"
    elif "position and hold" in b:
        r["autorizado"] = "alinhar e esperar"
    m = re.search(r"taxi to (?:and hold short of )?(.*?)(?: +(?:using|via) taxiway ([a-z0-9 ]+?))?\.", b)
    if m and "taxi to" in b:
        r["taxi"] = "pista" if m[1].startswith("runway") else m[1].strip()
        r["via"] = (m[2] or "").upper().split()
    m = re.search(r"turn (left|right) heading (\d{1,3})", b) or re.search(r"(?:fly|turn to)()? heading (\d{1,3})", b)
    if m:
        r["proa"] = int(m[2]) % 360
        if m[1]:
            r["virar"] = LADO[m[1]]
    m = re.search(r"(?:climb|descend|descent)(?: and maintain| to)? (?:(?:flight level|fl) ?(\d{2,3})|(\d[\d,]*))", b) \
        or re.search(r"\bmaintain (?:(?:flight level|fl) ?(\d{2,3})|(\d[\d,]{2,}))", b)
    if m:
        r["altitude"] = int(m[1]) * 100 if m[1] else int(m[2].replace(",", ""))
    m = re.search(r"squawk(?:ing)? ([0-7]{4})", b)
    if m:
        r["xpdr"] = m[1]
    m = re.search(r"(?:contact|departure (?:frequency )?(?:is|on)) (?:(.*?) on )?(\d{3}\.\d{1,3})", b)
    if m:
        r["freq"] = float(m[2])
        if "contact" in b[m.start():m.end()]:
            r["chamar"] = (m[1] or "").strip()
            if "when ready" in b[m.end():]:
                r["quando_pronto"] = True
    if re.search(r"resume own navigation|proceed (direct|on course)|cleared to .* airport", b):
        r["navegacao_propria"] = True
    m = re.search(r"(expect|cleared) (?:vectors )?(?:to )?(?:the )?((?:ils|visual|vor|gps|ndb|localizer)[^,.]*?) approach", b)
    if m:
        r["aproximacao"] = m[2].strip()
        if m[1] == "cleared":
            r["autorizado"] = "aproximacao"
    if "terminated" in b:
        r["encerrou"] = True
    if "hold position" in b:
        r["parar"] = True
    elif "continue taxi" in b:
        r["continuar"] = True
    if re.search(r"exit runway|turn next taxiway", b):
        r["livrar"] = True
    return r


def _telas_atc(paginas, linhas8, linhas16, com1):
    """Das paginas de menu na memoria (uma por aviao do trafego), a que esta desenhada na nossa janela. O FS
    escreve cada opcao com o numero na frente, em 8 e em 16 bits; texto velho costuma sobrar so em 16 (Lisboa,
    29/12/2026: respondi a uma autorizacao que ja tinha saido da tela e o 1 virou 'Tune Center')."""
    r = []
    for p in paginas:
        l = ["%s - %s" % o for o in p["opcoes"].items()]
        if p not in r and all(x in linhas8 and x in linhas16 for x in l):
            r.append(p)
    if len(r) > 1:
        def freq(p):
            m = re.search(r"on (\d{3}\.\d+)$", p["com"])
            return bool(m) and abs(float(m[1]) - com1) < 0.011
        r = [p for p in r if freq(p)] or r
    return r


def _semacento(t):
    return unicodedata.normalize("NFKD", t).encode("ascii", "ignore").decode()


MAPA = Mapa()


# --------------------------------------------------------------------------
# MCP
# --------------------------------------------------------------------------
def build_server():
    try:  # mcp 2.x
        from mcp.server.mcpserver import MCPServer as FastMCP
    except ImportError:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("fs04")

    # ------------------------------------------------------------------
    # O copiloto fala: avisos que vao junto na resposta das *_situacao e, se der, na tela do simulador
    # ------------------------------------------------------------------
    fala = {"fila": [], "urgente": False, "tela": True}

    relogio_sim = {"meu": None, "visto": None}

    def _olha_relogio(agl):
        """BH, 29/12/2026: o comandante foi de 1x pra 16x pra ver se alguem percebia. Ninguem percebeu.
        Perto do chao (taxi, decolagem, final abaixo de 500 ft) volta pra 1x."""
        x = struct.unpack("<H", fs.process(reads=[(0x0C1A, 2)])[0])[0] / 256
        if relogio_sim["visto"] is not None and x != relogio_sim["visto"] and x != relogio_sim["meu"]:
            dizer("Alguem mudou a velocidade do simulador: %gx" % x, urgente=True)
        relogio_sim["visto"] = x
        vivo = [m for m in (solo, pouso) if m["thread"] and m["thread"].is_alive()]
        if x > 1 and (solo in vivo or pouso in vivo and agl < 500):
            relogio_sim.update(meu=1, visto=1)
            fs.process(writes=[_w(0x0C1A, "<H", 256)])
            dizer("Perto do chao so em 1x: voltei de %gx" % x, urgente=True)

    def dizer(texto, urgente=False, seg=8):
        fala["fila"] = (fala["fila"] + [texto])[-20:]
        fala["urgente"] = fala["urgente"] or urgente
        if fala["tela"]:
            try:      # texto na janela do FS: a mensagem em 0x3380 e quantos segundos ela fica em 0x32FA
                fs.process(writes=[(0x3380, _semacento(texto).encode("ascii")[:126].ljust(128, b"\0")),
                                   _w(0x32FA, "<h", int(seg))])
                fala["some"] = time.time() + seg
            except Exception:
                pass

    def _limpa_tela():
        """O FS devia tirar o texto sozinho depois dos segundos pedidos, mas ele fica (29/12/2026)."""
        if fala.get("some") and time.time() > fala["some"]:
            fala["some"] = None
            fs.process(writes=[(0x3380, b" ".ljust(128, b"\0")), _w(0x32FA, "<h", 1)])

    def urgente():
        return fala["urgente"]

    def _avisos():
        r, fala["fila"], fala["urgente"] = fala["fila"], [], False
        return {"avisos": r} if r else {}

    @mcp.tool()
    def estado() -> dict:
        """Le o estado completo do aviao no FS2004: posicao, altitude, proa, atitude,
        velocidades, comandos, piloto automatico, radios e meteo. Em `perna`: tempo de voo
        pelo relogio do simulador, quanto falta pras 2h e o combustivel gasto."""
        return {**read_state(), "perna": PERNA.resumo()}

    @mcp.tool()
    def piloto_automatico(
        master: bool | None = None,
        proa_hold: bool | None = None,
        altitude_hold: bool | None = None,
        velocidade_hold: bool | None = None,
        nav_hold: bool | None = None,
        apr_hold: bool | None = None,
        yaw_damper: bool | None = None,
        proa: float | None = None,
        altitude_ft: float | None = None,
        vs_fpm: int | None = None,
        velocidade_kt: int | None = None,
    ) -> dict:
        """Ajusta o piloto automatico. So muda o que for passado. Proa magnetica em graus.
        Devolve o estado atualizado."""
        w = []
        flags = [(master, 0x07BC), (proa_hold, 0x07C8), (altitude_hold, 0x07D0),
                 (velocidade_hold, 0x07DC), (nav_hold, 0x07C4), (apr_hold, 0x0800),
                 (yaw_damper, 0x0808)]
        # valores antes dos modos, pra nao engatar com alvo velho
        if proa is not None:
            w.append(_w(0x07CC, "<H", int(round((proa % 360) / 360 * 65536)) % 65536))
        if altitude_ft is not None:
            w.append(_w(0x07D4, "<I", int(round(altitude_ft / M2FT * 65536))))
        if vs_fpm is not None:
            w.append(_w(0x07F2, "<h", int(vs_fpm)))
        if velocidade_kt is not None:
            w.append(_w(0x07E2, "<H", int(velocidade_kt)))
        for val, off in flags:
            if val is not None:
                w.append(_w(off, "<I", 1 if val else 0))
        if w:
            fd = fs.process(reads=[(0x2EE0, 4)])[0]
            fs.process(writes=w)
            time.sleep(0.4)  # FS aplica a escrita no ciclo seguinte
            if not any(fd):  # o FS acende o FD junto com qualquer modo: se estava apagado, apaga
                fs.process(writes=[_w(0x2EE0, "<I", 0)])
        return read_state()

    @mcp.tool()
    def comandos(
        manete: float | None = None,
        flaps: float | None = None,
        trem: str | None = None,
        freio_estacionamento: bool | None = None,
        profundor: float | None = None,
        aileron: float | None = None,
        leme: float | None = None,
        compensador: float | None = None,
        compensador_aileron: float | None = None,
        compensador_leme: float | None = None,
        spoiler: float | None = None,
    ) -> dict:
        """Mexe nos comandos. manete e flaps de 0 a 1; trem 'baixo' ou 'cima';
        profundor (+ puxa), aileron (+ direita), leme (+ direita) e compensadores de -1 a 1;
        spoiler de 0 (fechado) a 1 (todo aberto).
        Comandos de voo ficam na posicao ate serem mudados de novo.
        Atencao: joystick conectado pode sobrescrever os eixos."""
        w = []
        if manete is not None:
            t = int(_clamp(manete, 0, 1) * 16384)
            # todos os motores juntos (1..4), senao o bimotor roda feito piao
            for off in (0x088C, 0x0924, 0x09BC, 0x0A54):
                w.append(_w(off, "<h", t))
        if flaps is not None:
            w.append(_w(0x0BDC, "<I", int(_clamp(flaps, 0, 1) * 16383)))
        if trem is not None:
            down = trem.lower().strip() in ("baixo", "baixado", "down", "embaixo")
            w.append(_w(0x0BE8, "<I", 16383 if down else 0))
        if freio_estacionamento is not None:
            w.append(_w(0x0BC8, "<H", 32767 if freio_estacionamento else 0))
        if profundor is not None:
            w.append(_w(0x0BB2, "<h", int(ELEVATOR_SIGN * _clamp(profundor) * 16383)))
        if aileron is not None:
            w.append(_w(0x0BB6, "<h", int(AILERON_SIGN * _clamp(aileron) * 16383)))
        if leme is not None:
            w.append(_w(0x0BBA, "<h", int(RUDDER_SIGN * _clamp(leme) * 16383)))
        if compensador is not None:
            w.append(_w(0x0BC0, "<h", int(_clamp(compensador) * 16383)))
        if compensador_aileron is not None:
            w.append(_w(0x2EB0, "<d", _clamp(compensador_aileron)))
        if compensador_leme is not None:
            w.append(_w(0x2EC0, "<d", _clamp(compensador_leme)))
        if spoiler is not None:
            w.append(_w(0x0BD0, "<I", int(_clamp(spoiler, 0, 1) * 16383)))
        if w:
            fs.process(writes=w)
            time.sleep(0.4)  # FS aplica a escrita no ciclo seguinte
        return read_state()

    @mcp.tool()
    def pulso(profundor: float = 0, aileron: float = 0, leme: float = 0, segundos: float = 1.0) -> dict:
        """Aplica profundor/aileron/leme por alguns segundos (max 10) e volta ao neutro.
        Pra pilotar 'na mao' sem deixar comando preso. Devolve o estado ao final."""
        segundos = _clamp(segundos, 0.1, 10)
        fs.process(writes=[
            _w(0x0BB2, "<h", int(ELEVATOR_SIGN * _clamp(profundor) * 16383)),
            _w(0x0BB6, "<h", int(AILERON_SIGN * _clamp(aileron) * 16383)),
            _w(0x0BBA, "<h", int(RUDDER_SIGN * _clamp(leme) * 16383)),
        ])
        time.sleep(segundos)
        fs.process(writes=[_w(0x0BB2, "<h", 0), _w(0x0BB6, "<h", 0), _w(0x0BBA, "<h", 0)])
        return read_state()

    @mcp.tool()
    def radios(com1: float | None = None, nav1: float | None = None, xpdr: str | None = None,
               curso1: int | None = None) -> dict:
        """Sintoniza COM1/NAV1 (ex.: 118.10, 110.50) e transponder (ex.: '2000').
        curso1: curso (OBS) do NAV1, em graus magneticos."""
        w = []
        if com1 is not None:
            w.append(_w(0x034E, "<H", freq_to_bcd(com1)))
        if nav1 is not None:
            w.append(_w(0x0350, "<H", freq_to_bcd(nav1)))
        if xpdr is not None:
            code = xpdr.strip()
            if len(code) != 4 or any(c not in "01234567" for c in code):
                raise ValueError("Transponder: 4 digitos de 0 a 7")
            w.append(_w(0x0354, "<H", int(code, 16)))
        if curso1 is not None:
            w.append(_w(0x0C4E, "<H", int(curso1) % 360))
        if w:
            fs.process(writes=w)
            time.sleep(0.4)  # FS aplica a escrita no ciclo seguinte
        obs = struct.unpack("<H", fs.process(reads=[(0x0C4E, 2)])[0])[0]
        return {**read_state()["radios"], "curso1": obs}

    @mcp.tool()
    def pausa(pausar: bool) -> dict:
        """Pausa ou despausa o simulador."""
        fs.process(writes=[_w(0x0262, "<H", 1 if pausar else 0)])
        return {"pausado": pausar}

    @mcp.tool()
    def combustivel(perna_nm: float | None = None, abastecer_ate_gal: float | None = None,
                    vento_proa_kt: float = 0) -> dict:
        """Combustivel em galoes. perna_nm: diz o minimo pra sair (gasto previsto + 10% + 100 gal) e se da.
        vento_proa_kt: vento de frente no cruzeiro (negativo = de cauda).
        abastecer_ate_gal: deixa o TOTAL nesse valor, asas primeiro; so no chao e parado."""
        t = _tanques()
        cap = sum(x["cap"] for x in t.values())
        if abastecer_ate_gal is not None:
            st = read_state()
            if not st["no_chao"] or st["gs_kt"] > 1:
                return {"erro": "so abastece no chao e parado"}
            if not 0 <= abastecer_ate_gal <= cap:
                return {"erro": "cabem no maximo %d galoes" % cap}
            novo = _distribui(t, abastecer_ate_gal)
            fs.process(writes=[_w(t[n]["off"], "<i", int(g / t[n]["cap"] * CHEIO)) for n, g in novo.items()])
            time.sleep(0.4)
            t = _tanques()
        total = sum(x["gal"] for x in t.values())
        r = {"total_gal": round(total), "cheio_gal": cap, "tanques_gal": {n: round(x["gal"]) for n, x in t.items()}}
        if perna_nm is not None:
            gasto = gasto_previsto(perna_nm, _clamp(vento_proa_kt, -200, 200))
            minimo = gasto * 1.1 + 100  # pousa sempre com 100 gal ou mais
            r.update(gasto_previsto_gal=round(gasto), minimo_da_perna_gal=round(minimo), da_pra_perna=total >= minimo,
                     sobra_na_chegada_gal=round(total - gasto))
        return r

    @mcp.tool()
    def acertar_relogio(hora_local: str) -> dict:
        """Acerta a hora local do simulador ('08:00'), levando a UTC junto. Mexer so na local
        nao segura: ao mudar de fuso o FS refaz a conta pela UTC. O FS recarrega o cenario (~15 s)
        e nisso se diz pausado e mostra a alavanca do trem em cima: so volta quando passar."""
        h, m = (int(x) for x in hora_local.split(":"))
        if not (0 <= h < 24 and 0 <= m < 60):
            return {"erro": "hora de 00:00 a 23:59"}
        b, pausa = fs.process(reads=[(0x0238, 5), (0x0264, 2)])
        ja_pausado = any(pausa)
        PISTAS.esquece()                       # o cenario vai recarregar: medida velha nao vale
        utc = (b[3] * 60 + b[4] + (h * 60 + m) - (b[0] * 60 + b[1])) % 1440
        fs.process(writes=[(0x0238, bytes([h, m])), (0x023B, bytes([utc // 60, utc % 60]))])
        t0 = time.time()
        time.sleep(0.4)
        b = fs.process(reads=[(0x0238, 5)])[0]
        r = {"local": "%02d:%02d" % (b[0], b[1]), "utc": "%02d:%02d" % (b[3], b[4])}
        if ja_pausado:
            return {**r, "aviso": "o simulador ja estava pausado: a recarga acaba depois de despausar"}
        seg = b[2]
        while time.time() - t0 < 45:
            time.sleep(0.5)
            b, pausa = fs.process(reads=[(0x0238, 5), (0x0264, 2)])
            if b[2] != seg and not any(pausa):          # o relogio voltou a andar
                return {**r, "recarregou_em_s": round(time.time() - t0)}
        return {**r, "aviso": "o simulador nao voltou a andar em 45 s: conferir antes de mexer o aviao"}

    # ------------------------------------------------------------------
    # Rota: ponto a ponto, corrigindo o vento sozinha
    # ------------------------------------------------------------------
    rota = {"thread": None, "parar": threading.Event(), "sit": {"fase": "nenhuma rota ativa"}}

    def _parar_rota():
        rota["parar"].set()
        t = rota["thread"]
        if t is not None and t.is_alive():
            t.join(3)

    def _loop_rota(pontos, acima_ft, parar, sit):
        i, deriva, ant, pedida, antiga, outra, insisti = 0, None, None, None, None, 0, 0
        while not parar.is_set():
            st = read_state()
            if st["pausado"]:
                ant = None
                time.sleep(0.5)
                continue
            ap = st["piloto_automatico"]
            if st["no_chao"] or not ap["master"] or not ap["hdg_hold"]:
                sit.update(fase="PILOTO ASSUMIU", motivo="AP ou modo de proa desligado")
                return
            if pedida is not None and abs(_dif(ap["proa"], pedida)) > 1.6:
                # Acra, 29/12/2026: uma leitura atrasada virou "piloto assumiu" sem ninguem ter mexido. So vale se
                # continuar assim, e se for a proa anterior foi a escrita que se perdeu: pede de novo
                outra += 1
                if outra < 5:
                    time.sleep(0.4)
                    continue
                if antiga is not None and abs(_dif(ap["proa"], antiga)) < 0.6 and insisti < 2:
                    insisti, outra = insisti + 1, 0
                    fs.process(writes=[_w(0x07CC, "<H", int(round(pedida / 360 * 65536)) % 65536)])
                    time.sleep(0.4)
                    continue
                sit.update(fase="PILOTO ASSUMIU", motivo="alguem girou a proa pra %d" % ap["proa"])
                return
            outra = 0
            if acima_ft is not None and st["altitude_ft"] < acima_ft:
                sit.update(fase="reto ate %d ft" % acima_ft, altitude_ft=st["altitude_ft"])
                time.sleep(0.25)
                continue
            acima_ft = None
            la, lo = st["posicao"]["lat"], st["posicao"]["lon"]
            proa, tas, gs = st["proa_verdadeira"], max(st["tas_kt"], 60), st["gs_kt"]
            # deriva medida: rumo andado menos a proa, so com as asas niveladas e ja na proa pedida
            # (no comeco da curva o aviao ainda voa o rumo antigo)
            if ant is not None:
                andou, rumo_real = _dist_rumo(ant[0], ant[1], la, lo)
                na_proa = pedida is not None and abs(_dif(st["proa_mag"], pedida)) < 2.5
                if na_proa and abs(st["inclinacao_graus"]) < 3 and abs(_dif(proa, ant[2])) < 1 and andou > 0.03:
                    nova = _clamp(_dif(rumo_real, proa), -25, 25)
                    deriva = nova if deriva is None else deriva + 0.4 * (nova - deriva)
                if andou > 0.03:
                    ant = (la, lo, proa)
            else:
                ant = (la, lo, proa)
            nome, pla, plo = pontos[i]
            dist, rumo = _dist_rumo(la, lo, pla, plo)
            taxa = struct.unpack("<H", fs.process(reads=[(0x0C1A, 2)])[0])[0] / 256 or 1
            passo_nm = gs / 3600 * taxa * 0.6
            if i + 1 < len(pontos):            # antecipa a curva pro ponto seguinte
                _, prox = _dist_rumo(pla, plo, pontos[i + 1][1], pontos[i + 1][2])
                raio = (tas * 0.5144) ** 2 / (9.81 * math.tan(math.radians(23))) / 1852
                virada = min(120, abs(_dif(prox, rumo)))
                antes = raio * math.tan(math.radians(virada / 2)) + passo_nm
            else:
                antes = 1.0 + passo_nm
            if dist <= antes or (dist < 8 and abs(_dif(rumo, proa)) > 100):
                sit["passou_por"] = nome
                i += 1
                deriva = ant = None    # outro rumo, outra deriva: recomeca pelo vento lido
                if i == len(pontos):
                    sit.update(fase="FIM DA ROTA", dist_nm=round(dist, 1))
                    return
                continue
            vento = math.radians(_dif(st["meteo"]["vento_dir"], rumo))
            wca = math.degrees(math.asin(_clamp(st["meteo"]["vento_kt"] * math.sin(vento) / tas, -0.5, 0.5)))
            corr = wca if deriva is None else -deriva
            var = _dif(proa, st["proa_mag"])
            certo = rumo + corr - var
            alvo = pedida
            if pedida is None or abs(_dif(certo, pedida)) > 0.8:   # folga: nao fica trocando 1 grau
                alvo = round(certo) % 360
                fs.process(writes=[_w(0x07CC, "<H", int(round(alvo / 360 * 65536)) % 65536)])
                antiga, pedida, insisti = pedida, alvo, 0
            falta = dist + sum(_dist_rumo(*pontos[k][1:], *pontos[k + 1][1:])[0] for k in range(i, len(pontos) - 1))
            sit.update(fase="indo pra " + nome, dist_nm=round(dist, 1), faltam_total_nm=round(falta, 1),
                       proa_pedida=alvo, corrigindo_vento_graus=round(corr, 1),
                       altitude_ft=st["altitude_ft"], gs_kt=gs)
            time.sleep(0.6)
        sit["fase"] = "CANCELADA"

    def _ler_pontos(pontos):
        """'A 45.32 -75.67; B ...' vira [(nome, lat, lon)], ou {"erro": ...}."""
        lista = []
        for p in pontos.replace("\n", ";").split(";"):
            c = p.replace(",", " ").split()
            if not c:
                continue
            if len(c) != 3:
                return {"erro": "ponto mal escrito: %r (nome lat lon)" % p.strip()}
            la, lo = float(c[1]), float(c[2])
            if abs(la) > 90 or abs(lo) > 180:
                return {"erro": "coordenada impossivel em %s" % c[0]}
            lista.append((c[0], la, lo))
        return lista or {"erro": "nenhum ponto"}

    @mcp.tool()
    def voar_rota(pontos: str, curvar_acima_ft: float | None = None) -> dict:
        """Segue pontos em sequencia mexendo so na PROA do piloto automatico: corrige o vento
        medindo a deriva e antecipa as curvas. pontos: 'VALE1 -35.5 -71.5; VALE2 -34.1 -70.78'.
        curvar_acima_ft: segue reto ate o altimetro passar dessa altitude e so entao vira.
        Altitude e velocidade continuam com quem chama. Vale em qualquer velocidade de simulacao.
        Girar a proa ou desligar o AP devolve o comando ao piloto. Acompanhe com rota_situacao."""
        lista = _ler_pontos(pontos)
        if isinstance(lista, dict):
            return lista
        st = read_state()
        if st["no_chao"] or not st["piloto_automatico"]["master"]:
            return {"erro": "so no ar e com o piloto automatico ligado"}
        if any(d["thread"] is not None and d["thread"].is_alive() for d in (pouso, solo)):
            return {"erro": "pouso, taxi ou decolagem em andamento"}
        _parar_rota()
        if not st["piloto_automatico"]["hdg_hold"]:
            fs.process(writes=[_w(0x07CC, "<H", int(round(st["proa_mag"] / 360 * 65536)) % 65536),
                               _w(0x07C8, "<I", 1), _w(0x2EE0, "<I", 0)])
            time.sleep(0.4)
        rota["parar"] = threading.Event()
        rota["sit"] = sit = {"fase": "iniciando"}

        def alvo():
            try:
                _loop_rota(lista, curvar_acima_ft, rota["parar"], sit)
            except Exception as e:
                sit.update(fase="ERRO", motivo=str(e))
        rota["thread"] = threading.Thread(target=alvo, daemon=True)
        rota["thread"].start()
        time.sleep(0.6)
        return dict(sit)

    @mcp.tool()
    def rota_situacao(esperar_s: float = 0, avisar_a_nm: float | None = None) -> dict:
        """Como esta a rota. esperar_s (ate 25): volta na hora se mudar de ponto, se o piloto
        assumir, se pausarem ou se algum alarme acender (spoiler, estol...). avisar_a_nm: volta tambem quando faltarem essas milhas pro fim da rota (descida)."""
        def extra():                          # o que so aparecia no estado, e ninguem olhava em cruzeiro
            st = read_state()
            r = {"alarmes": [k for k, v in st["alarmes"].items() if v]} if any(st["alarmes"].values()) else {}
            if st["pausado"]:                 # o FS se diz pausado enquanto carrega cenario: so vale se durar
                time.sleep(3)
                if read_state()["pausado"]:
                    return {**r, "pausado": True}
            return r
        fim = time.time() + _clamp(esperar_s, 0, 25)
        antes, ja = rota["sit"].get("fase"), extra()
        while time.time() < fim and rota["thread"] is not None and rota["thread"].is_alive():
            if rota["sit"].get("fase") != antes:
                break
            if extra() != ja or urgente():
                break
            if avisar_a_nm is not None and rota["sit"].get("faltam_total_nm", 1e9) <= avisar_a_nm:
                break
            time.sleep(0.2)
        return {**rota["sit"], **extra(), "perna": PERNA.resumo(), **_avisos()}

    @mcp.tool()
    def rota_cancelar() -> dict:
        """Para de seguir a rota. O AP continua ligado na ultima proa."""
        _parar_rota()
        return dict(rota["sit"])

    @mcp.tool()
    def velocidade_simulacao(multiplicador: float) -> dict:
        """Muda a velocidade do simulador: 1, 2, 4, 8 ou 16 (x)."""
        m = _clamp(multiplicador, 0.25, 16)
        relogio_sim["meu"] = m
        fs.process(writes=[_w(0x0C1A, "<H", int(round(m * 256)))])
        return {"velocidade_x": m}

    @mcp.tool()
    def final(lat_cabeceira: float, lon_cabeceira: float, rumo_verdadeiro: float,
              elevacao_ft: float, rampa_graus: float = 3.0,
              mira_m: float = 300.0) -> dict:
        """Situacao na final de uma pista (dados da cabeceira tirados do r5.csv).
        Devolve distancia ate a cabeceira (nm, + antes dela), desvio lateral em METROS
        (+ = a direita do eixo, olhando pra pista), altura em relacao a rampa (ft,
        + = acima) e o rumo magnetico ate a cabeceira. Hora do simulador incluida.
        A rampa mira mira_m metros DENTRO da pista (300 = cruza a cabeceira a ~50 ft)."""
        st = read_state()
        lat, lon = st["posicao"]["lat"], st["posicao"]["lon"]
        dy = (lat - lat_cabeceira) * 60
        dx = (lon - lon_cabeceira) * 60 * math.cos(math.radians((lat + lat_cabeceira) / 2))
        ux, uy = math.sin(math.radians(rumo_verdadeiro)), math.cos(math.radians(rumo_verdadeiro))
        along = -(dx * ux + dy * uy)
        cross_m = (dx * uy - dy * ux) * 1852
        rampa = elevacao_ft + (along + mira_m / 1852.0) * 6076.1 * math.tan(math.radians(rampa_graus))
        brg_t = math.degrees(math.atan2(-dx, -dy)) % 360
        magvar = st.get("magvar", None)
        hh, mm = fs.process(reads=[(0x0238, 2)])[0]
        return {
            "dist_cabeceira_nm": round(along, 2),
            "desvio_lateral_m": round(cross_m),
            "altitude_ft": st["altitude_ft"],
            "rampa_ft": round(rampa),
            "acima_da_rampa_ft": round(st["altitude_ft"] - rampa),
            "rumo_ate_cabeceira_verdadeiro": round(brg_t),
            "proa_mag": st["proa_mag"], "proa_verdadeira": st["proa_verdadeira"],
            "gs_kt": st["gs_kt"], "vs_fpm": st["vs_fpm"],
            "hora_simulador": "%02d:%02d" % (hh, mm),
        }

    @mcp.tool()
    def rolagem(lat_cabeceira: float, lon_cabeceira: float, rumo_verdadeiro: float,
                frear: bool = True, ate_kt: float = 8.0, max_segundos: float = 90.0,
                comprimento_ft: float | None = None, reverso: bool = False) -> dict:
        """Chamar na final curta (150-50 ft), com o AP descendo e velocidade_hold LIGADO:
        no ar mantem a potencia, arredonda (-300 fpm) a 35 ft e so corta a manete
        abaixo de 20 ft e ja sobre a pista; alinha o nariz com o leme. No chao segura o eixo, abre spoilers e freia.
        comprimento_ft (comprimento da pista) liga o modo pista curta: o freio vai
        na forca que a pista que sobra exige (ate 100%), sem rampa lenta.
        Sem comprimento_ft: freio progressivo ate 70%, como antes.
        reverso=True usa o reverso dos motores no chao acima de 60 kt.
        Devolve desvios (m), onde parou e quanto sobrou de pista."""
        return _rolagem(lat_cabeceira, lon_cabeceira, rumo_verdadeiro, frear, ate_kt,
                        max_segundos, comprimento_ft, reverso)

    def _rolagem(lat_cabeceira, lon_cabeceira, rumo_verdadeiro, frear=True, ate_kt=8.0,
                 max_segundos=90.0, comprimento_ft=None, reverso=False, parar=None, no_mar=False):
        t0 = time.time()
        log = []
        flare = None            # arredondamento no profundor (pista ao nivel do mar)
        flare_max = 0.0
        traco, ultimo = [], 0.0        # [agl, vs, arfagem, profundor, m da cabeceira], dos 130 ft ao toque
        manete_zero = [_w(0x07DC, "<I", 0)]   # desliga o autothrottle junto
        manete_zero += [_w(off, "<h", 0) for off in (0x088C, 0x0924, 0x09BC, 0x0A54)]
        cortou = arredondou = False
        corte_agl = None
        ux, uy = math.sin(math.radians(rumo_verdadeiro)), math.cos(math.radians(rumo_verdadeiro))
        brk = 0.0
        toque_m = None
        along_m = 0.0
        rev_ligado = False
        corrigindo = usou_leme = False
        dire = _Direcao()
        while time.time() - t0 < _clamp(max_segundos, 5, 180):
            if parar is not None and parar.is_set():
                break
            st = read_state()
            if st["pausado"]:
                time.sleep(0.5)
                continue
            lat, lon = st["posicao"]["lat"], st["posicao"]["lon"]
            dy = (lat - lat_cabeceira) * 60
            dx = (lon - lon_cabeceira) * 60 * math.cos(math.radians((lat + lat_cabeceira) / 2))
            cross_m = (dx * uy - dy * ux) * 1852          # + = a direita do eixo
            along_m = (dx * ux + dy * uy) * 1852          # + = ja passou da cabeceira
            herr = (st["proa_verdadeira"] - rumo_verdadeiro + 540) % 360 - 180  # + = nariz pra direita
            gs = st["gs_kt"]
            chao = st["no_chao"]
            log.append(round(cross_m, 1))
            agl = st["altura_agl_ft"]
            if st["alarmes"]["spoiler_aberto_no_ar"]:
                fs.process(writes=[_w(0x0BD0, "<I", 0)])
            # Pista ao nivel do mar: a altitude-alvo do AP nao aceita negativo, entao ele captura os
            # 0 ft e flutua (Florianopolis 674 m, Belize 811, Nova Orleans 767, mira em 300). Solta so a
            # trava de altitude, que libera o profundor, e arredonda pela arfagem que da a razao pedida
            if agl < 125 and toque_m is None and time.time() - ultimo >= 0.3:
                ultimo = time.time()
                traco.append([round(agl), round(st["vs_fpm"]), round(st["arfagem_graus"], 1),
                              round(flare["u"], 2) if flare else 0, round(along_m)])
            if no_mar and not chao and agl <= 120:
                agora = time.time()
                if flare is None:
                    flare = {"arf": st["arfagem_graus"], "vs": st["vs_fpm"], "soma": 0.0, "t": agora,
                             "ant": st["arfagem_graus"], "u": 0.0, "topo": st["arfagem_graus"]}
                    fs.process(writes=[_w(0x07D0, "<I", 0)])
                dt = max(0.02, agora - flare["t"])
                quer_vs = max(-650.0, -330 - 8.0 * max(0.0, agl - 7))     # rampa ate uns 30 ft; o resto e o efeito solo
                por_grau = max(80.0, gs * 101.27 * math.pi / 180)        # ft/min por grau de rampa
                quer_arf = flare["arf"] + _clamp((quer_vs - flare["vs"]) / por_grau
                                                 + (quer_vs - st["vs_fpm"]) / por_grau * 0.25, -2.5, 3.0)
                # arredondando o nariz so sobe ou espera: empurrar perto do chao vira gangorra
                flare["topo"] = max(flare["topo"], quer_arf)
                quer_arf = max(quer_arf, flare["topo"] - 1.0)
                erro_arf = quer_arf - st["arfagem_graus"]
                taxa = (st["arfagem_graus"] - flare["ant"]) / dt
                flare["soma"] = _clamp(flare["soma"] + erro_arf * dt * 0.25, -0.3, 0.5)
                flare["u"] += _clamp(_clamp(erro_arf * 0.13 - taxa * 0.05 + flare["soma"], -0.25, 0.6)
                                     - flare["u"], -0.12, 0.12)
                flare["t"], flare["ant"] = agora, st["arfagem_graus"]
                flare_max = max(flare_max, st["arfagem_graus"])
                fs.process(writes=[_w(0x0BB2, "<h", int(ELEVATOR_SIGN * flare["u"] * 16383))])
                arredondou = True
            elif flare is not None and chao and flare["u"]:
                flare["u"] = 0.0
                fs.process(writes=[_w(0x0BB2, "<h", 0)])
            if not chao and not arredondou and agl <= 35:
                fs.process(writes=[_w(0x07F2, "<h", -300)])
                arredondou = True
            if not cortou and (chao or (agl <= (35 if no_mar else 20) and along_m > 0)):
                fs.process(writes=manete_zero)
                cortou = True
                corte_agl = agl
            if chao and toque_m is None:
                toque_m = along_m
            if chao and gs < ate_kt:
                break
            if chao:
                # leme conforme a velocidade: ganho fixo fazia o nariz ziguezaguear abaixo de 30 kt
                # e so mexe se precisar: tocou alinhado, deixa rolar reto (regra do comandante)
                if abs(cross_m) > 3 or abs(herr) > 1.5:
                    corrigindo = True
                elif abs(cross_m) < 1.5 and abs(herr) < 0.4:
                    corrigindo = False
                usou_leme = usou_leme or corrigindo
                leme = dire.leme(cross_m, herr, gs)
                if not corrigindo:
                    leme = 0.0
            else:   # no ar: so alinhar o nariz, correcao lateral suave
                alvo = _clamp(-cross_m / 15.0, -2, 2)
                leme = _clamp(-(herr - alvo) * 0.08, -0.8, 0.8)
            w = [_w(0x0BBA, "<h", int(RUDDER_SIGN * leme * 16383))]
            if rev_ligado and not chao:      # quicou: fecha o reverso e pede de novo no proximo toque
                # Recife, 29/12/2026: ficou marcado como ligado e a corrida foi de 910 pra 1.252 m
                w += [_w(off, "<h", 0) for off in (0x088C, 0x0924, 0x09BC, 0x0A54)]
                rev_ligado = False
            if reverso and cortou and chao and gs > 60 and not rev_ligado:
                w += [_w(off, "<h", -4096) for off in (0x088C, 0x0924, 0x09BC, 0x0A54)]
                rev_ligado = True
            elif rev_ligado and gs <= 60:
                w += [_w(off, "<h", 0) for off in (0x088C, 0x0924, 0x09BC, 0x0A54)]
                rev_ligado = False
            if frear and chao:
                w.append(_w(0x0BD0, "<i", 16383))          # spoilers abertos
                if comprimento_ft:
                    sobra = comprimento_ft * 0.3048 - along_m - 60   # 60 m de margem
                    v = gs * 0.5144
                    if sobra <= 5:
                        alvo_f = 1.0
                    else:
                        alvo_f = _clamp((v * v / (2 * sobra)) / 2.2 * 1.3, 0.35, 1.0)
                    brk = alvo_f if alvo_f > brk else max(alvo_f, brk - 0.02)
                    b = int(brk * 16383)
                else:
                    brk = min(1.0, brk + 0.02)
                    b = int(brk * 0.7 * 16383)
                w += [_w(0x0BC4, "<h", b), _w(0x0BC6, "<h", b)]
            fs.process(writes=w)
            time.sleep(0.1 if chao else 0.08)
        if flare is not None:
            fs.process(writes=[_w(0x0BB2, "<h", 0)])
        fs.process(writes=[_w(0x0BBA, "<h", 0), _w(0x0BC4, "<h", 0), _w(0x0BC6, "<h", 0),
                           _w(0x0BD0, "<i", 0)]
                          + [_w(off, "<h", 0) for off in (0x088C, 0x0924, 0x09BC, 0x0A54)])
        if read_state()["no_chao"]:   # parado: AP fora, compensador no neutro, freio puxado
            # modos do AP desarmados tambem: ficavam ligados na pista, prontos pra executar
            fs.process(writes=[_w(off, "<I", 0) for off in (0x07C8, 0x07D0, 0x07DC, 0x07C4, 0x0800, 0x2EE0)])
            fs.process(writes=[_w(0x07BC, "<I", 0), _w(0x0808, "<I", 0), _w(0x0BC0, "<h", 0),
                               _w(0x0BC8, "<H", 32767)] + _zera_compensadores())
        st = read_state()
        res = {
            "desvio_inicial_m": log[0] if log else None,
            "maior_desvio_m": max(log, key=abs) if log else None,
            **({"arfagem_max_no_arredondamento": round(flare_max, 1)} if flare is not None else {}),
            "desvio_final_m": log[-1] if log else None,
            "toque_apos_cabeceira_m": round(toque_m) if toque_m is not None else None,
            "corte_motor_agl_ft": corte_agl,
            "traco_agl_vs_arf_prof_m": traco[-40:],
            "corrigiu_com_leme": usou_leme,
            "parou_apos_cabeceira_m": round(along_m),
            "amostras": len(log),
            "gs_kt": st["gs_kt"],
            "freio_estacionamento": True,
        }
        if comprimento_ft:
            res["sobra_de_pista_m"] = round(comprimento_ft * 0.3048 - along_m)
        return res

    # ------------------------------------------------------------------
    # Pouso automatico: segura eixo, rampa e velocidade sozinho (4x por segundo)
    # ------------------------------------------------------------------
    pouso = {"thread": None, "parar": threading.Event(), "sit": {"fase": "nenhum pouso ativo"}}

    def _alvo_velocidade(st, kt):
        """IAS; se o painel (ERJ) segurar outro valor, manda o equivalente em Mach."""
        w = [_w(0x07E2, "<H", int(round(kt)))]
        if abs(st["piloto_automatico"]["velocidade_kt"] - kt) > 2 and st["ias_kt"] > 60:
            mach = struct.unpack("<H", fs.process(reads=[(0x11C6, 2)])[0])[0] / 20480
            if mach > 0.05:
                w.append(_w(0x07E8, "<I", int(mach * kt / st["ias_kt"] * 65536)))
        return w

    def _arremeter(st, elev_ft, rumo_mag, motivo, sit, vel, parar):
        """Primeiro velocidade, depois subida. Na Guatemala (28/12/2026) subia a 1800 ft/min desde
        o inicio: com o AP desligado outra vez o nariz foi a 25 graus e a velocidade caiu a 116 nos."""
        fs.process(writes=_zera_compensadores() + [_w(0x07BC, "<I", 1), _w(0x0BD0, "<I", 0), _w(0x07F2, "<h", 600), _w(0x07D4, "<I", int((elev_ft + 3000) / M2FT * 65536)),
                           _w(0x07CC, "<H", int(round((rumo_mag % 360) / 360 * 65536)) % 65536),
                           _w(0x07C8, "<I", 1), _w(0x07D0, "<I", 1), _w(0x07DC, "<I", 1)]
                   + _alvo_velocidade(st, vel + 60))
        sit.update(fase="ARREMETIDA", motivo=motivo, subida="ganhando velocidade")
        fim, quedas, trem, flap, devagar = time.time() + 90, 0, False, False, False
        while not parar.is_set() and time.time() < fim:
            time.sleep(0.25)
            st = read_state()
            if st["pausado"]:
                continue
            if st["crash"]:
                sit["subida"] = "crash"
                return
            ias = st["ias_kt"]
            if not st["piloto_automatico"]["master"]:
                # lento ou empinado e sem ninguem no comando vira estol: religa ate 3 vezes
                quedas += 1
                if quedas > 3 or (ias > vel + 25 and st["arfagem_graus"] < 15):
                    sit.update(fase="CANCELADO", subida="piloto automatico desligado: o comando e seu")
                    return
                fs.process(writes=[_w(0x07BC, "<I", 1), _w(0x07C8, "<I", 1), _w(0x07D0, "<I", 1), _w(0x07DC, "<I", 1),
                                   _w(0x07F2, "<h", 300)])
                sit["religou_na_subida"], devagar = quedas, True
                continue
            if devagar and ias > vel:
                devagar = False
                fs.process(writes=[_w(0x07F2, "<h", 600)])
            if not trem and st["vs_fpm"] > 300 and ias > vel:
                trem = True
                fs.process(writes=[_w(0x0BE8, "<I", 0)])
            if not flap and ias >= vel + 10:
                flap = True
                fs.process(writes=[_w(0x0BDC, "<I", int(0.33 * 16383))])
            if flap and trem and ias >= vel + 35:
                fs.process(writes=[_w(0x0BDC, "<I", 0), _w(0x07F2, "<h", 1800)])
                sit["subida"] = "pronta: %d nos, subindo a 1800 ft/min" % ias
                return
        sit.setdefault("subida", "")
        if sit["subida"] == "ganhando velocidade":
            sit["subida"] = "nao ganhou velocidade em 90 s: confira"

    def _loop_pouso(lat0, lon0, rumo, elev, comp, vel, mira, rampa, reverso, arremeter, parar, sit):
        ux, uy = math.sin(math.radians(rumo)), math.cos(math.radians(rumo))
        tg = math.tan(math.radians(rampa))
        deriva = 0.0
        ant = None
        vs_ant = None
        fora = 0
        pior = 0.0
        quedas = 0
        chao = []                                     # ultimas leituras do terreno embaixo
        dito = elev
        radio["arremeter"] = 0
        sabido = PISTAS.busca(lat0, lon0)
        if sabido is not None and abs(sabido - elev) > 10:
            elev = sabido
            sit["elevacao_usada_ft"] = "%d, medida antes (o arquivo diz %d)" % (elev, dito)
        while not parar.is_set():
            st = read_state()
            if st["pausado"]:
                ant = None
                time.sleep(0.5)
                continue
            ap = st["piloto_automatico"]
            if st["alarmes"]["spoiler_aberto_no_ar"]:
                # Caracas, 26/12/2026: o comandante abriu na final pra ver se alguem notava. Ninguem notou
                fs.process(writes=[_w(0x0BD0, "<I", 0)])
                sit["spoiler_aberto_na_final"] = sit.get("spoiler_aberto_na_final", 0) + 1
                sit["aviso_spoiler"] = "alguem abriu o spoiler a %d ft do chao: fechei" % st["altura_agl_ft"]
            if st["crash"]:
                sit.update(fase="crash")
                return
            if not ap["master"]:
                # 1a queda pode ser esbarrao ou falha: religa e segue (ou arremete, se baixo).
                # Desligou de novo: foi de proposito, o comando e do piloto.
                quedas += 1
                sit["quedas_do_ap"] = quedas
                if quedas > 1:
                    sit.update(fase="CANCELADO", motivo="piloto automatico desligado 2 vezes: o comando e seu")
                    return
                fs.process(writes=[_w(0x07BC, "<I", 1)])
                if arremeter and st["altitude_ft"] - elev < 500:
                    _arremeter(st, elev, rumo - ((st["proa_verdadeira"] - st["proa_mag"] + 540) % 360 - 180),
                               "piloto automatico caiu a %d ft" % (st["altitude_ft"] - elev), sit, vel, parar)
                    return
                sit["aviso"] = "o piloto automatico caiu e foi religado"
                vs_ant = None
                time.sleep(0.25)
                continue
            lat, lon = st["posicao"]["lat"], st["posicao"]["lon"]
            dy = (lat - lat0) * 60 * 1852
            dx = (lon - lon0) * 60 * 1852 * math.cos(math.radians((lat + lat0) / 2))
            cross = dx * uy - dy * ux                 # + = direita do eixo
            dist = -(dx * ux + dy * uy)               # m ate a cabeceira
            agl, gs = st["altura_agl_ft"], st["gs_kt"]
            var = (st["proa_verdadeira"] - st["proa_mag"] + 540) % 360 - 180
            agora = time.time()
            # deriva do vento: rumo que o aviao faz no chao menos a proa
            if ant is None:
                ant = (agora, dx, dy)
            elif agora - ant[0] >= 1.5:
                ex, ey = dx - ant[1], dy - ant[2]
                if math.hypot(ex, ey) > 30:
                    d = (math.degrees(math.atan2(ex, ey)) - st["proa_verdadeira"] + 540) % 360 - 180
                    if abs(d) < 25 and abs(st["inclinacao_graus"]) < 5:
                        deriva += 0.3 * (d - deriva)
                ant = (agora, dx, dy)
            v = max(gs, 60) * 0.5144
            corr = math.degrees(math.asin(_clamp(-cross / (v * 16.0), -0.35, 0.35)))
            lim = 20 if dist > 9000 else (8 if dist > 3000 else 4)
            corr = _clamp(corr, -lim, lim)
            # a pista esta mesmo na altura que o arquivo diz? So vale terreno plano e colado nela
            chao = (chao + [st["altitude_ft"] - agl])[-10:]
            if len(chao) == 10 and max(chao) - min(chao) <= 6 and dist < 1000:
                real = sum(chao) / 10
                if real > elev + 15:                  # mais alta: sobe a rampa ja, senao toca antes
                    elev = real
                    sit["elevacao_usada_ft"] = "%d, medida agora (o arquivo diz %d)" % (elev, dito)
                elif real < elev - 25 and dist < -2.5 * v and "pista_mais_baixa_ft" not in sit:   # so com as 10 leituras ja sobre a pista
                    sit["pista_mais_baixa_ft"] = round(elev - real)
                    toque = mira + (elev - real) / M2FT / tg
                    if arremeter and comp * 0.3048 - toque < v * v / 5.2 + 80:
                        PISTAS.aprende(lat0, lon0, real)
                        _arremeter(st, elev, rumo - var, "a pista esta a %d ft e nao a %d: tocaria a %d m. "
                                   "Medida guardada por 20 min: pode pousar de novo" % (real, elev, toque), sit, vel, parar)
                        return
            rampa_ft = elev + (dist + mira) * M2FT * tg
            erro_ft = st["altitude_ft"] - rampa_ft
            if ap["altitude_ft"] > elev and sit["fase"] == "aguardando rampa" and erro_ft < -30:
                vs = None                              # abaixo da rampa: segue nivelado
            else:
                sit["fase"] = "descendo na rampa"
                vs = _clamp(-gs * 101.27 * tg - erro_ft * 5, -1500, -200)
                vs = int(round(vs / 100.0) * 100)
            proa_mag = (rumo + corr - deriva - var) % 360
            w = [_w(0x07CC, "<H", int(round(proa_mag / 360 * 65536)) % 65536)]
            if not ap["hdg_hold"]:
                w.append(_w(0x07C8, "<I", 1))
            if ap["nav_hold"] or ap["apr_hold"]:
                w += [_w(0x07C4, "<I", 0), _w(0x0800, "<I", 0), _w(0x07C8, "<I", 1)]
            if vs is not None:
                alvo_alt = max(0.0, elev - 1000)
                if abs(ap["altitude_ft"] - alvo_alt) > 50 or not ap["alt_hold"]:
                    w += [_w(0x07D4, "<I", int(alvo_alt / M2FT * 65536)), _w(0x07D0, "<I", 1)]
                    vs_ant = None
                if vs != vs_ant or abs(ap["vs_fpm"] - vs) > 100:
                    w.append(_w(0x07F2, "<h", vs))
                    vs_ant = vs
            if not ap["spd_hold"]:
                w.append(_w(0x07DC, "<I", 1))
            if abs(ap["velocidade_kt"] - vel) > 2:
                w += _alvo_velocidade(st, vel)
            fs.process(writes=w)
            if dist < 5500:
                pior = max(pior, abs(cross))
            sit.update(dist_cabeceira_nm=round(dist / 1852, 2), desvio_lateral_m=round(cross),
                       acima_da_rampa_ft=round(erro_ft), agl_ft=agl, ias_kt=st["ias_kt"], gs_kt=gs,
                       vs_alvo=vs, deriva_graus=round(deriva, 1), pior_desvio_ultimas_3nm_m=round(pior))
            # Nouakchott, 29/12/2026: a torre mandou arremeter a 165 ft, a ponte acusou no radio e pousou assim mesmo
            if radio["arremeter"] and not st["no_chao"]:
                radio["arremeter"] = 0
                _arremeter(st, elev, rumo - var, "a torre mandou arremeter", sit, vel, parar)
                return
            # alto demais pra ainda tocar no comeco da pista: arremete em qualquer altura
            if arremeter and not st["no_chao"] and dist < 1852 and erro_ft > 150:
                _arremeter(st, elev, rumo - var, "alto demais: %+d ft da rampa" % erro_ft, sit, vel, parar)
                return
            # criterio de aproximacao estabilizada, dos 300 ft pra baixo
            if arremeter and 60 < st["altitude_ft"] - elev < 300:
                ruim = abs(cross) > 20 or erro_ft < -60 or erro_ft > 80
                fora = fora + 1 if ruim else 0
                if fora >= 4:
                    _arremeter(st, elev, rumo - var, "desvio %d m, rampa %+d ft" % (cross, erro_ft), sit, vel, parar)
                    return
            # Caracas, 26/12/2026: antes da cabeceira tem mar, 235 ft abaixo. Pista mais baixa so se decide
            # em cima dela; enquanto isso segue descendo, que chao a mais de 85 ft ainda da folga
            medindo = agl > 85 and dist > -3 * v and "pista_mais_baixa_ft" not in sit
            if (st["altitude_ft"] - elev <= (120 if elev < 150 else 60) and not medindo) or st["no_chao"] or (dist < 200 and agl <= (120 if elev < 150 else 60)):
                break
            time.sleep(0.25)
        if parar.is_set():
            sit.update(fase="CANCELADO", motivo="pedido")
            return
        sit["fase"] = "toque e rolagem"
        res = _rolagem(lat0, lon0, rumo, True, 8.0, 120.0, comp, reverso, parar, no_mar=elev < 150)
        sit.update(res)
        st = read_state()
        if st["no_chao"]:
            real = st["altitude_ft"] - st["altura_agl_ft"]
            if abs(real - dito) > 15:
                sit["aviso_cenario"] = ("a pista carregou a %d ft e o arquivo diz %d: cenario torto. "
                                        "Recarregar (acertar_relogio) conserta" % (real, dito))
        sit["fase"] = "PAROU" if not parar.is_set() else "CANCELADO"

    @mcp.tool()
    def pousar(lat_cabeceira: float, lon_cabeceira: float, rumo_verdadeiro: float,
               elevacao_ft: float, comprimento_ft: float, velocidade_kt: float,
               mira_m: float = 300.0, rampa_graus: float = 3.0, reverso: bool = True,
               arremeter_se_instavel: bool = True, pista_curta: bool = False) -> dict:
        """Pousa sozinho, corrigindo 4x por segundo: eixo, rampa, velocidade, arredondamento,
        reverso e freio. Chamar com o AP ligado, ate ~15 nm da pista, desvio menor que ~2 km e
        proa a menos de ~40 graus do rumo; abaixo da rampa ele segue nivelado ate cruza-la.
        Poe o simulador em 1x. Volta na hora: acompanhe com pousar_situacao. Trem e flaps sao
        por conta de quem chama. Se o AP cair uma vez, religa sozinho (abaixo de 500 ft,
        arremete); desligar de novo devolve o comando ao piloto.
        pista_curta: ignora mira_m e usa a tabela do comandante, 5 m a mais por grau de rampa
        (1 grau = 10 m, 2 = 15, 3 = 20, 4 = 25, 5 = 30)."""
        if pista_curta:
            mira_m = max(10.0, 5 * (rampa_graus - 1) + 10)
        if pouso["thread"] is not None and pouso["thread"].is_alive():
            return {"erro": "ja existe um pouso em andamento", **pouso["sit"]}
        if solo["thread"] is not None and solo["thread"].is_alive():
            return {"erro": "decolagem ou taxi em andamento", **solo["sit"]}
        st = read_state()
        if not st["piloto_automatico"]["master"]:
            return {"erro": "ligue o piloto automatico antes"}
        if st["no_chao"]:
            return {"erro": "o aviao esta no chao"}
        dif = (st["proa_verdadeira"] - rumo_verdadeiro + 540) % 360 - 180
        if abs(dif) > 60:
            return {"erro": "proa a %d graus do rumo da pista; alinhe antes" % dif}
        _parar_rota()
        relogio_sim["meu"] = 1
        fs.process(writes=[_w(0x0C1A, "<H", 256)])
        pouso["parar"] = threading.Event()
        pouso["sit"] = sit = {"fase": "aguardando rampa", "mira_m": round(mira_m)}

        def alvo():
            try:
                _loop_pouso(lat_cabeceira, lon_cabeceira, rumo_verdadeiro, elevacao_ft, comprimento_ft,
                            velocidade_kt, mira_m, rampa_graus, reverso, arremeter_se_instavel,
                            pouso["parar"], sit)
            except Exception as e:
                sit.update(fase="ERRO", motivo=str(e))
        pouso["thread"] = threading.Thread(target=alvo, daemon=True)
        pouso["thread"].start()
        time.sleep(0.6)
        return dict(sit)

    @mcp.tool()
    def pousar_situacao(esperar_s: float = 0) -> dict:
        """Como esta o pouso automatico (fase, distancia, desvio, rampa, resultado final).
        esperar_s (ate 25): segura a resposta esse tempo, mas volta NA HORA se a fase mudar
        se o piloto automatico cair ou se o spoiler abrir no ar (ele fecha e avisa). Melhor que esperar as cegas entre consultas."""
        fim = time.time() + _clamp(esperar_s, 0, 25)
        def marca():
            return tuple(pouso["sit"].get(k) for k in ("fase", "quedas_do_ap", "spoiler_aberto_na_final"))
        antes = marca()
        while time.time() < fim:
            t = pouso["thread"]
            if t is None or not t.is_alive():
                break
            if marca() != antes or urgente():
                break
            time.sleep(0.2)
        return {**pouso["sit"], **_avisos()}

    @mcp.tool()
    def pousar_cancelar() -> dict:
        """Interrompe o pouso automatico. O AP fica ligado com os ultimos alvos: assuma logo."""
        pouso["parar"].set()
        time.sleep(0.6)
        return dict(pouso["sit"])

    # ------------------------------------------------------------------
    # Taxi e decolagem: malha fechada 10x por segundo, sem precisar de pausa
    # ------------------------------------------------------------------
    solo = {"thread": None, "parar": threading.Event(), "sit": {"fase": "nenhuma manobra ativa"}}
    MANETES = (0x088C, 0x0924, 0x09BC, 0x0A54)

    def _manete(x):
        return [_w(off, "<h", int(_clamp(x, 0, 1) * 16384)) for off in MANETES]

    def _freios(esq, dir_):
        return [_w(0x0BC4, "<h", int(_clamp(esq, 0, 1) * 16383)), _w(0x0BC6, "<h", int(_clamp(dir_, 0, 1) * 16383))]

    def _leme(x):
        return _w(0x0BBA, "<h", int(RUDDER_SIGN * _clamp(x) * 16383))

    def _na_pista(st, lat0, lon0, rumo):
        """(m depois da cabeceira, m a direita do eixo, erro de proa em graus)."""
        ux, uy = math.sin(math.radians(rumo)), math.cos(math.radians(rumo))
        lat, lon = st["posicao"]["lat"], st["posicao"]["lon"]
        dy = (lat - lat0) * 60 * 1852
        dx = (lon - lon0) * 60 * 1852 * math.cos(math.radians((lat + lat0) / 2))
        return dx * ux + dy * uy, dx * uy - dy * ux, (st["proa_verdadeira"] - rumo + 540) % 360 - 180

    def _ganho_leme(gs):
        # segue o inverso da resposta medida no Learjet 45 (graus/s com leme todo): 19 a 12 kt,
        # 38 a 25 kt, 60 a 40 kt (o pico), 25 a 70 kt, 18 a 95 kt. Demais, o nariz ziguezagueia.
        pts = ((12, 0.034), (25, 0.020), (40, 0.014), (70, 0.035), (95, 0.055), (130, 0.065))
        if gs <= pts[0][0]:
            return pts[0][1]
        for (a, ga), (b, gb) in zip(pts, pts[1:]):
            if gs <= b:
                return ga + (gb - ga) * (gs - a) / (b - a)
        return pts[-1][1]

    class _Direcao:
        """Leme que leva o aviao pra uma linha paralela ao eixo, amortecendo o giro."""

        def __init__(self):
            self.ant = None

        def leme(self, desvio, erro_proa, gs):
            agora = time.time()
            giro = 0.0
            if self.ant and agora > self.ant[0]:
                giro = (erro_proa - self.ant[1] + 540) % 360 - 180
                giro /= agora - self.ant[0]
            self.ant = (agora, erro_proa)
            v = max(gs, 5) * 0.5144
            lim = 25 if gs < 15 else (12 if gs < 35 else 5)
            alvo = _clamp(-math.degrees(math.atan2(desvio, 6 + 3 * v)), -lim, lim)
            return _clamp(-(erro_proa - alvo + 0.7 * giro) * _ganho_leme(gs))

    def _ler_solo(parar):
        while not parar.is_set():
            st = read_state()
            if not st["pausado"]:
                return st
            time.sleep(0.3)
        return None

    def _loop_taxi(lat0, lon0, rumo, comp_m, lado, vel, parar, sit):
        dire = _Direcao()
        man = 0.25
        etapa = "abrir"          # abrir -> volta1 -> retorno -> volta2 -> alinhar
        pior = 0.0
        t0 = time.time()
        fs.process(writes=[_w(0x07BC, "<I", 0), _w(0x0BC8, "<H", 0), _w(0x0BD0, "<I", 0)])
        inicio = None
        while time.time() - t0 < 420:
            st = _ler_solo(parar)
            if st is None:
                break
            along, cross, herr = _na_pista(st, lat0, lon0, rumo)
            gs = st["gs_kt"]
            if inicio is None:
                inicio = along
                if abs(herr) > 90:
                    etapa = "retorno"
                elif along < 80:
                    etapa = "alinhar"
                elif comp_m - along < 60:
                    etapa = "volta1"
            pior = max(pior, abs(cross))
            sit.update(fase=etapa, m_da_cabeceira=round(along), desvio_m=round(cross, 1),
                       erro_proa=round(herr, 1), gs_kt=gs, pior_desvio_m=round(pior, 1))
            if not st["no_chao"] or abs(cross) > 40 or along < -40 or along > comp_m + 40:
                sit.update(fase="ABORTADO", motivo="fora da pista")
                break
            esq = dir_ = 0.0
            herr_volta = (herr - 180 + 540) % 360 - 180      # erro em relacao ao sentido contrario
            if etapa == "abrir":                             # abre pra esquerda antes da volta pela direita
                leme, alvo_v = dire.leme(cross + lado, herr, gs), 10
                if cross < -lado + 1.5 or along - inicio > 90 or comp_m - along < 45:
                    etapa = "volta1"
            elif etapa in ("volta1", "volta2"):
                resta = herr_volta if etapa == "volta1" else herr
                leme, alvo_v = 1.0, 5
                dir_ = 0.6 if gs > 4 else 0.25
                if -40 < resta < 20:                         # quase la: solta e deixa a direcao fina
                    dire = _Direcao()
                    etapa = "retorno" if etapa == "volta1" else "alinhar"
                    marca = along
                    continue
            elif etapa == "retorno":                         # andando pro lado da cabeceira
                resta_m = along - 45
                alvo_v = _clamp(math.sqrt(max(0.0, resta_m) * 2 * 0.35) / 0.5144, 7, vel)
                leme = dire.leme(-(cross - lado), herr_volta, gs)
                if along < 45:
                    etapa = "volta2"
            else:                                            # alinhar
                leme, alvo_v = dire.leme(cross, herr, gs), 7
                if abs(cross) < 1.5 and abs(herr) < 1.0 and abs(leme) < 0.05:
                    break
                if along > 200:
                    break
            err_v = alvo_v - gs
            man = _clamp(man + _clamp(err_v, -4, 4) * 0.004, 0, 0.5)
            if err_v < -2:
                man = min(man, 0.05)
                f = _clamp((-err_v - 2) * 0.03, 0, 0.35)
                esq, dir_ = max(esq, f), max(dir_, f)
            fs.process(writes=_manete(man) + _freios(esq, dir_) + [_leme(leme)])
            time.sleep(0.1)
        # para e segura
        fs.process(writes=_manete(0) + [_leme(0)] + _freios(0.4, 0.4))
        t1 = time.time()
        while time.time() - t1 < 15 and read_state()["gs_kt"] > 0.3:
            time.sleep(0.2)
        fs.process(writes=[_w(0x0BC8, "<H", 32767)] + _freios(0, 0))
        st = read_state()
        along, cross, herr = _na_pista(st, lat0, lon0, rumo)
        sit.update(m_da_cabeceira=round(along), desvio_m=round(cross, 1), erro_proa=round(herr, 1),
                   gs_kt=st["gs_kt"], pista_pela_frente_m=round(comp_m - along))
        if parar.is_set():
            sit["fase"] = "CANCELADO"
        elif sit["fase"] != "ABORTADO":
            sit["fase"] = "ALINHADO" if abs(cross) < 4 and abs(herr) < 3 else "PAROU DESALINHADO"

    def _avioes_no_chao():
        """Trafego do simulador no chao, tabela de TCAS do FSUIPC (0xE080, 40 bytes por aviao):
        [(nome, lat, lon, rumo, kt)]. id 0 e aviao que ja sumiu, com os dados velhos ainda na tabela."""
        b = fs.process(reads=[(0xE080, 960)])[0]
        r = []
        for i in range(0, 960, 40):
            ident, la, lo, _, rumo, kt = struct.unpack("<IfffHH", b[i:i + 20])
            if ident and (la or lo):
                r.append((b[i + 22:i + 37].split(b"\0")[0].decode("latin1"), la, lo, rumo * 360 / 65536, kt))
        return r

    def _meia_volta(rumo, lado, parar, sit):
        """Vira no lugar ate o nariz chegar perto do rumo: leme todo e freio do lado de dentro. Na taxiway de
        30 m de Orly e Madrid (29/12/2026), a mao e quase sem freio, abriu 26 e 28 m."""
        fs.process(writes=[_w(0x07BC, "<I", 0), _w(0x0BC8, "<H", 0), _w(0x0BD0, "<I", 0)])
        man, t0 = 0.2, time.time()
        while time.time() - t0 < 90:
            st = _ler_solo(parar)
            if st is None:
                return False
            resta, gs = _dif(rumo, st["proa_verdadeira"]), st["gs_kt"]
            if abs(resta) < 90 and resta * lado < 28:
                return True
            sit.update(fase="meia-volta", faltam_graus=round(abs(resta)), gs_kt=gs)
            man = _clamp(man + _clamp(4.5 - gs, -4, 4) * 0.004, 0, 0.45)
            f = 0.0 if gs < 1.5 else 0.25 if gs < 4 else 0.6
            if gs > 6.5:
                man = 0.0
            fs.process(writes=_manete(man) + _freios(f if lado < 0 else 0, f if lado > 0 else 0) + [_leme(lado)])
            time.sleep(0.1)
        sit.update(fase="ABORTADO", motivo="a meia-volta nao terminou")
        fs.process(writes=_manete(0) + [_leme(0)] + _freios(0.4, 0.4))
        return False

    def _loop_taxi_rota(pontos, vel, volta, parar, sit):
        """Segue a linha das taxiways olhando um pouco a frente (perseguicao), freia antes das
        curvas e para no ultimo ponto. Pontos em (nome, lat, lon); o primeiro trecho sai de onde
        o aviao esta. volta: (rumo, lado) se antes precisa de meia-volta."""
        if volta and not _meia_volta(*volta, parar, sit):
            fs.process(writes=_manete(0) + [_leme(0), _w(0x0BC8, "<H", 32767)] + _freios(0, 0))
            if parar.is_set():
                sit["fase"] = "CANCELADO"
            return
        sit.pop("faltam_graus", None)
        st = read_state()
        la0, lo0 = st["posicao"]["lat"], st["posicao"]["lon"]
        cl = math.cos(math.radians(la0))

        def xy(la, lo):
            return (lo - lo0) * 60 * 1852 * cl, (la - la0) * 60 * 1852
        P = [(0.0, 0.0)] + [xy(la, lo) for _, la, lo in pontos]
        nomes = ["saida"] + [n for n, _, _ in pontos]
        comp = [math.hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(P, P[1:])]
        rumos = [math.degrees(math.atan2(b[0] - a[0], b[1] - a[1])) for a, b in zip(P, P[1:])]
        acum = [0.0]
        for c in comp:
            acum.append(acum[-1] + c)
        i, man, pior, ant, acel = 0, 0.2, 0.0, None, 0.0
        segurou = False
        travado = None                                     # desde quando estamos cara a cara com alguem
        livre, olhou, passou = 1e9, 0.0, time.time()       # metros livres ate o aviao da frente

        def na_linha(m):
            k = 0
            while k < len(comp) - 1 and m > acum[k + 1]:
                k += 1
            r = math.radians(rumos[k])
            return P[k][0] + (m - acum[k]) * math.sin(r), P[k][1] + (m - acum[k]) * math.cos(r)
        fs.process(writes=[_w(0x07BC, "<I", 0), _w(0x0BC8, "<H", 0), _w(0x0BD0, "<I", 0)])
        t0 = time.time()
        while time.time() - t0 < 1200:
            st = _ler_solo(parar)
            if st is None:
                break
            gs, proa = st["gs_kt"], st["proa_verdadeira"]
            x, y = xy(st["posicao"]["lat"], st["posicao"]["lon"])

            def no_trecho(k):
                ux, uy = math.sin(math.radians(rumos[k])), math.cos(math.radians(rumos[k]))
                dx, dy = x - P[k][0], y - P[k][1]
                return dx * ux + dy * uy, dx * uy - dy * ux
            ao, lado = no_trecho(i)
            # troca de trecho quando ja esta mais perto do proximo (ou passou do fim deste)
            while i < len(comp) - 1:
                ao2, lado2 = no_trecho(i + 1)
                if ao >= comp[i] or (ao2 > 0 and abs(lado2) < abs(lado)):
                    i, ao, lado = i + 1, ao2, lado2
                else:
                    break
            pior = max(pior, abs(lado))
            feito = acum[i] + _clamp(ao, 0, comp[i])
            falta = acum[-1] - acum[i] - ao
            sit.update(fase="taxiando", indo_pra=nomes[i + 1], falta_m=round(falta), desvio_m=round(lado, 1),
                       pior_desvio_m=round(pior, 1), gs_kt=gs)
            if not st["no_chao"]:
                sit.update(fase="ABORTADO", motivo="saiu do chao")
                break
            # "hold position": freio na hora, depois se pensa (regra do comandante, Lisboa, 29/12/2026)
            if solo.get("segura"):
                sit["fase"] = "PARADO: ordem do solo"
                fs.process(writes=_manete(0) + _freios(1, 1) + ([_w(0x0BC8, "<H", 32767)] if gs < 1 else []))
                man, ant, segurou = 0.0, None, True
                t0 += time.time() - passou
                passou = time.time()
                time.sleep(0.1)
                continue
            if segurou:
                segurou, man = False, 0.2
                fs.process(writes=[_w(0x0BC8, "<H", 0)] + _freios(0, 0))
            if abs(lado) > 25:
                sit.update(fase="ABORTADO", motivo="longe demais da taxiway")
                break
            if falta < 1.5:
                sit["fase"] = "CHEGOU"
                break
            # aviao na frente, na nossa linha: para uns 70 m atras e espera ele sair (Recife, 28/12/2026:
            # o comandante pausou quando o American Pacific 195 estava 85 m a frente e a ponte nao via)
            agora = time.time()
            if agora - olhou >= 1:
                olhou, livre, quem, dele = agora, 1e9, None, None
                for nome, la, lo, rumo_dele, kt in _avioes_no_chao():
                    ax, ay = xy(la, lo)
                    if math.hypot(ax - x, ay - y) > 220:
                        continue
                    # onde ele esta e, se anda, onde vai estar em 5, 10 e 15 s: em Ottawa (29/12/2026) um
                    # American saiu do patio de lado e chegou a 15 m do nariz antes de entrar na linha
                    for seg in (0, 5, 10, 15) if 2 < kt < 60 else (0,):
                        d = seg * kt * 0.5144
                        px, py = ax + d * math.sin(math.radians(rumo_dele)), ay + d * math.cos(math.radians(rumo_dele))
                        for m in range(15, 200 if seg == 0 else 140, 10):
                            if feito + m > acum[-1] + 60:
                                break
                            lx, ly = na_linha(feito + m)
                            if math.hypot(px - lx, py - ly) < 25 and m < livre:
                                livre, quem, dele = m, nome, (rumo_dele, kt, la, lo)
                sit.pop("esperando", None)
                if quem is not None:
                    sit["esperando"] = "%s, %d m a frente" % (quem, livre)
                # os dois parados, um de cara pro outro: ninguem sai (Orly, Pacifica 5982, 29/12/2026)
                if dele and dele[1] < 2 and gs < 1 and abs(_dif(dele[0], proa)) > 110:
                    travado = travado or agora
                    if agora - travado > 12:
                        sit["impasse"] = "%s de frente e parado: taxi_mapa(desviar=True)" % quem
                        solo["obstaculo"] = dele[2:]
                else:
                    travado = None
                    sit.pop("impasse", None)
            if livre < 90:
                t0 += agora - passou           # esperar o outro nao gasta o prazo do taxi
            passou = agora
            # mira: um ponto da linha um pouco a frente
            v = gs * 0.5144
            olha, fechada = _clamp(11 + 1.6 * v, 12, 30), False
            for j in range(max(0, i - 1), min(i + 2, len(comp) - 1)):
                volta = abs((rumos[j + 1] - rumos[j] + 540) % 360 - 180)
                if volta > 100 and -25 < acum[j + 1] - feito < 60:
                    # curva que volta pra tras: vira antes do vertice, senao abre toda (Recife, L com a M: 16 m)
                    olha, fechada = _clamp(22 + (volta - 100) * 1.4, 22, 60), True
            alvo_m, k = min(feito + olha, acum[-1] + 5), i
            while k < len(comp) - 1 and alvo_m > acum[k + 1]:
                k += 1
            u = alvo_m - acum[k]
            tx = P[k][0] + u * math.sin(math.radians(rumos[k]))
            ty = P[k][1] + u * math.cos(math.radians(rumos[k]))
            dist = max(5.0, math.hypot(tx - x, ty - y))
            erro = (math.degrees(math.atan2(tx - x, ty - y)) - proa + 540) % 360 - 180
            quer = math.degrees(2 * max(v, 1.5) * math.sin(math.radians(_clamp(erro, -90, 90))) / dist)
            agora, giro = time.time(), 0.0
            if ant and agora > ant[0]:
                giro = ((proa - ant[1] + 540) % 360 - 180) / (agora - ant[0])
                acel += 0.2 * ((gs - ant[2]) / (agora - ant[0]) - acel)      # nos por segundo
            ant = (agora, proa, gs)
            pode = max(3.0, 1.55 * gs) if gs < 25 else 38 + (gs - 25) * 1.4     # graus/s com leme todo
            esforco = (quer + 0.5 * (quer - giro)) / pode
            leme = _clamp(esforco)
            # velocidade: a da reta, a da proxima curva e a da parada
            alvo_v = vel
            for j in range(i, len(comp) - 1):
                a_curva = acum[j + 1] - acum[i] - ao
                curva = abs((rumos[j + 1] - rumos[j] + 540) % 360 - 180)
                vc = vel if curva < 15 else (12 if curva < 35 else 7 if curva < 100 else 4)
                alvo_v = min(alvo_v, math.sqrt((vc * 0.5144) ** 2 + 2 * 0.35 * max(0.0, a_curva - 22)) / 0.5144)
            if abs(erro) > 25:
                alvo_v = min(alvo_v, 7 if abs(erro) < 60 else 4)
            if fechada and abs(erro) > 6:
                alvo_v = min(alvo_v, 4)
            alvo_v = min(alvo_v, max(2.5, math.sqrt(2 * 0.3 * max(0.0, falta)) / 0.5144))
            if livre < 200:
                alvo_v = min(alvo_v, math.sqrt(2 * 0.35 * max(0.0, livre - 70)) / 0.5144)
            # o motor demora uns segundos pra obedecer (Ottawa: 13 nos na curva e 10 m a mais na
            # parada): a manete olha a velocidade que o aviao VAI ter, e o freio cuida do excesso
            err_v = alvo_v - (gs + _clamp(2.0 * acel, -4, 4))
            man = _clamp(man + _clamp(err_v, -4, 2) * 0.004, 0, 0.4)
            if err_v < -0.5:
                man = min(man, _clamp(0.12 + err_v * 0.03, 0, 0.12))
            f = _clamp((gs - alvo_v - 0.7) * 0.08, 0, 0.5)
            if alvo_v < 2:                     # parado atras de alguem: segura no freio
                man, f = 0.0, max(f, 0.3)
            # curva fechada: o leme sozinho abre demais, o freio de dentro ajuda (como no taxiar)
            lado_f = _clamp((abs(esforco) - 0.8) * 0.5, 0, 0.35) if 2.5 < gs < 12 else 0.0
            fs.process(writes=_manete(man) + _freios(max(f, lado_f if esforco < 0 else 0),
                                                     max(f, lado_f if esforco > 0 else 0)) + [_leme(leme)])
            time.sleep(0.1)
        else:
            sit.update(fase="ABORTADO", motivo="demorou demais")
        fs.process(writes=_manete(0) + [_leme(0)] + _freios(0.4, 0.4))
        t1 = time.time()
        while time.time() - t1 < 15 and read_state()["gs_kt"] > 0.3:
            time.sleep(0.2)
        fs.process(writes=[_w(0x0BC8, "<H", 32767)] + _freios(0, 0))
        st = read_state()
        sit.update(gs_kt=st["gs_kt"], proa_verdadeira=st["proa_verdadeira"], freio_estacionamento=True)
        if parar.is_set():
            sit["fase"] = "CANCELADO"

    def _abortar_decolagem(st, sit, motivo):
        sit.update(fase="ABORTADA", motivo=motivo)
        fs.process(writes=_manete(0) + [_w(0x0BD0, "<I", 16383), _w(0x0BB2, "<h", 0)] + _freios(1, 1))

    def _loop_decolar(lat0, lon0, rumo, comp_m, vr, alt, proa, vel, vs, flaps, parar, sit):
        st = read_state()
        proa_pista = (rumo - ((st["proa_verdadeira"] - st["proa_mag"] + 540) % 360 - 180)) % 360
        sit["compensador_aileron_antes"] = st["comandos"]["compensador_aileron"]
        # 0) nada armado pra um lado: AP e yaw damper fora, rumo do AP = rumo da pista
        fs.process(writes=_zera_compensadores() + [
            _w(0x07BC, "<I", 0), _w(0x0808, "<I", 0), _w(0x07C8, "<I", 0),
            _w(0x07D0, "<I", 0), _w(0x07DC, "<I", 0), _w(0x07C4, "<I", 0), _w(0x0800, "<I", 0),
            _w(0x07CC, "<H", int(round(proa_pista / 360 * 65536)) % 65536)])
        # 1) procedimento: freio, flap, 90%, motores estaveis
        fs.process(writes=_freios(1, 1) + [
            _w(0x0BC8, "<H", 32767), _w(0x0BD0, "<I", 0), _w(0x07BC, "<I", 0), _leme(0),
            _w(0x0BB2, "<h", 0), _w(0x0BB6, "<h", 0), _w(0x0BC0, "<h", 0),
            _w(0x0BDC, "<I", int(_clamp(flaps, 0, 1) * 16383))] + _manete(0.9))
        sit["fase"] = "freio e 90%"
        ant, t0, bons = None, time.time(), 0
        while time.time() - t0 < 25:
            time.sleep(0.5)
            if parar.is_set():
                fs.process(writes=_manete(0))
                sit["fase"] = "CANCELADO"
                return
            n1, n2 = (struct.unpack("<H", b)[0] / 163.84 for b in fs.process(reads=[(0x0898, 2), (0x0930, 2)]))
            sit.update(n1_motor1=round(n1, 1), n1_motor2=round(n2, 1))
            bons = bons + 1 if ant and abs(n1 - ant[0]) < 0.4 and abs(n2 - ant[1]) < 0.4 and n1 > 55 else 0
            ant = (n1, n2)
            if bons >= 3:
                break
        if n1 < 55 or n2 < 55 or abs(n1 - n2) > 4:
            fs.process(writes=_manete(0))
            sit.update(fase="ABORTADA", motivo="motores nao estabilizaram iguais")
            return
        # 2) corrida
        fs.process(writes=_manete(0.95) + [_w(0x0BC8, "<H", 0)] + _freios(0, 0))
        dire = _Direcao()
        # La Paz (13.310 ft), 26/12/2026: ar ralo, 30 kt em 8 s com os motores bons. O empuxo cai com o ar
        minimo_8s = 35 * math.exp(-max(st["altitude_ft"], 0) / 27000)
        t0 = time.time()
        fase, prof, integ, pior = "corrida", 0.0, 0.0, 0.0
        ant_p = ant_b = None
        rot_t = None
        integ_asa = 0.0
        while True:
            st = _ler_solo(parar)
            if st is None:
                break
            along, cross, herr = _na_pista(st, lat0, lon0, rumo)
            ias, gs, agl = st["ias_kt"], st["gs_kt"], st["altura_agl_ft"]
            agora = time.time()
            if st["no_chao"]:
                pior = max(pior, abs(cross))
            sit.update(fase=fase, ias_kt=ias, m_usados=round(along), desvio_m=round(cross, 1),
                       pior_desvio_m=round(pior, 1), agl_ft=agl, arfagem=st["arfagem_graus"],
                       inclinacao=st["inclinacao_graus"])
            w = []
            if st["no_chao"]:
                w.append(_leme(dire.leme(cross, herr, gs)))
                v = gs * 0.5144
                para = along + v * v / (2 * 2.5) < comp_m - 60      # ainda da pra parar?
                if fase == "corrida" and para:
                    if abs(cross) > 10:
                        _abortar_decolagem(st, sit, "saiu do eixo: %d m" % cross)
                    elif agora - t0 > 8 and gs < minimo_8s:
                        _abortar_decolagem(st, sit, "nao acelera")
                    elif st["comandos"]["spoiler"] > 0.35:
                        _abortar_decolagem(st, sit, "spoiler aberto")
                    if sit["fase"] == "ABORTADA":
                        while read_state()["gs_kt"] > 1 and not parar.is_set():
                            st = read_state()
                            along, cross, herr = _na_pista(st, lat0, lon0, rumo)
                            fs.process(writes=[_leme(dire.leme(cross, herr, st["gs_kt"]))])
                            time.sleep(0.1)
                        fs.process(writes=[_w(0x0BC8, "<H", 32767), _w(0x0BD0, "<I", 0), _leme(0)] + _freios(0, 0))
                        return
            elif fase in ("corrida", "rotacao"):
                fase = "subida inicial"
                sit["saiu_do_chao_kt"] = ias
                sit["pista_que_sobrou_m"] = round(comp_m - along)
                w.append(_leme(0))
            if fase == "corrida" and ias >= vr:
                fase, rot_t = "rotacao", agora
            if fase != "corrida":
                # 3) nariz: sobe 3 graus por segundo ate 9, com amortecimento (sem tranco)
                alvo = min(9.0, 3.0 * (agora - rot_t))
                p = st["arfagem_graus"]
                taxa = 0.0
                if ant_p and agora > ant_p[0]:
                    taxa = (p - ant_p[1]) / (agora - ant_p[0])
                ant_p = (agora, p)
                e = alvo - p
                # no chao precisa de muito profundor; no ar, bem menos: alivia assim que sai
                integ = _clamp(integ + e * 0.012, -0.3, 0.75 if st["no_chao"] else 0.25)
                prof = _clamp(integ + e * 0.05 - taxa * 0.07, -0.4, 0.95)
                # asas niveladas desde o chao: o integral segura um puxao constante pra um lado
                b, giro = st["inclinacao_graus"], 0.0
                if ant_b and agora > ant_b[0]:
                    giro = (b - ant_b[1]) / (agora - ant_b[0])
                ant_b = (agora, b)
                integ_asa = _clamp(integ_asa - b * 0.003, -0.4, 0.4)
                asa = _clamp(integ_asa - b * 0.04 - giro * 0.015, -1, 1)
                w += [_w(0x0BB2, "<h", int(ELEVATOR_SIGN * prof * 16383)),
                      _w(0x0BB6, "<h", int(AILERON_SIGN * asa * 16383))]
            if fase == "subida inicial":
                if agl > 50 and st["vs_fpm"] > 300:
                    w.append(_w(0x0BE8, "<I", 0))                           # trem
                if agl > 400 and abs(st["inclinacao_graus"]) < 5:
                    # 4) passa pro piloto automatico
                    fs.process(writes=[
                        _w(0x07CC, "<H", int(round(proa_pista / 360 * 65536)) % 65536), _w(0x07C8, "<I", 1),
                        _w(0x07D4, "<I", int(alt / M2FT * 65536)), _w(0x07F2, "<h", int(vs)),
                        _w(0x07BC, "<I", 1), _w(0x07D0, "<I", 1), _w(0x0808, "<I", 1),
                        _w(0x07E2, "<H", int(vel)), _w(0x07DC, "<I", 1),
                        _w(0x0BB2, "<h", 0), _w(0x0BB6, "<h", 0), _leme(0)])
                    time.sleep(0.3)
                    # o FS acende o FD junto com o AP: apaga (o comandante nao quer ele aceso)
                    fs.process(writes=[_w(0x07F2, "<h", int(vs)), _w(0x2EE0, "<I", 0)])
                    break
            fs.process(writes=w)
            time.sleep(0.08)
        if parar.is_set():
            fs.process(writes=[_w(0x0BB2, "<h", 0), _w(0x0BB6, "<h", 0), _leme(0)])
            sit.update(fase="CANCELADO", motivo="pedido: o comando e seu")
            return
        # 5) limpa os flaps e toma a proa
        t1 = time.time()
        while time.time() - t1 < 90 and not parar.is_set():
            st = read_state()
            if st["ias_kt"] > vr + 40 or st["altura_agl_ft"] > 1500:
                break
            time.sleep(0.3)
        w = [_w(0x0BDC, "<I", 0)]
        if proa is not None:
            w.append(_w(0x07CC, "<H", int(round((proa % 360) / 360 * 65536)) % 65536))
        fs.process(writes=w)
        st = read_state()
        sit.update(fase="NO AR", ias_kt=st["ias_kt"], agl_ft=st["altura_agl_ft"], trem=st["comandos"]["trem"])

    def _iniciar_solo(alvo, *args):
        for d in (solo, pouso):
            if d["thread"] is not None and d["thread"].is_alive():
                return {"erro": "ja existe uma manobra em andamento", **d["sit"]}
        _parar_rota()
        relogio_sim["meu"] = 1
        fs.process(writes=[_w(0x0C1A, "<H", 256)])
        solo["parar"] = threading.Event()
        solo["segura"] = False
        solo["sit"] = sit = {"fase": "iniciando"}

        def roda():
            try:
                alvo(*args, solo["parar"], sit)
            except Exception as e:
                fs.process(writes=[_leme(0), _w(0x0BB2, "<h", 0), _w(0x0BB6, "<h", 0)])
                sit.update(fase="ERRO", motivo=str(e))
        solo["thread"] = threading.Thread(target=roda, daemon=True)
        solo["thread"].start()
        time.sleep(0.6)
        return dict(sit)

    @mcp.tool()
    def taxiar(lat_cabeceira: float, lon_cabeceira: float, rumo_verdadeiro: float, comprimento_ft: float,
               velocidade_kt: float = 20, folga_volta_m: float = 11) -> dict:
        """Leva o aviao, que ja esta EM CIMA da pista, ate a cabeceira dada e alinha pra decolar:
        abre pra esquerda, da meia-volta pela direita (leme todo e freio direito), volta pela pista,
        vira de novo, alinha, para e puxa o freio. Nao conhece taxiways nem ve outros avioes.
        Volta na hora: acompanhe com solo_situacao."""
        st = read_state()
        if not st["no_chao"]:
            return {"erro": "o aviao nao esta no chao"}
        along, cross, _ = _na_pista(st, lat_cabeceira, lon_cabeceira, rumo_verdadeiro)
        comp = comprimento_ft * 0.3048
        if abs(cross) > 25 or not -30 < along < comp + 30:
            return {"erro": "o aviao nao esta em cima dessa pista (%d m da cabeceira, %d m do eixo)" % (along, cross)}
        return _iniciar_solo(_loop_taxi, lat_cabeceira, lon_cabeceira, rumo_verdadeiro, comp,
                             _clamp(folga_volta_m, 0, 12), _clamp(velocidade_kt, 8, 30))

    @mcp.tool()
    def taxiar_rota(pontos: str, velocidade_kt: float = 15) -> dict:
        """Taxia por uma linha de pontos (taxiways do t5.csv do MakeRunways), freia nas curvas,
        para no ultimo e puxa o freio. pontos: 'D 45.320362 -75.673607; A 45.321293 -75.671509'.
        O primeiro trecho vai reto de onde o aviao esta. Nao ve outros avioes: confira o radar
        antes. Volta na hora: acompanhe com solo_situacao; solo_cancelar para."""
        lista = _ler_pontos(pontos)
        if isinstance(lista, dict):
            return lista
        st = read_state()
        if not st["no_chao"]:
            return {"erro": "o aviao nao esta no chao"}
        if st["gs_kt"] > 35:
            return {"erro": "rapido demais pra taxiar (%d kt)" % st["gs_kt"]}
        cl = math.cos(math.radians(st["posicao"]["lat"]))
        dy = (lista[0][1] - st["posicao"]["lat"]) * 60 * 1852
        dx = (lista[0][2] - st["posicao"]["lon"]) * 60 * 1852 * cl
        if math.hypot(dx, dy) > 4000:
            return {"erro": "o primeiro ponto esta a %d m" % math.hypot(dx, dy)}
        torto = abs((math.degrees(math.atan2(dx, dy)) - st["proa_verdadeira"] + 540) % 360 - 180)
        if math.hypot(dx, dy) > 15 and torto > 100:
            return {"erro": "o primeiro ponto esta atras do aviao"}
        return _iniciar_solo(_loop_taxi_rota, lista, _clamp(velocidade_kt, 5, 25), None)

    @mcp.tool()
    def decolar(lat_cabeceira: float, lon_cabeceira: float, rumo_verdadeiro: float, comprimento_ft: float,
                altitude_ft: float, proa_mag: float | None = None, velocidade_rotacao_kt: float = 120,
                velocidade_kt: float = 250, vs_fpm: int = 2000, flaps: float = 0.33) -> dict:
        """Decola sozinho de um aviao ja alinhado: freio, 90%, confere os motores, solta, segura o
        eixo, tira o nariz sem tranco, mantem as asas niveladas, recolhe o trem, liga o AP a 400 ft,
        recolhe os flaps e toma a proa. Aborta sozinho enquanto ainda der pra parar.
        Volta na hora: acompanhe com solo_situacao."""
        st = read_state()
        if not st["no_chao"]:
            return {"erro": "o aviao nao esta no chao"}
        along, cross, herr = _na_pista(st, lat_cabeceira, lon_cabeceira, rumo_verdadeiro)
        if abs(cross) > 8 or abs(herr) > 6:
            return {"erro": "desalinhado: %.1f m do eixo, %.1f graus de proa" % (cross, herr)}
        comp = comprimento_ft * 0.3048
        if comp - along < 900:
            return {"erro": "so ha %d m de pista pela frente" % (comp - along)}
        r = _iniciar_solo(_loop_decolar, lat_cabeceira, lon_cabeceira, rumo_verdadeiro, comp,
                          velocidade_rotacao_kt, altitude_ft, proa_mag, velocidade_kt, vs_fpm, flaps)
        if st["radios"]["xpdr"] == "1200":
            r = {**r, "aviso_transponder": "1200 e o VFR dos EUA, padrao de fabrica: fora de la, 2000"}
        return r

    @mcp.tool()
    def solo_situacao(esperar_s: float = 0) -> dict:
        """Como esta o taxi ou a decolagem. esperar_s (ate 25): volta na hora se a fase mudar."""
        fim = time.time() + _clamp(esperar_s, 0, 25)
        antes = solo["sit"].get("fase")
        while time.time() < fim and solo["thread"] is not None and solo["thread"].is_alive():
            if solo["sit"].get("fase") != antes or "impasse" in solo["sit"] or urgente():
                break
            time.sleep(0.2)
        return {**solo["sit"], **_avisos()}

    @mcp.tool()
    def solo_cancelar() -> dict:
        """Interrompe o taxi (para e puxa o freio) ou a decolagem (solta os comandos: assuma ja)."""
        solo["parar"].set()
        time.sleep(0.6)
        return dict(solo["sit"])

    @mcp.tool()
    def salvar_voo(nome: str) -> dict:
        """Salva o voo no FS2004 (posicao, combustivel, radios) na pasta Flight Simulator Files, como o
        menu Voos > Salvar. nome: so letras, numeros, espaco, hifen ou sublinhado. Voo com o mesmo
        nome e substituido. Pra carregar: menu Voos > Selecionar um voo."""
        nome = nome.strip()
        if nome.lower().endswith(".flt"):
            nome = nome[:-4]
        if not nome or len(nome) > 60 or not all(c.isascii() and (c.isalnum() or c in " -_") for c in nome):
            return {"erro": "nome so com letras sem acento, numeros, espaco, - e _ (ate 60)"}
        # primeiro o nome em 0x3F04; escrever 1 em 0x3F00 e que dispara a gravacao (0 carregaria)
        fs.process(writes=[(0x3F04, (nome + ".FLT").encode("ascii") + b"\0")])
        time.sleep(0.3)
        fs.process(writes=[_w(0x3F00, "<H", 1)])
        return {"pedido": "salvar", "arquivo": nome + ".FLT", "confira": "a pasta Flight Simulator Files"}

    @mcp.tool()
    def ir_pra_pista(lat_cabeceira: float, lon_cabeceira: float, rumo_verdadeiro: float,
                     elevacao_ft: float, m_da_cabeceira: float = 100) -> dict:
        """Leva o aviao parado pra outra pista, em qualquer lugar do mundo (pra testes): alinhado no
        eixo, no chao, freio puxado. So funciona parado no chao. Nao conta como voo."""
        st = read_state()
        if not st["no_chao"] or st["gs_kt"] > 1:
            return {"erro": "so com o aviao parado no chao"}
        if any(d["thread"] is not None and d["thread"].is_alive() for d in (solo, pouso)):
            return {"erro": "manobra em andamento"}
        if abs(lat_cabeceira) > 89 or abs(lon_cabeceira) > 180:
            return {"erro": "coordenada impossivel"}
        r = math.radians(rumo_verdadeiro)
        lat = lat_cabeceira + m_da_cabeceira * math.cos(r) / 1852 / 60
        lon = lon_cabeceira + m_da_cabeceira * math.sin(r) / 1852 / 60 / math.cos(math.radians(lat_cabeceira))

        def poe(alt_m):
            fs.process(writes=[
                _w(0x0560, "<q", int(lat * 10001750 / 90 * 2**32)), _w(0x0568, "<q", int(lon / 360 * 2**64)),
                _w(0x0570, "<q", int(alt_m * 2**32)), _w(0x0578, "<i", 0), _w(0x057C, "<i", 0),
                _w(0x0580, "<I", int((rumo_verdadeiro % 360) / 360 * 2**32) % 2**32)])
        fs.process(writes=[_w(0x05DC, "<H", 1), _w(0x0BC8, "<H", 32767)] + _manete(0))      # modo slew
        try:
            time.sleep(0.5)
            poe(elevacao_ft / M2FT + 15)
            t0 = time.time()
            time.sleep(4)
            while time.time() - t0 < 40:            # o cenario novo recarrega
                try:
                    if not read_state()["pausado"]:
                        break
                except RuntimeError:
                    pass
                time.sleep(1)
            time.sleep(2)
            chao = struct.unpack("<i", fs.process(reads=[(0x0020, 4)])[0])[0] / 256
            poe(chao + 1.4)
            time.sleep(0.5)
        finally:
            fs.process(writes=[_w(0x05DC, "<H", 0), _w(0x0BC8, "<H", 32767)])
        time.sleep(2)
        st = read_state()
        ao, lado, torto = _na_pista(st, lat_cabeceira, lon_cabeceira, rumo_verdadeiro)
        return {"m_da_cabeceira": round(ao), "desvio_m": round(lado, 1), "erro_proa": round(torto, 1),
                "no_chao": st["no_chao"], "altitude_ft": st["altitude_ft"], "elevacao_no_arquivo_ft": elevacao_ft,
                "crash": st["crash"]}

    # ------------------------------------------------------------------
    # Pelo mapa: taxi, pista, circuito e saida sem digitar coordenada
    # ------------------------------------------------------------------
    def _aero(st, icao):
        return MAPA.aeroporto(icao, st["posicao"]["lat"], st["posicao"]["lon"])

    def _vizinhos(tabela, tam=960):
        """Trafego do FSUIPC: 0xE080 no chao, 0xF080 no ar. [(nome, lat, lon, alt ft, rumo, kt)]"""
        b, r = fs.process(reads=[(tabela, tam)])[0], []
        for i in range(0, tam, 40):
            ident, la, lo, alt, rumo, kt = struct.unpack("<IfffHH", b[i:i + 20])
            if ident and (la or lo):
                r.append((b[i + 22:i + 37].split(b"\0")[0].decode("latin1"), la, lo, alt, rumo * 360 / 65536, kt))
        return r

    def _na_final(a, q, exceto_nm=0.0):
        """Quem esta em cima da pista ou chegando nela."""
        r = []
        for nome, la, lo, _, _, kt in _vizinhos(0xE080):
            ao, lado = a.no_eixo(q, a.xy(la, lo))
            if abs(lado) < 35 and -60 < ao < q["m"] + 60:
                r.append("%s em cima da pista, a %d m da cabeceira" % (nome, ao))
        for nome, la, lo, alt, rumo, kt in _vizinhos(0xF080):
            ao, lado = a.no_eixo(q, a.xy(la, lo))
            nm = -ao / 1852
            if exceto_nm < nm < 6 and abs(lado) < 250 + 200 * nm and abs(_dif(rumo, q["rumo"])) < 40 \
                    and alt - q["elev"] < 700 + 450 * nm:
                r.append("%s na final, a %.1f milhas" % (nome, nm))
        return r

    def _taxi(a, p, proa, pontos, vel, lado=None):
        """Comeca o taxi por pontos em metros; meia-volta antes, se o primeiro estiver pra tras."""
        lista, volta = list(pontos), None
        while len(lista) > 1 and math.dist(p, lista[0][1]) < 12:
            lista.pop(0)
        rumo = _angulo(p, lista[0][1])
        if abs(_dif(rumo, proa)) > 100:
            volta = (rumo, lado or (1 if _dif(rumo, proa) > 0 else -1))
            d = math.dist(p, lista[0][1])
            if d > 110:                # volta pra linha logo depois da curva, sem cortar pela grama
                u = 75 / d
                lista.insert(0, ("LINHA", (p[0] + u * (lista[0][1][0] - p[0]), p[1] + u * (lista[0][1][1] - p[1]))))
        geo = [(n or "TAXI", *a.geo(z)) for n, z in lista]
        return _iniciar_solo(_loop_taxi_rota, geo, _clamp(vel, 5, 25), volta)

    @mcp.tool()
    def taxi_mapa(pista: str | None = None, via: str = "", desviar: bool = False, aeroporto: str | None = None,
                  velocidade_kt: float = 20, so_ver: bool = False) -> dict:
        """Taxia sozinho ate a ESPERA da pista, pelas linhas do mapa (t5.csv), e para la. via: as taxiways que o
        solo mandou ('Z3 Z5 S1'). Da meia-volta na taxiway se precisar. so_ver: so mostra o caminho.
        desviar: em impasse com outro aviao, refaz o caminho pra mesma pista por outro lado.
        Depois: solo_situacao, entrar_na_pista, decolar_da_pista."""
        st = read_state()
        if not st["no_chao"] or st["gs_kt"] > 30:
            return {"erro": "so no chao e devagar"}
        velho, evitar = solo.get("plano") or {}, []
        if desviar:
            pista, aeroporto = pista or velho.get("pista"), aeroporto or velho.get("icao")
            if solo["thread"] is not None and solo["thread"].is_alive() and not so_ver:
                solo["parar"].set()
                solo["thread"].join(18)
        if not pista:
            return {"erro": "diga a pista"}
        a = _aero(st, aeroporto)
        if desviar:
            evitar = [a.xy(la, lo) for _, la, lo, *_ in _vizinhos(0xE080)]
            if solo.get("obstaculo"):
                evitar.append(a.xy(*solo["obstaculo"]))
            evitar = [e for e in evitar if a.perto(e)[0] < 25]
        st = read_state()
        p = a.xy(st["posicao"]["lat"], st["posicao"]["lon"])
        r = a.ate_a_pista(p, st["proa_verdadeira"], pista, via.replace(",", " ").split(), evitar)
        if r is None:
            return {"erro": "sem caminho no mapa ate a pista %s de %s" % (pista, a.icao)}
        plano = {"icao": a.icao, **{k: v for k, v in r.items() if k not in ("pontos", "entrada")}}
        if r["cruza"]:
            plano["atencao"] = "cruza a pista " + ", ".join(r["cruza"])
        if so_ver:
            return {**plano, "pontos": "; ".join("%s %.6f %.6f" % (n or "TAXI", *a.geo(z)) for n, z in r["pontos"])}
        solo.pop("obstaculo", None)
        q = _taxi(a, p, st["proa_verdadeira"], r["pontos"], velocidade_kt)
        if "erro" not in q:
            solo["plano"] = {**plano, "entrada": r["entrada"]}
            dizer("Taxi pra pista %s pela %s, %d m" % (r["pista"], r["taxiways"], r["metros"]))
        return {**plano, **q}

    @mcp.tool()
    def entrar_na_pista(mesmo_com_trafego: bool = False) -> dict:
        """Da espera (depois do taxi_mapa) entra na pista e alinha. Antes olha o radar: se ha aviao na pista ou
        na final, nao entra e diz quem e."""
        plano, st = solo.get("plano"), read_state()
        if not plano or not st["no_chao"]:
            return {"erro": "primeiro taxi_mapa ate a espera"}
        a = MAPA.aeroporto(plano["icao"])
        q, p = a.pista(plano["pista"]), a.xy(st["posicao"]["lat"], st["posicao"]["lon"])
        if math.dist(p, plano["entrada"][0][1]) > 250:
            return {"erro": "longe da entrada da pista %s" % q["nome"]}
        quem = _na_final(a, q)
        if quem and not mesmo_com_trafego:
            return {"esperar": quem}
        r = _taxi(a, p, st["proa_verdadeira"], plano["entrada"], 9)
        if plano.get("voltar_pela_pista"):
            r["depois"] = "a saida cai no meio da pista: quando parar, taxiar(%.6f, %.6f, %.2f, %d) volta ate a cabeceira" % (
                q["lat"], q["lon"], q["rumo"], q["ft"])
        return {**r, "pista": q["nome"], "pista_pela_frente_m": plano["pista_pela_frente_m"], "trafego": quem or "livre"}

    @mcp.tool()
    def decolar_da_pista(altitude_ft: float, proa_mag: float | None = None, pista: str | None = None,
                         velocidade_kt: float = 250, vs_fpm: int = 2000) -> dict:
        """decolar() com os dados da pista tirados do mapa: a do ultimo taxi_mapa, ou a que se disser."""
        st, plano = read_state(), solo.get("plano") or {}
        a = _aero(st, None)
        q = a.pista(pista or plano.get("pista") or "")
        r = decolar(q["lat"], q["lon"], q["rumo"], q["ft"], altitude_ft, proa_mag, velocidade_kt=velocidade_kt, vs_fpm=vs_fpm)
        return {"pista": q["nome"], **r}

    @mcp.tool()
    def livrar_pista(velocidade_kt: float = 18) -> dict:
        """Depois de parar no pouso: sai pela primeira saida boa que vem pela frente e para fora da pista,
        numa linha do mapa. Recolhe flaps e spoiler."""
        st = read_state()
        if not st["no_chao"]:
            return {"erro": "o aviao nao esta no chao"}
        a = _aero(st, None)
        p = a.xy(st["posicao"]["lat"], st["posicao"]["lon"])
        r = a.livrar(p, st["proa_verdadeira"])
        if not r:
            return {"erro": "o mapa de %s nao tem saida pela frente" % a.icao}
        if any(m["thread"] and m["thread"].is_alive() for m in (pouso, solo)):
            return {"erro": "ainda ha uma manobra em andamento: espere o PAROU"}     # antes de mexer em flap e spoiler
        fs.process(writes=[_w(0x0BDC, "<I", 0), _w(0x0BD0, "<I", 0)])
        nomes = [n for n, _ in r if n and n != "PISTA"]
        q = _taxi(a, p, st["proa_verdadeira"], r, velocidade_kt)
        if "erro" not in q:
            dizer("Livrando pela %s" % (nomes[0] if nomes else "proxima saida"))
        return {"saida": nomes[0] if nomes else "sem nome", **q}

    @mcp.tool()
    def chegada(aeroporto: str, pista: str, entrada: str = "reto", voar: bool = True) -> dict:
        """Prepara a chegada na pista que a torre deu. entrada: 'reto', 'vento esquerda', 'vento direita',
        'base esquerda' ou 'base direita'. voar: ja segue os pontos (voar_rota) e sintoniza o ILS. Altitude,
        velocidade, trem e flaps continuam com quem chama. Diz a mira e a saida. Depois, na FINAL: pousar_em."""
        entrada = entrada.lower().strip()
        if entrada not in ("reto", "vento esquerda", "vento direita", "base esquerda", "base direita"):
            return {"erro": "entrada: reto, vento esquerda/direita ou base esquerda/direita"}
        st = read_state()
        a = _aero(st, aeroporto)
        q = a.pista(pista)
        pts = a.circuito(q["nome"], entrada, a.xy(st["posicao"]["lat"], st["posicao"]["lon"]))
        mira, saida = a.mira(q["nome"])
        alto, qual = MAPA.relevo(q["lat"], q["lon"])
        texto = "; ".join("%s %.4f %.4f" % x for x in pts)
        nivel = math.ceil((q["elev"] + 2600) / 100) * 100
        r = {"aeroporto": a.icao, "pista": q["nome"], "entrada": entrada, "pontos": texto, "altitude_na_final_ft": nivel,
             "elevacao_ft": q["elev"], "comprimento_m": round(q["m"]), "ils": q["ils"], "curso_mag": round(q["mag"]) % 360,
             "mira_m": mira, "saida": saida or "nenhuma no mapa", "torre": a.freq.get("torre", [])}
        if q["recuo_m"]:
            r["cabeceira_deslocada_m"] = q["recuo_m"]
        if q["m"] < 1700:
            r["pista_curta"] = True
        if alto > nivel - 1500:
            r["relevo"] = "%s, perto daqui, fica a %d pes: conferir a altura antes de descer pra %d" % (qual, alto, nivel)
        if voar:
            r["rota"] = voar_rota(texto)
            if "erro" in r["rota"]:
                return r
            radios(nav1=q["ils"], curso1=r["curso_mag"])
        dizer("%s, pista %s. Mira %d m%s" % (a.icao, q["nome"], mira, ", saida %s a %d m" % (
            saida["taxiway"] or "sem nome", saida["m"]) if saida else ""))
        return r

    @mcp.tool()
    def pousar_em(aeroporto: str, pista: str, velocidade_kt: float = 117, mira_m: float | None = None,
                  rampa_graus: float = 3.0, pista_curta: bool = False) -> dict:
        """pousar() com os dados da pista tirados do mapa e a mira escolhida pela saida. Trem e flaps sao por
        conta de quem chama. Acompanhe com pousar_situacao; depois livrar_pista."""
        q = MAPA.aeroporto(aeroporto).pista(pista)
        mira, saida = MAPA.aeroporto(aeroporto).mira(pista)
        mira = mira if mira_m is None else mira_m
        r = pousar(q["lat"], q["lon"], q["rumo"], q["elev"], q["ft"], velocidade_kt, mira, rampa_graus,
                   pista_curta=pista_curta)
        if "erro" not in r and mira > 500 and not pista_curta:
            dizer("Mira longa de proposito: %d m, a saida e a %s m" % (mira, saida["m"] if saida else "?"), seg=15)
        return {"pista": q["nome"], "saida": saida, **r}

    # ------------------------------------------------------------------
    # Radio: ler a janela do controle, responder na hora e, no IFR, cumprir a ordem
    # ------------------------------------------------------------------
    radio = {"vigiar": False, "obedecer": False, "falas": None, "recentes": [], "ms": 0, "trava": threading.Lock(),
             "falha": None, "chamar": None, "destino": None, "pendente": 0, "arremeter": 0, "acusado": ("", 0), "tecla": 0, "insisti": 0}

    def _varre():
        """Uma passada so na memoria do FS: paginas de menu, linhas desenhadas (8 e 16 bits) e falas (<P>...)."""
        t0, titulos, l8, l16, falas = time.time(), [], set(), set(), {}
        with radio["trava"], MemoriaFS() as mem:
            for base, b in mem.pedacos():
                fim = len(b)
                for x in TITULOS_ATC:
                    k = b.find(x.encode())
                    while k >= 0 and len(titulos) < 1500:
                        titulos.append(base + k)
                        k = b.find(x.encode(), k + 9)
                k = b.find(b" - ")
                while k >= 0:
                    if k and 48 <= b[k - 1] <= 57:
                        t = b[k - 1:k + 100].split(b"\0")[0]
                        if 6 < len(t) < 95 and all(32 <= c < 127 or c > 160 for c in t):
                            l8.add(t.decode("latin1"))
                    k = b.find(b" - ", k + 3)
                k = b.find(b" \0-\0 \0")
                while k >= 0:
                    if k > 1 and 48 <= b[k - 2] <= 57 and b[k - 1] == 0:
                        t = b[k - 2:k + 200].decode("utf-16-le", "replace").split("\0")[0]
                        if 6 < len(t) < 95 and t.isprintable():
                            l16.add(t)
                    k = b.find(b" \0-\0 \0", k + 6)
                k = b.find(b"<P>")
                while k >= 0:
                    f = b.find(b"</P>", k, min(fim, k + 400))
                    if f > 0 and b[max(0, k - 2):k] != b'="' and k < 0x400000:
                        t = b[k + 3:f]
                        if all(32 <= c < 127 or c > 160 for c in t):
                            t = " ".join(t.decode("latin1").replace("<P>", " ").split())
                            falas[t] = falas.get(t, 0) + 1
                    k = b.find(b"<P>", k + 3)
            paginas = [x for x in (_pagina_atc(mem.ler(e - 64, 64 + 0x100 + 0x80 * 10)) for e in set(titulos)) if x]
        radio["ms"] = round((time.time() - t0) * 1000)
        return paginas, l8, l16, falas

    def _telas():
        paginas, l8, l16, falas = _varre()
        _anota(falas)
        return _telas_atc(paginas, l8, l16, read_state()["radios"]["com1"])

    def _anota(falas):
        """Guarda e devolve as falas novas: texto que apareceu ou que aumentou de copias desde a ultima passada."""
        antes, radio["falas"] = radio["falas"], falas
        if antes is None:
            return []
        agora, novas = time.time(), []
        radio["recentes"] = [x for x in radio["recentes"] if agora - x[0] < 900][-30:]
        for t, n in falas.items():
            if n > antes.get(t, 0) and not any(t == x and agora - q < 25 for q, x in radio["recentes"]):
                novas.append(t)
        # a ordem nova vale mais que a cobranca ("did you copy?"): fica por ultimo
        novas.sort(key=lambda t: len(entende(t)))
        for t in novas:
            radio["recentes"].append((agora, t))
            dizer("Controle: " + t, urgente=bool(entende(t)), seg=12)
            # fala que espera resposta: enquanto ela durar, um menu "Acknowledge" na memoria e o de agora
            if re.search(r"did you (copy|hear)|acknowledge", t) or (entende(t) and not re.search(r"readback|terminated|cancelled", t)):
                radio["pendente"] = agora
            _obedece(entende(t))
        return novas

    def _acuse(op):
        """A tecla que confirma o que o controle disse, se a janela oferece."""
        return next((k for k, o in op.items() if o.startswith(("Acknowledge", "Read back"))), None)

    def _aperta(n):
        fs.process(writes=[_w(0x3110, "<Q", 66181 if int(n) == 0 else 66171 + int(n))])     # ATC_MENU_n

    def _obedece(o):
        """IFR: a ordem do controle vira proa, altitude e transponder no piloto automatico."""
        if "chamar" in o and not o.get("quando_pronto"):   # "contact tower when ready" fica pra hora do pedido
            radio["chamar"] = o["freq"]
        elif "chamar" in o:                                # e a troca antiga nao vale mais (Salvador voltava pro solo)
            radio["chamar"] = None
        if o.get("arremeter"):                             # quem cumpre e o pouso, se ainda estiver no ar
            radio["arremeter"] = time.time()
        if o.get("parar"):
            solo["segura"] = True
        elif o.get("continuar") or o.get("taxi"):
            solo["segura"] = False
        if not radio["obedecer"]:
            return
        if "xpdr" in o:
            fs.process(writes=[_w(0x0354, "<H", int(o["xpdr"], 16))])
        st = read_state()
        if st["no_chao"] or not st["piloto_automatico"]["master"] or (pouso["thread"] and pouso["thread"].is_alive()):
            return
        if "proa" in o:
            _parar_rota()
            fs.process(writes=[_w(0x07CC, "<H", int(round(o["proa"] / 360 * 65536)) % 65536), _w(0x07C8, "<I", 1),
                               _w(0x2EE0, "<I", 0)])
            if o.get("navegacao_propria") and radio["destino"]:     # "proceed on course": retoma a rota
                voar_rota(radio["destino"])
        elif o.get("navegacao_propria") and radio["destino"] and not (rota["thread"] and rota["thread"].is_alive()):
            voar_rota(radio["destino"])
        if "altitude" in o:
            d = o["altitude"] - st["altitude_ft"]
            vs = 0 if abs(d) < 100 else int(math.copysign(2000 if abs(d) > 3000 else 1200, d))
            fs.process(writes=[_w(0x07D4, "<I", int(o["altitude"] / M2FT * 65536)), _w(0x07D0, "<I", 1)])
            time.sleep(0.2)
            fs.process(writes=[_w(0x07F2, "<h", vs), _w(0x2EE0, "<I", 0)])

    def _vigia_radio():
        while True:
            try:
                if not radio["vigiar"]:
                    time.sleep(1)
                    continue
                t = _telas()
                # dois menus na memoria, o velho e o novo (Rabat, 29/12/2026: na duvida ela calou, e o controle
                # cancelou o IFR). Com fala esperando resposta, o que tem "Acknowledge" e o da tela
                op = t[0]["opcoes"] if len(t) == 1 else {}
                espera = time.time() - radio["pendente"] < 60
                if not _acuse(op) and espera:
                    op = next((x["opcoes"] for x in t if _acuse(x["opcoes"])), op)
                n = _acuse(op)
                # o menu continua na memoria depois da tecla, mas a tecla tambem se perde (em 8x, Salvador-BH: o controle
                # cobrou duas vezes). A mesma resposta sai de novo calada, 5 s depois, ate 3 vezes
                mesma = bool(n) and not espera and radio["acusado"][0] == op[n] and time.time() - radio["acusado"][1] < 30
                if mesma and (time.time() - radio["tecla"] < 5 or radio["insisti"] >= 3):
                    n = None
                if n and (espera or len(t) == 1):
                    nova = not mesma
                    radio.update(pendente=0, tecla=time.time(), insisti=0 if nova else radio["insisti"] + 1)
                    if nova:
                        radio["acusado"] = (op[n], time.time())
                    _aperta(n)
                    if nova:
                        dizer("Acusado: " + re.sub(r"^(Acknowledge|Read back \(Acknowledge\))", "", op[n]).strip().lower())
                    time.sleep(1.5)
                elif radio["obedecer"]:              # troca de setor: sintoniza quem mandaram e se apresenta
                    com1, quer = read_state()["radios"]["com1"], radio["chamar"]
                    todas = [(k, o) for x in t for k, o in x["opcoes"].items()]
                    n, o = None, ""
                    if quer and abs(com1 - quer) < 0.011:
                        n, o = next(((k, o) for k, o in todas if re.match(r"Contact .* (Departure|Center|Approach|Tower)", o)), (None, ""))
                        if n:
                            radio["chamar"] = None
                    elif quer:
                        n, o = next(((k, o) for k, o in todas if "ATIS" not in o and re.match(r"\[ Tune .* on (\d+\.\d+)", o)
                                     and abs(float(re.search(r"on (\d+\.\d+)", o)[1]) - quer) < 0.011), (None, ""))
                    if n:
                        _aperta(n)
                        dizer(o.strip("[ ]"))
                        time.sleep(1.5)
                    elif any(o == "Report runway in sight" for o in op.values()) and radio.get("vista") != op:
                        radio["vista"] = dict(op)
                        dizer("O controle quer saber se a pista esta a vista", urgente=True)
                radio["falha"] = None
                time.sleep(max(1.2, radio["ms"] / 1000))
            except Exception as e:
                radio["falha"] = str(e)
                time.sleep(5)

    def _vigia_voo():
        """O que um copiloto canta: 10.000 pes, nivelado, trem, 1.000 e 500 pes, terreno, combustivel."""
        v, ant = {}, None
        while True:
            try:
                time.sleep(1)
                _limpa_tela()
                st = read_state()
                if st["pausado"]:
                    continue
                ap = st["piloto_automatico"]
                d = {"alt": st["altitude_ft"], "agl": st["altura_agl_ft"], "vs": st["vs_fpm"], "chao": st["no_chao"],
                     "trem": st["comandos"]["trem"], "ap": ap["altitude_ft"] if ap["master"] else None}
                _olha_relogio(d["agl"])
                if ant:
                    _canta(ant, d, v)
                ant = d
            except Exception:
                ant = None
                time.sleep(5)

    def _canta(a, d, v):
        if a["chao"] and not d["chao"]:
            v.clear()
            dizer("No ar")
        elif d["chao"] and not a["chao"]:
            dizer("No chao")
        if d["chao"]:
            return
        if (a["alt"] < 10000) != (d["alt"] < 10000) and abs(d["vs"]) > 200:
            dizer("10.000 pes, %s" % ("subindo" if d["vs"] > 0 else "descendo"))
        if d["trem"] != a["trem"] and d["trem"] in ("baixado", "recolhido"):
            dizer("Trem " + d["trem"])
        if d["ap"] and abs(d["alt"] - d["ap"]) < 60 and abs(d["vs"]) < 150:
            if abs(v.get("nivel", -9999) - d["ap"]) > 300:
                v["nivel"] = d["ap"]
                dizer("Nivelado, %s pes" % format(round(d["alt"]), ",").replace(",", "."))
        if d["vs"] < -200:
            for n in (1000, 500):
                if a["agl"] > n >= d["agl"]:
                    baixo = d["trem"] == "baixado"
                    dizer("%s pes%s" % (n, "" if baixo else ", TREM EM CIMA"), urgente=not baixo)
        if d["agl"] < 1200 and d["trem"] == "recolhido" and d["vs"] < 300 and d["agl"] > 0:
            if not v.get("terreno"):
                v["terreno"] = True
                dizer("TERRENO: so %d pes de altura com o trem em cima" % d["agl"], urgente=True)
        elif d["agl"] > 2000:
            v["terreno"] = False

    VIGIAS[:] = [_vigia_radio, _vigia_voo]

    @mcp.tool()
    def radio_vigiar(ligar: bool = True, obedecer_ifr: bool = False, destino: str | None = None) -> dict:
        """Liga o copiloto do radio: le cada fala do controle na hora, acusa sozinho o que pede resposta e poe as
        falas em 'avisos' nas *_situacao. obedecer_ifr: no plano IFR, cumpre proa, altitude e transponder no
        piloto automatico (cancela a voar_rota quando vem vetor). destino: ICAO; com ele, "proceed on course"
        retoma sozinho o rumo do aeroporto. "Hold position" no taxi puxa o freio na hora, sempre que estiver
        ligado. Pilotando o comandante, deixar desligado."""
        if destino:
            a = MAPA.aeroporto(destino)
            radio["destino"] = "%s %.4f %.4f" % (a.icao, a.la0, a.lo0)
        elif not ligar:
            radio["destino"] = None
        if ligar and not radio["vigiar"]:
            radio.update(falas=None, pendente=0)              # o que ja estava na memoria nao e fala nova
            try:
                _telas()
            except Exception as e:
                radio["falha"] = str(e)
        radio.update(vigiar=ligar, obedecer=ligar and obedecer_ifr)
        return {"vigiando": ligar, "obedecendo_ifr": radio["obedecer"], "leitura_ms": radio["ms"], "falha": radio["falha"]}

    @mcp.tool()
    def radio_pedir(pedido: str, aeroporto: str | None = None, saida: str = "Straight Out") -> dict:
        """Faz um pedido inteiro no radio, navegando a janela do controle: 'ifr' (autorizacao do plano, antes do
        taxi), 'taxi' (no IFR, pede o taxi IFR), 'decolagem' ou 'pouso' (so no visual).
        aeroporto: ICAO, pro pouso. saida, pro taxi: North, South, East, West ou Straight Out. Devolve o que a
        torre respondeu e o que isso quer dizer. A janela do ATC precisa estar aberta no simulador."""
        if pedido not in ("ifr", "pouso", "taxi", "decolagem"):
            return {"erro": "pedido: ifr, taxi, decolagem ou pouso"}
        if pedido == "pouso" and not aeroporto:
            return {"erro": "diga o ICAO do aeroporto"}
        icao = (aeroporto or "").upper()
        alvo = {"pouso": ("Request Full Stop Landing", "( %s )" % icao, "[ Nearest Airport List ]"),
                "ifr": ("Request IFR Clearance", "[ Taxi for Takeoff", "Clearance on", "Ground on"),
                "taxi": (("Request Taxi IFR", "Request Taxi - Depart %s" % saida), "[ Taxi for Takeoff", "Ground on"),
                "decolagem": ("Request Takeoff Clearance", "Tower on")}[pedido]
        ligado, radio["vigiar"], passos, t0 = radio["vigiar"], False, [], time.time()
        try:
            t = _telas()
            for _ in range(7):
                if time.time() - t0 > 45:
                    break
                if not t:
                    for _ in range(8):                  # Recife: o solo ainda confirmava a leitura
                        time.sleep(1.5)
                        t = _telas()
                        if t:
                            break
                    if not t:
                        return {"erro": "janela do controle fechada (ou o controle esta falando)", "passos": passos}
                # mais de um menu na memoria: vale o que oferece o passo mais adiantado
                op, n = t[0]["opcoes"], None
                for x in alvo:
                    achou = [(z["opcoes"], k) for z in t for k, o in z["opcoes"].items()
                             if any(y in o for y in ((x,) if isinstance(x, str) else x))]
                    if achou:
                        op, n = achou[0]
                        break
                if n is None:
                    if pedido == "pouso" and icao:           # torre certa: "Tune Lisbon Tower" sem a ATIS
                        n = next((k for k, o in op.items() if "Tower on" in o), None)
                    if n is None:
                        volta = next((k for k, o in op.items() if "-- Back --" in o), None)
                        if volta:
                            _aperta(volta)
                        return {"erro": "a janela nao oferece isso agora", "janela": t[0], "passos": passos}
                passos.append(op[n])
                _aperta(n)
                feito = any(y in op[n] for y in ((alvo[0],) if isinstance(alvo[0], str) else alvo[0]))
                time.sleep(1.2)
                if feito:
                    break
                t = _telas()
            else:
                return {"erro": "dei muitas voltas no menu", "passos": passos}
            marca, resposta, de_novo = time.time(), [], False
            while time.time() - marca < 25 and not resposta:   # espera a torre falar
                time.sleep(1)
                t = _telas()
                if not de_novo and time.time() - marca > 8 and len(t) == 1:   # Lisboa: a primeira tecla se perdeu
                    n = next((k for k, o in t[0]["opcoes"].items() if o == passos[-1]), None)
                    if n:
                        _aperta(n)
                    de_novo = True
                resposta = [x for q, x in radio["recentes"] if q >= t0 and entende(x)]
            if resposta:
                for _ in range(4):                             # e acusa quando a janela pedir
                    x = next((x["opcoes"] for x in t if _acuse(x["opcoes"])), None)
                    if x:
                        _aperta(_acuse(x))
                        radio["pendente"] = 0
                        passos.append(x[_acuse(x)])
                        break
                    time.sleep(1)
                    t = _telas()
            return {"passos": passos, "resposta": resposta or "ninguem respondeu ainda",
                    "ordem": entende(resposta[-1]) if resposta else {}}
        finally:
            radio["vigiar"] = ligado

    @mcp.tool()
    def atc(opcao: int | None = None, escolher: str | None = None, abrir_fechar: bool = False) -> dict:
        """Radio do FS2004: mostra a janela do controle (com quem se fala e as opcoes 1 a 9, 0 = decima) e as
        ultimas falas. opcao: escolhe uma pelo numero; escolher: pelo pedaco do texto ('Tune Lisbon Tower').
        So escolhe o que esta na tela. A janela precisa estar aberta no simulador; abrir_fechar: aperta a tecla dela."""
        r = {}
        if abrir_fechar:
            fs.process(writes=[_w(0x3110, "<Q", 65564)])  # controle ATC
            time.sleep(1)
        t = _telas()
        if opcao is not None or escolher:
            if len(t) != 1:
                return {"erro": "nao sei qual janela esta na tela", "janelas": t} if t else {
                    "erro": "janela do controle fechada: abra no simulador"}
            op = t[0]["opcoes"]
            n = str(opcao) if opcao is not None else next((k for k, o in op.items() if escolher.lower() in o.lower()), None)
            if n not in op:
                return {"erro": "essa opcao nao esta na janela", "janela": t[0]}
            _aperta(n)
            r["escolhi"] = op[n]
            time.sleep(1.5)
            t = _telas()
        r["janela"] = t[0] if len(t) == 1 else t or "fechada (ou o controle esta falando)"
        r["falas"] = [x for _, x in radio["recentes"][-6:]]
        r["leitura_ms"] = radio["ms"]
        return r

    @mcp.tool()
    def procurar_texto(texto: str, antes: int = 200, depois: int = 600, maximo: int = 12) -> list:
        """Procura um texto na memoria do FS2004 (so leitura), em 8 e em 16 bits por letra, e devolve
        endereco e o que ha em volta. Pra achar onde ficam as mensagens da janela do controle (ATC)."""
        if len(texto) < 5:
            return [{"erro": "texto curto demais: use 5 letras ou mais"}]
        p8, p16 = texto.encode("latin1", "replace"), texto.encode("utf-16-le")
        r = []
        with MemoriaFS() as mem:
            for end, p in mem.procura((p8, p16), min(maximo, 40)):
                ini = max(0, end - (antes if p == p8 else antes * 2 & ~1))
                b = mem.ler(ini, end - ini + (depois if p == p8 else depois * 2))
                t = b.decode("latin1") if p == p8 else b.decode("utf-16-le", "replace")
                r.append({"endereco": hex(end), "bits": 8 if p == p8 else 16,
                          "texto": "".join(c if c.isprintable() and ord(c) < 0x2100 else "." for c in t)})
        return r

    @mcp.tool()
    def ler_memoria(endereco: str, tamanho: int = 256) -> str:
        """Bytes crus da memoria do FS2004, em hexadecimal (so leitura, ate 8192)."""
        with MemoriaFS() as mem:
            return mem.ler(int(endereco, 16), max(1, min(tamanho, 8192))).hex()

    @mcp.tool()
    def ler_offset(offset: str, tipo: str = "I", tamanho: int | None = None):
        """Le um offset cru do FSUIPC (ex.: '0x0570'). tipo: formato struct
        (b,B,h,H,i,I,q,Q,f,d) ou 'str'/'bytes' com tamanho."""
        off = int(offset, 16)
        if tipo in ("str", "bytes"):
            size = tamanho or 16
            data = fs.process(reads=[(off, size)])[0]
            return data.split(b"\0", 1)[0].decode("latin-1") if tipo == "str" else data.hex()
        fmt = "<" + tipo
        return struct.unpack(fmt, fs.process(reads=[(off, struct.calcsize(fmt))])[0])[0]

    @mcp.tool()
    def escrever_offset(offset: str, tipo: str, valor: float) -> str:
        """Escreve um valor cru num offset do FSUIPC (tipo struct: b,B,h,H,i,I,q,Q,f,d)."""
        fmt = "<" + tipo
        v = valor if tipo in ("f", "d") else int(valor)
        fs.process(writes=[(int(offset, 16), struct.pack(fmt, v))])
        return "ok"

    return mcp


if __name__ == "__main__":
    if "--teste" in sys.argv:
        try:
            print(json.dumps(read_state(), indent=2, ensure_ascii=False))
        except Exception as e:
            print("ERRO:", e)
        sys.exit(0)
    threading.Thread(target=PERNA.vigia, daemon=True).start()
    servidor = build_server()
    for v in VIGIAS:
        threading.Thread(target=v, daemon=True).start()
    servidor.run()
