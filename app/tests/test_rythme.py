""" Tests du rythme d'envoi (services/rythme.py) : python -m unittest tests.test_rythme (depuis le dossier app). """

import os
import tempfile
import unittest

from services import rythme as r


class Horloge:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class TestReglages(unittest.TestCase):
    def test_valeurs_sures(self):
        self.assertEqual(r.normaliser(None), {"mode": "libre", "pause_s": 5})
        self.assertEqual(r.normaliser({"mode": "inconnu", "pause_s": "x"}), {"mode": "libre", "pause_s": 5})
        self.assertEqual(r.normaliser({"mode": "etale", "pause_s": 999})["pause_s"], r.PAUSE_MAX_S)
        self.assertEqual(r.normaliser({"mode": "limite", "pause_s": 0})["pause_s"], r.PAUSE_MIN_S)

    def test_ecriture_et_lecture(self):
        with tempfile.TemporaryDirectory() as d:
            chemin = os.path.join(d, "config", "rythme.json")
            self.assertEqual(r.lire(chemin)["mode"], "libre")  # fichier absent : défaut
            r.ecrire(chemin, {"mode": "limite", "pause_s": 7})
            self.assertEqual(r.lire(chemin), {"mode": "limite", "pause_s": 7})

    def test_fichier_illisible_retombe_sur_le_defaut(self):
        with tempfile.TemporaryDirectory() as d:
            chemin = os.path.join(d, "rythme.json")
            with open(chemin, "w", encoding="utf-8") as f:
                f.write("{pas du json")
            self.assertEqual(r.lire(chemin)["mode"], "libre")


class TestLimiteur(unittest.TestCase):
    def test_libre_ne_fait_jamais_attendre(self):
        h = Horloge()
        lim = r.Limiteur(h)
        for _ in range(100):
            lim.noter()
        self.assertEqual(lim.attente({"mode": "libre"}), 0.0)

    def test_limite_refuse_apres_28_envois_dans_30_minutes(self):
        h = Horloge()
        lim = r.Limiteur(h)
        reglages = {"mode": "limite"}
        for _ in range(r.MAX_FENETRE - 1):
            lim.noter()
            h.t += 1
        self.assertEqual(lim.attente(reglages), 0.0)  # le 28e passe
        lim.noter()
        h.t += 1
        self.assertGreater(lim.attente(reglages), 0)  # le 29e attend
        with self.assertRaises(r.PauseEnvoi) as ctx:
            r.preparer_envoi(lim, reglages)
        self.assertGreater(ctx.exception.attente, 1000)

    def test_une_place_se_libere_quand_le_plus_ancien_sort_de_la_fenetre(self):
        h = Horloge()
        lim = r.Limiteur(h)
        for _ in range(r.MAX_FENETRE):
            lim.noter()
        self.assertGreater(lim.attente({"mode": "limite"}), 0)
        h.t += r.FENETRE_S + 1
        self.assertEqual(lim.attente({"mode": "limite"}), 0.0)
        self.assertEqual(lim.compte(), 0)

    def test_etale_attend_la_pause_entre_deux_sms(self):
        h = Horloge()
        lim = r.Limiteur(h)
        reglages = {"mode": "etale", "pause_s": 10}
        self.assertEqual(lim.attente(reglages), 0.0)  # premier SMS : tout de suite
        lim.noter()
        h.t += 4
        self.assertAlmostEqual(lim.attente(reglages), 6.0)
        h.t += 6
        self.assertEqual(lim.attente(reglages), 0.0)

    def test_preparer_envoi_etale_dort_au_lieu_de_refuser(self):
        h = Horloge()
        lim = r.Limiteur(h)
        lim.noter()
        dormi = []
        r.preparer_envoi(lim, {"mode": "etale", "pause_s": 10}, dormir=dormi.append)
        self.assertEqual(dormi, [10.0])

    def test_proche_de_la_limite(self):
        lim = r.Limiteur(Horloge())
        for _ in range(r.SEUIL_AVERTISSEMENT - 1):
            lim.noter()
        self.assertFalse(lim.proche_de_la_limite())
        lim.noter()
        self.assertTrue(lim.proche_de_la_limite())

    def test_message_de_pause_est_une_cause_passagere_pour_le_logiciel(self):
        # Le logiciel range « n'a pas pu envoyer le SMS … » parmi les causes passagères : il renvoie le SMS plus tard.
        self.assertIn("reste en attente", r.message_pause(600))


if __name__ == "__main__":
    unittest.main()
