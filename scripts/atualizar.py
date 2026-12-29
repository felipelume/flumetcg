"""Atualiza catalogo.json a partir da planilha (estoque) e do Scryfall (preços do TCGPlayer).

Uso:
  python3 scripts/atualizar.py            # só estoque, lido da planilha
  python3 scripts/atualizar.py --precos   # estoque + preços + cotação do dólar

A planilha vem da variável de ambiente PLANILHA_ID (segredo do GitHub).
Linhas com "emprestado" ou "reservado" em Observações ficam fora do site.
"""
import argparse, csv, datetime, io, json, os, re, sys, time, unicodedata, urllib.error, urllib.request

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CATALOGO = os.path.join(RAIZ, "catalogo.json")
CONHECIDAS = os.path.join(RAIZ, "scripts", "cartas_conhecidas.json")
GID_CATALOGO = "2066445771"
QUEDA_MAXIMA = 0.30  # aborta se o estoque encolher mais que isso de uma vez
BRT = datetime.timezone(datetime.timedelta(hours=-3))


def baixar(url, corpo=None, tentativas=4):
    cab = {"User-Agent": "flumetcg-catalogo/1.0", "Accept": "application/json;q=0.9,*/*;q=0.8"}
    if corpo is not None:
        corpo = json.dumps(corpo).encode()
        cab["Content-Type"] = "application/json"
    for i in range(tentativas):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=corpo, headers=cab), timeout=60) as r:
                return r.read().decode("utf-8")
        except (urllib.error.URLError, TimeoutError) as e:
            cod = getattr(e, "code", None)
            if i == tentativas - 1 or (cod and cod != 429 and cod < 500):
                # não mostra a URL: ela contém o endereço da planilha
                raise SystemExit("Falha ao baixar dados (HTTP %s)" % (cod or "sem resposta"))
            espera = 65 if cod == 429 else 5 * (i + 1)
            print("%s: HTTP %s; tento de novo em %d s" % (url.split("/")[2], cod or "sem resposta", espera), flush=True)
            time.sleep(espera)


def scryfall(ids):
    achadas = []
    for i in range(0, len(ids), 75):
        achadas += json.loads(baixar("https://api.scryfall.com/cards/collection", {"identifiers": ids[i:i + 75]}))["data"]
        time.sleep(0.6)  # limite do Scryfall para este endereço: 2 por segundo
    return achadas


def norm(s):
    s = unicodedata.normalize("NFD", s or "")
    return re.sub(r"[^a-z0-9]", "", "".join(c for c in s if not unicodedata.combining(c)).lower())


def tipo(tl):
    t = tl.split(" // ")[0]
    if "Token" in t or "Emblem" in t:
        return ""
    if "Land" in t: return "Terreno"
    if "Planeswalker" in t: return "Planeswalker"
    if "Battle" in t: return "Batalha"
    if "Creature" in t: return "Criatura Lendária" if "Legendary" in t else "Criatura"
    if "Instant" in t: return "Mágica Instantânea"
    if "Sorcery" in t: return "Feitiço"
    if "Artifact" in t: return "Artefato"
    if "Enchantment" in t: return "Encantamento"
    return ""


def preco(d, foil):
    p = d.get("prices") or {}
    usd, fo, et = (float(p[k]) if p.get(k) else None for k in ("usd", "usd_foil", "usd_etched"))
    return next((x for x in ((fo, et, usd) if foil else (usd, fo, et)) if x is not None), None)


def carta_nova(d, qtd, nome, sigla, numero, foil, idioma, hoje):
    face = (d.get("card_faces") or [{}])[0]
    tl = d.get("type_line") or face.get("type_line") or ""
    cores = d["colors"] if d.get("colors") is not None else face.get("colors") or []
    ct = tipo(tl)
    return {
        "id": d["id"], "q": qtd, "n": nome if nome and norm(nome) != norm(d["name"]) and norm(nome) != norm(d["name"].split(" // ")[0]) else "",
        "e": d["name"], "s": sigla, "c": numero, "f": foil,
        "r": d["rarity"][0] if d["rarity"][0] in "curm" and d["rarity"] in ("common", "uncommon", "rare", "mythic") else "m",
        "co": "C" if ct == "Terreno" else "M" if len(cores) > 1 else cores[0] if cores else "C",
        "ct": ct, "mv": int(d.get("cmc") or 0), "tl": tl, "p": preco(d, foil), "t": d.get("tcgplayer_id"),
        "lg": idioma, "tk": int("Token" in tl or "Emblem" in tl or tl.strip() in ("Card", "Card // Card")),
        "ek": d.get("edhrec_rank"), "ad": hoje,
    }


def ler_planilha(texto):
    linhas = list(csv.reader(io.StringIO(texto)))
    cab = [c.strip().lower() for c in linhas[0]]
    if cab[0] != "quantidade" or cab[2] != "coleção" or cab[3] != "número":
        raise SystemExit("O cabeçalho da aba Catálogo mudou; nada foi alterado.")
    c_foil, c_obs = cab.index("foil"), cab.index("observações")
    c_lang = cab.index("idioma") if "idioma" in cab else None
    estoque = {}
    fora = 0
    for l in linhas[1:]:
        l += [""] * (len(cab) - len(l))
        try:
            q = int(float(l[0].replace(",", ".")))
        except ValueError:
            continue
        sigla, num = l[2].strip().upper(), l[3].strip()
        if q <= 0 or not sigla or not num:
            continue
        if re.search(r"emprestad|reservad", l[c_obs], re.I):
            fora += 1
            continue
        foil = int(l[c_foil].strip().lower() in ("sim", "foil", "yes"))
        bruto = l[c_lang].lower() if c_lang is not None else ""
        lang = ("en" if re.search(r"en|ing", bruto) else "") + ("pt" if "p" in bruto else "")
        x = estoque.setdefault("%s|%s|%d" % (sigla, num, foil), {"q": 0, "nome": l[1].strip(), "lg": ""})
        x["q"] += q
        x["lg"] = x["lg"] or lang
    return estoque, fora


def chave(c):
    return "%s|%s|%d" % (c["s"], c["c"], c["f"])


def gravar(caminho, obj, indent=None):
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"), indent=indent)
        f.write("\n")


COTACOES = [
    ("https://economia.awesomeapi.com.br/json/last/USD-BRL", lambda d: d["USDBRL"]["bid"]),
    ("https://open.er-api.com/v6/latest/USD", lambda d: d["rates"]["BRL"]),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--precos", action="store_true")
    ap.add_argument("--csv", help="arquivo CSV local, para testes")
    ap.add_argument("--forcar", action="store_true", help="aceita uma queda grande de estoque")
    a = ap.parse_args()

    antes = open(CATALOGO, encoding="utf-8").read()
    cat = json.loads(antes)
    memoria = json.load(open(CONHECIDAS, encoding="utf-8"))
    agora = datetime.datetime.now(BRT)
    hoje = agora.date().isoformat()
    atuais = {chave(c): c for c in cat["cartas"]}

    if a.csv:
        texto = open(a.csv, encoding="utf-8").read()
    else:
        pid = os.environ.get("PLANILHA_ID", "").strip()
        if not re.fullmatch(r"[\w-]{20,}", pid):
            raise SystemExit("Falta o segredo PLANILHA_ID.")
        texto = baixar("https://docs.google.com/spreadsheets/d/%s/export?format=csv&gid=%s" % (pid, GID_CATALOGO))
        if not texto.lstrip('"').startswith("Quantidade"):
            raise SystemExit("A planilha não abriu por link; confira o compartilhamento.")

    estoque, fora = ler_planilha(texto)
    tot_a, tot_n = sum(c["q"] for c in atuais.values()), sum(x["q"] for x in estoque.values())
    if tot_n < tot_a * (1 - QUEDA_MAXIMA) and not a.forcar:
        raise SystemExit("Estoque cairia de %d para %d cópias; parei por segurança." % (tot_a, tot_n))

    cartas, novas = [], []
    for k, x in estoque.items():
        if k in atuais:
            c = atuais[k]
            c["q"] = x["q"]
            c["lg"] = x["lg"] or c["lg"]
            cartas.append(c)
        else:
            novas.append(k)

    nao_achadas = []
    if novas:
        ids = []
        for k in novas:
            s, num, _ = k.split("|")
            ids.append({"id": memoria[k]["id"]} if k in memoria else {"set": s.lower(), "collector_number": num})
        dados = scryfall(ids)
        por_id = {d["id"]: d for d in dados}
        por_num = {(d["set"].upper(), d["collector_number"]): d for d in dados}
        for k in novas:
            s, num, f = k.split("|")
            m = memoria.get(k, {})
            d = por_id.get(m["id"]) if m else por_num.get((s, num))
            if not d:
                nao_achadas.append("%s %s" % (s, num))
                continue
            x = estoque[k]
            c = carta_nova(d, x["q"], x["nome"], s, num, int(f), x["lg"] or m.get("lg", ""), m.get("ad") or hoje)
            if m:
                c["n"] = m.get("n", "")
            cartas.append(c)
            cat["sets"].setdefault(s, {"n": d["set_name"], "i": ""})

    faltam_icones = any(not v["i"] for v in cat["sets"].values())
    if a.precos or faltam_icones:
        for s in json.loads(baixar("https://api.scryfall.com/sets"))["data"]:
            if s["code"].upper() in cat["sets"]:
                cat["sets"][s["code"].upper()]["i"] = s["icon_svg_uri"].split("?")[0].rsplit("/", 1)[-1][:-4]

    if a.precos:
        dados = {d["id"]: d for d in scryfall([{"id": i} for i in dict.fromkeys(c["id"] for c in cartas)])}
        for c in cartas:
            d = dados.get(c["id"])
            if d:
                p = preco(d, c["f"])
                c["p"] = p if p is not None else c["p"]
                c["ek"] = d.get("edhrec_rank")
        for url, ler in COTACOES:
            try:
                v = float(ler(json.loads(baixar(url, tentativas=1))))
            except (SystemExit, KeyError, ValueError):
                continue
            if 2 < v < 20:
                cat["cambio"] = round(v, 4)
                break
        else:
            print("::warning::Cotação indisponível; mantive a anterior.")
        cat["precos_em"] = agora.isoformat(timespec="minutes")

    ordem = {k: i for i, k in enumerate(estoque)}
    cartas.sort(key=lambda c: ordem[chave(c)])
    cat["cartas"] = cartas
    usados = {c["s"] for c in cartas}
    cat["sets"] = {s: v for s, v in sorted(cat["sets"].items()) if s in usados}
    for c in cartas:
        memoria[chave(c)] = {"id": c["id"], "lg": c["lg"], "n": c["n"], "ad": c["ad"]}

    gravar(CATALOGO, cat)
    gravar(CONHECIDAS, memoria)
    saiu = len(set(atuais) - {chave(c) for c in cartas})
    print("%d cartas, %d cópias | novas: %d | saíram: %d | fora do site: %d | preços: %s" % (
        len(cartas), sum(c["q"] for c in cartas), len(novas) - len(nao_achadas), saiu, fora, "sim" if a.precos else "não"))
    if nao_achadas:
        print("::warning::Não achei no Scryfall (confira coleção e número): " + ", ".join(nao_achadas[:30]))


if __name__ == "__main__":
    main()
