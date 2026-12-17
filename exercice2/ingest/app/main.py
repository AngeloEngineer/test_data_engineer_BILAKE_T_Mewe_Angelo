"""
reçoit des lots de lignes brutes et les écrit dans PostgreSQL.

On répond seulement après le COMMIT : si le simulateur n'a pas de réponse, il renvoie
le lot au moins une fois. Le renvoi ne crée pas de doublon grâce à UNIQUE (run_id, line_no).

Un seul écrivain à la fois  : les identifiants de evenements_bruts sont validés
dans l'ordre, donc le processor ne saute jamais une ligne.
Ce service doit tourner avec UN seul worker uvicorn .
"""
import os
import threading

import psycopg
from fastapi import FastAPI
from pydantic import BaseModel

DATABASE_URL = os.environ["DATABASE_URL"]

app = FastAPI()
verrou = threading.Lock()
connexion = None


class Ligne(BaseModel):
    no: int       # numéro de ligne dans le fichier
    texte: str    # ligne brute, transmise telle quelle (même illisible)


class Lot(BaseModel):
    run_id: str
    lignes: list[Ligne]


def obtenir_connexion():
    # Se reconnecte si la base a redémarré
    global connexion
    if connexion is None or connexion.closed:
        connexion = psycopg.connect(DATABASE_URL)
    return connexion


@app.post("/ingest")
def ingerer(lot: Lot):
    lignes = [(lot.run_id, l.no, l.texte) for l in lot.lignes]
    with verrou:
        conn = obtenir_connexion()
        try:
            with conn.transaction():  # COMMIT à la sortie du bloc
                cur = conn.cursor()
                cur.executemany(
                    "INSERT INTO evenements_bruts (run_id, line_no, raw_line) "
                    "VALUES (%s, %s, %s) ON CONFLICT (run_id, line_no) DO NOTHING",
                    lignes,
                )
                inserees = cur.rowcount
        except psycopg.OperationalError:
            conn.close()  # la prochaine requête se reconnectera
            raise
    return {"recues": len(lignes), "inserees": inserees}


@app.get("/sante")
def sante():
    with verrou:
        with obtenir_connexion().transaction():
            obtenir_connexion().execute("SELECT 1")
    return {"ok": True}