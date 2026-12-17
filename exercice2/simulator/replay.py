# Simulatur: rejoue le fichier JSONL, dans l'ordre, vers l'API d'ingestion

import argparse
import json
import time
import urllib.error
import urllib.request
from datetime import datetime

def lire_arguments():
    p = argparse.ArgumentParser(description="rejoue le fichier JSONL de paiements, dans l'ordre, vers l'API d'ingestion")
    p.add_argument("--fichier", default="data/paiements_eservices_2026-11.jsonl")
    p.add_argument("--debit", type=float, default=50, help="lignes par seconde")
    p.add_argument("--url", default="http://localhost:8010/ingest")
    p.add_argument("--run-id", default=datetime.now().strftime("run-%Y%m%d-%H%M%S"))
    p.add_argument("--lot", type=int, default=0, help="taille des lots")
    p.add_argument("--max-lignes", type=int, default=0, help="s'arrEter après N lignes, 0 signifie tout")
    p.add_argument("--tentatives", type=int, default=25, help="essais par lot avant d'abandonner")
    return p.parse_args()


def envoyer(url, run_id, lot, tentatives):
    #Envoie un lot, le renvoie tant que l'ingestion ne repond pas, retourne (réponse, échecs)
    corps = json.dumps({"run_id":run_id, "lignes":[{"no":no, "texte":t} for no, t in lot]}).encode()
    echecs = 0
    while True:
        try:
            requete = urllib.request.Request(url, corps, {"Content-Type": "application/json"})
            with urllib.request.urlopen(requete, timeout=30) as reponse:
                return json.load(reponse), echecs
        except urllib.error.HTTPError as e:
            if e.code < 500: # Requetes d'erreurs côté client , inutile de reessayer
               raise SystemExit(f"Erreur du simulateur: requete refusée (HTTP{e.code})")
            erreur = e
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            erreur = e
        echecs +=1
        if echecs >= tentatives:
            raise SystemExit(f"Abandon : l'ingestion ne répond pas: {erreur}")       
        time.sleep(1)


def main():
    a = lire_arguments()
    taille = a.lot or max(1, min(500, int(a.debit // 10)))
    
    try:
        with open(a.fichier, encoding="utf-8", newline="\n") as f:  #newline = "\n" implique qu'on ne touche pas aux fins de ligne, les lignes partent telles qu'ells sont
            lignes = [l.removesuffix("\n") for l in f]
    except (OSError, UnicodeDecodeError) as e:
        raise SystemExit(f"Erreur du simulateur: fichier illisible ({e})")
    if a.max_lignes:
        lignes = lignes[:a.max_lignes]

    acceptees = deja_presentes = echecs_envoi = 0
    debut = time.monotonic()
    dernier_affichage = debut

    for i in range(0, len(lignes), taille):
        attente = debut+i/a.debit-time.monotonic()
        if attente > 0:
            time.sleep(attente)

        lot = [(i+k+1, texte) for k, texte in enumerate(lignes[i:i+taille])]
        reponse, echecs = envoyer(a.url, a.run_id, lot, a.tentatives)
        acceptees += reponse["inserees"]
        deja_presentes += reponse["recues"] - reponse["inserees"]
        echecs_envoi += echecs

        if time.monotonic() - dernier_affichage >=5:
            print(f" {i+len(lot)}/{len(lignes)} lignes envoyées")
            dernier_affichage = time.monotonic()

    duree = time.monotonic() -debut
    print("Run: ", a.run_id)
    print("Lignes envoyées: ", len(lignes))
    print("Nouvelles: ", acceptees)
    print("déja présentes: ", deja_presentes)
    print("échecs d'envoi: ", echecs_envoi, " ;ingestion injoignable ou en errur, lots renvoyés")
    print(f"Débit effectif: {len(lignes) / duree:.0f} lignes (visé : {a.debit:.0f})")

if __name__ == "__main__":
    main()
