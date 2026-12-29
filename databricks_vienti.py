"""Hae tarjouslentojen hinnat ulkona ja vie ne CSV-tiedostoon Databricksia varten.

Databricks serverlessista ei paase ulos internetiin (DNS-virhe 29.12.2026),
joten haku ajetaan GitHub Actionsissa ja tulos committoidaan repoon
tiedostoon data/tarjouslennot.csv. Databricks-notebook lukee CSV:n ja
kirjoittaa taulun workspace.default.tarjouslennot.

Haku: Kiwi-varahaku ensin, Ryanair-varahaku varalla. Google ohitetaan,
koska se palauttaa nykyisin tyhjan sovelluskuoren (ks. README).
Meno ja paluu haetaan yhdensuuntaisina erikseen ja halvimmat
julkaisukelpoiset summataan. Hinta on siis erillislippujen summa,
ei yhden menopaluulipun hinta.
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from pathlib import Path

from hae_lennot import hae_kiwi, hae_ryanair

# (IATA, nimi) Helsingista. Valittu kohteita, joihin on suoria tai
# yhden vaihdon yhteyksia ja jotka kiinnostavat tarjousviesteissa.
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

# (lahtopaiva, paluupaiva) kevat 2027, viikon matka.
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


def halvin_julkaisukelpoinen(tulokset: list[dict]) -> dict | None:
    kelpoiset = [t for t in tulokset if t.get("julkaisukelpoinen") is True]
    if not kelpoiset:
        return None
    return min(kelpoiset, key=lambda t: t["hinta"])


def hae_yhdensuuntainen(lahto: str, kohde: str, pvm: str) -> dict | None:
    """Halvin julkaisukelpoinen yhdensuuntainen lento tai None."""
    for haku in (hae_kiwi, hae_ryanair):
        try:
            tulos = halvin_julkaisukelpoinen(
                haku(lahto, kohde, pvm, max_stops=1)
            )
        except Exception:  # noqa: BLE001 - varahakuun siirtyminen
            continue
        if tulos is not None:
            return tulos
    return None


def muodosta_rivi(
    kohde_koodi: str,
    kohde_nimi: str,
    lahtopaiva: str,
    paluupaiva: str,
    meno: dict,
    paluu: dict,
) -> dict:
    """Yhdista meno- ja paluulento yhdeksi Databricks-riviksi."""
    linkki = meno.get("varauslinkki") or (
        "https://www.skyscanner.fi/liikennevalineet/lennot/"
        f"hel/{kohde_koodi.lower()}/"
        f"{lahtopaiva[2:].replace('-', '')}/"
        f"{paluupaiva[2:].replace('-', '')}/"
    )
    yhtiot = " + ".join(
        dict.fromkeys(
            x for x in (meno.get("lennot_yht"), paluu.get("lennot_yht")) if x
        )
    )
    lahteet = "/".join(
        dict.fromkeys(x for x in (meno.get("lahde"), paluu.get("lahde")) if x)
    )
    return {
        "kohde": f"{kohde_nimi} ({kohde_koodi})",
        "hinta": round(float(meno["hinta"]) + float(paluu["hinta"]), 2),
        "lahtopaiva": lahtopaiva,
        "paluupaiva": paluupaiva,
        "lentoyhtio_tai_lahde": f"{yhtiot} ({lahteet})",
        "linkki": linkki,
        "hakuaika": max(meno.get("haettu") or "", paluu.get("haettu") or ""),
        "on_esimerkkidata": "false",
        "vaihdot_meno": meno.get("vaihdot"),
        "vaihdot_paluu": paluu.get("vaihdot"),
        "hintatyyppi": "meno+paluu erillisliput",
    }


def hae_rivit(
    kohteet: list[tuple[str, str]] = KOHTEET,
    paivaparit: list[tuple[str, str]] = PAIVAPARIT,
    tauko_s: float = 2.0,
    loki=print,
) -> list[dict]:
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
                loki(
                    f"Ei tulosta: HEL-{koodi} {lahtopaiva} / {paluupaiva} "
                    f"(meno={'ok' if meno else 'puuttuu'}, "
                    f"paluu={'ok' if paluu else 'puuttuu'})"
                )
                continue
            rivi = muodosta_rivi(koodi, nimi, lahtopaiva, paluupaiva, meno, paluu)
            rivit.append(rivi)
            loki(f"{rivi['kohde']} {lahtopaiva}: {rivi['hinta']} EUR")
    return sorted(rivit, key=lambda r: r["hinta"])


def kirjoita_csv(rivit: list[dict], polku: Path) -> None:
    polku.parent.mkdir(parents=True, exist_ok=True)
    with polku.open("w", newline="", encoding="utf-8") as f:
        kirjoittaja = csv.DictWriter(f, fieldnames=SARAKKEET)
        kirjoittaja.writeheader()
        kirjoittaja.writerows(rivit)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--output",
        default="data/tarjouslennot.csv",
        help="CSV-tiedoston polku (oletus data/tarjouslennot.csv)",
    )
    ap.add_argument(
        "--kohteet",
        default="",
        help="Pilkuilla erotetut IATA-koodit, oletus kaikki",
    )
    ap.add_argument("--tauko", type=float, default=2.0, help="Tauko hakujen valissa (s)")
    a = ap.parse_args()

    kohteet = KOHTEET
    if a.kohteet:
        valitut = {k.strip().upper() for k in a.kohteet.split(",") if k.strip()}
        kohteet = [(k, n) for k, n in KOHTEET if k in valitut]
        if not kohteet:
            print("Virhe: yhtaan tunnettua kohdetta ei valittu.", file=sys.stderr)
            return 1

    rivit = hae_rivit(kohteet=kohteet, tauko_s=a.tauko)
    if not rivit:
        print("Virhe: yhtaan rivia ei saatu, CSV:ta ei kirjoiteta.", file=sys.stderr)
        return 1
    kirjoita_csv(rivit, Path(a.output))
    print(f"Kirjoitettu {len(rivit)} rivia tiedostoon {a.output}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
