""" Installation de la mise à jour téléchargée dans l'application — ajout Kelaplus.

Le fichier est téléchargé dans le cache de l'application (cache/maj/KelaplusSMS.apk), puis l'installateur d'Android est ouvert dessus par le petit
module Java ApkInstaller (javaSrc/…/ApkInstaller.java, ApkProvider.java). Sans effet hors Android.
"""

import os
from os.path import join

from services.pathMgr import get_os_platform

platform = get_os_platform()

NOM_FICHIER = "KelaplusSMS.apk"


def _activite():
    from jnius import autoclass

    return autoclass("org.kivy.android.PythonActivity").mActivity


def dossier_telechargement() -> str:
    """ cache/maj de l'application (le seul dossier servi à l'installateur) ; sur ordinateur, un dossier temporaire. """
    if platform == "android":
        base = str(_activite().getCacheDir().getAbsolutePath())
    else:
        import tempfile

        base = tempfile.gettempdir()
    dossier = join(base, "maj")
    os.makedirs(dossier, exist_ok=True)
    return dossier


def chemin_apk() -> str:
    return join(dossier_telechargement(), NOM_FICHIER)


def _java():
    from jnius import autoclass

    return autoclass("com.greatfy.kelaplussms.ApkInstaller")


def peut_installer():
    """ True si Android autorise Kelaplus SMS à installer une application (Android 8+ : « Installer des applications inconnues »). None hors Android. """
    if platform != "android":
        return None
    try:
        return bool(_java().peutInstaller(_activite()))
    except Exception as e:
        print(f"Installation : autorisation illisible : {e}")
        return True  # au doute, on laisse Android répondre lui-même


def ouvrir_autorisation() -> bool:
    if platform != "android":
        return False
    try:
        return bool(_java().ouvrirAutorisation(_activite()))
    except Exception as e:
        print(f"Installation : réglage inaccessible : {e}")
        return False


def installer() -> bool:
    """ Ouvre l'installateur d'Android sur le fichier téléchargé. """
    if platform != "android":
        return False
    try:
        return bool(_java().installer(_activite(), NOM_FICHIER))
    except Exception as e:
        print(f"Installation impossible : {e}")
        return False
