import hashlib
import secrets
import asyncio
from threading import Thread
import sys
from os.path import dirname, abspath, join, exists
import json
#from functools import partial

from fastapi import FastAPI, Request, HTTPException, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from pydantic import BaseModel
import uvicorn

# local imports
from services.pathMgr import get_os_platform
from services.smsApi import SmsCrossPlatform, clean_and_validate_phone
from services.logSvc import LogService
from services.config import app_name, __version__ as app_version
from services import pairing
from services import relaisSms
from services import historique
from services import simRouting
from services import soldeSms
from services import rythme
from services import alertes

# OS specific
#try:
#    from kivy.utils import platform
#except ImportError:
#    if sys.platform.startswith("win"):
#        platform = "win"
#    elif sys.platform.startswith("linux"):
#        platform = "linux"
#    else:
#        platform = "unknown"

## global vars / obj
platform = get_os_platform()
logger = None
sms_api = SmsCrossPlatform()

## OS specific setups
# for android
if platform == "android":
    from android.storage import app_storage_path
    from jnius import autoclass
    base_path = app_storage_path()
#for other platforms like windows or linux
else:
    from services.serialMgr import SerialConDesktop
    from services.pathMgr import get_user_data_dir
    base_path = get_user_data_dir(app_name)
    serial_mgr = SerialConDesktop()

config_dir = join(base_path, 'config')

# Kelaplus : rythme d'envoi (envoi en masse, services/rythme.py) et alertes du téléphone (services/alertes.py).
fichier_rythme = join(config_dir, 'rythme.json')
limiteur_envois = rythme.Limiteur()
alertes_telephone = alertes.Alertes(config_dir)

## Functions

def set_serial_port(
    port:str, 
    baud_rate: int | None = 115200,
    timeout: int = 3,
    write_timeout: int = 5
):
    set_ok = False
    network_provider = "none"
    if platform != "android":
        set_ok = serial_mgr.initialize_gsm_module(
            port,
            baud_rate,
            timeout,
            write_timeout
        )
        network_provider = serial_mgr.get_net_operator()
        if set_ok:
            sms_api.set_serial_connection(serial_mgr)
    return set_ok, network_provider

def set_api_logger(log_obj:LogService):
    global logger
    logger = log_obj

def log_activities(message:str):
    if logger:
        Thread(
            target=logger.write_log,
            kwargs={
                "message": message
            },
            daemon=True
        ).start()

def hash_api_key(raw_key: str) -> str:
    """Hash the raw key using SHA-256."""
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

def generate_new_api_key() -> str:
    # Generate a high-entropy secret token
    new_raw_key = secrets.token_urlsafe(32)
    new_raw_key = f"osms_{new_raw_key}"
    # Hash and store in your DB
    new_hashed_key = hash_api_key(new_raw_key)
    app_api_keys = {
        new_hashed_key: {
            "name": "opensms",
            "scopes": ["sms:write"]
        }
    }
    keys_path = join(config_dir, "keys.json")
    with open(keys_path, "w") as kf:
        json.dump(app_api_keys, kf)
    print("Created/updated the API key")
    log_activities("Created/updated the API key")
    return new_raw_key

def get_api_keys() -> dict:
    keys_path = join(config_dir, "keys.json")
    api_keys = {}
    if exists(keys_path):
        with open(keys_path, "r") as kf:
            api_keys = json.load(kf)
    return api_keys

def envoyer_sms_direct(number: str, text: str, nom_client: str = "") -> bool:
    """ Envoie un SMS par la carte SIM du téléphone (Wi-Fi : POST /sms/ ; internet : relais, services/relaisSms.py). ValueError si le numéro est inutilisable. """
    valid_phone = clean_and_validate_phone(number)
    if not valid_phone:
        raise ValueError("Invalid phone number")

    # Kelaplus : téléphone double SIM, la SIM de l'opérateur du destinataire (06 → MTN, 05/04 → Airtel ; services/simRouting.py).
    sim = None
    try:
        sim = simRouting.choisir_sim(valid_phone, simRouting.sims_actives(), simRouting.lire_reglages())
    except Exception as e:
        print(f"SIM : choix impossible, SIM par défaut : {e}")
    # Rythme d'envoi : en mode « limite », PauseEnvoi refuse l'envoi quand la limite d'Android est proche ; en mode « étalé », on attend un peu.
    reglages_rythme = rythme.lire(fichier_rythme)
    try:
        rythme.preparer_envoi(limiteur_envois, reglages_rythme)
    except rythme.PauseEnvoi as pause:
        log_activities(f"Envoi en pause (limite d'Android) : {int(pause.attente)} s")
        raise
    stat = sms_api.send_sms(valid_phone, text, sim["id"] if sim else None)
    # Kelaplus : chaque envoi est gardé dans l'historique du téléphone (onglet « Historique »).
    try:
        historique.ajouter(valid_phone, text, bool(stat), nom_client, sim["operateur"] if sim else "")
    except Exception as e:
        print(f"Historique non enregistré : {e}")
    if stat:
        print(f"SMS dispatched to: {valid_phone}")
        log_activities(f"SMS dispatched to: {valid_phone}")
        envois = limiteur_envois.noter()
        alertes_telephone.envoi_reussi()
        # Sans rythme réglé, on prévient avant qu'Android ne demande son autorisation (envoi en masse).
        if reglages_rythme.get("mode") == "libre" and envois >= rythme.SEUIL_AVERTISSEMENT:
            alertes_telephone.approche_limite_masse(envois)
    else:
        print(f"SMS failed to: {valid_phone}")
        log_activities(f"SMS failed to: {valid_phone}")
        alertes_telephone.echec_envoi()
    return bool(stat)

# data formatting for request
class SmsData(BaseModel):
    number: str
    text: str
    #sub_text: str | None = None

class ControlData(BaseModel):
    """
    This is not yet implemented. Placeholder only.
    """
    api: str

# FastAPI app
app = FastAPI()
security = HTTPBearer()

# api server class with callback function
class PosiApiServer:

    def __init__(self, host="0.0.0.0", port=9292):
        self.host = host
        self.port = port
        self.kivyCallback = None
        self.server: uvicorn.Server | None = None
        self.thread: Thread | None = None

    # ----------------------------
    # Control callback
    # ----------------------------
    def set_control_caller(self, callback=None):
        self.controlCallback = callback

    # ----------------------------
    # Kivy callback
    # ----------------------------
    def set_kivy_caller(self, callback=None):
        self.kivyCallback = callback

    # ----------------------------
    # Internal server runner
    # ----------------------------
    def _run(self, port=None):
        final_port = port if port else self.port
        config = uvicorn.Config(
            app,
            host=self.host,
            port=final_port,
            log_level="info",
            loop="asyncio"
        )
        try:
            self.server = uvicorn.Server(config)
            app.state.server = self  # attach instance
            asyncio.run(self.server.serve())
        except OSError as e:
            err_msg = f"Error while port binding {final_port}: {e}"
            print(f"Error while port binding {final_port}: {e}")
            log_activities(f"Server Error: {err_msg}")
            if self.controlCallback:
                self.controlCallback("bind_error", str(e))
        except Exception as e:
            err_msg = f"Error while starting the server: {e}"
            print(f"Server error: {e}")
            log_activities(err_msg)
            if self.controlCallback:
                self.controlCallback("error", str(e))
        finally:
            self.server = None

    # ----------------------------
    # Public start
    # ----------------------------
    def start(self, port=None):
        if self.thread and self.thread.is_alive():
            print("Server already running")
            return
        self.thread = Thread(
            target=self._run,
            kwargs={
                "port": port
            },
            daemon=True
        )
        self.thread.start()
        print("FastAPI started")

    # ----------------------------
    # Public stop
    # ----------------------------
    def stop(self):
        if self.server:
            print("Stopping FastAPI...")
            self.server.should_exit = True
        if self.thread:
            self.thread.join(timeout=5)
        self.server = None
        self.thread = None
        print("FastAPI stopped")

# handle post requests

async def verify_api_key(
    request: Request,
    credentials: HTTPAuthorizationCredentials = Depends(security)
) -> dict:
    client_ip = request.client.host if request.client else "unknown"
    raw_token = credentials.credentials
    hashed_token = hash_api_key(raw_token)

    # 1. Lookup candidate in DB by hash
    app_api_keys = get_api_keys()
    client_info = app_api_keys.get(hashed_token)

    # 2. Timing-safe comparison against stored hash
    if not client_info or not secrets.compare_digest(
        hashed_token,
        hash_api_key(raw_token)
    ):
        print(f"Authentication failed from IP: {client_ip}")
        log_activities(f"Authentication failed from IP: {client_ip}")
        raise HTTPException(
            status_code=401,
            detail="Invalid or expired API key",
        )
    return client_info

@app.post("/sms/")
async def process_sms_req(
    item: SmsData,
    request: Request,
    client: dict = Depends(verify_api_key)
):
    server: PosiApiServer = request.app.state.server

    client_ip = request.client.host if request.client else "unknown"
    print(f"Authenticated request from: {client_ip}")
    log_activities(f"Authenticated request from: {client_ip}")

    try:
        stat = envoyer_sms_direct(item.number, item.text, (client or {}).get("name", ""))
    except ValueError:
        raise HTTPException(
            status_code=400,
            detail="Invalid phone number",
        )
    except rythme.PauseEnvoi as pause:
        # Cause passagère : Kelaplus garde le SMS en attente et le renvoie tout seul.
        raise HTTPException(status_code=503, detail=rythme.message_pause(pause.attente))

    if server.kivyCallback:
        Thread(
            target=server.kivyCallback,
            kwargs={
                "stat": stat
            },
            daemon=True
        ).start()

    return {"stat": stat}

# --- Jumelage avec Kelaplus (voir services/pairing.py) -----------------------------------------------------------------------

class PairData(BaseModel):
    poste: str = "Ordinateur"
    ecole: str = ""

def _soldes_sans_erreur() -> list:
    try:
        return soldeSms.resume_pour_kelaplus(historique.envois(historique.MAX_ENVOIS))
    except Exception as e:
        print(f"Solde SMS illisible : {e}")
        return []

@app.get("/kelaplus/ping")
async def kelaplus_ping():
    """ Sans clé : permet à Kelaplus de trouver ce téléphone sur le réseau. Ne révèle que le nom de l'appareil. """
    return {
        "service": "kelaplus-sms",
        "version": app_version,
        # Identité stable : Kelaplus retrouve ce téléphone même si sa box lui donne une autre adresse.
        "id": pairing.identifiant(),
        "appareil": pairing.nom_appareil(),
        "ordinateurs": len(pairing.ordinateurs_connectes()),
        # Solde de SMS de chaque SIM (opérateur ou estimation) : Kelaplus l'affiche à côté du téléphone.
        "soldes": _soldes_sans_erreur(),
    }

@app.post("/kelaplus/pair")
async def kelaplus_pair(item: PairData, request: Request):
    """ Kelaplus demande à se connecter : rien n'est accordé ici, l'utilisateur doit autoriser sur le téléphone. """
    client_ip = request.client.host if request.client else "unknown"
    demande = pairing.creer_demande(item.poste, item.ecole)
    log_activities(f"Demande de connexion de Kelaplus ({item.poste}) depuis {client_ip}")
    return {"id": demande["id"], "statut": demande["statut"], "delai": pairing.DUREE_DEMANDE_S}

@app.get("/kelaplus/pair/{id_demande}")
async def kelaplus_pair_etat(id_demande: str):
    """ Kelaplus attend la réponse : « attente », « accepte » (avec la clé, une seule fois), « refuse » ou « expire ». """
    etat = pairing.etat_demande(id_demande)
    if etat.get("statut") == "accepte":
        log_activities("Kelaplus connecté : la clé a été remise à l'ordinateur")
    return etat

class RelaisData(BaseModel):
    url: str
    cle: str
    canal: str
    secret: str
    poste: str = ""

# SMS par internet : les accès au relais remis par l'ordinateur (services/relaisSms.py).
fichier_relais_sms = join(config_dir, "relais_sms.json")

def traiter_demande_relais(demande: dict):
    """ Une demande venue du relais internet : un SMS à envoyer, ou une simple vérification (ping). Renvoie (statut, corps) comme le ferait POST /sms/. """
    if demande.get("c") == "ping":
        return 200, {"service": "kelaplus-sms", "version": app_version, "appareil": pairing.nom_appareil(), "soldes": _soldes_sans_erreur()}
    try:
        ok = envoyer_sms_direct(str(demande.get("number", "")), str(demande.get("text", "")), "internet")
    except ValueError:
        return 400, {"detail": "Invalid phone number"}
    except rythme.PauseEnvoi as pause:
        return 503, {"detail": rythme.message_pause(pause.attente)}
    return (200, {"stat": True}) if ok else (500, {"detail": "Le téléphone n'a pas pu envoyer le SMS (permission SMS, carte SIM ou réseau)."})

relais_sms = relaisSms.RelaisSms(traiter_demande_relais, fichier_relais_sms, alerte=alertes_telephone)

@app.post("/kelaplus/relais")
async def kelaplus_relais(item: RelaisData, request: Request, client: dict = Depends(verify_api_key)):
    """ L'ordinateur jumelé remet l'accès au relais internet (sur le Wi-Fi, avec sa clé API) : le téléphone peut ensuite recevoir ses demandes d'envoi de partout. """
    if not relaisSms.enregistrer_acces(fichier_relais_sms, item.model_dump()):
        raise HTTPException(status_code=400, detail="Accès au relais invalide")
    log_activities(f"SMS par internet activé pour {item.poste or 'un ordinateur'}")
    return {"ok": True, "version": app_version}

@app.post("/control/")
async def internal_control(item: ControlData, request: Request):
    server: PosiApiServer = request.app.state.server
    return item

# test locally
if __name__ == "__main__":
    apiServ = PosiApiServer()
    #apiServ.set_kivy_caller(kivy_func)
    apiServ.start()
