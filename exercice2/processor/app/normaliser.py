# Transforme une ligne brute (c'est a dire evenement brute) en événement canonique, ou la rejette avec un motif.


import json
import uuid
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

#Configurations
types = {"INITIE", "REUSSI", "ECHOUE", "REMBOURSE"}
types_v2 = {
    "payment.initiated": "INITIE",
    "payment.succeeded": "REUSSI",
    "payment.failed": "ECHOUE",
    "payment.refunded": "REMBOURSE"
}
canaux = {"TMONEY", "FLOOZ", "CARTE"}
montant_max = 2000000000 #tient dans un integer PostgreSQL: Un message ne doit jamais faire planter le batch


class Rejet(Exception):
    def __init__(self, motif, detail=""):
        self.motif = motif
        self.detail = detail


def lire(obj, *chemin):
    #Lit obj[a][b]... et renvoie None si un maillon manque
    for cle in chemin:
        if not isinstance(obj, dict):
            return None
        obj = obj.get(cle)
    return obj


def lire_montant(valeur):
    #Entier en XOF, que le montant arrive en v1 (c-a-d nombre ou texte) ou en v2 (ex: 2000.00)
    if isinstance(valeur, bool):
        raise Rejet("montant_invalide", repr(valeur))
    try:
        m = Decimal(str(valeur))
    except InvalidOperation:
        raise Rejet("montant_invalide", repr(valeur))
    if not m.is_finite() or m != m.to_integral_value() or m<0 or m > montant_max:
        raise Rejet("montant_invalide", repr(valeur))
    return int(m)


def horodatage_v1(texte):
    if texte is None:
        raise Rejet("champ-manquant", "ts")
    try:
        t = datetime.fromisoformat(texte)
    except (TypeError, ValueError):
        raise Rejet("horodatage_invalide", repr(texte))
    if t.tzinfo is None: # sans fuseau = UTC
        return t.replace(tzinfo=timezone.utc)
    return t.astimezone(timezone.utc)


def horodatage_v2(ms):
    if ms is None:
        raise Rejet("champ_manquant", "occurredAt")
    if isinstance(ms, bool) or not isinstance(ms, int):
        raise Rejet("horodatage_invalide", repr(ms))
    try:
        return datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(milliseconds=ms) #epoch en millisecondes
    except OverflowError:
        raise Rejet("horodatage_invalide", repr(ms))


def construire(version, event_id, type_, ts_utc, transaction_id, montant, devise, service_code, canal, region, motif_echec):
    #Controle communs aux deux versions, puis évenement canonique
    for nom, valeur in (("event_id", event_id), ("type", type_), ("transaction_id", transaction_id), ("montant", montant), ("service_code", service_code), ("canal", canal)):
        if valeur is None or valeur == "":
            raise Rejet("champ_manquant", nom)
    try:
        event_id = str(uuid.UUID(str(event_id)))
    except ValueError:
        raise Rejet("event_id_invalide", repr(event_id))
    if type_ not in types:
        raise Rejet("type_non_reconnu", repr(type_))
    if devise != "XOF":
        raise Rejet("devise_non_reconnu", repr(devise))
    if canal not in canaux:
        raise Rejet("canal_non_reconnu", repr(canal))
    return {
        "event_id": event_id,
        "source_version": version,
        "type": type_,
        "ts_utc": ts_utc,
        "transaction_id": str(transaction_id),
        "montant_xof": lire_montant(montant),
        "service_code": str(service_code),
        "canal": canal,
        "region": region or None,
        "motif_echec": motif_echec or None
    }


def depuis_v1(o):
    return construire(
        version=1,
        event_id=o.get("event_id"),
        type_=str(o.get("type")).removeprefix("PAIEMENT_"),
        ts_utc =horodatage_v1(o.get("ts")),
        transaction_id=o.get("transaction_id"),
        montant=o.get("montant"),
        devise=o.get("devise"),
        service_code=o.get("service_code"),
        canal=o.get("canal"),
        region=o.get("region"),
        motif_echec=o.get("motif_echec")
    )


def depuis_v2(o):
    methode = lire(o, "payment", "method")
    fournisseur = lire(o, "payment", "provider")
    # carte_bancaire --> CARTE, sinon le fournisseur a.k.a tmoney ou flooz
    canal = "CARTE" if methode == "carte_bancaire" else (str(fournisseur).upper() if fournisseur else None)
    return construire(
        version=2,
        event_id=o.get("eventId"),
        type_=types_v2.get(o.get("eventType"), o.get("eventType")),
        # Lorsque le type est inconnu: le garder comme ca pour motif de rejet
        ts_utc =horodatage_v2(o.get("occurredAt")),
        transaction_id=lire(o, "tx", "id"),
        montant=lire(o, "tx", "amount"),
        devise=lire(o, "tx", "currency"),
        service_code=lire(o, "service", "code"),
        canal=canal,
        region=lire(o, "geo", "region"),
        motif_echec=lire(o, "failure", "code")
    )


def normaliser(ligne):
    #Ici on normalise une ligne brute en ligne canonique, cette foonction lève Rejet avec un motif sinon
    if ligne.strip() == "":
        raise Rejet("ligne_vide")
    try:
        o = json.loads(ligne)
    except json.JSONDecodeError as e:
        raise Rejet("json_invalide", str(e))
    if not isinstance(o, dict):
        raise Rejet("pas_un_objet", ligne[:100])

    version = o.get("schema_version", 1) #absent = v1
    if version == 1:
        return depuis_v1(o)
    if version == 2:
        return depuis_v2(o)
    raise Rejet("version_inconnue", repr(version))
    