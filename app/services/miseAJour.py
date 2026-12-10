""" Mise à jour de Kelaplus SMS — ajout Kelaplus.

L'application demande à GitHub la dernière version publiée (dépôt greatfycg-png/kelaplus-sms). Si elle est plus récente que celle installée, elle le
propose ; « Mettre à jour » télécharge le fichier signé KelaplusSMS.apk (lien fixe), que l'on ouvre pour l'installer par-dessus : réglages, historique
et connexions avec Kelaplus sont gardés (même signature).
"""

import os
import re

DEPOT = "greatfycg-png/kelaplus-sms"
API_DERNIERE = f"https://api.github.com/repos/{DEPOT}/releases/latest"
LIEN_APK = f"https://github.com/{DEPOT}/releases/latest/download/KelaplusSMS.apk"


def version_tuple(version: str) -> tuple:
    """ « v1.4.0 », « 1.4 » → (1, 4, 0) ; les parties non numériques sont ignorées. """
    nombres = [int(x) for x in re.findall(r"\d+", str(version or ""))[:3]]
    return tuple(nombres + [0] * (3 - len(nombres)))


def plus_recente(distante: str, locale: str) -> bool:
    return version_tuple(distante) > version_tuple(locale)


def derniere_version(delai: float = 8.0) -> dict | None:
    """ {"version": "1.5.0", "notes": "…"} de la dernière version publiée ; None sans internet ou en cas d'erreur. """
    try:
        import requests
        r = requests.get(API_DERNIERE, headers={"Accept": "application/vnd.github+json", "User-Agent": "KelaplusSMS"}, timeout=delai)
        if r.status_code != 200:
            return None
        j = r.json()
        tag = str(j.get("tag_name") or "")
        if not tag:
            return None
        return {"version": tag.lstrip("vV"), "notes": str(j.get("body") or "")[:600]}
    except Exception as e:
        print(f"Mise à jour : vérification impossible : {e}")
        return None


TAILLE_MINIMALE_APK = 1_000_000


def verifier_apk(chemin: str, taille_annoncee: int = 0) -> None:
    """ Refuse un fichier qui n'est manifestement pas l'APK complet (page d'erreur, téléchargement coupé) : ValueError. """
    taille = os.path.getsize(chemin)
    if taille < TAILLE_MINIMALE_APK:
        raise ValueError("Le fichier téléchargé est trop petit pour être l'application.")
    if taille_annoncee and taille != taille_annoncee:
        raise ValueError("Le téléchargement s'est arrêté avant la fin.")
    with open(chemin, "rb") as f:
        if f.read(2) != b"PK":
            raise ValueError("Le fichier téléchargé n'est pas une application Android.")


def telecharger(destination: str, progres=None, annule=None, lien: str = LIEN_APK, delai: float = 30.0) -> str:
    """ Télécharge l'APK dans `destination` (fichier « .part » puis renommé : jamais un fichier à moitié écrit sous le nom final).

    progres(fait, total) est appelé à chaque bloc (total = 0 s'il est inconnu) ; annule() renvoyant True interrompt (InterruptedError).
    ValueError si le fichier reçu n'est pas complet. Renvoie `destination`.
    """
    import requests

    os.makedirs(os.path.dirname(destination) or ".", exist_ok=True)
    part = destination + ".part"
    try:
        with requests.get(lien, stream=True, timeout=delai, allow_redirects=True, headers={"User-Agent": "KelaplusSMS"}) as r:
            r.raise_for_status()
            total = int(r.headers.get("Content-Length") or 0)
            fait = 0
            with open(part, "wb") as f:
                for bloc in r.iter_content(65536):
                    if annule and annule():
                        raise InterruptedError("Téléchargement annulé")
                    if not bloc:
                        continue
                    f.write(bloc)
                    fait += len(bloc)
                    if progres:
                        progres(fait, total)
        verifier_apk(part, total)
        os.replace(part, destination)
        return destination
    except BaseException:
        try:
            os.remove(part)
        except OSError:
            pass
        raise
