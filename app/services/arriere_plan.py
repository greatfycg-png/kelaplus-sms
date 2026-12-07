""" Fonctionnement en arrière-plan — ajout Kelaplus.

Pour que Kelaplus SMS envoie les SMS même écran éteint, application fermée ou après un redémarrage du téléphone :

  - le service d'avant-plan (appSvc.py) reste en marche (notification permanente) ;
  - au redémarrage du téléphone, un récepteur (BootReceiver.java) le relance, sauf si l'utilisateur l'a désactivé (drapeau `no_boot.flag`) ;
  - l'économie de batterie d'Android ne doit pas l'arrêter : on demande à l'utilisateur de la lever pour l'application ;
  - le service écrit un « battement » (`battement.txt`) toutes les 30 secondes : s'il redémarre longtemps après le dernier, c'est qu'Android l'avait arrêté
    (alertes.py prévient alors l'utilisateur).

Les fonctions de fichier sont pures (dossier passé en argument, testées) ; les fonctions Android sont sans effet ailleurs.
"""

import os
import time
from os.path import join

from services.config import app_name
from services.pathMgr import get_os_platform

platform = get_os_platform()

# Commande à lancer UNE fois depuis un ordinateur (USB, débogage activé) pour lever la limite d'Android sur les SMS en masse.
COMMANDE_ADB = "adb shell settings put global sms_outgoing_check_max_count 100000"

if platform == "android":
    from android.storage import app_storage_path

    _base = app_storage_path()
else:
    from services.pathMgr import get_user_data_dir

    _base = get_user_data_dir(app_name)

DOSSIER_CONFIG = join(_base, "config")


# ── Démarrage avec le téléphone (drapeau lu par BootReceiver.java) ─────────────────────────────────────────────────────────────────


def _drapeau(dossier: str) -> str:
    return join(dossier, "no_boot.flag")


def demarrage_telephone_actif(dossier: str = DOSSIER_CONFIG) -> bool:
    """ Actif par défaut : seul un drapeau « no_boot.flag » le désactive (ainsi, en cas de doute, le service démarre). """
    return not os.path.exists(_drapeau(dossier))


def regler_demarrage_telephone(actif: bool, dossier: str = DOSSIER_CONFIG) -> None:
    os.makedirs(dossier, exist_ok=True)
    if actif:
        try:
            os.remove(_drapeau(dossier))
        except FileNotFoundError:
            pass
    else:
        with open(_drapeau(dossier), "w", encoding="utf-8") as f:
            f.write("1")


# ── Battement du service ───────────────────────────────────────────────────────────────────────────────────────────────────────────


def _fichier_battement(dossier: str) -> str:
    return join(dossier, "battement.txt")


def ecrire_battement(dossier: str = DOSSIER_CONFIG, maintenant: float = None) -> None:
    os.makedirs(dossier, exist_ok=True)
    with open(_fichier_battement(dossier), "w", encoding="utf-8") as f:
        f.write(str(maintenant if maintenant is not None else time.time()))


def lire_battement(dossier: str = DOSSIER_CONFIG):
    """ Heure du dernier battement du service, ou None s'il n'a jamais battu (première installation). """
    try:
        with open(_fichier_battement(dossier), "r", encoding="utf-8") as f:
            return float(f.read().strip())
    except Exception:
        return None


def effacer_battement(dossier: str = DOSSIER_CONFIG) -> None:
    """ Arrêt voulu du service (bouton « Arrêter » ou fermeture normale) : le prochain démarrage ne passera pas pour une interruption d'Android. """
    try:
        os.remove(_fichier_battement(dossier))
    except FileNotFoundError:
        pass


def ecart_depuis_dernier_battement(dossier: str = DOSSIER_CONFIG, maintenant: float = None):
    """ Secondes écoulées depuis le dernier battement (au démarrage du service : durée de l'interruption), ou None. """
    dernier = lire_battement(dossier)
    if dernier is None:
        return None
    return max(0.0, (maintenant if maintenant is not None else time.time()) - dernier)


# ── Android : batterie, permissions, réglages ───────────────────────────────────────────────────────────────────────────────────────


def _activite():
    from jnius import autoclass

    return autoclass("org.kivy.android.PythonActivity").mActivity


def economie_batterie_levee():
    """ True si Android ne limite pas l'application en arrière-plan ; False sinon ; None hors Android. """
    if platform != "android":
        return None
    try:
        from jnius import autoclass

        Context = autoclass("android.content.Context")
        activite = _activite()
        pm = activite.getSystemService(Context.POWER_SERVICE)
        return bool(pm.isIgnoringBatteryOptimizations(activite.getPackageName()))
    except Exception as e:
        print(f"Économie de batterie : état illisible : {e}")
        return None


def demander_levee_economie_batterie() -> bool:
    """ Ouvre la fenêtre d'Android « Autoriser l'application à fonctionner en arrière-plan ? ». Repli : la liste des applications non optimisées. """
    if platform != "android":
        return False
    from jnius import autoclass

    Intent = autoclass("android.content.Intent")
    Settings = autoclass("android.provider.Settings")
    Uri = autoclass("android.net.Uri")
    activite = _activite()
    try:
        intention = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
        intention.setData(Uri.parse("package:" + activite.getPackageName()))
        activite.startActivity(intention)
        return True
    except Exception as e:
        print(f"Demande directe impossible, liste des applications : {e}")
    try:
        activite.startActivity(Intent(Settings.ACTION_IGNORE_BATTERY_OPTIMIZATION_SETTINGS))
        return True
    except Exception as e:
        print(f"Réglages de batterie indisponibles : {e}")
        return False


def ouvrir_parametres_application() -> bool:
    """ Les réglages d'Android pour CETTE application (autorisations, batterie, démarrage automatique). """
    if platform != "android":
        return False
    from jnius import autoclass

    Intent = autoclass("android.content.Intent")
    Settings = autoclass("android.provider.Settings")
    Uri = autoclass("android.net.Uri")
    activite = _activite()
    intention = Intent(Settings.ACTION_APPLICATION_DETAILS_SETTINGS)
    intention.setData(Uri.fromParts("package", activite.getPackageName(), None))
    activite.startActivity(intention)
    return True


# Écrans de « démarrage automatique » des constructeurs qui arrêtent les applications en arrière-plan (essayés dans l'ordre).
ECRANS_DEMARRAGE_AUTO = (
    ("com.miui.securitycenter", "com.miui.permcenter.autostart.AutoStartManagementActivity"),  # Xiaomi
    ("com.huawei.systemmanager", "com.huawei.systemmanager.startupmgr.ui.StartupNormalAppListActivity"),  # Huawei
    ("com.coloros.safecenter", "com.coloros.safecenter.permission.startup.StartupAppListActivity"),  # Oppo
    ("com.oppo.safe", "com.oppo.safe.permission.startup.StartupAppListActivity"),  # Oppo (ancien)
    ("com.vivo.permissionmanager", "com.vivo.permissionmanager.activity.BgStartUpManagerActivity"),  # Vivo
    ("com.samsung.android.lool", "com.samsung.android.sm.battery.ui.BatteryActivity"),  # Samsung
    ("com.transsion.phonemaster", "com.cyin.himgr.autostart.AutoStartActivity"),  # Tecno, Infinix, itel
)


def ouvrir_demarrage_automatique() -> bool:
    """ Ouvre l'écran « démarrage automatique » du constructeur (Xiaomi, Huawei, Oppo, Vivo, Samsung, Tecno…) s'il existe ; sinon les réglages de l'application. """
    if platform != "android":
        return False
    from jnius import autoclass

    Intent = autoclass("android.content.Intent")
    ComponentName = autoclass("android.content.ComponentName")
    activite = _activite()
    for paquet, classe in ECRANS_DEMARRAGE_AUTO:
        try:
            intention = Intent()
            intention.setComponent(ComponentName(paquet, classe))
            activite.startActivity(intention)
            return True
        except Exception:
            continue
    return ouvrir_parametres_application()


def permission_sms_accordee():
    """ True si l'autorisation d'envoyer des SMS est accordée ; None hors Android. """
    if platform != "android":
        return None
    try:
        from jnius import autoclass

        PackageManager = autoclass("android.content.pm.PackageManager")
        try:
            contexte = autoclass("org.kivy.android.PythonService").mService
            if contexte is None:
                raise ValueError
        except Exception:
            contexte = _activite()
        return int(contexte.checkSelfPermission("android.permission.SEND_SMS")) == PackageManager.PERMISSION_GRANTED
    except Exception as e:
        print(f"Permission SMS : état illisible : {e}")
        return None
