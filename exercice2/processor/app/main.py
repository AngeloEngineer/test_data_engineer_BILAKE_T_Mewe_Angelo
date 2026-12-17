#lit les lignes brutes, les normalise, déduplique et met à jour l'état des transactions.


import os
import time

import psycopg

from app.normaliser import Rejet, normaliser

#Configurations
DATABASE_URL = os.environ["DATABASE_URL"]
taille_du_lot = 500
attente = 3  # secondes d'attente quand il n'y a rien à traiter

# Faits portés par chaque type d'événement : colonne date, colonne montant
faits = {
    "INITIE": ("initie_at", "montant_initie"), 
    "REUSSI" : ("reussi_at", "montant_reussi"), 
    "ECHOUE" : ("echoue_at", None), 
    "REMBOURSE" : ("rembourse_at", "montant_rembourse")
}

# COALESCE : un fait déjà connu n'est jamais écrasé. Le résultat ne dépend donc pas de l'ordre d'arrivée (REUSSI avant INITIE donne la même ligne) et rejouer un événement ne change rien.
SQL_TRANSACTION = """
INSERT INTO transactions (transaction_id, service_code, canal, region, motif_echec, initie_at, reussi_at, echoue_at, rembourse_at, montant_initie, montant_reussi, montant_rembourse)
VALUES (%(transaction_id)s, %(service_code)s, %(canal)s, %(region)s, %(motif_echec)s, %(initie_at)s, %(reussi_at)s, %(echoue_at)s, %(rembourse_at)s, %(montant_initie)s, %(montant_reussi)s, %(montant_rembourse)s)
ON CONFLICT (transaction_id) DO UPDATE SET
    region = COALESCE(transactions.region, EXCLUDED.region),
    motif_echec = COALESCE(transactions.motif_echec, EXCLUDED.motif_echec),
    initie_at = COALESCE(transactions.initie_at, EXCLUDED.initie_at),
    reussi_at = COALESCE(transactions.reussi_at, EXCLUDED.reussi_at),
    echoue_at = COALESCE(transactions.echoue_at, EXCLUDED.echoue_at),
    rembourse_at = COALESCE(transactions.rembourse_at, EXCLUDED.rembourse_at),
    montant_initie = COALESCE(transactions.montant_initie, EXCLUDED.montant_initie),
    montant_reussi = COALESCE(transactions.montant_reussi, EXCLUDED.montant_reussi),
    montant_rembourse = COALESCE(transactions.montant_rembourse, EXCLUDED.montant_rembourse)
                  """

SQL_EVENEMENT = """
INSERT INTO evenements_canoniques (event_id, raw_id, source_version, type, ts_utc, transaction_id, montant_xof, service_code, canal, region, motif_echec)
VALUES (%(event_id)s, %(raw_id)s, %(source_version)s, %(type)s, %(ts_utc)s, %(transaction_id)s, %(montant_xof)s, %(service_code)s, %(canal)s, %(region)s, %(motif_echec)s)
ON CONFLICT (event_id) DO NOTHING
RETURNING event_id
"""

# pour chaque transaction terminée du lot, on regarde les 15 minutes qui se terminent à son
# heure d'événement, pour son canal suivant la règle : au moins 10 terminées et plus de 40 % d'échecs.
# L'évaluation se fait événement par événement un lot peut couvrir des heures d'événements lors d'un rejeu, et un événement tardif est évalué à SA propre heure.
SQL_ALERTES = """
INSERT INTO alertes (canal, fenetre_debut, detectee_evt, raw_id, termines, echecs, taux_echec)
SELECT DISTINCT ON (canal, fenetre_debut) canal, fenetre_debut, ts_utc, raw_id, termines, echecs, round(100.0 * echecs / termines, 1)
FROM (
    SELECT e.canal, e.ts_utc, e.raw_id, w.termines, w.echecs, date_bin('15 minutes', e.ts_utc, TIMESTAMPTZ '2000-01-01 00:00:00+00') AS fenetre_debut
    FROM evenements_canoniques e
    CROSS JOIN LATERAL (
        SELECT count(*) AS termines, count(*) FILTER (WHERE x.type = 'ECHOUE') AS echecs
        FROM evenements_canoniques x
        WHERE x.canal = e.canal AND x.type IN ('REUSSI', 'ECHOUE') AND x.ts_utc > e.ts_utc - INTERVAL '15 minutes' AND x.ts_utc <= e.ts_utc
    ) w
    WHERE e.raw_id BETWEEN %s AND %s AND e.type IN ('REUSSI', 'ECHOUE')
) t
WHERE termines >= 10 AND echecs * 100 > 40 * termines
ORDER BY canal, fenetre_debut, ts_utc
ON CONFLICT (canal, fenetre_debut) DO NOTHING
"""


def mettre_a_jour_transaction(conn, ev):
    col_date, col_montant = faits[ev["type"]]
    params = {c: None for pair in faits.values() for c in pair if c}
    params[col_date] = ev["ts_utc"]
    if col_montant:
        params[col_montant] = ev["montant_xof"]
    params.update({k: ev[k] for k in ("transaction_id", "service_code", "canal", "region", "motif_echec")})
    conn.execute(SQL_TRANSACTION, params)


def traiter_une_ligne(conn, raw_id, texte):
    #Chaque ligne brute aboutit dans UNE table : rejetée, doublon, ou événement canonique."""
    try:
        ev = normaliser(texte)
    except Rejet as r:
        conn.execute("INSERT INTO evenements_rejetes (raw_id, motif, detail) VALUES (%s, %s, %s)",(raw_id, r.motif, r.detail))
        return

    ev["raw_id"] = raw_id
    # La clé primaire event_id fait la déduplication ce qui implique que pas de ligne renvoyée = déjà vu
    if conn.execute(SQL_EVENEMENT, ev).fetchone() is None:
        premier = conn.execute("SELECT raw_id FROM evenements_canoniques WHERE event_id = %s", (ev["event_id"],)).fetchone()[0]
        conn.execute("INSERT INTO evenements_dupliques (raw_id, event_id, first_raw_id) VALUES (%s, %s, %s)", (raw_id, ev["event_id"], premier))
        return
    mettre_a_jour_transaction(conn, ev)


def traiter_un_lot(conn):
    with conn.transaction():  # tout ou rien
        # FOR UPDATE : si un second processor démarrait par erreur, il attendrait ici
        dernier = conn.execute("SELECT last_raw_id FROM processor_checkpoint WHERE name = 'processor' FOR UPDATE").fetchone()[0]
        lignes = conn.execute("SELECT id, raw_line FROM evenements_bruts WHERE id > %s ORDER BY id LIMIT %s",(dernier, taille_du_lot)).fetchall()
        for raw_id, texte in lignes: 
            traiter_une_ligne(conn, raw_id, texte)
        if lignes:
            conn.execute(SQL_ALERTES, (lignes[0][0], lignes[-1][0]))
            conn.execute("UPDATE processor_checkpoint SET last_raw_id = %s WHERE name = 'processor'", (lignes[-1][0],))
    return lignes[-1][0] if lignes else None


def main():
    conn = None
    while True:
        try:
            if conn is None or conn.closed:
                conn = psycopg.connect(DATABASE_URL)
            jusqua = traiter_un_lot(conn)
            if jusqua is None:
                time.sleep(attente)
            else:
                print(f"lot traité jusqu'à l'id {jusqua}", flush=True)
        except psycopg.OperationalError as e:  # base indisponible : on réessaie
            print(f"base indisponible ({e}), nouvel essai dans {attente}s", flush=True)
            conn = None
            time.sleep(attente)


if __name__ == "__main__":
    main()