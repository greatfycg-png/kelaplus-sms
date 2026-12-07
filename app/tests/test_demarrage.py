""" Câblage du démarrage avec le téléphone et des alertes (BootReceiver, manifeste, permissions, service) : python -m unittest tests.test_demarrage. """

import os
import re
import unittest

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def lire(*morceaux) -> str:
    with open(os.path.join(RACINE, *morceaux), "r", encoding="utf-8") as f:
        return f.read()


class TestDemarrageTelephone(unittest.TestCase):
    def test_le_manifeste_declare_le_recepteur_de_demarrage(self):
        xml = lire("xmlSrc", "stop_receiver.xml")
        self.assertIn("com.greatfy.kelaplussms.BootReceiver", xml)
        self.assertIn("android.intent.action.BOOT_COMPLETED", xml)
        self.assertIn("android.intent.action.MY_PACKAGE_REPLACED", xml)
        # Le récepteur d'arrêt d'origine reste déclaré.
        self.assertIn("in.daslearning.opensms.StopServiceReceiver", xml)

    def test_les_permissions_sont_demandees(self):
        spec = lire("buildozer.spec")
        self.assertIn("android.permission.RECEIVE_BOOT_COMPLETED", spec)
        self.assertIn("android.permission.REQUEST_IGNORE_BATTERY_OPTIMIZATIONS", spec)
        # La liste des permissions reste bien formée : chaque ligne finit par une virgule sauf la dernière.
        bloc = re.search(r"android\.permissions = (.*?)\n\n", spec, re.S).group(1)
        lignes = [l.strip() for l in bloc.splitlines() if l.strip()]
        self.assertTrue(all(l.endswith(",") for l in lignes[:-1]), lignes)
        self.assertFalse(lignes[-1].endswith(","), lignes[-1])

    def test_java_et_python_se_mettent_d_accord_sur_le_drapeau(self):
        java = lire("javaSrc", "main", "java", "com", "greatfy", "kelaplussms", "BootReceiver.java")
        arriere_plan = lire("services", "arriere_plan.py")
        self.assertIn('"no_boot.flag"', java)
        self.assertIn("no_boot.flag", arriere_plan)
        self.assertIn('"config"', java)  # le même dossier que le dossier de configuration de Python

    def test_le_recepteur_relance_le_service_par_reflexion_et_ne_plante_jamais(self):
        java = lire("javaSrc", "main", "java", "com", "greatfy", "kelaplussms", "BootReceiver.java")
        self.assertIn('Class.forName("com.greatfy.kelaplussms.ServiceOpensmssvc")', java)
        self.assertIn("catch (Throwable", java)

    def test_le_service_est_toujours_un_service_d_avant_plan_qui_redemarre(self):
        spec = lire("buildozer.spec")
        self.assertRegex(spec, r"services = opensmssvc:services/appSvc\.py:foreground:sticky")


class TestCablageService(unittest.TestCase):
    def test_le_service_ecrit_un_battement_et_surveille_la_permission(self):
        svc = lire("services", "appSvc.py")
        self.assertIn("ecrire_battement", svc)
        self.assertIn("permission_sms_accordee", svc)
        self.assertIn("service_interrompu", svc)
        self.assertIn("effacer_battement", svc)

    def test_l_envoi_respecte_le_rythme_et_previent_en_cas_d_echec(self):
        api = lire("services", "postApi.py")
        self.assertIn("rythme.preparer_envoi", api)
        self.assertIn("alertes_telephone.echec_envoi()", api)
        self.assertIn("status_code=503", api)  # pause d'envoi : cause passagère, le logiciel renvoie plus tard
        self.assertIn("alerte=alertes_telephone", api)

    def test_les_reglages_exposent_les_trois_points(self):
        settings = lire("screens", "settings.py")
        for texte in ("Fonctionner en arrière-plan", "Autoriser en arrière-plan", "Démarrer avec le téléphone", "Alertes du téléphone", "Envoi en masse", "Copier la commande"):
            self.assertIn(texte, settings)
        main = lire("main.py")
        for nom in ("def demander_batterie", "def basculer_demarrage_telephone", "def basculer_alertes", "def choisir_rythme", "def copier_commande_adb", "def proposer_batterie"):
            self.assertIn(nom, main)


if __name__ == "__main__":
    unittest.main()
