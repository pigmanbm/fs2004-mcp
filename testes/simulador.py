"""Simulador de bancada: um aviao simplificado que fala os mesmos offsets do FSUIPC,
para testar o pouso automatico sem Windows, sem FS2004 e sem FSUIPC.

Nao substitui o voo de verdade: a fisica e grosseira. Serve pra pegar erro de logica.

Uso: python testes/simulador.py
"""
import ctypes
import math
import os
import random
import struct
import sys
import threading
import time as relogio
import types


class _DLL:
    def __getattr__(self, nome):
        f = type("F", (), {})()
        setattr(self, nome, f)
        return f


ctypes.WinDLL = lambda *a, **k: _DLL()
sys.modules.setdefault("mcp", types.ModuleType("mcp"))
sys.modules.setdefault("mcp.server", types.ModuleType("mcp.server"))
_m = types.ModuleType("mcp.server.mcpserver")
T = {}


class MCPServer:
    def __init__(self, nome):
        pass

    def tool(self):
        def d(f):
            T[f.__name__] = f
            return f
        return d


_m.MCPServer = MCPServer
sys.modules["mcp.server.mcpserver"] = _m
if "wintypes" not in dir(ctypes):
    import ctypes.wintypes  # noqa: F401
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import fs04_mcp as M  # noqa: E402

M2 = M.M2FT
K = 0.5144


class Sim:
    def __init__(s, lat, lon, hdg, alt, ias, var, solo, vento=(0, 0), painel_mach=False, rajada=0):
        s.lat, s.lon, s.hdg, s.alt, s.ias, s.var, s.gr = lat, lon, hdg, alt, ias, var, solo
        s.vento, s.painel_mach, s.rajada = vento, painel_mach, rajada
        s.bank = s.vs = s.t = s.rud = s.brk = s.gs = 0.0
        s.on, s.thr, s.spo = 0, 0.3, 0
        s.derruba_ap = []   # altitudes (ft) em que o AP cai
        s.ap = dict(m=1, h=1, a=1, s=1, hv=(hdg - var) % 360, av=alt, vv=0, sv=ias)

    def mach(s):
        return s.ias * (1 + s.alt * 1.6e-5) / 650

    def step(s, dt):
        s.t += dt
        a = s.ap
        if s.derruba_ap and s.alt < s.derruba_ap[0]:
            s.derruba_ap.pop(0)
            a["m"] = 0
        tas = s.ias * (1 + s.alt * 1.6e-5)
        if not s.on:
            alvo = 0
            if a["m"] and a["h"]:
                e = ((a["hv"] + s.var) - s.hdg + 540) % 360 - 180
                alvo = max(-25, min(25, e * 1.6))
            s.bank += max(-5 * dt, min(5 * dt, alvo - s.bank))
            s.hdg += math.degrees(9.81 * math.tan(math.radians(s.bank)) / (max(tas, 60) * K)) * dt
            tv = a["vv"] if a["m"] and a["a"] else s.vs
            if a["m"] and a["a"] and abs(s.alt - a["av"]) < abs(s.vs) / 60 * 3:
                tv = (a["av"] - s.alt) * 20
            s.vs += max(-250 * dt, min(250 * dt, tv - s.vs))
            s.alt += s.vs / 60 * dt
            if a["s"]:
                s.ias += max(-1.2 * dt, min(1.2 * dt, a["sv"] - s.ias))
            elif s.thr <= 0.02:
                s.ias -= 1.5 * dt
            if s.alt <= s.gr + 4:
                s.on, s.alt, s.vs_toque = 1, s.gr + 4, s.vs
        else:
            s.vs = 0
            s.hdg += s.rud * 14 * dt
            s.ias = max(0, s.ias - (0.8 + 3 * s.brk + (1.6 if s.thr < 0 else 0)) / K * dt)
            tas = s.ias
        wf, wk = s.vento
        wk = 0 if s.on else wk * max(0, min(1, (s.alt - s.gr) / 1500 + 0.25))
        vx = (tas * math.sin(math.radians(s.hdg)) - wk * math.sin(math.radians(wf))) * K
        vy = (tas * math.cos(math.radians(s.hdg)) - wk * math.cos(math.radians(wf))) * K
        if s.rajada and not s.on:
            vx += random.gauss(0, s.rajada)
            vy += random.gauss(0, s.rajada)
        s.gs = math.hypot(vx, vy) / K
        s.lat += vy * dt / 1852 / 60
        s.lon += vx * dt / 1852 / 60 / math.cos(math.radians(s.lat))

    def process(s, reads=(), writes=()):
        a = s.ap
        for off, b in writes:
            if off == 0x07CC: a["hv"] = struct.unpack("<H", b)[0] * 360 / 65536
            elif off == 0x07D4: a["av"] = struct.unpack("<I", b)[0] / 65536 * M2
            elif off == 0x07F2: a["vv"] = struct.unpack("<h", b)[0]
            elif off == 0x07E2 and not s.painel_mach: a["sv"] = struct.unpack("<H", b)[0]
            elif off == 0x07E8 and s.painel_mach:
                a["sv"] = struct.unpack("<I", b)[0] / 65536 * s.ias / s.mach()
            elif off == 0x07BC: a["m"] = struct.unpack("<I", b)[0]
            elif off == 0x07C8: a["h"] = struct.unpack("<I", b)[0]
            elif off == 0x07D0: a["a"] = struct.unpack("<I", b)[0]
            elif off == 0x07DC: a["s"] = struct.unpack("<I", b)[0]
            elif off == 0x088C: s.thr = struct.unpack("<h", b)[0] / 16384
            elif off == 0x0BBA: s.rud = struct.unpack("<h", b)[0] / 16383
            elif off == 0x0BC4: s.brk = struct.unpack("<h", b)[0] / 16383
            elif off == 0x0BD0: s.spo = struct.unpack("<I", b)[0]
        v = {
            0x0560: ("<q", s.lat * 10001750 * 2**32 / 90), 0x0568: ("<q", s.lon * 2**64 / 360),
            0x0570: ("<q", s.alt / M2 * 2**32), 0x0580: ("<I", (s.hdg % 360) / 360 * 2**32 % 2**32),
            0x02A0: ("<h", s.var * 65536 / 360), 0x02B4: ("<i", s.gs / M.MS2KT * 65536),
            0x02BC: ("<i", s.ias * 128), 0x02B8: ("<i", s.ias * 128),
            0x02C8: ("<i", s.vs / 60 / M2 * 256), 0x0020: ("<i", s.gr / M2 * 256),
            0x0366: ("<H", s.on), 0x057C: ("<i", -s.bank / 360 * 2**32),
            0x07BC: ("<I", a["m"]), 0x07C8: ("<I", a["h"]), 0x07D0: ("<I", a["a"]),
            0x07DC: ("<I", a["s"]), 0x07CC: ("<H", a["hv"] / 360 * 65536 % 65536),
            0x07D4: ("<I", max(0, a["av"]) / M2 * 65536), 0x07E2: ("<H", a["sv"]),
            0x07F2: ("<h", a["vv"]), 0x11C6: ("<H", s.mach() * 20480),
            0x0BD0: ("<I", s.spo), 0x034E: ("<H", 0x2000), 0x0350: ("<H", 0x1000),
        }
        return [struct.pack(v[o][0], int(v[o][1])) if o in v else bytes(n) for o, n in reads]


M.build_server()
PISTA = (-7.265803, -35.901291, 125.0, 1646.0, 5246)   # Campina Grande 15
VAR = -22.2


def corre(nome, espera, lateral_m=0, dist_nm=12, proa=0, alt=5000, ias=150, v=130, cai=(), **k):
    lat0, lon0, rumo, elev, comp = PISTA
    n, r = dist_nm * 1852, math.radians(rumo)
    x = -n * math.sin(r) + lateral_m * math.cos(r)
    y = -n * math.cos(r) - lateral_m * math.sin(r)
    s = Sim(lat0 + y / 1852 / 60, lon0 + x / 1852 / 60 / math.cos(math.radians(lat0)),
            rumo + proa, alt, ias, VAR, elev, **k)
    s.derruba_ap = list(cai)
    s.step(0.02)
    M.fs = s
    principal = threading.current_thread()

    def dorme(d):
        if threading.current_thread() is principal:
            relogio.sleep(0.01)
        else:
            for _ in range(max(1, int((d + 0.03) / 0.02))):
                s.step(0.02)
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=dorme)
    q = T["pousar"](lat0, lon0, rumo, elev, comp, v)
    t = relogio.time()
    while relogio.time() - t < 30 and "erro" not in q:
        relogio.sleep(0.02)
        q = T["pousar_situacao"]()
        if q["fase"] in ("PAROU", "ARREMETIDA", "ERRO", "CANCELADO", "crash"):
            break
    if q.get("fase") == "ARREMETIDA":
        a0 = s.alt
        for _ in range(1500):
            s.step(0.02)
        q["subiu_ft"] = round(s.alt - a0)
    ok = q.get("fase") == espera
    if espera == "PAROU" and ok:
        ok = q["sobra_de_pista_m"] > 0 and q["toque_apos_cabeceira_m"] > 0 and abs(q["maior_desvio_m"]) < 20
    if espera == "ARREMETIDA" and ok:
        ok = q["subiu_ft"] > 300
    campos = ("fase", "motivo", "quedas_do_ap", "toque_apos_cabeceira_m", "maior_desvio_m",
              "sobra_de_pista_m", "subiu_ft")
    print("OK   " if ok else "FALHA", nome, {c: q[c] for c in campos if c in q})
    return ok


if __name__ == "__main__":
    casos = [
        corre("alinhado", "PAROU"),
        corre("1500 m a esquerda, proa 35 graus fora", "PAROU", lateral_m=-1500, dist_nm=14, proa=35),
        corre("vento cruzado de 20 kt", "PAROU", lateral_m=300, vento=(215, 20)),
        corre("vento de cauda de 10 kt", "PAROU", vento=(305, 10)),
        corre("painel que so aceita Mach, com rajada", "PAROU", lateral_m=-600, proa=10,
              painel_mach=True, vento=(60, 18), rajada=3),
        corre("alto demais perto da pista", "ARREMETIDA", dist_nm=3, alt=4200),
        corre("torto demais perto da pista", "ARREMETIDA", lateral_m=400, dist_nm=1.6, alt=2250),
        corre("AP cai uma vez a 2000 ft: religa e pousa", "PAROU", cai=(3646,)),
        corre("AP cai uma vez a 300 ft: arremete", "ARREMETIDA", cai=(1946,)),
        corre("AP desligado duas vezes: devolve ao piloto", "CANCELADO", cai=(3646, 3400)),
    ]
    print("%d de %d" % (sum(casos), len(casos)))
    sys.exit(0 if all(casos) else 1)
