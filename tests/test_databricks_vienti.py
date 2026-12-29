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
