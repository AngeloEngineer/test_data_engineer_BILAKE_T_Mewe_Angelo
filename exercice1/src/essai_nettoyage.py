"""lit et nettoie les fichiers sans toucher à la base. Script provisoire, supprimé quand l'étape 4 branche le chargement."""
from collections import Counter
from pathlib import Path

from lecture import COLONNES_CONVERSION, COLONNES_MARCHES, COLONNES_RELEVES, lire_csv
from nettoyage import construire_facteurs, construire_marches, traiter_lot

DOSSIER_DONNEES = Path(__file__).resolve().parent.parent / "donnees"


def main():
    marches = construire_marches(lire_csv(DOSSIER_DONNEES / "marches_ref.csv", COLONNES_MARCHES))
    facteurs = construire_facteurs(lire_csv(DOSSIER_DONNEES / "unites_conversion.csv", COLONNES_CONVERSION))
    print(f"{len(marches)} marchés, {len(facteurs)} règles de conversion\n")

    base = {}                       # simule core.releves_prix : releve_id -> relevé
    mises_a_jour = 0
    rejets_sur_releve_charge = 0
    motifs_total = Counter()

    for chemin in sorted(DOSSIER_DONNEES.glob("releves_prix_*.csv")):
        resultat = traiter_lot(lire_csv(chemin, COLONNES_RELEVES), marches, facteurs)
        motifs = Counter(r["motif"] for r in resultat["rejets"])
        motifs_total += motifs

        print(f"=== {chemin.name}")
        print(f"lues {resultat['lignes_lues']} | doublons exacts {resultat['doublons_exacts']}"
              f" | versions écartées {resultat['versions_ecartees']}"
              f" | rejetées {len(resultat['rejets'])} | acceptées {len(resultat['acceptes'])}")
        for motif, nombre in sorted(motifs.items()):
            print(f"    {motif:25s} {nombre}")
        for rejet in resultat["rejets"]:
            if rejet["motif"] == "prix_aberrant":
                print("    aberrant :", rejet["ligne_brute"])

        for releve in resultat["acceptes"]:
            existant = base.get(releve["releve_id"])
            if existant is None:
                base[releve["releve_id"]] = releve
            elif releve["date_saisie"] > existant["date_saisie"]:
                base[releve["releve_id"]] = releve
                mises_a_jour += 1
        for rejet in resultat["rejets"]:
            existant = base.get(rejet["releve_id"])
            if existant is not None and rejet["date_saisie"] > existant["date_saisie"]:
                rejets_sur_releve_charge += 1
        print()

    print("=== Simulation de core.releves_prix après les fichiers dans l'ordre")
    print(f"relevés distincts : {len(base)} | corrections appliquées : {mises_a_jour}"
          f" | rejets plus récents qu'un relevé déjà chargé : {rejets_sur_releve_charge}")
    print("rejets par motif :", dict(sorted(motifs_total.items())))


if __name__ == "__main__":
    main()