""" Service en arrière-plan : démarrage du serveur par le service lui-même, verrous de réveil, arrêt voulu : python -m unittest tests.test_verrous_serveur. """

import os
import unittest

from services import arriere_plan

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lire(*morceaux) -> str:
    with open(os.path.join(RACINE, *morceaux), "r", encoding="utf-8") as f:
        return f.read()


class TestServeurAutonome(unittest.TestCase):
    def test_demarre_tout_seul_par_defaut(self):
        # Fichier de demande resté sur « stop » après un redémarrage du service, sans arrêt voulu : le serveur doit quand même démarrer.
        self.assertTrue(arriere_plan.serveur_a_demarrer({"server": "stop"}, {"boot": True}))
        self.assertTrue(arriere_plan.serveur_a_demarrer({}, {}))

    def test_l_arret_voulu_est_respecte(self):
        self.assertFalse(arriere_plan.serveur_a_demarrer({"server": "stop", "arret_voulu": True}, {"boot": True}))

    def test_reglage_desactive_est_respecte(self):
        self.assertFalse(arriere_plan.serveur_a_demarrer({"server": "stop"}, {"boot": False}))
        self.assertTrue(arriere_plan.serveur_a_demarrer({"server": "start"}, {"boot": False}))

    def test_port(self):
        self.assertEqual(arriere_plan.port_du_serveur({"port": 9300}, {"port": 9292}), 9300)
        self.assertEqual(arriere_plan.port_du_serveur({}, {"port": "9400"}), 9400)
        self.assertEqual(arriere_plan.port_du_serveur({"port": "abc"}, {}), 9292)
        self.assertEqual(arriere_plan.port_du_serveur({"port": 99999}, {}), 9292)

    def test_lecture_de_config(self):
        import tempfile

        with tempfile.TemporaryDirectory() as d:
            self.assertEqual(arriere_plan.lire_config_app(d), {})
            with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
                f.write('{"boot": false, "port": 9300}')
            self.assertEqual(arriere_plan.lire_config_app(d), {"boot": False, "port": 9300})
            with open(os.path.join(d, "config.json"), "w", encoding="utf-8") as f:
                f.write("pas du json")
            self.assertEqual(arriere_plan.lire_config_app(d), {})

    def test_verrous_sans_effet_hors_android(self):
        self.assertFalse(arriere_plan.prendre_verrous())
        arriere_plan.rendre_verrous()


class TestCablage(unittest.TestCase):
    def test_le_service_prend_et_rend_les_verrous(self):
        svc = lire("services", "appSvc.py")
        self.assertIn("arriere_plan.prendre_verrous()", svc)
        self.assertIn("arriere_plan.rendre_verrous()", svc)
        self.assertIn("serveur_a_demarrer", svc)

    def test_une_erreur_du_serveur_n_arrete_pas_le_service(self):
        svc = lire("services", "appSvc.py")
        self.assertIn("prochain_essai_serveur", svc)

    def test_l_ecran_marque_l_arret_voulu(self):
        main = lire("main.py")
        self.assertIn('self.req_template["arret_voulu"] = True', main)
        self.assertIn('self.req_template["arret_voulu"] = False', main)

    def test_permission_de_reveil(self):
        self.assertIn("android.permission.WAKE_LOCK", lire("buildozer.spec"))


if __name__ == "__main__":
    unittest.main()
