"""Hae tarjouslentojen hinnat ulkona ja vie ne CSV-tiedostoon Databricksia varten.

Databricks serverlessista ei paase ulos internetiin (DNS-virhe 29.12.2026),
joten haku ajetaan GitHub Actionsissa ja tulos committoidaan repoon
tiedostoon data/tarjouslennot.csv. Databricks-notebook lukee CSV:n ja
kirjoittaa taulun workspace.default.tarjouslennot.

Lahteet (testattu 29.12.2026):
- Skiplagged MCP (mcp.skiplagged.com/mcp, ei tunnuksia):
  sk_destinations_anywhere tasmallisilla paivapareilla, noin 40-47 kohdetta
  per haku. Hinnat ovat USD:sta muunnettuja arvioita.
- DepartGuru Helsinki RSS: noin 72 rivia, joista meno-paluut otetaan.
  Kayttoehdot sallivat ohjelmallisen kayton, kun lahde ja alkuperainen
  linkki sailyvat.
- FlyCheapClub Helsinki RSS: noin 18 hinnanlaskurivia, meno-paluu.
- whentofly HTTP API (whentofly.io/search, ei avainta): anywhere-haku
  paivaikkunassa, hinnat valimuistista (cached indicators), book_url
  sailytetaan muuttamattomana kaytto ehtojen mukaisesti.
- Ryanair farfnd: yhdensuuntaiset hinnat valituille kohteille ja
  paivapareille, meno ja paluu summataan erillislippuina.

Ei kaytossa: Kiwi MCP aikakatkaisee, Piratefly antaa vain hintahistoriaa
ilman meno-paluuriveja. Vain Pythonin standardikirjasto.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path

KOHTEET = [
    ("BCN", "Barcelona"),
    ("ALC", "Alicante"),
    ("STN", "Lontoo Stansted"),
    ("WMI", "Varsova Modlin"),
    ("DUB", "Dublin"),
    ("PRG", "Praha"),
    ("VIE", "Wien"),
    ("BGY", "Milano Bergamo"),
    ("LIS", "Lissabon"),
    ("ATH", "Ateena"),
    ("FCO", "Rooma"),
    ("CPH", "Kööpenhamina"),
]

PAIVAPARIT = [
    ("2027-02-10", "2027-02-17"),
    ("2027-03-10", "2027-03-17"),
]

SARAKKEET = [
    "kohde",
    "hinta",
    "lahtopaiva",
    "paluupaiva",
    "lentoyhtio_tai_lahde",
    "linkki",
    "hakuaika",
    "on_esimerkkidata",
    "vaihdot_meno",
    "vaihdot_paluu",
    "hintatyyppi",
]

UA = {"User-Agent": "flights_muse/1.0 (tarjouslentojen haku)"}


def nyt_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def hae_url(url: str, timeout: int = 60) -> bytes:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def rivi(kohde, hinta, lahto, paluu, lahde, linkki, hakuaika,
         vaihdot_meno="", vaihdot_paluu="", hintatyyppi="meno-paluu"):
    return {
        "kohde": kohde,
        "hinta": round(float(hinta), 2),
        "lahtopaiva": lahto,
        "paluupaiva": paluu,
        "lentoyhtio_tai_lahde": lahde,
        "linkki": linkki,
        "hakuaika": hakuaika,
        "on_esimerkkidata": "false",
        "vaihdot_meno": vaihdot_meno,
        "vaihdot_paluu": vaihdot_paluu,
        "hintatyyppi": hintatyyppi,
    }


# --- Ryanair (vanha putki, nyt omavarainen) ---

def halvin_julkaisukelpoinen(tulokset: list[dict]) -> dict | None:
    kelpoiset = [t for t in tulokset if t.get("julkaisukelpoinen") is True]
    if not kelpoiset:
        return None
    return min(kelpoiset, key=lambda t: t["hinta"])


def hae_ryanair(lahto: str, kohde: str, pvm: str) -> list[dict]:
    kuukausi = pvm[:8] + "01"
    url = (
        f"https://www.ryanair.com/api/farfnd/v4/oneWayFares/{lahto}/{kohde}"
        f"/cheapestPerDay?outboundMonthOfDate={kuukausi}&currency=EUR"
    )
    data = json.loads(hae_url(url, timeout=30))
    tulokset = []
    for fare in data.get("outbound", {}).get("fares", []):
        if fare.get("day") != pvm or fare.get("soldOut") or fare.get("unavailable"):
            continue
        hinta = (fare.get("price") or {}).get("value")
        if hinta is None:
            continue
        tulokset.append({
            "hinta": float(hinta),
            "valuutta": "EUR",
            "lennot_yht": "Ryanair",
            "lahde": "ryanair",
            "haettu": nyt_iso(),
            "vaihdot": 0,
            "varauslinkki": None,
            "julkaisukelpoinen": True,
        })
    return tulokset


def hae_yhdensuuntainen(lahto: str, kohde: str, pvm: str) -> dict | None:
    try:
        return halvin_julkaisukelpoinen(hae_ryanair(lahto, kohde, pvm))
    except Exception:  # noqa: BLE001
        return None


def muodosta_rivi(kohde_koodi, kohde_nimi, lahtopaiva, paluupaiva, meno, paluu):
    linkki = meno.get("varauslinkki") or (
        "https://www.skyscanner.fi/liikennevalineet/lennot/"
        f"hel/{kohde_koodi.lower()}/"
        f"{lahtopaiva[2:].replace('-', '')}/"
        f"{paluupaiva[2:].replace('-', '')}/"
    )
    yhtiot = " + ".join(dict.fromkeys(
        x for x in (meno.get("lennot_yht"), paluu.get("lennot_yht")) if x))
    lahteet = "/".join(dict.fromkeys(
        x for x in (meno.get("lahde"), paluu.get("lahde")) if x))
    return rivi(
        f"{kohde_nimi} ({kohde_koodi})",
        float(meno["hinta"]) + float(paluu["hinta"]),
        lahtopaiva, paluupaiva,
        f"{yhtiot} ({lahteet})", linkki,
        max(meno.get("haettu") or "", paluu.get("haettu") or ""),
        meno.get("vaihdot"), paluu.get("vaihdot"),
        "meno+paluu erillisliput",
    )


def hae_rivit(kohteet=KOHTEET, paivaparit=PAIVAPARIT, tauko_s=2.0, loki=print):
    rivit = []
    for koodi, nimi in kohteet:
        for lahtopaiva, paluupaiva in paivaparit:
            meno = hae_yhdensuuntainen("HEL", koodi, lahtopaiva)
            if tauko_s:
                time.sleep(tauko_s)
            paluu = hae_yhdensuuntainen(koodi, "HEL", paluupaiva)
            if tauko_s:
                time.sleep(tauko_s)
            if meno is None or paluu is None:
                loki(f"Ei tulosta: HEL-{koodi} {lahtopaiva} / {paluupaiva}")
                continue
            r = muodosta_rivi(koodi, nimi, lahtopaiva, paluupaiva, meno, paluu)
            rivit.append(r)
            loki(f"{r['kohde']} {lahtopaiva}: {r['hinta']} EUR")
    return sorted(rivit, key=lambda x: x["hinta"])


# --- Skiplagged MCP ---

def parse_skiplagged(teksti: str, lahto: str, paluu: str, hakuaika: str) -> list[dict]:
    rivit = []
    kaava = re.compile(
        r"\|\s*\*\*(.+?)\*\*\s*\(([A-Z]{3})\)\s*\|[^|]*\|\s*([^|]*?)\s*\|"
        r"\s*€([\d.,]+)\s*\|\s*\[See flight\]\((https://[^)]+)\)"
    )
    for nimi, koodi, tyyppi, hinta, linkki in kaava.findall(teksti):
        rivit.append(rivi(
            f"{nimi.strip()} ({koodi})",
            hinta.replace(",", ""),
            lahto, paluu,
            f"Skiplagged ({tyyppi.strip()})",
            linkki, hakuaika,
            hintatyyppi="meno-paluu, arvio USD-muunnoksesta",
        ))
    return rivit


def hae_skiplagged(paivaparit=PAIVAPARIT, loki=print) -> list[dict]:
    rivit = []
    for lahto, paluu in paivaparit:
        payload = {
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "sk_destinations_anywhere", "arguments": {
                "from": "HEL", "depart": lahto, "return": paluu,
                "currency": "EUR"}},
        }
        req = urllib.request.Request(
            "https://mcp.skiplagged.com/mcp",
            data=json.dumps(payload).encode(),
            headers={**UA, "Content-Type": "application/json",
                     "Accept": "application/json, text/event-stream"})
        with urllib.request.urlopen(req, timeout=90) as resp:
            teksti = resp.read().decode("utf-8", "replace")
        sisalto = ""
        for line in teksti.splitlines():
            if line.startswith("data:"):
                data = json.loads(line[5:])
                for osa in data.get("result", {}).get("content", []):
                    sisalto += osa.get("text", "")
        uudet = parse_skiplagged(sisalto, lahto, paluu, nyt_iso())
        loki(f"Skiplagged {lahto}: {len(uudet)} rivia")
        rivit.extend(uudet)
    return rivit


# --- RSS-lahteet ---

def _rss_items(xml_bytes: bytes):
    return ET.fromstring(xml_bytes).findall(".//item")


def parse_flycheap(xml_bytes: bytes, hakuaika: str) -> list[dict]:
    rivit = []
    for item in _rss_items(xml_bytes):
        otsikko = item.findtext("title") or ""
        linkki = item.findtext("link") or ""
        m = re.search(r"HEL-([A-Z]{3})-roundtrip-(\d{4}-\d{2}-\d{2})-(\d{4}-\d{2}-\d{2})", linkki)
        h = re.search(r"€([\d,]+) round trip", otsikko)
        nimi = re.search(r"Helsinki → (.+?) ·", otsikko)
        if not (m and h and nimi):
            continue
        rivit.append(rivi(
            f"{nimi.group(1).strip()} ({m.group(1)})",
            h.group(1).replace(",", ""),
            m.group(2), m.group(3),
            "FlyCheapClub", linkki, hakuaika,
            hintatyyppi="meno-paluu, hinnanlasku",
        ))
    return rivit


def _paiva_vuosi(paiva: int, kuukausi: int, julkaistu: date) -> str:
    vuosi = julkaistu.year
    if date(vuosi, kuukausi, paiva) < julkaistu:
        vuosi += 1
    return f"{vuosi:04d}-{kuukausi:02d}-{paiva:02d}"


def parse_departguru(xml_bytes: bytes, hakuaika: str) -> list[dict]:
    rivit = []
    for item in _rss_items(xml_bytes):
        otsikko = item.findtext("title") or ""
        linkki = item.findtext("link") or ""
        kuvaus = item.findtext("description") or ""
        if not otsikko.startswith("Helsinki →") or "meno-paluu" not in otsikko:
            continue
        h = re.search(r"meno-paluu ([\d\s.,]+) €", otsikko)
        nimi = re.search(r"Helsinki → (.+?) meno-paluu", otsikko)
        koodi = re.search(r"-hel-([a-z]{3})-", linkki)
        paivat = re.search(r"Meno (\d{1,2})\.(\d{1,2})\., paluu (\d{1,2})\.(\d{1,2})\.", kuvaus)
        if not (h and nimi and paivat):
            continue
        try:
            julkaistu = parsedate_to_datetime(item.findtext("pubDate")).date()
        except Exception:  # noqa: BLE001
            julkaistu = date.today()
        yhtio = kuvaus.split(",")[0].strip() if kuvaus else ""
        rivit.append(rivi(
            f"{nimi.group(1).strip()} ({koodi.group(1).upper()})" if koodi
            else nimi.group(1).strip(),
            h.group(1).replace("\xa0", "").replace(" ", "").replace(".", "").replace(",", "."),
            _paiva_vuosi(int(paivat.group(1)), int(paivat.group(2)), julkaistu),
            _paiva_vuosi(int(paivat.group(3)), int(paivat.group(4)), julkaistu),
            f"{yhtio} (DepartGuru)" if yhtio else "DepartGuru",
            linkki, hakuaika,
            hintatyyppi="meno-paluu, tarjoussyote",
        ))
    return rivit


# --- whentofly ---

def parse_whentofly(data: dict, hakuaika: str) -> list[dict]:
    rivit = []
    for x in data.get("results", []):
        if x.get("currency") != "EUR" or x.get("price") is None:
            continue
        rivit.append(rivi(
            f"{x.get('city')} ({x.get('destination')})",
            x["price"],
            x.get("depart_date") or "",
            x.get("return_date") or "",
            f"{x.get('airline_name') or ''} (whentofly)".strip(),
            x.get("book_url") or "",
            hakuaika,
            x.get("transfers", ""), x.get("return_transfers", ""),
            f"meno-paluu, {x.get('freshness') or 'whentofly'}",
        ))
    return rivit


def hae_whentofly(loki=print) -> list[dict]:
    params = urllib.parse.urlencode({
        "from": "HEL", "to": "anywhere",
        "earliest": "2027-02-01", "latest": "2027-03-31",
        "min_days": 3, "max_days": 10, "top_n": 12,
        "currency": "EUR", "ch": "out-flights-muse",
    })
    data = json.loads(hae_url(f"https://whentofly.io/search?{params}", timeout=90))
    rivit = parse_whentofly(data, nyt_iso())
    loki(f"whentofly: {len(rivit)} rivia")
    return rivit


def hae_kaikki_rivit(loki=print) -> list[dict]:
    lahdehaut = [
        ("Skiplagged", lambda: hae_skiplagged(loki=loki)),
        ("DepartGuru", lambda: parse_departguru(
            hae_url("https://departguru.com/fi/feed/helsinki.xml"), nyt_iso())),
        ("FlyCheapClub", lambda: parse_flycheap(
            hae_url("https://flycheapclub.com/helsinki/rss.xml"), nyt_iso())),
        ("whentofly", lambda: hae_whentofly(loki=loki)),
        ("Ryanair", lambda: hae_rivit(tauko_s=1.0, loki=loki)),
    ]
    rivit = []
    for nimi, haku in lahdehaut:
        try:
            uudet = haku()
            loki(f"{nimi}: {len(uudet)} rivia yhteensa")
            rivit.extend(uudet)
        except Exception as e:  # noqa: BLE001 - yksi lahde ei kaada putkea
            loki(f"{nimi} epaonnistui: {e}")
    return sorted(rivit, key=lambda x: x["hinta"])


def kirjoita_csv(rivit: list[dict], polku: Path) -> None:
    polku.parent.mkdir(parents=True, exist_ok=True)
    with polku.open("w", newline="", encoding="utf-8") as f:
        kirjoittaja = csv.DictWriter(f, fieldnames=SARAKKEET)
        kirjoittaja.writeheader()
        kirjoittaja.writerows(rivit)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--output", default="data/tarjouslennot.csv")
    ap.add_argument("--kohteet", default="",
                    help="Pilkuilla erotetut IATA-koodit, vain Ryanair-haku")
    ap.add_argument("--tauko", type=float, default=1.0)
    a = ap.parse_args()

    if a.kohteet:
        valitut = {k.strip().upper() for k in a.kohteet.split(",") if k.strip()}
        kohteet = [(k, n) for k, n in KOHTEET if k in valitut]
        if not kohteet:
            print("Virhe: yhtaan tunnettua kohdetta ei valittu.", file=sys.stderr)
            return 1
        rivit = hae_rivit(kohteet=kohteet, tauko_s=a.tauko)
    else:
        rivit = hae_kaikki_rivit()
    if not rivit:
        print("Virhe: yhtaan rivia ei saatu, CSV:ta ei kirjoiteta.", file=sys.stderr)
        return 1
    kirjoita_csv(rivit, Path(a.output))
    print(f"Kirjoitettu {len(rivit)} rivia tiedostoon {a.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
