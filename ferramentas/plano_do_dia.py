"""Um plano de voo (.PLN) so, com todas as pernas do dia e os pontos de cada uma no meio.

python plano_do_dia.py r5.csv saida.PLN SLLP "SPIM/15:MAR1 -12.55 -77.25;MAR2 -11.82 -77.52" SBRB SBPV

O primeiro e a partida; cada seguinte e ICAO, com /pista e :pontos opcionais. Sem pista, escolhe a
mais alinhada com a chegada. Antes de cada pouso entra sozinho o ponto F+ICAO, 17 nm na final.
r5.csv sai do MakeRunways.

Com IFR:29000 no lugar do primeiro argumento extra (antes da partida), faz um plano IFR direto nesse
nivel, sem pontos no meio: python plano_do_dia.py r5.csv saida.PLN IFR:29000 LPPT GMME"""
import csv
import math
import sys

RAIO = 3440.065


def dist_rumo(a, b):
    p1, p2, dl = math.radians(a[0]), math.radians(b[0]), math.radians(b[1] - a[1])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    y, x = math.sin(dl) * math.cos(p2), math.cos(p1) * math.sin(p2) - math.sin(p1) * math.cos(p2) * math.cos(dl)
    return 2 * RAIO * math.asin(h ** 0.5), math.degrees(math.atan2(y, x)) % 360


def ponto(a, rumo, nm):
    p, r, d = math.radians(a[0]), math.radians(rumo), nm / RAIO
    q = math.asin(math.sin(p) * math.cos(d) + math.cos(p) * math.sin(d) * math.cos(r))
    dl = math.atan2(math.sin(r) * math.sin(d) * math.cos(p), math.cos(d) - math.sin(p) * math.sin(q))
    return math.degrees(q), (a[1] + math.degrees(dl) + 540) % 360 - 180


def grau(v, pos, neg):
    m = round(abs(v) * 60, 2)
    return "%s%d* %.2f'" % (pos if v >= 0 else neg, m // 60, m % 60)


def coord(p, alt):
    return "%s, %s, %+010.2f" % (grau(p[0], "N", "S"), grau(p[1], "E", "W"), alt)


def pistas(arquivo):
    r = {}
    for x in csv.reader(open(arquivo, errors="replace")):
        try:
            r.setdefault(x[0], []).append(dict(num=int(x[1]) // 10, lat=float(x[2]), lon=float(x[3]), alt=float(x[4]),
                                               rumo=(float(x[5]) + float(x[9])) % 360, comp=int(x[6]), ils=x[7],
                                               centro=(float(x[10]), float(x[11]))))
        except (ValueError, IndexError):
            pass
    return r


def monta(P, partida, resto):
    lista = [(partida, "A", P[partida][0]["centro"], P[partida][0]["alt"])]
    pernas, aqui = [], P[partida][0]["centro"]
    for item in resto:
        cab, _, pts = item.partition(":")
        icao, _, num = cab.partition("/")
        meio = []
        for t in filter(None, (t.strip() for t in pts.split(";"))):
            n, la, lo = t.split()
            meio.append((n, "U", (float(la), float(lo)), 0))
        antes = meio[-1][2] if meio else aqui
        chega = dist_rumo(antes, P[icao][0]["centro"])[1]
        op = [p for p in P[icao] if not num or p["num"] == int(num)]
        maior = max(p["comp"] for p in op)
        p = min((p for p in op if p["comp"] > 0.8 * maior),
                key=lambda p: abs((p["rumo"] - chega + 180) % 360 - 180) - (15 if p["ils"] != "0" else 0))
        cb = (p["lat"], p["lon"])
        meio.append(("F" + icao, "U", ponto(cb, p["rumo"] + 180, 17), 0))
        tudo = [aqui] + [m[2] for m in meio] + [cb]
        nm = sum(dist_rumo(a, b)[0] for a, b in zip(tudo, tudo[1:]))
        pernas.append((lista[-1][0], icao, p, nm))
        lista += meio + [(icao, "A", p["centro"], p["alt"])]
        aqui = p["centro"]
    return lista, pernas


def texto(lista, titulo, nivel=30000, tipo="VFR"):
    d, c = lista[0], lista[-1]
    L = ["[flightplan]", "AppVersion=9.1.40901", "title=" + titulo, "description=%s, %s" % (d[0], c[0]), "type=" + tipo,
         "routetype=0", "cruising_altitude=%d" % nivel, "departure_id=%s, %s" % (d[0], coord(d[2], d[3])),
         "destination_id=%s, %s" % (c[0], coord(c[2], c[3])), "departure_name=" + d[0], "destination_name=" + c[0]]
    for i, (n, t, p, alt) in enumerate(lista):
        L.append("waypoint.%d=, %s, , %s, %s, %s, " % (i, n, n, t, coord(p, alt)))
    return "\r\n".join(L) + "\r\n"


if __name__ == "__main__":
    arq, saida, *resto = sys.argv[1:]
    ifr = resto.pop(0)[4:] if resto[0].startswith("IFR:") else None
    partida, resto = resto[0], resto[1:]
    lista, pernas = monta(pistas(arq), partida, resto)
    if ifr:                      # no IFR quem leva ate a final e o controle
        lista = [x for x in lista if x[1] == "A"]
    open(saida, "w", newline="").write(texto(lista, "%s to %s" % (partida, lista[-1][0]), int(ifr or 30000), "IFR" if ifr else "VFR"))
    for de, para, p, nm in pernas:
        print("%s-%s pista %02d (%.0f verdadeiro, %d ft, ILS %s, elev %d): %d nm, ~%d min, %d gal com 10%% + 100" % (
            de, para, p["num"], p["rumo"], p["comp"], p["ils"], p["alt"], nm, (nm - 60) / 7.15 + 25, (35 + .37 * nm) * 1.1 + 100))
