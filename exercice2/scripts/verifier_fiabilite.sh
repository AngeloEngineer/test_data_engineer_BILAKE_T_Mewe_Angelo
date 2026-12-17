#!/usr/bin/env bash
# Démonstration de fiabilité : un passage sans incident, puis un passage où le processor est tué
# deux fois en plein traitement. Les résultats finaux doivent être identiques.
# WARNING : efface la base de l'exercice 2 (docker compose down -v).
# Usage : ./scripts/verifier_fiabilite.sh       
set -euo pipefail
cd "$(dirname "$0")/.."

FICHIER="${FICHIER:-data/paiements_eservices_2026-11.jsonl}"
DEBIT="${DEBIT:-500}"
PYTHON="${PYTHON:-.venv/bin/python}"

# Exécute une requête SQL dans la base et renvoie le résultat brut
sql() {
    docker compose exec -T postgres sh -c 'psql -At -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<< "$1"
}

# Repart d'une base vide et démarre les trois services
demarrer() {
    docker compose down -v >/dev/null 2>&1
    docker compose up -d --build --wait
    sleep 5
}

# Attend que le processor ait traité tout ce qui a été ingéré
rattraper() {
    local reste
    for _ in $(seq 1 150); do
        reste=$(sql "SELECT coalesce((SELECT max(id) FROM evenements_bruts), 0)
                          - coalesce((SELECT last_raw_id FROM processor_checkpoint WHERE name = 'processor'), 0)")
        [ "$reste" = "0" ] && return 0
        sleep 2
    done
    echo "Le processor n'a pas rattrapé son retard."
    return 1
}

# Résumé des résultats : comptes, états, et une empreinte de chaque table
resume() {
    sql "
    SELECT 'bruts|' || count(*) FROM evenements_bruts
    UNION ALL SELECT 'canoniques|' || count(*) FROM evenements_canoniques
    UNION ALL SELECT 'dupliques|' || count(*) FROM evenements_dupliques
    UNION ALL SELECT 'rejetes|' || count(*) FROM evenements_rejetes
    UNION ALL SELECT 'transactions|' || count(*) FROM transactions
    UNION ALL (SELECT 'etat ' || etat || '|' || count(*) FROM transactions GROUP BY etat)
    UNION ALL SELECT 'empreinte canoniques|' || md5(string_agg(
        ROW(event_id, raw_id, source_version, type, ts_utc, transaction_id, montant_xof,
            service_code, canal, region, motif_echec)::text, ';' ORDER BY event_id))
        FROM evenements_canoniques
    UNION ALL SELECT 'empreinte dupliques|' || md5(string_agg(
        ROW(raw_id, event_id, first_raw_id)::text, ';' ORDER BY raw_id)) FROM evenements_dupliques
    UNION ALL SELECT 'empreinte rejetes|' || md5(string_agg(
        ROW(raw_id, motif, detail)::text, ';' ORDER BY raw_id)) FROM evenements_rejetes
    UNION ALL SELECT 'empreinte transactions|' || md5(string_agg(
        ROW(transaction_id, service_code, canal, region, motif_echec, initie_at, reussi_at, echoue_at,
            rembourse_at, montant_initie, montant_reussi, montant_rembourse, etat, ecart_montant)::text,
            ';' ORDER BY transaction_id)) FROM transactions
    ORDER BY 1"
}

echo "== Passage A : sans incident"
demarrer
$PYTHON simulator/replay.py --fichier "$FICHIER" --debit "$DEBIT"
rattraper
A=$(resume)

echo "== Passage B : le processor est tué deux fois en plein traitement"
demarrer
$PYTHON simulator/replay.py --fichier "$FICHIER" --debit "$DEBIT" &
rejeu=$!
sleep 40
docker compose kill processor          # SIGKILL : arrêt brutal, sans fermeture propre
sleep 15                               # le retard s'accumule pendant l'arrêt
docker compose start processor
sleep 3
docker compose kill processor          # deuxième arrêt, pendant le rattrapage du retard
sleep 5
docker compose start processor
wait "$rejeu"
rattraper
B=$(resume)

echo "== Résultats du passage B"
echo "$B"

erreurs=0
if [ "$A" = "$B" ]; then
    echo "  ok      passages A et B identiques (comptes, états, empreintes des tables)"
else
    echo "  ERREUR  les passages A et B diffèrent :"
    diff <(echo "$A") <(echo "$B") || true
    erreurs=$((erreurs + 1))
fi

# $1 : ce qu'on contrôle, $2 : valeur attendue, $3 : requête SQL
verifier() {
    local obtenu
    obtenu=$(sql "$3")
    if [ "$obtenu" = "$2" ]; then
        echo "  ok      $1 : $obtenu"
    else
        echo "  ERREUR  $1 : $obtenu (attendu : $2)"
        erreurs=$((erreurs + 1))
    fi
}

echo "== Contrôles (valeurs établies au profilage)"
verifier "événements canoniques" 78450 "SELECT count(*) FROM evenements_canoniques"
verifier "doublons écartés" 2353 "SELECT count(*) FROM evenements_dupliques"
verifier "messages rejetés" 323 "SELECT count(*) FROM evenements_rejetes"
verifier "transactions" 40047 "SELECT count(*) FROM transactions"
verifier "bruts = canoniques + doublons + rejets" t "SELECT (SELECT count(*) FROM evenements_bruts) =
    (SELECT count(*) FROM evenements_canoniques) + (SELECT count(*) FROM evenements_dupliques)
    + (SELECT count(*) FROM evenements_rejetes)"

if [ "$erreurs" -eq 0 ]; then
    echo "Tout est conforme."
else
    echo "$erreurs contrôle(s) en échec."
    exit 1
fi