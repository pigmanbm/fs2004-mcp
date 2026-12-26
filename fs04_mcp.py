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
import json
import os
import math
import struct
import sys
import threading
import time
from ctypes import wintypes

# --------------------------------------------------------------------------
# Win32
# --------------------------------------------------------------------------
user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
user32.FindWindowW.restype = wintypes.HWND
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
PERNA = Perna(os.path.join(os.path.dirname(os.path.abspath(__file__)), "perna.json"))


# --------------------------------------------------------------------------
# MCP
# --------------------------------------------------------------------------
def build_server():
    try:  # mcp 2.x
        from mcp.server.mcpserver import MCPServer as FastMCP
    except ImportError:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("fs04")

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
        """Combustivel em galoes. perna_nm: diz o minimo pra sair (gasto previsto + 10%) e se da.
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
            minimo = gasto * 1.1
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
        i, deriva, ant, pedida = 0, None, None, None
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
                sit.update(fase="PILOTO ASSUMIU", motivo="alguem girou a proa pra %d" % ap["proa"])
                return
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
                pedida = alvo
            falta = dist + sum(_dist_rumo(*pontos[k][1:], *pontos[k + 1][1:])[0] for k in range(i, len(pontos) - 1))
            sit.update(fase="indo pra " + nome, dist_nm=round(dist, 1), faltam_total_nm=round(falta, 1),
                       proa_pedida=alvo, corrigindo_vento_graus=round(corr, 1),
                       altitude_ft=st["altitude_ft"], gs_kt=gs)
            time.sleep(0.6)
        sit["fase"] = "CANCELADA"

    @mcp.tool()
    def voar_rota(pontos: str, curvar_acima_ft: float | None = None) -> dict:
        """Segue pontos em sequencia mexendo so na PROA do piloto automatico: corrige o vento
        medindo a deriva e antecipa as curvas. pontos: 'VALE1 -35.5 -71.5; VALE2 -34.1 -70.78'.
        curvar_acima_ft: segue reto ate o altimetro passar dessa altitude e so entao vira.
        Altitude e velocidade continuam com quem chama. Vale em qualquer velocidade de simulacao.
        Girar a proa ou desligar o AP devolve o comando ao piloto. Acompanhe com rota_situacao."""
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
        if not lista:
            return {"erro": "nenhum ponto"}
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
            return {**r, "pausado": True} if st["pausado"] else r
        fim = time.time() + _clamp(esperar_s, 0, 25)
        antes, ja = rota["sit"].get("fase"), extra()
        while time.time() < fim and rota["thread"] is not None and rota["thread"].is_alive():
            if rota["sit"].get("fase") != antes:
                break
            if extra() != ja:
                break
            if avisar_a_nm is not None and rota["sit"].get("faltam_total_nm", 1e9) <= avisar_a_nm:
                break
            time.sleep(0.2)
        return {**rota["sit"], **extra(), "perna": PERNA.resumo()}

    @mcp.tool()
    def rota_cancelar() -> dict:
        """Para de seguir a rota. O AP continua ligado na ultima proa."""
        _parar_rota()
        return dict(rota["sit"])

    @mcp.tool()
    def velocidade_simulacao(multiplicador: float) -> dict:
        """Muda a velocidade do simulador: 1, 2, 4, 8 ou 16 (x)."""
        m = _clamp(multiplicador, 0.25, 16)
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
                 max_segundos=90.0, comprimento_ft=None, reverso=False, parar=None):
        t0 = time.time()
        log = []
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
            if not chao and not arredondou and agl <= 35:
                fs.process(writes=[_w(0x07F2, "<h", -300)])
                arredondou = True
            if not cortou and (chao or (agl <= 20 and along_m > 0)):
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
            "desvio_final_m": log[-1] if log else None,
            "toque_apos_cabeceira_m": round(toque_m) if toque_m is not None else None,
            "corte_motor_agl_ft": corte_agl,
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

    def _arremeter(st, elev_ft, rumo_mag, motivo, sit):
        fs.process(writes=_zera_compensadores() + [_w(0x07BC, "<I", 1), _w(0x0BD0, "<I", 0), _w(0x07F2, "<h", 1800), _w(0x07D4, "<I", int((elev_ft + 3000) / M2FT * 65536)),
                           _w(0x07CC, "<H", int(round((rumo_mag % 360) / 360 * 65536)) % 65536),
                           _w(0x07C8, "<I", 1), _w(0x07D0, "<I", 1), _w(0x07DC, "<I", 1)]
                   + _alvo_velocidade(st, 160))
        sit.update(fase="ARREMETIDA", motivo=motivo)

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
                               "piloto automatico caiu a %d ft" % (st["altitude_ft"] - elev), sit)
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
                                   "Medida guardada por 20 min: pode pousar de novo" % (real, elev, toque), sit)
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
            # alto demais pra ainda tocar no comeco da pista: arremete em qualquer altura
            if arremeter and not st["no_chao"] and dist < 1852 and erro_ft > 150:
                _arremeter(st, elev, rumo - var, "alto demais: %+d ft da rampa" % erro_ft, sit)
                return
            # criterio de aproximacao estabilizada, dos 300 ft pra baixo
            if arremeter and 60 < st["altitude_ft"] - elev < 300:
                ruim = abs(cross) > 20 or erro_ft < -60 or erro_ft > 80
                fora = fora + 1 if ruim else 0
                if fora >= 4:
                    _arremeter(st, elev, rumo - var, "desvio %d m, rampa %+d ft" % (cross, erro_ft), sit)
                    return
            # Caracas, 26/12/2026: antes da cabeceira tem mar, 235 ft abaixo. Pista mais baixa so se decide
            # em cima dela; enquanto isso segue descendo, que chao a mais de 85 ft ainda da folga
            medindo = agl > 85 and dist > -3 * v and "pista_mais_baixa_ft" not in sit
            if (st["altitude_ft"] - elev <= 60 and not medindo) or st["no_chao"] or (dist < 200 and agl <= 60):
                break
            time.sleep(0.25)
        if parar.is_set():
            sit.update(fase="CANCELADO", motivo="pedido")
            return
        sit["fase"] = "toque e rolagem"
        res = _rolagem(lat0, lon0, rumo, True, 8.0, 120.0, comp, reverso, parar)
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
               arremeter_se_instavel: bool = True) -> dict:
        """Pousa sozinho, corrigindo 4x por segundo: eixo, rampa, velocidade, arredondamento,
        reverso e freio. Chamar com o AP ligado, ate ~15 nm da pista, desvio menor que ~2 km e
        proa a menos de ~40 graus do rumo; abaixo da rampa ele segue nivelado ate cruza-la.
        Poe o simulador em 1x. Volta na hora: acompanhe com pousar_situacao. Trem e flaps sao
        por conta de quem chama. Se o AP cair uma vez, religa sozinho (abaixo de 500 ft,
        arremete); desligar de novo devolve o comando ao piloto."""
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
        fs.process(writes=[_w(0x0C1A, "<H", 256)])
        pouso["parar"] = threading.Event()
        pouso["sit"] = sit = {"fase": "aguardando rampa"}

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
            if marca() != antes:
                break
            time.sleep(0.2)
        return dict(pouso["sit"])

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
        fs.process(writes=[_w(0x0C1A, "<H", 256)])
        solo["parar"] = threading.Event()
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
            if solo["sit"].get("fase") != antes:
                break
            time.sleep(0.2)
        return dict(solo["sit"])

    @mcp.tool()
    def solo_cancelar() -> dict:
        """Interrompe o taxi (para e puxa o freio) ou a decolagem (solta os comandos: assuma ja)."""
        solo["parar"].set()
        time.sleep(0.6)
        return dict(solo["sit"])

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
    build_server().run()
