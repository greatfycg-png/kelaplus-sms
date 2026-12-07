""" Tests des alertes du téléphone (services/alertes.py) et du suivi de l'arrière-plan (services/arriere_plan.py) : python -m unittest tests.test_alertes. """

import os
import tempfile
import unittest

from services import alertes as a
from services import arriere_plan as ap
from services import relaisSms as rs


class Horloge:
    def __init__(self, t=1_000_000.0):
        self.t = t

    def __call__(self):
        return self.t


class Recueil:
    def __init__(self):
        self.vues = []

    def __call__(self, titre, texte):
        self.vues.append((titre, texte))


class TestEspaceur(unittest.TestCase):
    def test_jamais_deux_fois_la_meme_alerte_avant_son_delai(self):
        h = Horloge()
        e = a.Espaceur(h)
        self.assertTrue(e.peut("x", 60))
        self.assertFalse(e.peut("x", 60))
        h.t += 61
        self.assertTrue(e.peut("x", 60))
        self.assertTrue(e.peut("autre", 60))

    def test_oublier_permet_de_renvoyer_tout_de_suite(self):
        e = a.Espaceur(Horloge())
        e.peut("x", 3600)
        e.oublier("x")
        self.assertTrue(e.peut("x", 3600))


class TestAlertes(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        self.recueil = Recueil()
        self.h = Horloge()
        self.alertes = a.Alertes(self.dossier, self.recueil, self.h)

    def test_un_echec_est_signale_tout_de_suite_puis_espace(self):
        self.assertTrue(self.alertes.echec_envoi())
        self.assertFalse(self.alertes.echec_envoi())
        self.assertEqual(len(self.recueil.vues), 1)
        self.assertIn("n'a pas pu partir", self.recueil.vues[0][1])

    def test_le_resume_compte_les_echecs_survenus_entre_temps(self):
        self.alertes.echec_envoi()
        for _ in range(4):
            self.alertes.echec_envoi()
        self.h.t += a.DELAI_ECHEC_S + 1
        self.assertTrue(self.alertes.echec_envoi())
        self.assertIn("5 SMS n'ont pas pu partir", self.recueil.vues[1][1])

    def test_un_envoi_reussi_remet_le_compteur_a_zero(self):
        self.alertes.echec_envoi()
        self.alertes.envoi_reussi()
        self.assertTrue(self.alertes.echec_envoi())  # la nouvelle panne est signalée sans attendre le délai
        self.assertEqual(len(self.recueil.vues), 2)

    def test_relais_injoignable_seulement_apres_plusieurs_echecs_et_assez_longtemps(self):
        self.assertFalse(self.alertes.relais_injoignable(2, 3600))
        self.assertFalse(self.alertes.relais_injoignable(9, 60))
        self.assertTrue(self.alertes.relais_injoignable(a.RELAIS_ECHECS_MIN, a.RELAIS_DUREE_MIN_S))
        self.assertFalse(self.alertes.relais_injoignable(50, 7200))  # espacé
        self.alertes.relais_retabli()
        self.assertTrue(self.alertes.relais_injoignable(a.RELAIS_ECHECS_MIN, a.RELAIS_DUREE_MIN_S))

    def test_permission_retiree_et_service_interrompu(self):
        self.assertTrue(self.alertes.permission_sms_retiree())
        self.assertFalse(self.alertes.permission_sms_retiree())
        self.assertFalse(self.alertes.service_interrompu(30))  # coupure trop courte : pas une interruption
        self.assertTrue(self.alertes.service_interrompu(a.INTERRUPTION_MIN_S + 60))
        self.assertIn("économie de batterie", self.recueil.vues[-1][1])

    def test_l_interrupteur_coupe_toutes_les_alertes(self):
        a.regler_alertes(self.dossier, False)
        self.assertFalse(self.alertes.echec_envoi())
        self.assertFalse(self.alertes.permission_sms_retiree())
        self.assertEqual(self.recueil.vues, [])
        a.regler_alertes(self.dossier, True)
        self.assertTrue(self.alertes.echec_envoi())

    def test_une_notification_qui_echoue_ne_gene_pas_l_envoi(self):
        def casse(titre, texte):
            raise RuntimeError("pas de notification")

        al = a.Alertes(self.dossier, casse, self.h)
        self.assertFalse(al.echec_envoi())  # pas d'exception

    def test_alerte_de_masse(self):
        self.assertTrue(self.alertes.approche_limite_masse(25))
        self.assertIn("25 SMS", self.recueil.vues[0][1])


class TestRelaisAlerte(unittest.TestCase):
    def test_le_relais_previent_quand_il_est_injoignable_puis_retabli(self):
        class Vue:
            def __init__(self):
                self.evenements = []

            def relais_injoignable(self, echecs, depuis):
                self.evenements.append(("panne", echecs))

            def relais_retabli(self):
                self.evenements.append(("retabli",))

        vue = Vue()
        h = Horloge()
        etat = {"n": 0}

        def http(url, corps, entetes, delai):
            etat["n"] += 1
            if etat["n"] <= 2:
                raise ConnectionError("hors ligne")
            return 200, []

        with tempfile.TemporaryDirectory() as d:
            fichier = os.path.join(d, "acces.json")
            r = rs.RelaisSms(lambda demande: (200, {}), fichier, http=http, horloge=h, pause=lambda s: None, alerte=vue)
            acces = {"url": "https://x.supabase.co", "cle": "k" * 20, "secret": "BwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwc", "canal": "4bb06f8e4e3a7715d201d573d0aa423762e55dabd61a2c02278fa56cc6d294e0", "poste": "t"}
            self.assertTrue(rs.enregistrer_acces(fichier, acces))
            appels = {"n": 0}

            def passer_et_arreter(a, attente=0):
                appels["n"] += 1
                if appels["n"] >= 4:
                    r._arret.set()
                return http("u", {}, {}, 1) and 0

            r.passer = passer_et_arreter
            r._boucle(rs.lire_acces(fichier)[0])
        types = [e[0] for e in vue.evenements]
        self.assertIn("panne", types)
        self.assertIn("retabli", types)


class TestArrierePlan(unittest.TestCase):
    def test_demarrage_telephone_actif_par_defaut_et_reglable(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(ap.demarrage_telephone_actif(d))
            ap.regler_demarrage_telephone(False, d)
            self.assertFalse(ap.demarrage_telephone_actif(d))
            self.assertTrue(os.path.exists(os.path.join(d, "no_boot.flag")))  # le même nom que celui lu par BootReceiver.java
            ap.regler_demarrage_telephone(True, d)
            self.assertTrue(ap.demarrage_telephone_actif(d))
            ap.regler_demarrage_telephone(True, d)  # déjà actif : sans erreur

    def test_battement_et_ecart(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(ap.lire_battement(d))
            self.assertIsNone(ap.ecart_depuis_dernier_battement(d))
            ap.ecrire_battement(d, 1000.0)
            self.assertEqual(ap.lire_battement(d), 1000.0)
            self.assertEqual(ap.ecart_depuis_dernier_battement(d, 1600.0), 600.0)
            self.assertEqual(ap.ecart_depuis_dernier_battement(d, 900.0), 0.0)  # jamais négatif

    def test_arret_voulu_efface_le_battement(self):
        with tempfile.TemporaryDirectory() as d:
            ap.ecrire_battement(d, 1000.0)
            ap.effacer_battement(d)
            self.assertIsNone(ap.ecart_depuis_dernier_battement(d))
            ap.effacer_battement(d)  # déjà effacé : sans erreur

    def test_hors_android_les_fonctions_systeme_sont_sans_effet(self):
        self.assertIsNone(ap.economie_batterie_levee())
        self.assertFalse(ap.demander_levee_economie_batterie())
        self.assertFalse(ap.ouvrir_parametres_application())
        self.assertFalse(ap.ouvrir_demarrage_automatique())
        self.assertIsNone(ap.permission_sms_accordee())

    def test_la_commande_adb_est_complete(self):
        self.assertEqual(ap.COMMANDE_ADB, "adb shell settings put global sms_outgoing_check_max_count 100000")


if __name__ == "__main__":
    unittest.main()
