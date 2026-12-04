""" Tests de l'envoi de SMS par internet (services/relaisSms.py) : python -m unittest tests.test_relais_sms (depuis le dossier app). """

import json
import os
import tempfile
import time
import unittest

from services import relaisSms as r

SECRET = "BwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwcHBwc"  # 32 octets de 0x07
CANAL = "4bb06f8e4e3a7715d201d573d0aa423762e55dabd61a2c02278fa56cc6d294e0"
# Enveloppe produite par le poste (node:crypto, AES-256-GCM, HKDF-SHA256) : le téléphone doit la lire.
DU_POSTE = "AwMDAwMDAwMDAwMDbeYJzXTBVs1bECElPwZsQOHxpeg263D_7xcN9HlCoV9793V_bmYNi9xS92f2NrVukbQ3EG2S__v9E_MMT2Rt25FXNPo0ApNxyJK6SB2-1zFD6D6EXIASUcG3jLRoLRDjl7-bIO7gZSORSfuy5680LnTtyEUpoFQUYZ4Q6AA"


class TestAes(unittest.TestCase):
    def test_vecteur_aes256_fips197(self):
        cle = bytes(range(32))
        bloc = bytes.fromhex("00112233445566778899aabbccddeeff")
        self.assertEqual(r._chiffrer_bloc(r._developper_cle(cle), bloc).hex(), "8ea2b7ca516745bfeafc49904b496089")

    def test_vecteur_gcm_nist_cas_14(self):
        sortie = r.aes_gcm_chiffrer(bytes(32), bytes(12), bytes(16))
        self.assertEqual(sortie[:16].hex(), "cea7403d4d606b6e074ec5d3baf39d18")
        self.assertEqual(sortie[16:].hex(), "d0d1c8a799996bf0265b98b5d48ab919")

    def test_aller_retour_et_alteration(self):
        cle, iv = os.urandom(32), os.urandom(12)
        clair = "Le message de 160 caractères : é à ç — ok".encode("utf-8") * 9
        chiffre = r.aes_gcm_chiffrer(cle, iv, clair)
        self.assertEqual(r.aes_gcm_dechiffrer(cle, iv, chiffre), clair)
        altere = bytearray(chiffre)
        altere[3] ^= 1
        with self.assertRaises(ValueError):
            r.aes_gcm_dechiffrer(cle, iv, bytes(altere))


class TestEnveloppes(unittest.TestCase):
    def test_lit_ce_que_le_poste_chiffre(self):
        d = r.dechiffrer(SECRET, DU_POSTE)
        self.assertEqual(d["c"], "sms")
        self.assertEqual(d["number"], "+242061234567")
        self.assertEqual(d["text"], "Bonjour é à — test")

    def test_canal_et_aller_retour(self):
        self.assertEqual(r.canal_de(SECRET), CANAL)
        self.assertEqual(r.dechiffrer(SECRET, r.chiffrer(SECRET, {"a": 1, "b": "é"})), {"a": 1, "b": "é"})

    def test_mauvaise_cle_refusee(self):
        with self.assertRaises(ValueError):
            r.dechiffrer(r.nouveau_secret(), DU_POSTE)

    def test_demande_valide(self):
        maintenant = time.time()
        bonne = {"c": "sms", "number": "x", "text": "y", "t": maintenant * 1000, "n": "abcdefgh12"}
        self.assertTrue(r.demande_valide(bonne, maintenant))
        self.assertFalse(r.demande_valide({**bonne, "t": (maintenant - 3600) * 1000}, maintenant))
        self.assertFalse(r.demande_valide({**bonne, "c": "autre"}, maintenant))
        self.assertFalse(r.demande_valide({**bonne, "n": "court"}, maintenant))


class FauxRelais:
    """ Se comporte comme les deux fonctions du relais : kela_telephone_prendre et kela_telephone_repondre. """

    def __init__(self):
        self.en_attente = []
        self.reponses = {}
        self.appels = []

    def __call__(self, url, corps, entetes, delai):
        self.appels.append((url, corps, entetes))
        if url.endswith("kela_telephone_prendre"):
            lignes, self.en_attente = self.en_attente, []
            return 200, lignes
        if url.endswith("kela_telephone_repondre"):
            self.reponses[corps["p_id"]] = corps["p_reponse"]
            return 204, None
        return 404, None


class TestTravailleur(unittest.TestCase):
    def setUp(self):
        self.dossier = tempfile.mkdtemp()
        self.fichier = os.path.join(self.dossier, "relais_sms.json")
        self.acces = {"url": "https://exemple.supabase.co", "cle": "sb_publishable_abcdefghij", "secret": SECRET, "canal": CANAL, "poste": "Secretariat"}
        self.relais = FauxRelais()
        self.envoyes = []

        def traiter(d):
            if d["c"] == "ping":
                return 200, {"appareil": "Test", "version": "1.7.0"}
            if d["number"] == "invalide":
                return 400, {"detail": "Invalid phone number"}
            self.envoyes.append((d["number"], d["text"]))
            return 200, {"stat": True}

        self.travailleur = r.RelaisSms(traiter, self.fichier, http=self.relais)

    def demande(self, **champs):
        d = {"c": "sms", "number": "+242061234567", "text": "Bonjour", "t": time.time() * 1000, "n": os.urandom(8).hex(), **champs}
        return {"id": os.urandom(4).hex(), "demande": r.chiffrer(SECRET, d)}

    def test_enregistrer_et_relire_un_acces(self):
        self.assertTrue(r.enregistrer_acces(self.fichier, self.acces))
        self.assertEqual(len(r.lire_acces(self.fichier)), 1)
        self.assertTrue(r.enregistrer_acces(self.fichier, self.acces))  # même canal : remplacé, pas doublé
        self.assertEqual(len(r.lire_acces(self.fichier)), 1)

    def test_acces_refuses(self):
        self.assertFalse(r.enregistrer_acces(self.fichier, {**self.acces, "url": "http://exemple.org"}))  # pas de https
        self.assertFalse(r.enregistrer_acces(self.fichier, {**self.acces, "canal": "0" * 64}))  # canal qui ne correspond pas au secret
        self.assertFalse(r.enregistrer_acces(self.fichier, {**self.acces, "secret": "court"}))
        self.assertEqual(r.lire_acces(self.fichier), [])

    def test_envoie_le_sms_et_depose_la_reponse_chiffree(self):
        ligne = self.demande()
        self.relais.en_attente = [ligne]
        self.assertEqual(self.travailleur.passer(self.acces, 20), 1)
        self.assertEqual(self.envoyes, [("+242061234567", "Bonjour")])
        rep = r.dechiffrer(SECRET, self.relais.reponses[ligne["id"]])
        self.assertEqual(rep, {"s": 200, "b": {"stat": True}})
        # Le relais ne reçoit que la clé publique dans l'entête, jamais le secret ni le texte en clair.
        for url, corps, entetes in self.relais.appels:
            self.assertEqual(list(entetes), ["apikey", "Content-Type"])
            self.assertNotIn("Bonjour", json.dumps(corps))
            self.assertNotIn(SECRET, json.dumps(corps))

    def test_une_demande_rejouee_n_envoie_pas_deux_fois(self):
        ligne = self.demande()
        self.relais.en_attente = [ligne, {**ligne, "id": "autre"}]
        self.travailleur.passer(self.acces)
        self.assertEqual(len(self.envoyes), 1)
        self.assertEqual(r.dechiffrer(SECRET, self.relais.reponses["autre"])["s"], 409)

    def test_demande_ancienne_ou_illisible_refusee(self):
        ancienne = self.demande(t=(time.time() - 3600) * 1000)
        autre_cle = {"id": "x2", "demande": r.chiffrer(r.nouveau_secret(), {"c": "sms"})}
        self.relais.en_attente = [ancienne, autre_cle]
        self.travailleur.passer(self.acces)
        self.assertEqual(self.envoyes, [])
        self.assertEqual(r.dechiffrer(SECRET, self.relais.reponses[ancienne["id"]])["s"], 400)
        self.assertEqual(r.dechiffrer(SECRET, self.relais.reponses["x2"])["s"], 500)

    def test_numero_invalide_et_ping(self):
        mauvais = self.demande(number="invalide")
        ping = self.demande(c="ping")
        self.relais.en_attente = [mauvais, ping]
        self.travailleur.passer(self.acces)
        self.assertEqual(r.dechiffrer(SECRET, self.relais.reponses[mauvais["id"]])["s"], 400)
        self.assertEqual(r.dechiffrer(SECRET, self.relais.reponses[ping["id"]])["b"]["version"], "1.7.0")

    def test_relais_en_panne_leve_une_erreur_claire(self):
        self.travailleur.http = lambda *a: (500, None)
        with self.assertRaises(RuntimeError):
            self.travailleur.passer(self.acces)


if __name__ == "__main__":
    unittest.main()
