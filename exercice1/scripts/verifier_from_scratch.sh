#!/usr/bin/env bash
# Vérifie que le dépôt, tel qu'il est sur GitHub, fonctionne depuis zéro en suivant le README.
# Usage : ./scripts/verifier_depuis_zero.sh [url_du_depot]
set -euo pipefail

DEPOT="${1:-https://github.com/AngeloEngineer/test_data_engineer_BILAKE_T_Mewe_Angelo.git}"
DOSSIER="$(mktemp -d "$HOME/verif_exercice1.XXXXXX")"
export COMPOSE_PROJECT_NAME=verif_exercice1     # base séparée : la base de travail n'est pas touchée

nettoyer() {
    cd "$DOSSIER/exercice1" 2>/dev/null && docker compose down -v >/dev/null 2>&1 || true
    rm -rf "$DOSSIER"
}
trap nettoyer EXIT

echo "== Clonage de $DEPOT"
git clone --quiet "$DEPOT" "$DOSSIER"
cd "$DOSSIER/exercice1"
cp .env.example .env

echo "== Octobre : premier lancement"
cp donnees/releves_prix_2026-10.csv inbox/
docker compose up --build --exit-code-from ingestion

for mois in 11 12; do
    echo "== Dépôt du mois $mois"
    cp "donnees/releves_prix_2026-$mois.csv" inbox/
    docker compose run --rm ingestion
done

echo "== Rejeu : les trois fichiers doivent être ignorés"
docker compose run --rm ingestion

erreurs=0

# $1 : ce qu'on contrôle, $2 : valeur attendue, $3 : requête SQL
verifier() {
    local obtenu
    obtenu=$(docker compose exec -T db sh -c 'psql -At -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<< "$3")
    if [ "$obtenu" = "$2" ]; then
        echo "  ok      $1 : $obtenu"
    else
        echo "  ERREUR  $1 : $obtenu (attendu : $2)"
        erreurs=$((erreurs + 1))
    fi
}

echo "== Contrôles"
verifier "relevés valides" 3000 "SELECT count(*) FROM core.releves_prix"
verifier "fichiers chargés" 3 "SELECT count(*) FROM core.ingestion_fichiers WHERE statut = 'charge'"
verifier "lignes du journal (aucun échec)" 3 "SELECT count(*) FROM core.ingestion_fichiers"
verifier "lignes rejetées" 88 "SELECT count(*) FROM quarantaine.releves_rejetes"
verifier "doublons exacts écartés" 45 "SELECT sum(doublons_ecartes) FROM core.ingestion_fichiers"
verifier "versions corrigées appliquées" 75 "SELECT sum(versions_ecartees + releves_mis_a_jour) FROM core.ingestion_fichiers"

if [ "$erreurs" -eq 0 ]; then
    echo "Tout est conforme."
else
    echo "$erreurs contrôle(s) en échec."
    exit 1
fi