import csv
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import databricks_vienti as dv


def tulos(hinta, **kw):
    pohja = {
        "hinta": hinta,
        "valuutta": "EUR",
        "lennot_yht": "Ryanair",
        "lahde": "ryanair",
        "haettu": "2026-12-29T17:00:00Z",
        "vaihdot": 0,
        "varauslinkki": None,
        "julkaisukelpoinen": True,
    }
    pohja.update(kw)
    return pohja


class TestDatabricksVienti(unittest.TestCase):
    def test_halvin_julkaisukelpoinen_ohittaa_kelvottoman(self):
        tulokset = [
            tulos(10, julkaisukelpoinen=False),
            tulos(50),
            tulos(40),
        ]
        self.assertEqual(dv.halvin_julkaisukelpoinen(tulokset)["hinta"], 40)

    def test_halvin_none_jos_ei_kelpoisia(self):
        self.assertIsNone(
            dv.halvin_julkaisukelpoinen([tulos(10, julkaisukelpoinen=False)])
        )
        self.assertIsNone(dv.halvin_julkaisukelpoinen([]))

    def test_muodosta_rivi_summaa_hinnat(self):
        meno = tulos(22.88, haettu="2026-12-29T17:00:00Z")
        paluu = tulos(30.0, lennot_yht="Wizz Air", lahde="kiwi",
                      haettu="2026-12-29T17:01:00Z", vaihdot=1)
        rivi = dv.muodosta_rivi("STN", "Lontoo Stansted",
                                "2027-02-10", "2027-02-17", meno, paluu)
        self.assertEqual(rivi["kohde"], "Lontoo Stansted (STN)")
        self.assertEqual(rivi["hinta"], 52.88)
        self.assertEqual(rivi["on_esimerkkidata"], "false")
        self.assertEqual(rivi["hakuaika"], "2026-12-29T17:01:00Z")
        self.assertIn("Ryanair + Wizz Air", rivi["lentoyhtio_tai_lahde"])
        self.assertIn("hel/stn/270210/270217", rivi["linkki"])

    def test_hae_rivit_ohittaa_puuttuvan_suunnan(self):
        def fake(lahto, kohde, pvm):
            if lahto == "HEL":
                return tulos(50)
            return None

        with mock.patch.object(dv, "hae_yhdensuuntainen", side_effect=fake):
            rivit = dv.hae_rivit(
                kohteet=[("BCN", "Barcelona")],
                paivaparit=[("2027-02-10", "2027-02-17")],
                tauko_s=0,
                loki=lambda *a: None,
            )
        self.assertEqual(rivit, [])

    def test_kirjoita_csv(self):
        rivi = dv.muodosta_rivi("BCN", "Barcelona", "2027-02-10",
                                "2027-02-17", tulos(71), tulos(80))
        with tempfile.TemporaryDirectory() as tmp:
            polku = Path(tmp) / "data" / "tarjouslennot.csv"
            dv.kirjoita_csv([rivi], polku)
            with polku.open(encoding="utf-8") as f:
                luetut = list(csv.DictReader(f))
        self.assertEqual(len(luetut), 1)
        self.assertEqual(luetut[0]["hinta"], "151.0")
        self.assertEqual(luetut[0]["on_esimerkkidata"], "false")


if __name__ == "__main__":
    unittest.main()


class TestUudetLahteet(unittest.TestCase):
    def test_parse_skiplagged(self):
        teksti = (
            "| **London** (LHR) | United Kingdom | Standard | €56 | "
            "[See flight](https://skiplagged.com/flights/HEL/LHR/2027-02-10/2027-02-17) |\n"
            "| **Stockholm** (ARN) | Sweden | Standard | €78 | "
            "[See flight](https://skiplagged.com/flights/HEL/ARN/2027-02-10/2027-02-17) |"
        )
        rivit = dv.parse_skiplagged(teksti, "2027-02-10", "2027-02-17", "2026-12-29T20:00:00Z")
        self.assertEqual(len(rivit), 2)
        self.assertEqual(rivit[0]["kohde"], "London (LHR)")
        self.assertEqual(rivit[0]["hinta"], 56.0)
        self.assertIn("Skiplagged", rivit[0]["lentoyhtio_tai_lahde"])

    def test_parse_flycheap(self):
        xml = """<rss><channel><item>
        <title>Helsinki → Abu Dhabi · ↓ 30% · Save €125 · €287 round trip</title>
        <link>https://flycheapclub.com/en/from-helsinki/deal/HEL-AUH-roundtrip-2027-03-02-2027-03-14/</link>
        </item></channel></rss>""".encode()
        rivit = dv.parse_flycheap(xml, "2026-12-29T20:00:00Z")
        self.assertEqual(len(rivit), 1)
        self.assertEqual(rivit[0]["hinta"], 287.0)
        self.assertEqual(rivit[0]["lahtopaiva"], "2027-03-02")
        self.assertEqual(rivit[0]["paluupaiva"], "2027-03-14")

    def test_parse_departguru_vain_helsinki_menopaluu(self):
        xml = """<rss><channel>
        <item><title>Helsinki → Manama meno-paluu 123,02 €, −61 % tavallisesta hinnasta</title>
        <link>https://departguru.com/fi/d/2026-12-27-hel-bah-pegasus-rt/?src=rss_helsinki</link>
        <description>Pegasus, meno-paluu: hinta on henkilöltä. Meno 9.3., paluu 22.3., 13 yötä.</description>
        <pubDate>Sun, 27 Dec 2026 18:03:47 +0200</pubDate></item>
        <item><title>Oulu → Gran Canaria meno-paluu 295 €</title>
        <link>https://departguru.com/fi/d/2026-12-27-oul-lpa-rt/</link>
        <description>Meno 9.3., paluu 22.3.</description>
        <pubDate>Sun, 27 Dec 2026 18:03:47 +0200</pubDate></item>
        <item><title>Helsinki → Split alk. 103 €</title>
        <link>https://departguru.com/fi/d/2026-12-27-hel-spu-finnair/</link>
        <description>Finnair, yhteen suuntaan.</description>
        <pubDate>Sun, 27 Dec 2026 18:03:47 +0200</pubDate></item>
        </channel></rss>""".encode()
        rivit = dv.parse_departguru(xml, "2026-12-29T20:00:00Z")
        self.assertEqual(len(rivit), 1)
        self.assertEqual(rivit[0]["kohde"], "Manama (BAH)")
        self.assertEqual(rivit[0]["hinta"], 123.02)
        self.assertEqual(rivit[0]["lahtopaiva"], "2027-03-09")
        self.assertIn("DepartGuru", rivit[0]["lentoyhtio_tai_lahde"])
        self.assertIn("departguru.com", rivit[0]["linkki"])

    def test_parse_whentofly(self):
        data = {"results": [{
            "city": "London", "destination": "LON", "price": 41.0,
            "currency": "EUR", "depart_date": "2027-02-12",
            "return_date": "2027-02-20", "airline_name": "Ryanair",
            "book_url": "https://whentofly.io/book/abc?ch=out-flights-muse",
            "transfers": 0, "return_transfers": 0,
            "freshness": "cached_indicators",
        }, {
            "city": "X", "destination": "XXX", "price": 10,
            "currency": "USD", "depart_date": "2027-02-12",
            "return_date": "2027-02-20", "book_url": "https://example.com",
        }]}
        rivit = dv.parse_whentofly(data, "2026-12-29T20:00:00Z")
        self.assertEqual(len(rivit), 1)
        self.assertEqual(rivit[0]["hinta"], 41.0)
        self.assertIn("whentofly.io/book/abc", rivit[0]["linkki"])
