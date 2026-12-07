""" Rythme d'envoi des SMS (envoi en masse) — ajout Kelaplus.

Android protège l'utilisateur contre les envois de SMS en masse : au-delà d'environ 30 SMS en 30 minutes pour une application, il affiche « envoi de SMS en
masse » et demande d'autoriser. Une application ne peut pas supprimer cette demande ; elle peut seulement ne pas la provoquer. Trois rythmes au choix :

  - « libre »   : aucune pause (par défaut) ; Android peut demander son autorisation lors d'un gros envoi ;
  - « limite »  : on garde une marge sous la limite d'Android (28 SMS par fenêtre de 30 minutes) ; au-delà, le téléphone REFUSE temporairement l'envoi
                  (le logiciel le met en attente et le renvoie tout seul), jusqu'à ce qu'une place se libère ;
  - « etale »   : une pause entre deux SMS (quelques secondes).

Les réglages sont dans `rythme.json` (dossier de configuration) : l'application les écrit, le service les relit à chaque envoi. Le compteur des envois est tenu
en mémoire par le service (il repart de zéro si le service redémarre : au pire Android demande une fois son autorisation).
"""

import json
import os
import threading
import time
from os.path import join

MODES = ("libre", "limite", "etale")
LIBELLES = {
    "libre": "Libre (sans pause)",
    "limite": "Respecter la limite d'Android (28 SMS en 30 min)",
    "etale": "Étalé (une pause entre deux SMS)",
}
# Limite d'Android : 30 SMS en 30 minutes par application ; on garde 2 SMS de marge.
FENETRE_S = 30 * 60
MAX_FENETRE = 28
# Étalé : pause entre deux SMS (secondes), bornée pour ne pas faire attendre une requête trop longtemps.
PAUSE_DEFAUT_S = 5
PAUSE_MIN_S = 1
PAUSE_MAX_S = 20
# En mode libre, on prévient quand on approche de la limite d'Android (avant sa demande d'autorisation).
SEUIL_AVERTISSEMENT = 24

REGLAGES_PAR_DEFAUT = {"mode": "libre", "pause_s": PAUSE_DEFAUT_S}


def normaliser(brut) -> dict:
    """ Réglages sûrs : un mode inconnu ou une pause hors bornes retombent sur le défaut. """
    r = brut if isinstance(brut, dict) else {}
    mode = r.get("mode") if r.get("mode") in MODES else REGLAGES_PAR_DEFAUT["mode"]
    try:
        pause = int(r.get("pause_s", PAUSE_DEFAUT_S))
    except (TypeError, ValueError):
        pause = PAUSE_DEFAUT_S
    return {"mode": mode, "pause_s": max(PAUSE_MIN_S, min(PAUSE_MAX_S, pause))}


def lire(chemin: str) -> dict:
    try:
        with open(chemin, "r", encoding="utf-8") as f:
            return normaliser(json.load(f))
    except Exception:
        return dict(REGLAGES_PAR_DEFAUT)


def ecrire(chemin: str, reglages: dict) -> dict:
    propres = normaliser(reglages)
    os.makedirs(os.path.dirname(chemin) or ".", exist_ok=True)
    temporaire = f"{chemin}.tmp"
    with open(temporaire, "w", encoding="utf-8") as f:
        json.dump(propres, f)
    os.replace(temporaire, chemin)
    return propres


class PauseEnvoi(Exception):
    """ L'envoi est refusé pour l'instant (limite d'Android bientôt atteinte) : à renvoyer dans `attente` secondes. """

    def __init__(self, attente: float):
        super().__init__(f"Pause d'envoi : réessayez dans {int(attente) + 1} s")
        self.attente = attente


def message_pause(attente: float) -> str:
    """ Le détail renvoyé au logiciel : il le range parmi les causes passagères (renvoi automatique plus tard). """
    minutes = int(attente // 60) + 1
    return (
        f"Pause d'envoi : le téléphone garde une marge sous la limite d'Android (28 SMS en 30 minutes). "
        f"L'envoi reprendra dans environ {minutes} min : le SMS reste en attente."
    )


class Limiteur:
    """ Compte les envois récents et dit s'il faut attendre. Sûr pour plusieurs fils (le service reçoit des requêtes en parallèle). """

    def __init__(self, horloge=time.time):
        self._horloge = horloge
        self._envois = []
        self._verrou = threading.Lock()

    def _purger(self, maintenant: float) -> None:
        limite = maintenant - FENETRE_S
        self._envois = [t for t in self._envois if t > limite]

    def compte(self) -> int:
        """ Nombre de SMS partis dans la dernière fenêtre de 30 minutes. """
        with self._verrou:
            self._purger(self._horloge())
            return len(self._envois)

    def attente(self, reglages: dict) -> float:
        """ Secondes à attendre avant d'envoyer : 0 si on peut envoyer tout de suite. En mode « limite », une attente > 0 est un REFUS (PauseEnvoi). """
        mode = reglages.get("mode", "libre")
        maintenant = self._horloge()
        with self._verrou:
            self._purger(maintenant)
            if mode == "limite" and len(self._envois) >= MAX_FENETRE:
                return max(1.0, self._envois[0] + FENETRE_S - maintenant)
            if mode == "etale" and self._envois:
                return max(0.0, self._envois[-1] + reglages.get("pause_s", PAUSE_DEFAUT_S) - maintenant)
        return 0.0

    def noter(self) -> int:
        """ Un SMS est parti ; renvoie le nombre d'envois dans la fenêtre. """
        maintenant = self._horloge()
        with self._verrou:
            self._purger(maintenant)
            self._envois.append(maintenant)
            return len(self._envois)

    def proche_de_la_limite(self) -> bool:
        return self.compte() >= SEUIL_AVERTISSEMENT


def preparer_envoi(limiteur: Limiteur, reglages: dict, dormir=time.sleep) -> None:
    """ À appeler juste avant d'envoyer : attend (mode étalé) ou lève PauseEnvoi (mode limite). """
    attente = limiteur.attente(reglages)
    if attente <= 0:
        return
    if reglages.get("mode") == "limite":
        raise PauseEnvoi(attente)
    dormir(min(attente, PAUSE_MAX_S))
