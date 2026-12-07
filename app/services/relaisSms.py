""" Envoi de SMS par internet — ajout Kelaplus.

Sur le Wi-Fi de l'école, Kelaplus parle directement au serveur du téléphone (POST /sms/). Hors de ce réseau, l'ordinateur dépose sa demande d'envoi sur le
RELAIS en ligne (le même Supabase que la synchronisation de Kelaplus) ; ce téléphone, qui a une connexion internet, la prend à l'instant où elle arrive
(`kela_telephone_prendre` garde la demande ouverte jusqu'à 20 s), envoie le SMS avec sa carte SIM et dépose la réponse (`kela_telephone_repondre`).

Le relais ne voit que des enveloppes illisibles : AES-256-GCM, clé = HKDF-SHA256(secret partagé, info « kelaplus-relais-sms-v1 »), enveloppe =
base64url(iv 12 octets + texte chiffré + étiquette 16 octets) — le même format que le relais de l'application mobile de Kelaplus. Le secret est remis par
l'ordinateur (POST /kelaplus/relais, avec sa clé API) quand il est sur le même réseau que le téléphone ; le canal est l'empreinte SHA-256 de ce secret.

L'AES-GCM est écrit ici en Python pur (messages de quelques centaines d'octets) : aucune bibliothèque de plus à compiler pour Android.
"""

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time

INFO_CLE = b"kelaplus-relais-sms-v1"
AGE_MAX_DEMANDE_S = 300
ATTENTE_SERVEUR_S = 20
MAX_ACCES = 5

# ── AES-256 (chiffrement d'un bloc ; GCM n'a pas besoin du déchiffrement de bloc) ───────────────────────────────────────────────────


def _construire_sbox() -> list:
    sbox = [0] * 256
    p = q = 1
    while True:
        p = (p ^ ((p << 1) & 0xFF) ^ (0x1B if p & 0x80 else 0)) & 0xFF  # p × 3
        q ^= (q << 1) & 0xFF
        q ^= (q << 2) & 0xFF
        q ^= (q << 4) & 0xFF
        if q & 0x80:
            q ^= 0x09  # q ÷ 3
        x = q
        for k in range(1, 5):
            x ^= ((q << k) | (q >> (8 - k))) & 0xFF
        sbox[p] = x ^ 0x63
        if p == 1:
            break
    sbox[0] = 0x63
    return sbox


_SBOX = _construire_sbox()


def _xtime(a: int) -> int:
    return ((a << 1) ^ 0x1B) & 0xFF if a & 0x80 else a << 1


def _developper_cle(cle: bytes) -> list:
    """ 15 clés de tour de 16 octets (AES-256). """
    nk, nr = 8, 14
    mots = [list(cle[4 * i : 4 * i + 4]) for i in range(nk)]
    rcon = 1
    for i in range(nk, 4 * (nr + 1)):
        t = list(mots[i - 1])
        if i % nk == 0:
            t = [_SBOX[t[1]] ^ rcon, _SBOX[t[2]], _SBOX[t[3]], _SBOX[t[0]]]
            rcon = _xtime(rcon)
        elif i % nk == 4:
            t = [_SBOX[b] for b in t]
        mots.append([mots[i - nk][j] ^ t[j] for j in range(4)])
    return [sum((mots[4 * r + c] for c in range(4)), []) for r in range(nr + 1)]


def _chiffrer_bloc(cles: list, bloc: bytes) -> bytes:
    s = [bloc[i] ^ cles[0][i] for i in range(16)]
    for r in range(1, 15):
        s = [_SBOX[b] for b in s]
        # ShiftRows (l'état est rangé colonne par colonne)
        s = [s[(i + 4 * (i % 4)) % 16] for i in range(16)]
        if r < 14:  # MixColumns
            n = []
            for c in range(4):
                a = s[4 * c : 4 * c + 4]
                t = a[0] ^ a[1] ^ a[2] ^ a[3]
                n += [a[0] ^ t ^ _xtime(a[0] ^ a[1]), a[1] ^ t ^ _xtime(a[1] ^ a[2]), a[2] ^ t ^ _xtime(a[2] ^ a[3]), a[3] ^ t ^ _xtime(a[3] ^ a[0])]
            s = n
        s = [s[i] ^ cles[r][i] for i in range(16)]
    return bytes(s)


# ── GCM ─────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────────


def _gmul(x: int, y: int) -> int:
    z, v = 0, y
    for i in range(127, -1, -1):
        if (x >> i) & 1:
            z ^= v
        v = (v >> 1) ^ (0xE1000000000000000000000000000000 if v & 1 else 0)
    return z


def _ghash(h: int, chiffre: bytes) -> int:
    y = 0
    for i in range(0, len(chiffre), 16):
        bloc = chiffre[i : i + 16].ljust(16, b"\0")
        y = _gmul(y ^ int.from_bytes(bloc, "big"), h)
    return _gmul(y ^ (len(chiffre) * 8), h)  # longueur des données associées (0) ‖ longueur du chiffré (en bits)


def _ctr(cles: list, iv: bytes, donnees: bytes) -> bytes:
    sortie = bytearray()
    for i in range(0, len(donnees), 16):
        compteur = iv + (2 + i // 16).to_bytes(4, "big")
        flux = _chiffrer_bloc(cles, compteur)
        sortie += bytes(a ^ b for a, b in zip(donnees[i : i + 16], flux))
    return bytes(sortie)


def _etiquette(cles: list, iv: bytes, chiffre: bytes) -> bytes:
    h = int.from_bytes(_chiffrer_bloc(cles, bytes(16)), "big")
    j0 = _chiffrer_bloc(cles, iv + (1).to_bytes(4, "big"))
    return (_ghash(h, chiffre) ^ int.from_bytes(j0, "big")).to_bytes(16, "big")


def aes_gcm_chiffrer(cle: bytes, iv: bytes, clair: bytes) -> bytes:
    """ Texte chiffré suivi de l'étiquette de 16 octets. """
    cles = _developper_cle(cle)
    chiffre = _ctr(cles, iv, clair)
    return chiffre + _etiquette(cles, iv, chiffre)


def aes_gcm_dechiffrer(cle: bytes, iv: bytes, chiffre_et_etiquette: bytes) -> bytes:
    if len(chiffre_et_etiquette) < 16:
        raise ValueError("Enveloppe trop courte.")
    chiffre, etiquette = chiffre_et_etiquette[:-16], chiffre_et_etiquette[-16:]
    cles = _developper_cle(cle)
    if not hmac.compare_digest(_etiquette(cles, iv, chiffre), etiquette):
        raise ValueError("Enveloppe illisible.")
    return _ctr(cles, iv, chiffre)


# ── Enveloppes du relais ────────────────────────────────────────────────────────────────────────────────────────────────────────────


def _b64url(octets: bytes) -> str:
    return base64.urlsafe_b64encode(octets).rstrip(b"=").decode("ascii")


def _depuis_b64url(texte: str) -> bytes:
    return base64.urlsafe_b64decode(texte + "=" * (-len(texte) % 4))


def cle_aes(secret: str) -> bytes:
    """ HKDF-SHA256 (sel vide) du secret partagé, comme le poste (node:crypto hkdfSync) et l'application mobile (@noble/hashes). """
    prk = hmac.new(b"\0" * 32, _depuis_b64url(secret), hashlib.sha256).digest()
    return hmac.new(prk, INFO_CLE + b"\x01", hashlib.sha256).digest()


def canal_de(secret: str) -> str:
    return hashlib.sha256(_depuis_b64url(secret)).hexdigest()


def chiffrer(secret: str, valeur) -> str:
    iv = os.urandom(12)
    return _b64url(iv + aes_gcm_chiffrer(cle_aes(secret), iv, json.dumps(valeur, ensure_ascii=False).encode("utf-8")))


def dechiffrer(secret: str, enveloppe: str):
    brut = _depuis_b64url(enveloppe)
    if len(brut) < 28:
        raise ValueError("Enveloppe trop courte.")
    return json.loads(aes_gcm_dechiffrer(cle_aes(secret), brut[:12], brut[12:]).decode("utf-8"))


def demande_valide(d, maintenant: float) -> bool:
    """ Format et âge d'une demande déchiffrée (une demande plus ancienne que 5 minutes ne se rejoue pas). """
    if not isinstance(d, dict):
        return False
    return (
        d.get("c") in ("sms", "ping")
        and isinstance(d.get("t"), (int, float))
        and abs(maintenant * 1000 - float(d["t"])) <= AGE_MAX_DEMANDE_S * 1000
        and isinstance(d.get("n"), str)
        and 8 <= len(d["n"]) <= 64
    )


# ── Accès enregistrés (remis par l'ordinateur sur le Wi-Fi) ────────────────────────────────────────────────────────────────────────


def _lire(chemin: str, defaut):
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return defaut


def _ecrire(chemin: str, donnees) -> None:
    temporaire = f"{chemin}.tmp"
    with open(temporaire, "w", encoding="utf-8") as f:
        json.dump(donnees, f)
    os.replace(temporaire, chemin)


def acces_valide(a) -> bool:
    return (
        isinstance(a, dict)
        and isinstance(a.get("url"), str)
        and a["url"].startswith("https://")
        and len(a["url"]) <= 200
        and isinstance(a.get("cle"), str)
        and 10 <= len(a["cle"]) <= 400
        and isinstance(a.get("secret"), str)
        and 40 <= len(a["secret"]) <= 60
        and isinstance(a.get("canal"), str)
        and a["canal"] == canal_de(a["secret"])
    )


def enregistrer_acces(fichier: str, a: dict) -> bool:
    """ Garde l'accès au relais d'un ordinateur (un seul par canal ; les plus anciens partent au-delà de 5). """
    if not acces_valide(a):
        return False
    liste = [x for x in _lire(fichier, []) if isinstance(x, dict) and x.get("canal") != a["canal"]]
    liste.append({"url": a["url"].rstrip("/"), "cle": a["cle"], "secret": a["secret"], "canal": a["canal"], "poste": str(a.get("poste", ""))[:60]})
    _ecrire(fichier, liste[-MAX_ACCES:])
    return True


def lire_acces(fichier: str) -> list:
    return [x for x in _lire(fichier, []) if acces_valide(x)]


# ── Le travailleur : prend les demandes, les traite, répond ────────────────────────────────────────────────────────────────────────


def _http_post(url: str, corps: dict, entetes: dict, delai: float):
    import requests  # présent dans l'application (mise à jour) ; importé ici pour que les tests n'en aient pas besoin

    r = requests.post(url, json=corps, headers=entetes, timeout=delai)
    try:
        donnees = r.json() if r.text else None
    except Exception:
        donnees = None
    return r.status_code, donnees


class RelaisSms:
    """ `traiter(demande: dict) -> (statut: int, corps: dict)` fait le travail (envoi du SMS) ; `fichier` : les accès enregistrés. """

    def __init__(self, traiter, fichier: str, http=_http_post, horloge=time.time, pause=time.sleep, alerte=None):
        self.traiter = traiter
        # `alerte` : relais_injoignable(echecs, depuis_s) et relais_retabli() (services/alertes.py) ; facultatif.
        self.alerte = alerte
        self.fichier = fichier
        self.http = http
        self.horloge = horloge
        self.pause = pause
        self._vus = {}
        self._canaux = {}
        self._arret = threading.Event()
        self._verrou = threading.Lock()

    # -- échanges avec le relais
    def _rpc(self, a: dict, fonction: str, args: dict, delai: float):
        statut, donnees = self.http(f"{a['url']}/rest/v1/rpc/{fonction}", args, {"apikey": a["cle"], "Content-Type": "application/json"}, delai)
        if statut >= 400:
            raise RuntimeError(f"Relais : {fonction} a répondu {statut}")
        return donnees

    def passer(self, a: dict, attente: int = 0) -> int:
        """ Prend les demandes en attente de ce canal et répond à chacune ; renvoie leur nombre. """
        lignes = self._rpc(a, "kela_telephone_prendre", {"p_canal": a["canal"], "p_attente": attente}, attente + 15) or []
        for ligne in lignes:
            self._traiter_ligne(a, ligne)
        return len(lignes)

    def _traiter_ligne(self, a: dict, ligne: dict) -> None:
        maintenant = self.horloge()
        with self._verrou:
            for n, t in list(self._vus.items()):
                if maintenant - t > 2 * AGE_MAX_DEMANDE_S:
                    del self._vus[n]
        try:
            d = dechiffrer(a["secret"], ligne["demande"])
            if not demande_valide(d, maintenant):
                reponse = {"s": 400, "b": {"detail": "Demande expirée ou illisible : réessayez."}}
            elif d["n"] in self._vus:
                reponse = {"s": 409, "b": {"detail": "Demande déjà traitée."}}
            else:
                with self._verrou:
                    self._vus[d["n"]] = maintenant
                statut, corps = self.traiter(d)
                reponse = {"s": statut, "b": corps}
        except Exception as e:  # mauvaise clé, texte altéré, envoi impossible : le poste lit la raison
            reponse = {"s": 500, "b": {"detail": f"Le téléphone n'a pas pu traiter la demande : {e}"}}
        self._rpc(a, "kela_telephone_repondre", {"p_id": ligne["id"], "p_canal": a["canal"], "p_reponse": chiffrer(a["secret"], reponse)}, 15)

    # -- boucle de fond
    def _prevenir(self, nom: str, *args) -> None:
        """ Prévient l'utilisateur (notification) sans jamais gêner la boucle. """
        if self.alerte is None:
            return
        try:
            getattr(self.alerte, nom)(*args)
        except Exception as e:
            print(f"Alerte du relais : {e}")

    def _boucle(self, a: dict) -> None:
        echecs = 0
        debut_panne = None
        while not self._arret.is_set() and any(x["canal"] == a["canal"] for x in lire_acces(self.fichier)):
            try:
                self.passer(a, ATTENTE_SERVEUR_S)
                if echecs > 0:
                    self._prevenir("relais_retabli")
                echecs = 0
                debut_panne = None
            except Exception as e:
                echecs += 1
                if debut_panne is None:
                    debut_panne = self.horloge()
                print(f"SMS par internet : {e}")
                self._prevenir("relais_injoignable", echecs, self.horloge() - debut_panne)
                self.pause(min(60, 2 ** min(echecs, 6)))

    def surveiller(self) -> None:
        """ Une boucle par ordinateur connu ; les accès ajoutés ou retirés (fichier) sont repris toutes les 5 secondes. """
        while not self._arret.is_set():
            vivants = {c: t for c, t in self._canaux.items() if t.is_alive()}
            self._canaux = vivants
            for a in lire_acces(self.fichier):
                if a["canal"] not in self._canaux:
                    t = threading.Thread(target=self._boucle, args=(a,), daemon=True)
                    self._canaux[a["canal"]] = t
                    t.start()
            self._arret.wait(5)

    def demarrer(self) -> threading.Thread:
        t = threading.Thread(target=self.surveiller, daemon=True)
        t.start()
        return t

    def arreter(self) -> None:
        self._arret.set()


def nouveau_secret() -> str:
    return _b64url(secrets.token_bytes(32))
