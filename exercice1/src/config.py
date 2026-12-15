import os
from pathlib import Path


class ErreurConfiguration(Exception):
    pass


def lire_variable(nom):
    valeur = os.environ.get(nom)
    if not valeur:
        raise ErreurConfiguration(f"Variable d'environnement manquante : {nom}")
    return valeur


def chaine_connexion():
    return (
        f"host={lire_variable('POSTGRES_HOST')} "
        f"port={lire_variable('POSTGRES_PORT')} "
        f"dbname={lire_variable('POSTGRES_DB')} "
        f"user={lire_variable('POSTGRES_USER')} "
        f"password={lire_variable('POSTGRES_PASSWORD')}"
    )

def dossier_inbox():
    return Path(os.environ.get("INBOX_DIR", "/app/inbox"))


def dossier_donnees():
    return Path(os.environ.get("DONNEES_DIR", "/app/donnees"))
