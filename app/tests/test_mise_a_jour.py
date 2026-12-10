"""Mise à jour : comparaison des versions et lecture de la dernière version publiée.

Lancer :  python -m unittest tests.test_mise_a_jour   (depuis le dossier app/)
"""
import sys
import unittest
from os.path import abspath, dirname

sys.path.insert(0, dirname(dirname(abspath(__file__))))

from services import miseAJour as m


class MiseAJourTest(unittest.TestCase):
    def test_comparaison(self):
        self.assertTrue(m.plus_recente("v1.5.0", "1.4.0"))
        self.assertTrue(m.plus_recente("1.10.0", "1.9.3"))
        self.assertFalse(m.plus_recente("v1.4.0", "1.4.0"))
        self.assertFalse(m.plus_recente("1.3", "1.4.0"))
        self.assertEqual(m.version_tuple("v2"), (2, 0, 0))

    def test_lien_fixe(self):
        self.assertTrue(m.LIEN_APK.endswith("/releases/latest/download/KelaplusSMS.apk"))


class TelechargementTest(unittest.TestCase):
    def _faux(self, contenu: bytes, annonce=None):
        class Reponse:
            headers = {"Content-Length": str(len(contenu) if annonce is None else annonce)}

            def raise_for_status(self):
                pass

            def iter_content(self, n):
                for i in range(0, len(contenu), n):
                    yield contenu[i:i + n]

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

        return Reponse()

    def test_telechargement_complet(self):
        import os
        import tempfile
        from unittest import mock

        contenu = b"PK" + b"x" * 1_200_000
        vus = []
        with tempfile.TemporaryDirectory() as d, mock.patch("requests.get", return_value=self._faux(contenu)):
            dest = os.path.join(d, "maj", "KelaplusSMS.apk")
            m.telecharger(dest, progres=lambda f, t: vus.append((f, t)))
            self.assertEqual(os.path.getsize(dest), len(contenu))
            self.assertFalse(os.path.exists(dest + ".part"))
        self.assertEqual(vus[-1], (len(contenu), len(contenu)))

    def test_fichier_incomplet_refuse_et_rien_ne_reste(self):
        import os
        import tempfile
        from unittest import mock

        contenu = b"PK" + b"x" * 1_200_000
        with tempfile.TemporaryDirectory() as d, mock.patch("requests.get", return_value=self._faux(contenu, annonce=len(contenu) + 500)):
            dest = os.path.join(d, "KelaplusSMS.apk")
            with self.assertRaises(ValueError):
                m.telecharger(dest)
            self.assertFalse(os.path.exists(dest))
            self.assertFalse(os.path.exists(dest + ".part"))

    def test_page_d_erreur_refusee(self):
        import os
        import tempfile
        from unittest import mock

        with tempfile.TemporaryDirectory() as d, mock.patch("requests.get", return_value=self._faux(b"<html>erreur</html>")):
            with self.assertRaises(ValueError):
                m.telecharger(os.path.join(d, "a.apk"))

    def test_annulation(self):
        import os
        import tempfile
        from unittest import mock

        contenu = b"PK" + b"x" * 1_200_000
        with tempfile.TemporaryDirectory() as d, mock.patch("requests.get", return_value=self._faux(contenu)):
            dest = os.path.join(d, "a.apk")
            with self.assertRaises(InterruptedError):
                m.telecharger(dest, annule=lambda: True)
            self.assertFalse(os.path.exists(dest + ".part"))


if __name__ == "__main__":
    unittest.main()
