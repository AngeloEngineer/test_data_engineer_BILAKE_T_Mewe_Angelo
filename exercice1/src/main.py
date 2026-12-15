import logging
import sys
from collections import Counter

import psycopg

from config import ErreurConfiguration, chaine_connexion, dossier_donnees, dossier_inbox
from journalisation import journaliser, configurer_journalisation
from lecture import COLONNES_CONVERSION, COLONNES_MARCHES, COLONNES_RELEVES, ErreurFichier, calculer_empreinte, lire_csv
from nettoyage import construire_facteurs, construire_marches, traiter_lot
from chargement import charger_fichier, charger_referentiels, enregistrer_echec, fichier_deja_charge


def traiter_fichier(connexion, chemin, marches, facteurs):
    #Retourne 'chargé', "ignoré" ou échec
    empreinte = calculer_empreinte(chemin)

    nom_precedent = fichier_deja_charge(connexion, empreinte)
    if nom_precedent:
        journaliser(logging.INFO, "fichier ignoré : ce contenu est déja chargé", fichier=chemin.name, charger_sous_le_nom=nom_precedent)
        return "ignore"
    
    try:
        lignes = lire_csv(chemin, COLONNES_RELEVES)
        resultat = traiter_lot(lignes, marches, facteurs)
        ecritures = charger_fichier(connexion, chemin.name, empreinte, lignes, resultat)
    except (ErreurFichier, psycopg.Error) as erreur:
        # la transaction a été annulée , rienn'est resté dans la base sauf la trace de l'échec
        enregistrer_echec(connexion, chemin.name, empreinte, str(erreur))
        journaliser(logging.ERROR, "chargement échoué, aucune donnée écrite", fichier=chemin.name, erreur=str(erreur))
        return "echec"
    
    journaliser(
        logging.INFO, "fichier chargé", fichier=chemin.name,
        lignes_lues=resultat["lignes_lues"],
        doublons_exacts=resultat["doublons_exacts"],
        versions_ecartees=resultat["versions_ecartees"],
        lignes_rejetees=len(resultat["rejets"]),
        lignes_acceptees=len(resultat["acceptes"]),
        releves_inseres=ecritures["inseres"],
        releves_mis_a_jour=ecritures["mis_a_jour"],
        rejets_par_motif=dict(Counter(r["motif"] for r in resultat["rejets"]))
    )
    return "charge"


def main():
    configurer_journalisation()
    try:
        lignes_marches = lire_csv(dossier_donnees() / "marches_ref.csv", COLONNES_MARCHES)
        lignes_conversion = lire_csv(dossier_donnees() / "unites_conversion.csv", COLONNES_CONVERSION)
        marches = construire_marches(lignes_marches)
        facteurs = construire_facteurs(lignes_conversion)

        #Autocomit: les transactions sont ouvertes explicitement, une par fichier
        with psycopg.connect(chaine_connexion(), autocommit=True) as connexion:
            charger_referentiels(connexion, lignes_marches, lignes_conversion)

            fichiers = sorted(dossier_inbox().glob("*.csv"))
            journaliser(logging.INFO, "démarrage", fichier_dans_inbox=len(fichiers))
            bilan = Counter()
            for chemin in fichiers:
                issue = traiter_fichier(connexion, chemin, marches, facteurs)
                bilan[issue] += 1
                if issue == "echec":
                     break    #Les fichiers suivants peuvent dépendre de celui-ci : on s'arrÊte
    except (ErreurConfiguration, ErreurFichier, psycopg.Error, OSError) as erreur:
        journaliser(logging.ERROR, "arrêt sur erreur", erreur=str(erreur))
        return 1

    journaliser(logging.INFO, "traitement terminé", **bilan)
    return 1 if bilan["echec"] else 0


if __name__ == "__main__":
    sys.exit(main())