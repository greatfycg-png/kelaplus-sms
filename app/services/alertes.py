""" Alertes du téléphone — ajout Kelaplus.

Quand quelque chose empêche les SMS de partir, le téléphone le dit par une notification (en plus de ce que le logiciel affiche dans « Messages en
attente ») : envois en échec, relais internet injoignable depuis un moment, permission SMS retirée, service interrompu par Android (économie de batterie),
approche de la limite d'envoi en masse. Chaque alerte est espacée (jamais la même plus d'une fois par délai) pour ne pas harceler.

La logique (espacement, regroupement des échecs) est pure et testée ; l'affichage de la notification passe par Android (`_afficher`), sans effet ailleurs.
Un interrupteur « Alertes du téléphone » (réglages) les coupe : `alertes.json` dans le dossier de configuration.
"""

import json
import os
import threading
import time
from os.path import join

from services.pathMgr import get_os_platform

platform = get_os_platform()

CANAL_ID = "kelaplus_sms_alertes"
CANAL_NOM = "Alertes Kelaplus SMS"

# Délais minimaux entre deux alertes du même genre (secondes).
DELAI_ECHEC_S = 15 * 60
DELAI_RELAIS_S = 60 * 60
DELAI_PERMISSION_S = 6 * 60 * 60
DELAI_INTERRUPTION_S = 30 * 60
DELAI_MASSE_S = 60 * 60
# Le relais est dit injoignable après ce nombre d'échecs de suite ET cette durée.
RELAIS_ECHECS_MIN = 5
RELAIS_DUREE_MIN_S = 10 * 60
# Le service est dit « interrompu » quand son dernier battement date de plus que cela au redémarrage.
INTERRUPTION_MIN_S = 3 * 60


def _fichier_reglage(dossier: str) -> str:
    return join(dossier, "alertes.json")


def alertes_actives(dossier: str) -> bool:
    try:
        with open(_fichier_reglage(dossier), "r", encoding="utf-8") as f:
            return bool(json.load(f).get("actives", True))
    except Exception:
        return True


def regler_alertes(dossier: str, actives: bool) -> None:
    os.makedirs(dossier, exist_ok=True)
    with open(_fichier_reglage(dossier), "w", encoding="utf-8") as f:
        json.dump({"actives": bool(actives)}, f)


class Espaceur:
    """ « Cette alerte peut-elle partir maintenant ? » : jamais deux fois la même (même clé) avant son délai. """

    def __init__(self, horloge=time.time):
        self._horloge = horloge
        self._dernieres = {}
        self._verrou = threading.Lock()

    def peut(self, cle: str, delai_s: float) -> bool:
        maintenant = self._horloge()
        with self._verrou:
            derniere = self._dernieres.get(cle)
            if derniere is not None and maintenant - derniere < delai_s:
                return False
            self._dernieres[cle] = maintenant
            return True

    def oublier(self, cle: str) -> None:
        with self._verrou:
            self._dernieres.pop(cle, None)


class Alertes:
    """ `afficher(titre, texte)` fait paraître la notification ; `dossier` : où se trouve l'interrupteur des alertes. """

    def __init__(self, dossier: str, afficher=None, horloge=time.time):
        self.dossier = dossier
        self._afficher = afficher or _afficher_android
        self._espaceur = Espaceur(horloge)
        self._echecs = 0
        self._derniere_raison = ""
        self._verrou = threading.Lock()

    def _envoyer(self, cle: str, delai_s: float, titre: str, texte: str) -> bool:
        if not alertes_actives(self.dossier):
            return False
        if not self._espaceur.peut(cle, delai_s):
            return False
        try:
            self._afficher(titre, texte)
            return True
        except Exception as e:  # une notification qui échoue ne doit jamais gêner l'envoi des SMS
            print(f"Alerte non affichée : {e}")
            return False

    # -- les alertes
    def echec_envoi(self, raison: str = "") -> bool:
        """ Un SMS n'a pas pu partir : la première fois tout de suite, puis un résumé toutes les 15 minutes au plus. """
        with self._verrou:
            self._echecs += 1
            self._derniere_raison = raison or self._derniere_raison
            n, motif = self._echecs, self._derniere_raison
        texte = "Un SMS n'a pas pu partir" if n == 1 else f"{n} SMS n'ont pas pu partir"
        texte += f" ({motif})." if motif else " : vérifiez la permission SMS, la carte SIM et le réseau mobile."
        texte += " Ils restent en attente dans Kelaplus et seront renvoyés."
        envoyee = self._envoyer("echec", DELAI_ECHEC_S, "Kelaplus SMS : envoi en échec", texte)
        if envoyee:
            with self._verrou:
                self._echecs = 0
        return envoyee

    def envoi_reussi(self) -> None:
        """ Un SMS est parti : les échecs passés sont oubliés, la prochaine panne sera de nouveau signalée tout de suite. """
        with self._verrou:
            self._echecs = 0
        self._espaceur.oublier("echec")

    def relais_injoignable(self, echecs: int, depuis_s: float) -> bool:
        if echecs < RELAIS_ECHECS_MIN or depuis_s < RELAIS_DUREE_MIN_S:
            return False
        minutes = int(depuis_s // 60)
        return self._envoyer(
            "relais",
            DELAI_RELAIS_S,
            "Kelaplus SMS : relais en ligne injoignable",
            f"Le téléphone n'arrive plus à joindre le relais internet depuis {minutes} min (pas de connexion ?). Sur le Wi-Fi de l'école, les envois restent possibles.",
        )

    def relais_retabli(self) -> None:
        """ Le relais répond de nouveau : la prochaine coupure sera de nouveau signalée. """
        self._espaceur.oublier("relais")

    def permission_sms_retiree(self) -> bool:
        return self._envoyer(
            "permission",
            DELAI_PERMISSION_S,
            "Kelaplus SMS : permission SMS retirée",
            "Android a retiré l'autorisation d'envoyer des SMS. Ouvrez Kelaplus SMS ▸ Réglages et autorisez « SMS », sinon aucun message ne partira.",
        )

    def service_interrompu(self, ecart_s: float) -> bool:
        if ecart_s < INTERRUPTION_MIN_S:
            return False
        minutes = int(ecart_s // 60)
        return self._envoyer(
            "interruption",
            DELAI_INTERRUPTION_S,
            "Kelaplus SMS : service redémarré",
            f"Le téléphone avait arrêté Kelaplus SMS pendant environ {minutes} min (économie de batterie ?). Il est reparti. "
            "Ouvrez Réglages ▸ Fonctionner en arrière-plan pour retirer cette limite.",
        )

    def approche_limite_masse(self, nombre: int) -> bool:
        return self._envoyer(
            "masse",
            DELAI_MASSE_S,
            "Kelaplus SMS : envoi en masse",
            f"{nombre} SMS sont partis en moins de 30 minutes : Android va peut-être demander son autorisation. "
            "Ouvrez Réglages ▸ Envoi en masse pour l'éviter.",
        )


# ── Affichage Android ──────────────────────────────────────────────────────────────────────────────────────────────────────────────


def _contexte():
    from jnius import autoclass

    try:
        service = autoclass("org.kivy.android.PythonService").mService
        if service is not None:
            return service
    except Exception:
        pass
    return autoclass("org.kivy.android.PythonActivity").mActivity


def _afficher_android(titre: str, texte: str) -> None:
    """ Notification Android (canal à forte importance). Sans effet hors Android. """
    if platform != "android":
        print(f"[alerte] {titre} : {texte}")
        return
    from jnius import autoclass

    contexte = _contexte()
    Context = autoclass("android.content.Context")
    try:
        NotificationChannel = autoclass("android.app.NotificationChannel")
    except Exception:
        NotificationChannel = None  # Android 7 et moins
    NotificationManager = autoclass("android.app.NotificationManager")
    Builder = autoclass("android.app.Notification$Builder")
    BigTextStyle = autoclass("android.app.Notification$BigTextStyle")
    PendingIntent = autoclass("android.app.PendingIntent")

    gestionnaire = contexte.getSystemService(Context.NOTIFICATION_SERVICE)
    # Android 8 et plus : les notifications passent par un « canal » ; Android 7 (API 24-25) n'en a pas (la classe n'existe pas).
    avec_canal = int(autoclass("android.os.Build$VERSION").SDK_INT) >= 26
    if avec_canal:
        canal = NotificationChannel(CANAL_ID, CANAL_NOM, NotificationManager.IMPORTANCE_HIGH)
        canal.setDescription("Problèmes d'envoi, relais injoignable, permission retirée.")
        gestionnaire.createNotificationChannel(canal)

    ouvrir = contexte.getPackageManager().getLaunchIntentForPackage(contexte.getPackageName())
    intention = PendingIntent.getActivity(contexte, 0, ouvrir, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT) if ouvrir else None

    constructeur = Builder(contexte, CANAL_ID) if avec_canal else Builder(contexte)
    constructeur.setContentTitle(titre)
    constructeur.setContentText(texte)
    constructeur.setStyle(BigTextStyle().bigText(texte))
    constructeur.setSmallIcon(contexte.getApplicationInfo().icon)
    constructeur.setAutoCancel(True)
    if not avec_canal:
        constructeur.setPriority(1)  # PRIORITY_HIGH : sans canal, c'est la notification elle-même qui porte l'importance
    if intention is not None:
        constructeur.setContentIntent(intention)
    gestionnaire.notify(int(time.time()) % 2_000_000_000, constructeur.build())
