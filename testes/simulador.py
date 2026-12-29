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
    def __init__(s, lat, lon, hdg, alt, ias, var, solo, vento=(0, 0), painel_mach=False, rajada=0, solta=-0.8, forca=0.6):
        # arfagem so entra na conta com a trava de altitude solta: 'solta' = graus/s que o nariz cai
        # sozinho (medido perto do Recife, 28/12/2026), 'forca' = profundor mais ou menos eficaz
        # forca 0.6: profundor do Lear medido no gravador do pouso 4 de 28/12/2026
        s.solta, s.forca, s.arf, s.giro_arf, s.prof, s.vs_toque, s.arf_max = solta, forca, 3.2, 0.0, 0.0, 0.0, 0.0
        s.arf_solta, s.vs_solta = 3.2, 0.0
        s.lat, s.lon, s.hdg, s.alt, s.ias, s.var, s.gr = lat, lon, hdg, alt, ias, var, solo
        s.vento, s.painel_mach, s.rajada = vento, painel_mach, rajada
        s.bank = s.vs = s.t = s.rud = s.brk = s.gs = 0.0
        s.on, s.thr, s.spo = 0, 0.3, 0
        s.abre_spo = None   # altitude (ft) em que alguem abre o spoiler
        s.derruba_ap = []   # altitudes (ft) em que o AP cai
        s.ap = dict(m=1, h=1, a=1, s=1, hv=(hdg - var) % 360, av=alt, vv=0, sv=ias)

    def mach(s):
        return s.ias * (1 + s.alt * 1.6e-5) / 650

    def step(s, dt):
        s.t += dt
        a = s.ap
        if s.abre_spo and s.alt < s.abre_spo:
            s.abre_spo, s.spo = None, 16383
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
            if a["m"] and a["a"] and a["av"] < 1 and s.vs < 0:   # captura do nivel do mar (Recife: -524 a 92 ft)
                tv = max(tv, -s.alt * 5.7)
            if a["m"] and not a["a"]:              # trava solta: quem manda e o profundor
                q = (s.ias / 120) ** 2
                s.giro_arf += (q * s.prof * s.forca * 14 + s.solta * 1.4 - s.giro_arf * 1.4) * dt
                s.arf += s.giro_arf * dt
                s.arf_max = max(s.arf_max, s.arf)
                tv = s.vs_solta + (s.arf - s.arf_solta) * s.ias * 101.27 * math.pi / 180
                s.vs += (tv + 8 * max(0, 15 - (s.alt - s.gr - 4)) - s.vs) * min(1, dt / 1.5)   # efeito solo
            else:
                s.arf_solta, s.vs_solta, s.giro_arf = s.arf, s.vs, 0.0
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
            elif off == 0x0BB2: s.prof = struct.unpack("<h", b)[0] / 16383
            elif off == 0x0BC4: s.brk = struct.unpack("<h", b)[0] / 16383
            elif off == 0x0BD0: s.spo = struct.unpack("<I", b)[0]
        v = {
            0x0560: ("<q", s.lat * 10001750 * 2**32 / 90), 0x0568: ("<q", s.lon * 2**64 / 360),
            0x0570: ("<q", s.alt / M2 * 2**32), 0x0580: ("<I", (s.hdg % 360) / 360 * 2**32 % 2**32),
            0x02A0: ("<h", s.var * 65536 / 360), 0x02B4: ("<i", s.gs / M.MS2KT * 65536),
            0x02BC: ("<i", s.ias * 128), 0x02B8: ("<i", s.ias * 128),
            0x02C8: ("<i", s.vs / 60 / M2 * 256), 0x0020: ("<i", s.gr / M2 * 256),
            0x0578: ("<i", -s.arf / 360 * 2**32), 0x0366: ("<H", s.on), 0x057C: ("<i", -s.bank / 360 * 2**32),
            0x07BC: ("<I", a["m"]), 0x07C8: ("<I", a["h"]), 0x07D0: ("<I", a["a"]),
            0x07DC: ("<I", a["s"]), 0x07CC: ("<H", a["hv"] / 360 * 65536 % 65536),
            0x07D4: ("<I", max(0, a["av"]) / M2 * 65536), 0x07E2: ("<H", a["sv"]),
            0x07F2: ("<h", a["vv"]), 0x11C6: ("<H", s.mach() * 20480),
            0x0BD0: ("<I", s.spo), 0x034E: ("<H", 0x2000), 0x0350: ("<H", 0x1000),
        }
        return [struct.pack(v[o][0], int(v[o][1])) if o in v else bytes(n) for o, n in reads]


M.build_server()
M.PISTAS = M.Pistas()                # memoria so desta rodada, nada em disco
PISTA = (-7.265803, -35.901291, 125.0, 1646.0, 5246)   # Campina Grande 15
RECIFE = (-8.115545, -34.927231, 161.5, 33.0, 9823)      # Recife 18, 33 ft: o AP flutua
VAR = -22.2


def corre(nome, espera, lateral_m=0, dist_nm=12, proa=0, alt=5000, ias=150, v=130, cai=(), chao_real=None, antes=None, spo=None, aviso=None,
          comp=None, toque=None, lembra=False, pista=None, vs_toque=None, **k):
    lat0, lon0, rumo, elev, comp0 = pista or PISTA
    comp = comp or comp0
    if not lembra:
        M.PISTAS.l = []
    n, r = dist_nm * 1852, math.radians(rumo)
    x = -n * math.sin(r) + lateral_m * math.cos(r)
    y = -n * math.cos(r) - lateral_m * math.sin(r)
    s = Sim(lat0 + y / 1852 / 60, lon0 + x / 1852 / 60 / math.cos(math.radians(lat0)),
            rumo + proa, alt, ias, VAR, elev if chao_real is None else chao_real, **k)
    s.derruba_ap = list(cai)
    s.abre_spo = spo
    if antes is not None:                 # terreno de outra altura antes da cabeceira (mar, barranco)
        passo, pista = s.step, s.gr

        def step(dt):
            a = (s.lat - lat0) * 60 * 1852 * math.cos(r)
            a += (s.lon - lon0) * 60 * 1852 * math.cos(math.radians(lat0)) * math.sin(r)
            s.gr = pista if a >= -20 else antes
            passo(dt)
        s.step = step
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
        a0, baixa, t = s.alt, s.ias, relogio.time()
        while relogio.time() - t < 20 and q.get("subida") == "ganhando velocidade":
            relogio.sleep(0.005)
            baixa = min(baixa, s.ias)
            q = T["pousar_situacao"]()
        relogio.sleep(0.05)                # a linha de execucao do pouso termina antes do proximo teste
        for _ in range(1500):
            s.step(0.02)
        q["subiu_ft"], q["menor_ias"] = round(s.alt - a0), round(baixa)
    ok = q.get("fase") == espera
    if espera == "PAROU" and ok:
        ok = q["sobra_de_pista_m"] > 0 and q["toque_apos_cabeceira_m"] > 0 and abs(q["maior_desvio_m"]) < 20
    if espera == "ARREMETIDA" and ok:
        ok = q["subiu_ft"] > 300 and q["menor_ias"] > v - 12 and "pronta" in q["subida"]
    if toque:
        ok = ok and toque[0] <= q["toque_apos_cabeceira_m"] <= toque[1]
    if aviso:
        ok = ok and aviso in q
    if vs_toque:                           # nem flutuar, nem bater, nem levantar demais o nariz
        q["vs_no_toque"], q["arfagem_max"] = round(s.vs_toque), round(s.arf_max, 1)
        ok = ok and vs_toque[0] <= s.vs_toque <= vs_toque[1] and s.arf_max < 9
    campos = ("fase", "motivo", "aviso_spoiler", "quedas_do_ap", "toque_apos_cabeceira_m", "maior_desvio_m",
              "sobra_de_pista_m", "subiu_ft", "menor_ias", "subida", "religou_na_subida",
              "vs_no_toque", "arfagem_max")
    print("OK   " if ok else "FALHA", nome, {c: q[c] for c in campos if c in q})
    return ok


def interpola(x, pts):
    if x <= pts[0][0]:
        return pts[0][1]
    for (a, ya), (b, yb) in zip(pts, pts[1:]):
        if x <= b:
            return ya + (yb - ya) * (x - a) / (b - a)
    return pts[-1][1]


class SimSolo:
    """Aviao no chao: roda do nariz com atraso, freio de um lado so, motor que demora a reagir,
    rotacao e as asas caindo pra esquerda ao sair do chao (como aconteceu em Curitiba)."""

    PISTA = (-25.399315, -49.234463, 158.48, 3056.0, 4704)   # Curitiba Bacacheri 18
    VAR = -15.8

    def __init__(s, along, cross, proa, motor2=1.0, tomba=-6.0, spoiler=0, resposta=1.0, trim_ail=0.0, empuxo=1.0, atraso=1.5):
        s.atraso = atraso         # segundos que o motor leva pra obedecer
        s.resposta = resposta     # 1 = Lear medido; mais ou menos = outro aviao
        lat0, lon0, rumo, elev, _ = s.PISTA
        r = math.radians(rumo)
        x = along * math.sin(r) + cross * math.cos(r)
        y = along * math.cos(r) - cross * math.sin(r)
        s.lat = lat0 + y / 1852 / 60
        s.lon = lon0 + x / 1852 / 60 / math.cos(math.radians(lat0))
        s.hdg, s.alt, s.gr = rumo + proa, elev + 4, elev
        s.v = s.vs = s.t = s.pitch = s.taxa = s.bank = s.giro = 0.0
        s.leme_real = s.potencia = 0.0
        s.outro, s.perto = None, 1e9
        s.motor2, s.tomba, s.empuxo = motor2, tomba, empuxo
        s.o = {"thr": 0, "leme": 0, "prof": 0, "ail": 0, "be": 0, "bd": 0, "park": 1, "spo": spoiler,
               "flap": 0, "trem": 16383, "ap": 0, "hdg": 0, "alt": 0, "vs": 0, "spd": 0, "hh": 0, "ah": 0, "sh": 0, "ta": trim_ail, "tl": 0.0}
        s.on = 1
        s.max_pitch = s.max_bank = 0.0

    def step(s, dt):
        o = s.o
        s.t += dt
        s.potencia += (o["thr"] - s.potencia) * min(1, dt / s.atraso)
        s.leme_real += (o["leme"] - s.leme_real) * min(1, dt / 0.35)
        kt = s.v / K
        ias = kt * (1 - s.alt * 1.45e-5)
        if s.on:
            freio = 6 * (o["be"] + o["bd"]) / 2 + (6 if o["park"] else 0)
            ac = s.potencia * 3.6 * s.empuxo - 0.12 - (0.6 if o["spo"] > 8000 else 0)
            if s.v < 0.05 and abs(ac) < freio + 0.1:
                s.v = 0.0
            else:
                s.v = max(0.0, s.v + (ac - (freio if s.v > 0 else 0)) * dt)
            # giro (graus/s) com leme todo, medido no Learjet 45 em Curitiba (25/12/2026):
            # cresce ate ~40 kt, onde um toque de 6% vira o nariz 6 graus, e cai depois
            alvo = s.resposta * s.leme_real * interpola(kt, ((0, 0), (12, 19), (25, 38), (40, 60), (70, 25), (95, 18), (140, 15)))
            if kt < 25:
                alvo += math.degrees(s.v * (o["bd"] - o["be"]) / 9)
            s.giro += (alvo - s.giro) * min(1, dt / 0.6)
            s.hdg += s.giro * dt
            q = (ias / 120) ** 2
            s.taxa += (q * o["prof"] * 14 - 7 * q * (0.32 if s.pitch < 0.5 else 0.12) - s.taxa * 1.4) * dt
            s.pitch = max(-1.0, s.pitch + s.taxa * dt)
            if s.pitch <= -1.0:
                s.taxa = max(0, s.taxa)
            if ias > 122 and s.pitch > 5:
                s.on, s.giro_bank = 0, s.tomba
                s.vs = 200
        else:
            q = (ias / 120) ** 2
            s.v += (s.potencia * 3.6 - 0.3 - 9.81 * math.sin(math.radians(s.pitch)) * 0.6) * dt
            if o["ap"]:
                erro = ((o["hdg"] + s.VAR) - s.hdg + 540) % 360 - 180
                tb = max(-25, min(25, erro * 1.6)) if o["hh"] else 0
                s.bank += max(-5 * dt, min(5 * dt, tb - s.bank))
                s.vs += max(-400 * dt, min(400 * dt, (o["vs"] if o["ah"] else 0) - s.vs))
                s.pitch += (6 - s.pitch) * dt * 0.5
                if o["sh"]:
                    s.v += max(-1, min(1, (o["spd"] - ias) * K)) * dt * 0.5 - (s.potencia * 3.6 - 1.2) * dt
            else:
                s.taxa += (q * o["prof"] * 14 - 0.6 * q * s.pitch * 0.25 - s.taxa * 1.4) * dt
                s.pitch += s.taxa * dt
                s.giro_bank += ((o["ail"] + o["ta"]) * 40 * q + s.tomba * 0.4 - s.giro_bank * 1.5) * dt
                s.bank += s.giro_bank * dt
                s.vs += (s.v / K * 101.27 * math.sin(math.radians(s.pitch - 3.0)) - s.vs) * dt * 0.8
            s.hdg += math.degrees(9.81 * math.tan(math.radians(s.bank)) / max(s.v, 40)) * dt
            s.alt += s.vs / 60 * dt
            s.max_pitch = max(s.max_pitch, s.pitch)
            s.max_bank = max(s.max_bank, abs(s.bank))
            if s.alt < s.gr + 4:
                s.alt, s.vs = s.gr + 4, max(0, s.vs)
        s.lat += s.v * math.cos(math.radians(s.hdg)) * dt / 1852 / 60
        s.lon += s.v * math.sin(math.radians(s.hdg)) * dt / 1852 / 60 / math.cos(math.radians(s.lat))

    def process(s, reads=(), writes=()):
        o = s.o
        nomes = {0x088C: ("thr", "<h", 16384), 0x0BBA: ("leme", "<h", 16383), 0x0BB2: ("prof", "<h", 16383),
                 0x0BB6: ("ail", "<h", 16383), 0x0BC4: ("be", "<h", 16383), 0x0BC6: ("bd", "<h", 16383),
                 0x0BC8: ("park", "<H", 1), 0x0BD0: ("spo", "<I", 1), 0x0BDC: ("flap", "<I", 1),
                 0x0BE8: ("trem", "<I", 1), 0x07BC: ("ap", "<I", 1), 0x07CC: ("hdg", "<H", 65536 / 360),
                 0x07D4: ("alt", "<I", 65536 / M2), 0x07F2: ("vs", "<h", 1), 0x07E2: ("spd", "<H", 1),
                 0x07C8: ("hh", "<I", 1), 0x07D0: ("ah", "<I", 1), 0x07DC: ("sh", "<I", 1),
                 0x2EB0: ("ta", "<d", 1), 0x2EC0: ("tl", "<d", 1)}
        for off, b in writes:
            if off in nomes:
                n, f, d = nomes[off]
                o[n] = struct.unpack(f, b)[0] / d
        ias = s.v / K * (1 - s.alt * 1.45e-5)
        n1 = 25 + 55 * s.potencia ** 0.5
        v = {0x0560: ("<q", s.lat * 10001750 * 2**32 / 90), 0x0568: ("<q", s.lon * 2**64 / 360),
             0x0570: ("<q", s.alt / M2 * 2**32), 0x0580: ("<I", (s.hdg % 360) / 360 * 2**32 % 2**32),
             0x0578: ("<i", -s.pitch / 360 * 2**32), 0x057C: ("<i", -s.bank / 360 * 2**32),
             0x02A0: ("<h", s.VAR * 65536 / 360), 0x02B4: ("<i", s.v * 65536), 0x02B8: ("<i", s.v / K * 128),
             0x02BC: ("<i", ias * 128), 0x02C8: ("<i", s.vs / 60 / M2 * 256), 0x0020: ("<i", s.gr / M2 * 256),
             0x0366: ("<H", s.on), 0x0898: ("<H", n1 * 163.84), 0x0930: ("<H", n1 * s.motor2 * 163.84),
             0x034E: ("<H", 0x2000), 0x0350: ("<H", 0x1000)}
        for off, (n, f, d) in nomes.items():
            v[off] = (f, max(0, o[n] * d) if f not in ("<h", "<d") else o[n] * d)
        return [s.tcas() if of == 0xE080 else
                struct.pack(v[of][0], v[of][1] if v[of][0] == "<d" else int(v[of][1])) if of in v else bytes(n)
                for of, n in reads]

    def tcas(s):
        """Um aviao do simulador na frente: outro(t) da (id, lat, lon)."""
        b = bytearray(960)
        if s.outro:
            ident, la, lo, rumo, kt = (*s.outro(s.t), 0, 0)[:5]
            struct.pack_into("<IfffHH", b, 0, ident, la, lo, 37, int(rumo * 65536 / 360) % 65536, kt)
            b[22:29] = b"Trafego"
            s.perto = min(s.perto, math.hypot((la - s.lat) * 111120, (lo - s.lon) * 111120 * math.cos(math.radians(la))) if ident else 1e9)
        return bytes(b)


LA_PAZ = (-16.513918, -68.1735, 271.89, 13310.0, 13116)
CURITIBA = SimSolo.PISTA


def corre_solo(nome, espera, quem, along=0, cross=0, proa=0, mais=None, pista=None, **k):
    SimSolo.PISTA = pista or CURITIBA
    lat0, lon0, rumo, elev, comp = SimSolo.PISTA
    s = SimSolo(along, cross, proa, **k)
    M.fs = s
    principal = threading.current_thread()

    def dorme(d):
        if threading.current_thread() is principal:
            relogio.sleep(0.01)
        else:
            for _ in range(max(1, int((d + 0.02) / 0.02))):
                s.step(0.02)
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=dorme)
    q = T[quem](lat0, lon0, rumo, comp, **(mais or {}))
    t = relogio.time()
    fins = ("ALINHADO", "PAROU DESALINHADO", "ABORTADO", "ABORTADA", "NO AR", "ERRO", "CANCELADO")
    while relogio.time() - t < 40 and "erro" not in q:
        relogio.sleep(0.02)
        q = T["solo_situacao"]()
        if q["fase"] in fins and not M_viva():
            break
    ok = q.get("fase") == espera or (espera == "erro" and "erro" in q)
    if espera == "ALINHADO" and ok:
        ok = q["pior_desvio_m"] <= 15 and q["pista_pela_frente_m"] > 1200
    if espera == "NO AR" and ok:
        q["arfagem_max"], q["inclinacao_max"] = round(s.max_pitch, 1), round(s.max_bank, 1)
        ok = q["pior_desvio_m"] < 5 and s.max_pitch < 14 and s.max_bank < 26 and q["pista_que_sobrou_m"] > 250
    campos = ("erro", "fase", "motivo", "desvio_m", "erro_proa", "pior_desvio_m", "pista_pela_frente_m",
              "saiu_do_chao_kt", "pista_que_sobrou_m", "arfagem_max", "inclinacao_max")
    print("OK   " if ok else "FALHA", nome, {c: q[c] for c in campos if c in q})
    return ok


OTTAWA = (45.310772, -75.654877, 306.05, 374, 9988)             # CYOW 32, com as taxiways do t5.csv


def corre_taxiway(nome, espera, pontos, desvio_max, along=0, cross=0, proa=0, kt=0, vel=15, pista=None, outro=None, **k):
    """Taxi pela linha das taxiways: mede de fora o quanto o aviao se afasta da linha."""
    SimSolo.PISTA = pista or OTTAWA
    s = SimSolo(along, cross, proa, **k)
    s.v, s.outro = kt * K, outro
    M.fs = s
    principal = threading.current_thread()
    cl = math.cos(math.radians(s.lat))
    lat0, lon0 = s.lat, s.lon

    def xy(la, lo):
        return (lo - lon0) * 60 * 1852 * cl, (la - lat0) * 60 * 1852
    L = [(0, 0)] + [xy(*map(float, p.split()[1:])) for p in pontos.split(";")]
    pior, curva = [0.0], [0.0]

    def dorme(d):
        if threading.current_thread() is principal:
            relogio.sleep(0.01)
            return
        for _ in range(max(1, int((d + 0.02) / 0.02))):
            s.step(0.02)
        x, y = xy(s.lat, s.lon)
        perto = 1e9
        for (ax, ay), (bx, by) in zip(L, L[1:]):
            c2 = (bx - ax) ** 2 + (by - ay) ** 2 or 1
            u = max(0, min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / c2))
            perto = min(perto, math.hypot(x - ax - u * (bx - ax), y - ay - u * (by - ay)))
        pior[0] = max(pior[0], perto)
        if abs(s.giro) > 6:
            curva[0] = max(curva[0], s.v / K)
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=dorme)
    q = T["taxiar_rota"](pontos, velocidade_kt=vel)
    t = relogio.time()
    while relogio.time() - t < 60 and "erro" not in q:
        relogio.sleep(0.02)
        q = T["solo_situacao"]()
        if q["fase"] in ("CHEGOU", "ABORTADO", "ERRO", "CANCELADO") and not M_viva():
            break
    x, y = xy(s.lat, s.lon)
    fim = math.hypot(x - L[-1][0], y - L[-1][1])
    ok = q.get("fase") == espera or (espera == "erro" and "erro" in q)
    if espera == "CHEGOU" and ok:
        ok = s.perto > 45 and pior[0] <= desvio_max and fim < 3 and curva[0] < 11 and s.v < 0.2 and s.o["park"] > 0
    print("OK   " if ok else "FALHA", nome, {"fase": q.get("fase", q.get("erro")), "longe_da_linha_m": round(pior[0], 1),
                                             "parou_a_m": round(fim, 1), "perto_do_outro_m": round(min(s.perto, 9999)), "kt_na_curva": round(curva[0], 1), "tempo_s": round(s.t), "motivo": q.get("motivo")})
    return ok


def corre_rolagem(nome, cross=0, proa=0, kt=122, resposta=1.0, sem_leme=False):
    """So a parte do chao depois do toque: o eixo segura e o nariz nao pode ziguezaguear."""
    lat0, lon0, rumo, elev, comp = SimSolo.PISTA
    s = SimSolo(250, cross, proa, resposta=resposta)
    s.v, s.o["park"] = kt * K, 0
    M.fs = s
    proas = []

    def dorme(d):
        for _ in range(max(1, int((d + 0.02) / 0.02))):
            s.step(0.02)
            if s.v > 2:
                proas.append((s.hdg - rumo + 540) % 360 - 180)
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=dorme)
    q = T["rolagem"](lat0, lon0, rumo, comprimento_ft=comp, max_segundos=120)
    trocas, lado = 0, 0
    for p in proas:                      # quantas vezes o nariz cruza de um lado pro outro (>1 grau)
        if abs(p) > 1 and (p > 0) != (lado > 0):
            trocas += lado != 0
            lado = 1 if p > 0 else -1
    lento = max(abs(p) for p in proas[len(proas) // 2:])
    ok = trocas <= 1 and lento < 2.5 and abs(q["desvio_final_m"]) < 3 and q["sobra_de_pista_m"] > 0
    if sem_leme:
        ok = ok and q.get("corrigiu_com_leme") is False
    print("OK   " if ok else "FALHA", nome, {"zigue_zagues": trocas, "maior_proa_na_metade_final": round(lento, 1),
          "maior_desvio_m": q["maior_desvio_m"], "desvio_final_m": q["desvio_final_m"], "sobra_m": q["sobra_de_pista_m"]})
    return ok


class SimRota(Sim):
    """O aviao de cruzeiro, com vento que a ponte pode ler (ou ler errado), relogio, tanques e FD."""

    def __init__(s, *a, vento_lido=None, taxa=1, **k):
        super().__init__(*a, **k)
        s.vento_lido = vento_lido or s.vento
        s.taxa, s.fd, s.utc, s.local, s.chao = taxa, 0, 43200.0, 8 * 3600.0, 0
        s.tq = {0: [0, 359], 8: [0, 269], 32: [0, 269]}
        s.trilha, s.pedidas = [], []
        s.trem_cima = False
        s.recarga = -1.0          # ate quando o FS esta recarregando o cenario

    def step(s, dt):
        super().step(dt)
        s.utc += dt
        s.local += dt
        for t in s.tq.values():
            t[0] = max(0, t[0] - dt * 0.02)
        s.trilha.append((s.lat, s.lon, s.hdg, s.alt))

    def process(s, reads=(), writes=()):
        for off, b in writes:
            if off in (0x07BC, 0x07C8, 0x07D0, 0x07DC) and any(b):
                s.fd = 1
            if off == 0x0C1A:
                s.taxa = struct.unpack("<H", b)[0] / 256
            if off == 0x07CC:
                s.pedidas.append(struct.unpack("<H", b)[0] * 360 / 65536)
            if off == 0x2EE0:
                s.fd = b[0]
            if off == 0x0238:
                s.local = b[0] * 3600 + b[1] * 60
                s.recarga = s.t + 15
            if off == 0x023B:
                s.utc = b[0] * 3600 + b[1] * 60
            if 0x0B74 <= off < 0x0BAC:
                t = s.tq[off - 0x0B74]
                t[0] = struct.unpack("<i", b)[0] / 8388608 * t[1]
        base = super().process(reads, writes)
        l, u = int(s.local), int(s.utc)
        rel = bytes([l // 3600 % 24, l // 60 % 60, l % 60, u // 3600 % 24, u // 60 % 60])
        tq = bytearray(56)
        for d, (g, c) in s.tq.items():
            struct.pack_into("<iI", tq, d, int(g / c * 8388608), c)
        out = []
        for (off, n), r in zip(reads, base):
            if 0x0238 <= off < 0x023D: r = rel[off - 0x0238:off - 0x0238 + n]
            elif off == 0x0B74: r = bytes(tq[:n])
            elif off == 0x0C1A: r = struct.pack("<H", int(s.taxa * 256))
            elif off == 0x2EE0: r = struct.pack("<I", s.fd)
            elif off == 0x0264: r = struct.pack("<H", int(s.t < s.recarga))
            elif off == 0x0BE8: r = struct.pack("<I", 0 if s.t < s.recarga or s.trem_cima else 16383)
            elif off == 0x0E90: r = struct.pack("<H", int(s.vento_lido[1]))
            elif off == 0x0E92: r = struct.pack("<H", int(s.vento_lido[0] / 360 * 65536) % 65536)
            out.append(r)
        return out


def _dorme(s, principal):
    def dorme(d):
        if threading.current_thread() is principal:
            relogio.sleep(0.01)
        else:                                       # 1 s de verdade = `taxa` segundos no simulador
            for _ in range(max(1, int((d + 0.03) * s.taxa / 0.1))):
                s.step(0.1)
    return dorme


ROTA = "VALE1 -35.5 -71.5; VALE2 -34.1 -70.78; FINAL -33.7035 -70.6228"   # Santiago, 26/12/2026


def corre_rota(nome, espera, longe_max, mexe=None, acima=None, volta_max=None, rota=ROTA, **k):
    s = SimRota(-36.6, -71.3, 340, 30000 if not acima else 5000, 280, 7.0, 0, **k)
    if acima:
        s.ap.update(av=30000, vv=2000)
    M.fs = s
    principal = threading.current_thread()
    M.time = types.SimpleNamespace(time=lambda: s.t / s.taxa, sleep=_dorme(s, principal))
    q = T["voar_rota"](rota, curvar_acima_ft=acima)
    t = relogio.time()
    while relogio.time() - t < 60 and "erro" not in q:
        relogio.sleep(0.02)
        q = T["rota_situacao"]()
        if mexe and len(s.trilha) > 2000:
            s.ap["hv"], mexe = 90, None
        if q["fase"] in ("FIM DA ROTA", "PILOTO ASSUMIU", "ERRO", "CANCELADA"):
            break
    longe = [min(M._dist_rumo(a, b, float(c[1]), float(c[2]))[0] for a, b, _, _ in s.trilha)
             for c in (x.split() for x in rota.split(";"))]
    ok = q["fase"] == espera
    if espera == "FIM DA ROTA":
        ok = ok and max(longe) <= longe_max
    if volta_max is not None:            # depois da curva, a proa pedida ja nasce certa
        novas = [p for p in s.pedidas if 50 < p < 130]
        ok = ok and max(novas) - min(novas) <= volta_max
    if acima:
        cedo = [h for _, _, h, z in s.trilha if z < acima - 20]
        ok = ok and max(abs((h - 340 + 540) % 360 - 180) for h in cedo) < 0.5
    print("OK   " if ok else "FALHA", nome, {"fase": q["fase"], "passou_a_nm": [round(x, 2) for x in longe],
                                            **({"motivo": q["motivo"]} if "motivo" in q else {})})
    return ok


def corre_rota_teimosa():
    """O AP que responde atrasado, ou perde uma escrita, nao e o piloto assumindo (Acra, 29/12/2026)."""
    velho, conta = SimRota.process, [0, 0]

    def process(s, reads=(), writes=()):
        antes = s.ap["hv"]
        for off, _ in writes:
            if off == 0x07CC:
                conta[0] += 1
                if conta[0] == 4:
                    conta[1] = 3                    # a 4a proa pedida demora 3 leituras pra aparecer
                elif conta[0] == 6:
                    writes = [w for w in writes if w[0] != 0x07CC]          # e a 6a se perde
        r = velho(s, reads, writes)
        if conta[1] and any(o == 0x07CC for o, _ in reads):
            conta[1] -= 1
            r = [struct.pack("<H", int(antes / 360 * 65536 + 3000) % 65536) if o == 0x07CC else x for (o, _), x in zip(reads, r)]
        return r
    SimRota.process = process
    try:
        ok = corre_rota("rota: AP que responde atrasado e escrita perdida: segue ate o fim", "FIM DA ROTA", 1.2, vento=(270, 60))
    finally:
        SimRota.process = velho
    return ok and conta[0] >= 7


def corre_quique():
    """Tocou, quicou e tocou de novo (Recife, 29/12/2026): o reverso tem que ser pedido outra vez."""
    velho, e = Sim.process, {"toque": None, "voo": False, "rev": []}

    def process(s, reads=(), writes=()):
        for off, b in writes:
            if off == 0x088C and struct.unpack("<h", b)[0] < 0:
                e["rev"].append(s.t)
        r = velho(s, reads, writes)
        for i, (off, n) in enumerate(reads):
            if off == 0x0366 and any(r[i]):
                if e["toque"] is None:
                    e["toque"] = s.t
                if 0.4 < s.t - e["toque"] < 1.2:
                    e["voo"] = True
                    r[i] = b"\0" * n
        return r
    Sim.process = process
    try:
        ok = corre("quicou no pouso: para na pista", "PAROU")
    finally:
        Sim.process = velho
    depois = [t for t in e["rev"] if t > (e["toque"] or 0) + 1.2]
    return [ok, diz("quicou no pouso: pede o reverso de novo no segundo toque", e["voo"] and bool(depois), len(e["rev"]), len(depois))]


def corre_go_around():
    """A torre manda arremeter na final curta (Nouakchott, 29/12/2026)."""
    velha, M.MemoriaFS = M.MemoriaFS, None
    falas, feito = [], []

    class Mem:
        def __enter__(q): return q
        def __exit__(q, *_): pass
        def pedacos(q): yield 0x10000, b"".join(b"\0<P>" + f + b"</P>\0" for f in falas)
        def ler(q, e, n): return b""
    M.MemoriaFS = Mem
    passo = Sim.step

    def step(s, dt):
        passo(s, dt)
        if not feito and s.alt - PISTA[3] < 300:
            feito.append(1)
            T["atc"]()
            falas.append(b"Learjet 6LJ, go around, traffic on the runway.")
            T["atc"]()
    Sim.step = step
    try:
        return corre("torre manda arremeter a 300 ft: arremete", "ARREMETIDA")
    finally:
        Sim.step, M.MemoriaFS = passo, velha


def corre_acuse():
    """Um acuse por fala, mesmo com o menu teimando na memoria; e fala velha nao vira aviso ao ligar."""
    s = SimRota(39.2, -8.9, 200, 3500, 190, -5, 100)
    s.t = 1000.0                                  # o relogio de verdade nao comeca do zero
    M.fs = s
    para, telas = [], []

    def dorme(d):
        if para:
            raise SystemExit
        relogio.sleep(0.001)
        s.step(d)
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=dorme)
    c = Controle(s, {"a": ("Lisbon Ground on 118.950", [("Acknowledge Taxi Clearance", "a", None), ("Say Again", "a", None)])}, "a")
    c.com1 = 118.95
    c.falas.append("Learjet 6LJ, turn left heading 100.")
    velho = s.process

    def process(reads=(), writes=()):
        telas.extend(b for o, b in writes if o == 0x3380)
        return velho(reads, writes)
    s.process = process

    class Mem:
        def __enter__(q): return q
        def __exit__(q, *_): pass
        def pedacos(q): yield 0x10000, c.memoria()
        def ler(q, e, n): return c.memoria()[e - 0x10000:e - 0x10000 + n]
    velha, M.MemoriaFS = M.MemoriaFS, Mem
    try:
        T["rota_situacao"]()
        T["radio_vigiar"](True)
        ts = [threading.Thread(target=v, daemon=True) for v in M.VIGIAS[:2]]
        t0 = s.t
        for t in ts:
            t.start()
        while s.t < t0 + 25:
            relogio.sleep(0.002)
        um = len(c.teclas)
        c.falas.append("<P>Learjet 6LJ, did you copy?")
        while s.t < t0 + 28 or (len(c.teclas) == um and s.t < t0 + 60):
            relogio.sleep(0.002)
        dois = len(c.teclas)
        while s.t < t0 + 75:
            relogio.sleep(0.002)
        para.append(1)
        for t in ts:
            t.join(5)
        T["radio_vigiar"](False)
        av = T["rota_situacao"]().get("avisos", [])
    finally:
        M.MemoriaFS = velha
    vazias = [i for i, b in enumerate(telas) if not b.strip(b" \0")]
    return [diz("radio: um acuse so por fala, reaperta calado, outro se o controle cobrar", 1 < um <= 4
                and sum("Acusado" in x for x in av) == 3 and not any("heading 100" in x or "<P>" in x for x in av), um, dois, av),
            diz("texto na tela do FS some depois de lido", bool(vazias) and vazias[-1] == len(telas) - 1 > 0, len(telas), vazias)]


def corre_relogio():
    """Alguem mexe na velocidade do simulador: canta. Com um pouso baixo em andamento: volta pra 1x."""
    s = SimRota(39.2, -8.9, 200, 3500, 190, -5, 100)
    s.t = 1000.0
    M.fs = s
    para = []

    def dorme(d):
        if para:
            raise SystemExit
        relogio.sleep(0.001)
        s.step(0.1)
        if s.t > 1000.5 and s.taxa == 1 and len(vistas) == 1:
            s.taxa = 16
            vistas.append(16)
        if s.t > 1002:
            para.append(1)
    vistas = [1]
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=dorme)
    T["rota_situacao"]()
    t = threading.Thread(target=M.VIGIAS[1], daemon=True)
    t.start()
    t.join(20)
    av = T["rota_situacao"]().get("avisos", [])
    a = diz("alguem poe 16x no cruzeiro: canta, e nao desfaz", any("16x" in x for x in av) and s.taxa == 16, av)
    if not TEM_MAPA:
        return [a]
    b, s = _solo_em("LPPT", 38.79452, -9.130785, 202.6)
    taxa, velho = [16], s.process

    def process(reads=(), writes=()):
        for o, x in writes:
            if o == 0x0C1A:
                taxa[0] = struct.unpack("<H", x)[0] / 256
        r = velho(reads, writes)
        return [struct.pack("<H", int(taxa[0] * 256)) if o == 0x0C1A else x for (o, _), x in zip(reads, r)]
    s.process = process
    T["taxi_mapa"]("03")
    taxa[0] = 16
    fim, dorme2 = [], M.time.sleep
    t = threading.Thread(target=M.VIGIAS[1], daemon=True)

    def dorme3(d):
        if threading.current_thread() is t:
            if fim:
                raise SystemExit
            relogio.sleep(0.005)
        else:
            dorme2(d)
    M.time.sleep = dorme3
    t.start()
    t0 = relogio.time()
    while taxa[0] != 1 and relogio.time() - t0 < 5:
        relogio.sleep(0.01)
    fim.append(1)
    t.join(5)
    T["solo_cancelar"]()
    _espera_solo()
    return [a, diz("alguem poe 16x no taxi: volta pra 1x", taxa[0] == 1, taxa)]


def corre_perna():
    """2h em 16x, com o relogio pulando 5h no meio e o tanque baixando."""
    s = SimRota(-36, -71, 0, 30000, 280, 7, 0, taxa=16)
    for t in s.tq.values():
        t[0] = t[1]
    s.on, s.ias = 1, 0
    M.fs = s
    M.time = types.SimpleNamespace(time=lambda: s.t / 16, sleep=lambda d: None)
    P = M.Perna()
    ok = []

    def anda(minutos):
        for _ in range(int(minutos * 60 / 32)):
            for _ in range(32):
                s.utc += 1
                s.t += 1
            P.tick()
    anda(5)
    ok.append("seg" not in P.d)                          # taxi nao conta
    s.on, s.ias, s.gs = 0, 280, 400.0
    anda(60)
    s.utc += 5 * 3600                                    # alguem acertou o relogio
    anda(40)
    r = P.resumo()
    ok.append(abs(P.d["seg"] / 60 - 100) < 2 and "faltam" in r.get("aviso", ""))
    anda(25)
    ok.append("PASSOU" in P.resumo().get("aviso", ""))
    s.on, s.gs = 1, 5.0
    anda(5)
    fim = P.resumo()
    ok.append(fim["situacao"] == "perna encerrada" and abs(fim["horas"] - 2.1) <= 0.1)
    print("OK   " if all(ok) else "FALHA", "cronometro da perna, relogio pulou 5h no meio", ok, fim)
    return all(ok)


def corre_tanques():
    s = SimRota(-36, -71, 0, 100, 0, 7, 100)
    s.on, s.ias = 1, 0
    s.tq = {0: [0, 359], 8: [61, 269], 32: [61, 269]}
    M.fs = s

    def dorme(d):
        s.t += d
        if s.t >= s.recarga:              # recarregando, o relogio fica parado
            s.utc += d
            s.local += d
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=dorme)
    c = T["combustivel"]
    a, b = c(perna_nm=648), c(perna_nm=648, abastecer_ate_gal=410)
    cheio, demais = c(abastecer_ate_gal=897), c(abastecer_ate_gal=1000)
    s.on = 0
    voando = c(abastecer_ate_gal=400)
    s.on = 1
    rel = T["acertar_relogio"]("08:00")
    ok = [a["total_gal"] == 122, a["da_pra_perna"] is False, b["total_gal"] == 410, b["da_pra_perna"] is True, b["minimo_da_perna_gal"] == 402,
          b["tanques_gal"]["esq"] == b["tanques_gal"]["dir"] == 205, cheio["total_gal"] == 897,
          "erro" in demais, "erro" in voando, (rel["local"], rel["utc"]) == ("08:00", "12:00"),
          14 < rel.get("recarregou_em_s", 0) < 20, M.read_state()["comandos"]["trem"] == "baixado"]
    real = [(548, 247, 0), (694, 278, 0), (648, 275, 0), (909, 339, 0), (327, 137, 0), (301, 135, 0), (748, 327, 25)]
    ok += [g <= M.gasto_previsto(nm, v) * 1.1 for nm, g, v in real]
    s.fd = 0
    s.on = 0
    T["piloto_automatico"](proa_hold=True, proa=90)
    ok.append(s.fd == 0)
    print("OK   " if all(ok) else "FALHA", "tanques, relogio e FD apagado", b, rel)
    return all(ok)


def M_viva():
    return any(t is not threading.current_thread() and t.name.startswith("Thread") and t.is_alive()
               for t in threading.enumerate())


# ---------------------------------------------------------------------------
# Mapa, meia-volta, impasse e radio (29/12/2026)
# ---------------------------------------------------------------------------
# Os dados dos aeroportos saem do seu FS2004 (MakeRunways) e nao vem no repositorio: copie r5.csv, t5.csv e
# f5.csv pra testes/mapa. Sem eles, os testes de taxi pelo mapa sao pulados.
PASTA_MAPA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mapa")
TEM_MAPA = all(os.path.exists(os.path.join(PASTA_MAPA, f)) for f in ("r5.csv", "t5.csv", "f5.csv"))
M.MAPA = M.Mapa(PASTA_MAPA)


def diz(nome, ok, *mais):
    print("OK   " if ok else "FALHA", nome, *mais)
    return bool(ok)


def corre_mapa():
    r = []
    a = M.MAPA.aeroporto("LEMD")
    t = a.ate_a_pista(a.xy(40.530618, -3.577415), 0, "36L", "Z3 Z5 Z6 Z7 Z8 S1".split())
    r.append(diz("mapa: Madrid, a rota que o solo mandou", t["taxiways"] == "Z3 Z5 Z6 Z7 Z8 S1" and 4300 < t["metros"] < 4500
                 and math.dist(t["pontos"][-1][1], a.xy(40.492947, -3.575413)) < 2, t["taxiways"], t["metros"]))
    a = M.MAPA.aeroporto("LFPO")
    p = a.xy(48.727989, 2.343601)
    t = a.ate_a_pista(p, 77, "25", evitar=[a.xy(48.72810, 2.34416)])
    r.append(diz("mapa: Orly, desvia do Pacifica pela paralela sul", t["taxiways"].startswith("W44 W45 W47"), t["taxiways"]))
    a = M.MAPA.aeroporto("LPPT")
    p = a.xy(38.79452, -9.130785)
    r.append(diz("mapa: Lisboa, avisa que cruza a pista", a.ate_a_pista(p, 22.6, "03")["cruza"] == ["17", "21", "35"]
                 and not a.ate_a_pista(p, 22.6, "21")["cruza"]))
    m, s = a.mira("03")
    m2, _ = a.mira("21")
    r.append(diz("mira pela saida, com teto e cabeceira deslocada", (m, s["taxiway"]) == (1000, "U5") and m2 >= 800, m, m2))
    a = M.MAPA.aeroporto("FACT")
    q = a.pista("19")
    m, s = a.mira("19")
    c = a.livrar(a.ponto(q, m + M.CORRE_M), q["rumo"])
    r.append(diz("Cidade do Cabo, 19: mira e livra pro lado do patio (direita)", s["lado"] == "direita" and a.no_eixo(q, c[-1][1])[1] > 80
                 and M.MAPA.aeroporto("LEMD").sem_patio(M.MAPA.aeroporto("LEMD").pista("36L")) == 0, m, s))
    ruim = 0
    for ic in ("LFPO", "LEMD", "LPPT", "GMME"):
        a = M.MAPA.aeroporto(ic)
        for n in a.pistas:
            for k, tipo in enumerate(a.tipo):
                if tipo == 5 and not a.ate_a_pista(a.nos[k], 0, n):
                    ruim += 1
    r.append(diz("de toda vaga de patio se chega em toda pista (4 aeroportos)", ruim == 0, ruim))
    c = {e: [x[0] for x in M.MAPA.aeroporto("LPPT").circuito("03", e, (0, 50000))] for e in ("reto", "vento esquerda", "base direita")}
    r.append(diz("circuito", c["vento esquerda"] == ["VENTO1", "VENTO2", "BASE", "FINAL"] and c["reto"][-1] == "FINAL", c))
    return r


def _solo_em(icao, la, lo, proa, outros=lambda t: []):
    a = M.MAPA.aeroporto(icao)
    q = next(iter(a.pistas.values()))
    SimSolo.PISTA = (la, lo, 0, q["elev"], 9000)
    s = SimSolo(0, 0, proa)
    s.trilha = []

    def tcas():
        b = bytearray(960)
        for i, (nome, *v) in enumerate(outros(s.t)):
            struct.pack_into("<IfffHH", b, i * 40, i + 1, v[0], v[1], v[2], int(v[3] * 65536 / 360) % 65536, int(v[4]))
            b[i * 40 + 22:i * 40 + 22 + len(nome)] = nome.encode()
        return bytes(b)
    s.tcas = tcas
    M.fs = s
    principal = threading.current_thread()

    def dorme(d):
        if threading.current_thread() is principal:
            relogio.sleep(0.01)
        else:
            for _ in range(max(1, int((d + 0.02) / 0.02))):
                s.step(0.02)
            s.trilha.append(a.xy(s.lat, s.lon))
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=dorme)
    return a, s


def _espera_solo(lim=60, ate=None):
    t, q = relogio.time(), {}
    while relogio.time() - t < lim:
        relogio.sleep(0.02)
        q = T["solo_situacao"]()
        if ate and ate(q):
            break
        if q["fase"] in ("CHEGOU", "ABORTADO", "ERRO", "CANCELADO") and not M_viva():
            break
    return q


def corre_taxi_mapa():
    r = []
    # Madrid: parado pro norte na Z3, o solo mandou pra 36L, la atras
    a, s = _solo_em("LEMD", 40.530618, -3.577415, 0)
    q = T["taxi_mapa"]("36L", via="Z3 Z5 Z6 Z7 Z8 S1")
    q = _espera_solo()
    abriu = max(a.perto(p)[0] for p in s.trilha)
    longe = math.dist(a.xy(s.lat, s.lon), a.xy(40.492947, -3.575413))
    r.append(diz("taxi_mapa: meia-volta na taxiway e 4,4 km ate a espera", q["fase"] == "CHEGOU" and longe < 3 and abriu < 24,
                 {"abriu_m": round(abriu, 1), "parou_a_m": round(longe, 1), "s": round(s.t)}, q.get("motivo", "")))
    q = T["entrar_na_pista"]()
    q2 = _espera_solo()
    ao, lado = a.no_eixo(a.pista("36L"), a.xy(s.lat, s.lon))
    torto = M._dif(s.hdg, a.pista("36L")["rumo"])
    r.append(diz("entrar_na_pista alinha pra decolar", q2["fase"] == "CHEGOU" and abs(lado) < 4 and abs(torto) < 2 and ao < 200,
                 {"eixo_m": round(lado, 1), "torto": round(torto, 1), "da_cabeceira_m": round(ao)}))
    # com alguem na pista, nao entra
    a, s = _solo_em("LEMD", 40.492930, -3.575490, 70, lambda t: [("Pacifica 1", 40.500, -3.574665, 2004, 0, 40)])
    T["taxi_mapa"]("36L")
    _espera_solo()
    q = T["entrar_na_pista"]()
    r.append(diz("entrar_na_pista: com aviao na pista, espera", "esperar" in q, q))
    # Orly: Pacifica de frente na W44
    a, s = _solo_em("LFPO", 48.727900, 2.343200, 74, lambda t: [("Pacifica 5982", 48.72830, 2.34520, 299, 254, 0)])
    T["taxi_mapa"]("25")
    q = _espera_solo(ate=lambda q: "impasse" in q)
    imp = q.get("impasse", "")
    q = T["taxi_mapa"](desviar=True)
    rota = q.get("taxiways", "")
    q = _espera_solo()
    r.append(diz("impasse de frente em Orly: percebe, vira e vai por outro lado", "5982" in imp and "W47" in rota
                 and q["fase"] == "CHEGOU", rota, q.get("motivo", ""), round(s.t)))
    # Lisboa: parou no pouso, livra
    a, s = _solo_em("LPPT", 38.781610, -9.135786, 22.7)
    q = T["livrar_pista"]()
    f = _espera_solo()
    lado = abs(a.no_eixo(a.pista("03"), a.xy(s.lat, s.lon))[1])
    a2, s2 = _solo_em("LPPT", 38.79452, -9.130785, 202.6)
    T["taxi_mapa"]("03")
    s2.o["flap"] = 1.0 if "flap" in s2.o else None
    antes, escritas = s2.process, []
    s2.process = lambda reads=(), writes=(): (escritas.extend(o for o, _ in writes), antes(reads, writes))[1]
    q3 = T["livrar_pista"]()
    r.append(diz("livrar_pista no meio de outra manobra: recusa sem mexer no flap", "erro" in q3 and 0x0BDC not in escritas, q3))
    T["solo_cancelar"]()
    _espera_solo()
    r.append(diz("livrar_pista em Lisboa, pela U5, do lado do patio", q["saida"] == "U5" and f["fase"] == "CHEGOU" and lado > 85, round(lado)))
    return r


FRASES = (
    ("Learjet 6LJ, go around, make left traffic, runway 25.", {"pista": "25", "arremeter": True, "entrada": "vento esquerda"}),
    ("Learjet 6LJ, enter right traffic, runway 6.", {"pista": "06", "entrada": "vento direita"}),
    ("Learjet N456LJ, Orly Tower. Make left downwind, runway 7.  Altimeter 2992.", {"pista": "07", "entrada": "vento esquerda"}),
    ("Learjet N456LJ, Lisbon Tower. Fly straight in, runway 3.  Altimeter 2992.", {"pista": "03", "entrada": "reto"}),
    ("Learjet 6LJ, cleared to land runway 36L.", {"pista": "36L", "autorizado": "pouso"}),
    ("Learjet N456LJ, cleared for takeoff runway 36L, west departure approved.", {"autorizado": "decolagem"}),
    ("Learjet N456LJ, taxi to and hold short of runway 36L using taxiway Z3 Z5 Z6 Z7 Z8 S1. Contact tower on 118.075 when ready.",
     {"pista": "36L", "taxi": "pista", "via": ["Z3", "Z5", "Z6", "Z7", "Z8", "S1"], "freq": 118.075}),
    ("Learjet 6LJ, readback is correct. Contact ground on 121.9 when ready to taxi.", {"freq": 121.9, "quando_pronto": True}),
    ("Learjet N456LJ, taxi to gate 35  using taxiway LS W3 W2.", {"taxi": "gate 35", "via": ["LS", "W3", "W2"]}),
    ("Learjet N456LJ, is cleared to Sale airport as filed. Fly runway heading, climb and maintain 5,000. Departure frequency is "
     "119.1, squawk 4076.", {"altitude": 5000, "freq": 119.1, "xpdr": "4076"}),
    ("Learjet 6LJ, turn left heading 165, climb and maintain flight level 280.", {"proa": 165, "virar": "esquerda", "altitude": 28000}),
    ("Learjet 6LJ, you are 12 miles north. Turn right heading 190, descend and maintain 3,000. Expect vectors ILS runway 22 "
     "approach.", {"proa": 190, "altitude": 3000, "pista": "22", "aproximacao": "ils runway 22"}),
    ("Learjet 6LJ, you are 8 miles north. Turn right heading 210. Maintain 2,500 until established on the localizer. Cleared ILS "
     "runway 22 approach. Contact Sale Tower on 118.3.", {"proa": 210, "altitude": 2500, "autorizado": "aproximacao",
                                                        "freq": 118.3, "chamar": "sale tower"}),
    ("Learjet 6LJ, you're leaving my airspace. Resume own navigation. Contact Casablanca Center on 124.500.",
     {"navegacao_propria": True, "freq": 124.5, "chamar": "casablanca center"}),
    ("Learjet 6LJ, you were not cleared to land. Clear the runway.", {}),
    ("Learjet 6LJ, did you copy?", {}),
    ("Learjet 6LJ, Climb and maintain FL290.", {"altitude": 29000}),
    ("Learjet 6LJ, please expedite your climb to FL290.", {"altitude": 29000}),
    ("Learjet 6LJ, please expedite your descent to 5,000.", {"altitude": 5000}),
    ("Learjet 6LJ contact Lisbon Departure on 119.1.", {"freq": 119.1, "chamar": "lisbon departure"}),
    ("Learjet 6LJ, Turn right heading 165 proceed on course, Climb and maintain 7,000.",
     {"proa": 165, "navegacao_propria": True, "altitude": 7000}),
    ("Learjet 6LJ, hold position, caution the departing Boeing MD-80.", {"parar": True}),
    ("Learjet 6LJ, continue taxi.", {"continuar": True}),
    ("Learjet N456LJ, taxi to and hold short of runway 3 via taxiway S3 S2 S1 U3 U2 U1 M3. Contact tower on 118.1 when ready.",
     {"pista": "03", "via": ["S3", "S2", "S1", "U3", "U2", "U1", "M3"], "taxi": "pista"}),
    ("Learjet 6LJ, you are 300 feet above your assigned altitude. Descend and maintain 5,000.", {"altitude": 5000}),
)


def corre_frases():
    ruins = [(f, M.entende(f)) for f, quer in FRASES if any(M.entende(f).get(k) != v for k, v in quer.items())
             or (not quer and M.entende(f))]
    return diz("entende o controle (%d frases do FS2004)" % len(FRASES), not ruins, ruins)


class Controle:
    """Um controle de mentira: as paginas de menu e as falas na memoria, como o fs9.exe guarda."""

    def __init__(s, sim, paginas, atual):
        s.sim, s.paginas, s.atual, s.falas, s.teclas = sim, paginas, atual, [], []
        s.com1, s.velha = None, None              # velha: menu de antes que continua inteiro na memoria (Rabat)
        velho = sim.process

        def process(reads=(), writes=()):
            for off, b in writes:
                if off == 0x3110:
                    s.tecla(struct.unpack("<Q", b)[0] - 66171)
            r = velho(reads, [w for w in writes if w[0] != 0x3110])
            return [struct.pack("<H", M.freq_to_bcd(s.com1)) if s.com1 and o == 0x034E else x for (o, _), x in zip(reads, r)]
        sim.process = process

    def tecla(s, n):
        com, op = s.paginas[s.atual]
        s.teclas.append((s.atual, n))
        if n <= len(op):
            nome, vai, fala = op[n - 1]
            if nome.startswith("[ Tune"):
                s.com1 = float(nome.split(" on ")[1].split()[0])
            s.atual = vai
            if fala:
                s.falas.append(fala)

    def memoria(s):
        def pagina(com, op):
            b = struct.pack("<11I", len(op), *([1] * 10)).rjust(64, b"\0")
            b += (com if com.startswith("Select") else "Choose an option for %s:" % com).encode().ljust(0x100, b"\0")
            return b + b"".join(o[0].encode().ljust(0x80, b"\0") for o in op) + b"\0" * 0x80 * (10 - len(op))
        com, op = s.paginas[s.atual]
        b = b"\0" * 64
        if s.velha:
            b += pagina(*s.velha)
            for i, o in enumerate(s.velha[1]):
                t = "%d - %s" % (i + 1, o[0])
                b += b"\0\0" + t.encode() + b"\0\0\0"
                b += b"\0" * (len(b) % 2) + b"\0\0" + t.encode("utf-16-le") + b"\0\0"
        b += pagina(com, op)
        b += pagina("Barajas Ground on 121.700", [("Acknowledge Taxi Clearance",), ("Say Again",)])      # de outro aviao
        for i, o in enumerate(op):
            t = "%d - %s" % (i + 1, o[0])
            b += b"\0\0" + t.encode() + b"\0\0\0"
            b += b"\0" * (len(b) % 2) + b"\0\0" + t.encode("utf-16-le") + b"\0\0"
        b += b"\0" * (len(b) % 2) + "1 - Acknowledge Landing Clearance".encode("utf-16-le") + b"\0\0"      # texto velho
        for f in s.falas:
            b += b"\0<P>" + f.encode() + b"</P>\0"
        return b


def corre_radio():
    r = []
    s = SimRota(39.2, -8.9, 200, 3500, 190, -5, 100)
    M.fs = s
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=lambda d: s.step(d))
    pag = {
        "centro": ("Lisbon Center on 132.350", [("[ Tune Lisbon Center on 132.350 ]", "centro", None),
                                                ("[ Nearest Airport List ]", "lista", None)]),
        "lista": ("Select an airport from the following list:", [("[ Montijo ( LPMT ) ]", "x", None), ("[ Lisbon ( LPPT ) ]", "torre", None),
                                               ("[ -- Back -- ]", "centro", None)]),
        "torre": ("Lisbon Tower on 118.100", [("[ Tune Lisbon ATIS on 124.150 ]", "x", None),
                                              ("Request Touch and Go", "x", None),
                                              ("Request Full Stop Landing", "acusa",
                                               "Learjet N456LJ, Lisbon Tower. Fly left downwind, runway 3.  Altimeter 2992.")]),
        "acusa": ("Lisbon Tower on 118.100", [("Acknowledge Pattern Entry Instructions", "fim", None), ("Say Again", "x", None)]),
        "fim": ("Lisbon Tower on 118.100", [("[ Tune Lisbon ATIS on 124.150 ]", "x", None), ("Say Again", "x", None)]),
    }
    c = Controle(s, pag, "centro")

    class Mem:
        def __enter__(q): return q
        def __exit__(q, *_): pass
        def pedacos(q): yield 0x10000, c.memoria()
        def ler(q, e, n): return c.memoria()[e - 0x10000:e - 0x10000 + n]
    velha, M.MemoriaFS = M.MemoriaFS, Mem
    try:
        j = T["atc"]()
        r.append(diz("radio: acha a nossa janela no meio das dos outros", j["janela"]["com"] == "Lisbon Center on 132.350", j["janela"]))
        q = T["radio_pedir"]("pouso", "LPPT")
        r.append(diz("radio_pedir pouso: lista, torre, pedido, resposta e acuse", c.atual == "fim"
                     and [n for _, n in c.teclas] == [2, 2, 3, 1] and q["ordem"].get("entrada") == "vento esquerda", q))
        pag["fim"] = ("Lisbon Ground on 118.950", [("[ Tune Lisbon ATIS on 124.150 ]", "x", None), ("Request IFR Clearance", "le",
                      "Learjet N456LJ, is cleared to Sale airport as filed. Fly runway heading, climb and maintain 5,000. Departure "
                      "frequency is 119.1, squawk 4076.")])
        pag["le"] = ("Lisbon Ground on 118.950", [("Read back (Acknowledge) IFR Clearance", "lido", None), ("Say Again", "x", None)])
        pag["lido"] = ("Lisbon Ground on 118.950", [("Request Taxi IFR", "x", None), ("Cancel IFR", "x", None)])
        q = T["radio_pedir"]("ifr")
        r.append(diz("radio_pedir ifr: pede, ouve e le de volta", c.atual == "lido" and q["ordem"].get("xpdr") == "4076", q))
        # troca de setor: acusa, sintoniza e se apresenta. E vetores de IFR e vetores de IFR
        T["radio_vigiar"](True, obedecer_ifr=True)
        para = []

        def dorme(d):
            if para:
                raise SystemExit
            s.step(d)
        M.time.sleep = dorme
        t = threading.Thread(target=M.VIGIAS[0], daemon=True)
        c.paginas["lido"] = ("Lisbon Departure on 119.100", [("Acknowledge Handoff ", "sint", "Learjet 6LJ, contact Lisbon Center on 127.900."),
                                                             ("Say Again", "x", None)])
        c.paginas["sint"] = ("Lisbon Departure on 119.100", [("[ Tune Lisbon ATIS on 124.150 ]", "x", None),
                                                             ("[ Tune Lisbon Center on 127.900 ]", "apres", None)])
        c.paginas["apres"] = ("Lisbon Center on 127.900", [("Contact Lisbon Center", "vet", None), ("Cancel IFR", "x", None)])
        c.paginas["vet"] = ("Lisbon Center on 127.900", [("Acknowledge Instruction", "centro", None), ("Say Again", "x", None)])
        c.velha = ("Lisbon Departure on 119.100", [("[ Select a New IFR Destination ]", "x", None), ("Cancel IFR", "x", None)])
        c.falas.append("Learjet 6LJ, turn left heading 165, descend and maintain 3,000.")
        t.start()
        t0 = relogio.time()
        while c.atual != "centro" and relogio.time() - t0 < 10:
            relogio.sleep(0.02)
        relogio.sleep(0.2)
        para.append(1)
        t.join(5)
        T["radio_vigiar"](False)
        av = T["rota_situacao"]().get("avisos", [])
        r.append(diz("vigia do radio: acusa sozinho e cumpre o vetor do IFR", c.atual == "centro" and abs(s.ap["hv"] - 165) < 0.1
                     and abs(s.ap["av"] - 3000) < 2 and s.ap["vv"] < 0 and any("heading 165" in x for x in av), av[-3:]))
    finally:
        M.MemoriaFS = velha
    # menu com pagina velha so em 16 bits nao engana (Lisboa)
    p = {"com": "Lisbon Tower on 118.100", "opcoes": {"1": "Acknowledge Landing Clearance"}}
    l = {"1 - Acknowledge Landing Clearance"}
    r.append(diz("radio: texto velho, so em 16 bits, nao vale", M._telas_atc([p], set(), l, 118.1) == []
                 and M._telas_atc([p], l, l, 118.1) == [p]))
    return r


def corre_hold():
    """Hold position no meio do taxi: freio na hora; continue taxi: anda e chega."""
    a, s = _solo_em("LPPT", 38.79452, -9.130785, 202.6)
    velha = M.MemoriaFS
    pag = {"solo": ("Lisbon Ground on 118.950", [("[ Tune Lisbon ATIS on 124.150 ]", "solo", None)])}
    c = Controle(s, pag, "solo")

    class Mem:
        def __enter__(q): return q
        def __exit__(q, *_): pass
        def pedacos(q): yield 0x10000, c.memoria()
        def ler(q, e, n): return c.memoria()[e - 0x10000:e - 0x10000 + n]
    M.MemoriaFS = Mem
    try:
        T["atc"]()
        T["taxi_mapa"]("03", via="S3 S2")
        t = relogio.time()
        while s.v < 5 and relogio.time() - t < 20:
            relogio.sleep(0.005)
        c.falas.append("Learjet 6LJ, hold position, caution the departing Boeing MD-80.")
        T["atc"]()
        t0 = s.t
        while s.v > 0.1 and relogio.time() - t < 30:
            relogio.sleep(0.002)
        parou = s.t - t0
        relogio.sleep(0.2)
        parado = s.v < 0.1 and s.o["park"] > 0 and T["solo_situacao"]()["fase"].startswith("PARADO")
        c.falas.append("Learjet 6LJ, continue taxi.")
        T["atc"]()
        q = _espera_solo()
    finally:
        M.MemoriaFS = velha
    return diz("hold position: freio na hora; continue taxi: segue ate a espera", parado and parou < 30 and q["fase"] == "CHEGOU",
               {"parou_em_s": round(parou, 1)}, q["fase"], q.get("motivo", ""))


def corre_copiloto():
    s = SimRota(39.2, -8.9, 200, 10400, 250, -5, 100)
    s.ap.update(av=5000, vv=-2000)
    s.trem_cima = True
    M.fs = s
    para = []

    def dorme(d):
        if para:
            raise SystemExit
        for _ in range(10):
            s.step(d / 10)
        if 5050 < s.alt < 5600:
            s.ap["vv"] = -400
        if s.alt < 5030 and s.t > 330:
            s.ap.update(av=300, vv=-1500)
        if s.t > 640:
            para.append(1)
    M.time = types.SimpleNamespace(time=lambda: s.t, sleep=dorme)
    T["rota_situacao"]()
    t = threading.Thread(target=M.VIGIAS[1], daemon=True)
    t.start()
    t.join(20)
    av = T["pousar_situacao"]().get("avisos", [])
    ok = all(any(x in a for a in av) for x in ("10.000 pes, descendo", "Nivelado, 5.0", "1000 pes, TREM", "TERRENO"))
    return diz("copiloto canta: 10.000, nivelado, 1.000 pes com o trem em cima", ok, av)


def corre_atc():
    """Janela do controle: cabecalhos copiados da memoria do FS2004 no voo pra Reykjavik (29/12/2026)."""
    viva = bytes.fromhex("fc66cc1851feffffb9435095070000a4e0ed6c200200000040af6c20e0af6c20" + "00" * 32)
    morta = bytes.fromhex("0000000000000000e84281956d010080" + "42884288" * 12)
    corpo = b"Choose an option for Sondrestrom Center on 121.300:\0".ljust(0x100, b"\xcd")
    corpo += b"[ Tune Sondrestrom Center on 121.300 ]\0".ljust(0x80, b"\0") + b"[ Nearest Airport List ]\0".ljust(0x480, b"\0")
    pag = M._pagina_atc(viva + corpo)
    falas = M._mensagens_do_voo('[ATC]\nRadioMsg0="<P>Learjet 6LJ, did you copy?</P>"\nRadioMsg1="<P>Squawk 4076. </P>"\nx=1')
    # Lisboa, 29/12/2026: menu de 2 opcoes por cima de um de 8, com os enderecos velhos ainda la
    suja = bytes.fromhex("00000000400000004cdcb299d61000a4e0ed6c2002000000aca16c20d4a16c20f8a46c200ca56c2020a56c2034a56c20"
                         "48a56c205ca56c200000000000000000")
    corpo2 = b"Choose an option for Lisbon Ground on 118.950:\0".ljust(0x100, b"\xcd")
    corpo2 += b"[ Tune Lisbon ATIS on 124.150 ]\0".ljust(0x80, b"\0") + b"Request IFR Clearance\0in Pattern\0]".ljust(0x480, b"\0")
    pag2 = M._pagina_atc(suja + corpo2)
    ok = ((pag2 or {}).get("opcoes") == {"1": "[ Tune Lisbon ATIS on 124.150 ]", "2": "Request IFR Clearance"}
          and pag == {"com": "Sondrestrom Center on 121.300", "opcoes": {"1": "[ Tune Sondrestrom Center on 121.300 ]",
                                                                      "2": "[ Nearest Airport List ]"}}
          and M._pagina_atc(morta + corpo) is None and M._pagina_atc(viva[:20]) is None
          and falas == ["Learjet 6LJ, did you copy?", "Squawk 4076."])
    print("%-5s radio: le a janela do controle e as falas gravadas no voo" % ("OK" if ok else "FALHA"), pag)
    return ok


if __name__ == "__main__":
    elev_teste = PISTA[3]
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
        corre("AP cai na final e outra vez na arremetida, lento: religa (Guatemala)", "ARREMETIDA", cai=(1946, 1945)),
        corre("AP desligado duas vezes: devolve ao piloto", "CANCELADO", cai=(3646, 3400)),
        corre("pista 141 ft mais baixa que no arquivo (Cuiaba): toca longe e avisa", "PAROU",
              chao_real=1505, comp=9000),
        corre("cenario recarregado, pista de volta na altura certa: nao usa medida velha", "PAROU",
              lembra=True, toque=(150, 520)),
        corre("mais baixa e curta: arremete em vez de varar", "ARREMETIDA", chao_real=1505, comp=4500),
        corre("e na segunda tentativa pousa", "PAROU", chao_real=1505, comp=4500, lembra=True, toque=(150, 500)),
        corre("mar 235 ft abaixo antes da pista curta (Caracas): nao arremete a toa", "PAROU", antes=elev_teste - 235,
              comp=4500, toque=(150, 520)),
        corre("abriram o spoiler na final (Caracas): fecha, avisa e pousa", "PAROU", spo=PISTA[3] + 200,
              toque=(150, 520), aviso="aviso_spoiler"),
        corre("pista 60 ft mais alta que no arquivo: nao toca antes dela", "PAROU", chao_real=1706,
              comp=9000, toque=(50, 600)),
        corre("nivel do mar (Recife): arredonda no profundor", "PAROU", pista=RECIFE, alt=3000, v=117,
              toque=(250, 430), vs_toque=(-420, -60)),
        corre("idem, profundor 50% mais forte", "PAROU", pista=RECIFE, alt=3000, v=117, forca=0.9,
              toque=(250, 430), vs_toque=(-420, -60)),
        corre("idem, profundor 40% mais fraco", "PAROU", pista=RECIFE, alt=3000, v=117, forca=0.4,
              toque=(250, 430), vs_toque=(-420, -60)),
        corre("idem, nariz que cai o dobro", "PAROU", pista=RECIFE, alt=3000, v=117, solta=-1.8,
              toque=(250, 430), vs_toque=(-420, -60)),
        corre("idem, nariz que sobe sozinho", "PAROU", pista=RECIFE, alt=3000, v=117, solta=0.8,
              toque=(250, 430), vs_toque=(-420, -60)),
        corre_solo("taxi: do fim da pista ate a cabeceira", "ALINHADO", "taxiar", along=932, cross=0.5, proa=-4.5),
        corre_solo("taxi: ja virado pro lado da cabeceira", "ALINHADO", "taxiar", along=700, cross=-4, proa=175),
        corre_solo("taxi: na cabeceira, torto", "ALINHADO", "taxiar", along=30, cross=5, proa=-12),
        corre_solo("taxi: fora da pista, recusa", "erro", "taxiar", along=500, cross=60),
        corre_taxiway("taxiway: para a 1.400 m da 32 de Ottawa e livra pela D", "CHEGOU", "R 45.320362 -75.673607; D 45.320667 -75.672920; A 45.321293 -75.671509",
                      12, along=1400),
        corre_taxiway("taxiway: idem, leme 50% mais forte", "CHEGOU", "R 45.320362 -75.673607; D 45.320667 -75.672920; A 45.321293 -75.671509",
                      12, along=1400, resposta=1.5),
        corre_taxiway("taxiway: motor que demora 4 s pra baixar (Ottawa: 13 nos na curva, passou 10 m)", "CHEGOU",
                      "R 45.320362 -75.673607; D 45.320667 -75.672920; A 45.321293 -75.671509", 9, along=1247, vel=22, atraso=4.0),
        corre_taxiway("taxiway: idem, com 40% mais empuxo", "CHEGOU",
                      "R 45.320362 -75.673607; D 45.320667 -75.672920; A 45.321293 -75.671509", 9, along=1247, vel=22, atraso=4.0, empuxo=1.4),
        corre_taxiway("taxiway: idem, leme 50% mais fraco", "CHEGOU", "R 45.320362 -75.673607; D 45.320667 -75.672920; A 45.321293 -75.671509",
                      14, along=1400, resposta=0.5),
        corre_taxiway("taxiway: da A ate o ponto de espera da 32", "CHEGOU",
                      "A1 45.319366 -75.667824; A2 45.317730 -75.664688; E1 45.313519 -75.656479; E2 45.311756 -75.654724; "
                      "ESPERA 45.311497 -75.654984",
                      12, along=1740, cross=180, proa=180, vel=20),
        corre_taxiway("taxiway: Recife, sai pela L e volta pela M (curva de 127 graus: abriu 16 m)", "CHEGOU",
                      "L1 -8.133130 -34.921299; L2 -8.133557 -34.920647; L3 -8.134486 -34.919235; M1 -8.133613 -34.919537; M2 -8.131428 -34.920292",
                      10, along=1697, pista=RECIFE),
        corre_taxiway("taxiway: idem, leme 30% mais fraco", "CHEGOU",
                      "L1 -8.133130 -34.921299; L2 -8.133557 -34.920647; L3 -8.134486 -34.919235; M1 -8.133613 -34.919537; M2 -8.131428 -34.920292",
                      10, along=1697, pista=RECIFE, resposta=0.7),
        corre_taxiway("taxiway: Recife, da espera entra e alinha na 18 (abriu 15 m)", "CHEGOU",
                      "PISTA -8.115730 -34.927170; ALINHA -8.116655 -34.926856", 10, along=88, cross=-53, proa=140.5, vel=9, pista=RECIFE),
        corre_taxiway("taxiway: aviao parado 300 m a frente na M, sai aos 90 s (American Pacific 195)", "CHEGOU",
                      "M5 -8.116992 -34.925232; ESPERA -8.116149 -34.926525", 10, along=962, cross=-162, proa=180, pista=RECIFE,
                      outro=lambda t: (1 if t < 90 else 0, -8.12080, -34.92393)),
        corre_taxiway("taxiway: aviao mais devagar na frente", "CHEGOU",
                      "M5 -8.116992 -34.925232; ESPERA -8.116149 -34.926525", 10, along=962, cross=-162, proa=180, vel=19, pista=RECIFE,
                      outro=lambda t: (1 if t < 200 else 0, -8.12230 + 2.6e-5 * min(t, 190), -34.92342 - 0.88e-5 * min(t, 190))),
        corre_taxiway("taxiway: aviao sai do patio de lado e cruza a M na nossa frente (Ottawa)", "CHEGOU",
                      "M5 -8.116992 -34.925232; ESPERA -8.116149 -34.926525", 10, along=962, cross=-162, proa=180, pista=RECIFE,
                      outro=lambda t: (1, -8.12180, -34.92210 - 7.0e-5 * max(0, min(t - 10, 60)), 270, 15 if 10 < t < 70 else 0)),
        corre_taxiway("taxiway: aviao no patio, 70 m ao lado, nao para", "CHEGOU",
                      "M5 -8.116992 -34.925232; ESPERA -8.116149 -34.926525", 10, along=962, cross=-162, proa=180, pista=RECIFE,
                      outro=lambda t: (1, -8.12000, -34.92480)),
        corre_taxiway("taxiway: ponto atras do aviao, recusa", "erro", "R 45.320362 -75.673607; D 45.320667 -75.672920; A 45.321293 -75.671509", 0, along=2500),
        corre_rolagem("rolagem: tocou no eixo, nem usa o leme", cross=0.6, proa=-0.1, sem_leme=True),
        corre_rolagem("rolagem: 5 m fora, proa 3 graus", cross=5, proa=3),
        corre_rolagem("rolagem: idem, leme 50% mais forte", cross=5, proa=3, resposta=1.5),
        corre_rolagem("rolagem: idem, leme 50% mais fraco", cross=5, proa=3, resposta=0.5),
        corre_solo("taxi com leme 50% mais forte", "ALINHADO", "taxiar", along=932, resposta=1.5),
        corre_solo("decolagem torta, leme 50% mais forte", "NO AR", "decolar", along=100, cross=3, proa=3,
                   resposta=1.5, mais={"altitude_ft": 20000}),
        corre_solo("decolagem alinhada", "NO AR", "decolar", along=100, cross=-1, proa=-0.9,
                   mais={"altitude_ft": 20000, "proa_mag": 183}),
        corre_solo("decolagem 4 m fora, proa 4 graus", "NO AR", "decolar", along=100, cross=4, proa=4,
                   mais={"altitude_ft": 20000}),
        corre_solo("decolagem com compensador de aileron em -17% (Florianopolis)", "NO AR", "decolar", along=100,
                   trim_ail=-0.1728, mais={"altitude_ft": 20000}),
        corre_solo("decolagem com puxao forte pra esquerda que ninguem zerou", "NO AR", "decolar", along=100,
                   tomba=-30.0, mais={"altitude_ft": 20000}),
        corre_solo("decolagem com motor 2 fraco: nem sai", "ABORTADA", "decolar", along=100, motor2=0.8,
                   mais={"altitude_ft": 20000}),
        corre_solo("La Paz: ar ralo, acelera devagar e decola", "NO AR", "decolar", along=111, pista=LA_PAZ,
                   empuxo=0.6, mais={"altitude_ft": 30000}),
        corre_solo("La Paz com metade do que devia: aborta", "ABORTADA", "decolar", along=111, pista=LA_PAZ,
                   empuxo=0.3, mais={"altitude_ft": 30000}),
        corre_solo("decolagem desalinhada: recusa", "erro", "decolar", along=100, proa=15,
                   mais={"altitude_ft": 20000}),
        corre_rota("rota: vento de oeste de 25 kt", "FIM DA ROTA", 1.7, vento=(270, 25)),
        corre_rota("rota: idem em 16x", "FIM DA ROTA", 4, vento=(270, 25), taxa=16),
        corre_rota("rota: 60 kt de vento que o instrumento nao mostra", "FIM DA ROTA", 1.7, vento=(270, 60),
                   vento_lido=(0, 0)),
        corre_rota("rota: so curva acima de 10.000 ft", "FIM DA ROTA", 40, vento=(270, 25), acima=10000),
        corre_rota("rota: piloto gira a proa e assume", "PILOTO ASSUMIU", 0, mexe=True),
        corre_rota("rota: curva fechada nao leva a deriva do trecho antigo (Santiago)", "FIM DA ROTA", 6,
                   rota="A -35.6 -71.75; B -35.55 -69.0", vento=(270, 60), volta_max=5),
        corre_rota_teimosa(),
        corre_go_around(),
        *corre_quique(),
        *corre_relogio(),
        corre_perna(),
        corre_tanques(),
        corre_atc(),
        *(corre_mapa() + corre_taxi_mapa() + [corre_hold()] if TEM_MAPA else []),
        corre_frases(),
        *corre_radio(),
        *corre_acuse(),
        corre_copiloto(),
    ]
    if not TEM_MAPA:
        print("PULADOS os testes de taxi pelo mapa: faltam r5.csv, t5.csv e f5.csv em testes/mapa")
    print("%d de %d" % (sum(casos), len(casos)))
    sys.exit(0 if all(casos) else 1)
