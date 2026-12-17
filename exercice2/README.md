# Exercice 2 : suivi en quasi temps réel des paiements e-services

un simulateur rejoue le fichier JSONL vers un service d'ingestion, un processor normalise les événements (v1 et v2) vers un schéma canonique, et PostgreSQL conserve tout : journal brut, événements, doublons, rejets, état des transactions, indicateurs et alertes.

**NB**: Un schéma canonique est un format de référence unique, auquel on ramène des données venues de sources différentes pour qu'elles se ressemblent toutes.
Dans notre projet ici c'st le format unique et commun dans lequel on convertit tous les événements, qu'ils viennent de la v1 ou de la v2, pour pouvoir les traiter de la même façon.


Documents associés : [ARCHITECTURE.md](ARCHITECTURE.md) et [DECISIONS.md](DECISIONS.md) .

## Prérequis et environnement

À installer : **Git**, **Docker** et **Docker Compose v2 ou plus récent** (la commande `docker compose`, sans tiret). Rien d'autre : Python et PostgreSQL tournent dans les conteneurs.

| | |
|---|---|
| Poste de développement | Linux : Pop!_OS 24.04 LTS |
| Outils utilisés | Docker 29.9.0, Docker Compose 5.7.1, Git 2.43.0, Python 3.12.3 (notebook de profilage) |
| Dans les conteneurs | Python 3.12, PostgreSQL 16, `psycopg` 3 (version 3.2 ou plus) |
| Linux, macOS | les commandes ci-dessous s'utilisent telles quelles dans un terminal |
| Windows | les mêmes commandes dans un terminal **WSL 2** ou **Git Bash**, avec Docker Desktop lancé (non testé sous Windows) |

## 1. Démarrage pas à pas

Prérequis : Docker avec Compose, Python 3.

Toutes les commandes se lancent depuis le dossier `exercice2/`.

```bash
# 1. Configuration avec des valeurs de variables
cp .env.example .env

# 2. Fichier de données : placer le JSONL fourni ici (non versionné)
#    data/paiements_eservices_2026-11.jsonl

# 3. Environnement Python du simulateur
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 4. Démarrer PostgreSQL, l'ingestion et le processor
docker compose up -d --build --wait

# 5. Rejouer le fichier (500 lignes/s ; --debit est paramétrable)
python simulator/replay.py --debit 500
```

Options du simulateur : `--fichier`, `--debit` , `--url`, `--run-id`, `--lot`, `--max-lignes`, `--tentatives`. Les lignes illisibles sont transmises de facon brutes. Un lot refusé est renvoyé jusqu'à `--tentatives` essais.

Ports sur la machine hôte définis dans `.env` : ingestion `8010`, PostgreSQL `5434`.

Pour vérifier que le processor a tout traité : `traite` doit être égal à `bruts`.

```bash
docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
SELECT (SELECT count(*) FROM evenements_bruts) AS bruts,
       (SELECT last_raw_id FROM processor_checkpoint) AS traite;
SQL
```

Arrêt : `docker compose down` (données conservées) ou `docker compose down -v` (base effacée).

> Les scripts de `db/init/` ne s'exécutent qu'à la **création** du volume mais par ordre alphabétique

## 2. Schéma canonique et correspondance v1 / v2

Table `evenements_canoniques` : `event_id` (clé primaire), `raw_id`, `source_version`, `type`, `ts_utc`, `transaction_id`, `montant_xof`, `service_code`, `canal`, `region`, `motif_echec`.

| Champ canonique | Format v1 | Format v2 |
|---|---|---|
| `type` | `PAIEMENT_X` donne `X` | `payment.initiated / succeeded / failed / refunded` donne `INITIE / REUSSI / ECHOUE / REMBOURSE` |
| `ts_utc` | sans fuseau = UTC | epoch en millisecondes |
| `montant_xof` | entier ou chaîne | `"2000.00"` converti en entier XOF |
| `canal` | valeur du champ | `carte_bancaire` donne `CARTE`, sinon le fournisseur en majuscules (`TMONEY`, `FLOOZ`) |
| `motif_echec` | `motif_echec` | `failure.code` (mêmes 4 codes) |

La v2 existe dès le 1er novembre dans le fichier : le format se reconnaît à `schema_version`, jamais à la date.

**Isolement des non conformes** : table `evenements_rejetes` (`raw_id`, `motif`, `detail`). Motifs : `ligne_vide`, `json_invalide`, `pas_un_objet`, `version_inconnue`, `champ_manquant` (détail = champ), `type_inconnu`, `event_id_invalide`, `horodatage_invalide`, `montant_invalide`, `devise_inconnue`, `canal_inconnu`. Une région absente n'est pas un rejet.

**Doublons** : même `event_id` ; la clé primaire garde le premier, les copies vont dans `evenements_dupliques`. La déduplication tient après redémarrage car elle repose sur la base, pas sur la mémoire du processor.

**État d'une transaction** : table `transactions` (un fait par étape) et colonne générée `etat` : `INCOHERENT` si réussi et échoué coexistent, sinon `REMBOURSE` > `REUSSI` > `ECHOUE` > `INITIE`. Il ne dépend pas de l'ordre d'arrivée. La colonne générée `ecart_montant` signale les transactions dont le montant réussi diffère du montant initié.

**Indicateurs par fenêtre de 15 minutes** : vue `indicateurs_15min` (par fenêtre, canal et service), en temps d'événement. C'est une vue recalculée à chaque lecture : un événement en retard retombe dans sa fenêtre d'origine. Il n'y a donc pas de fenêtre « figée » : les chiffres d'une fenêtre peuvent encore bouger tant que des retards arrivent (jusqu'à près de 6 h dans les données).

**Alertes (B2)** : table `alertes`, une ligne par canal et par fenêtre de 15 minutes (première détection). Règle appliquée : sur 15 minutes, au moins 10 transactions terminées et un taux d'échec supérieur à 40 %.

## 3. Démonstration de fiabilité

```bash
./scripts/verifier_fiabilite.sh          
```

**Attention : le script efface la base** (`docker compose down -v`). Il fait deux passages :

- **A** : relance complet sans incident ;
- **B** : relance complet pendant lequel le processor est tué deux fois (`docker compose kill processor`, le second pendant le rattrapage), puis redémarré.

Il compare ensuite les comptes, les états et les empreintes md5 des quatre tables (canoniques, doublons, rejets, transactions), puis contrôle les chiffres attendus.

Résultat obtenu en local chez moi :

```
  ok      passages A et B identiques (comptes, états, empreintes des tables)
  ok      événements canoniques : 78450
  ok      doublons écartés : 2353
  ok      messages rejetés : 323
  ok      transactions : 40047
  ok      bruts = canoniques + doublons + rejets
Tout est conforme.
```

## 4. Chiffres de contrôle issue du fichier complet rejoué

Requêtes lancées avec la commande `psql` ci-dessus (`docker compose exec -T postgres sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL' ... SQL`).

| Mesure | Valeur | Requête |
|---|---|---|
| Lignes reçues (brutes) | 81 126 | `SELECT count(*) FROM evenements_bruts;` |
| Événements canoniques | 78 450 | `SELECT count(*) FROM evenements_canoniques;` |
| Doublons écartés | 2 353 | `SELECT count(*) FROM evenements_dupliques;` |
| Messages rejetés | 323 | `SELECT count(*) FROM evenements_rejetes;` |
| Transactions | 40 047 | `SELECT count(*) FROM transactions;` |
| Transactions avec écart de montant | 159 | `SELECT count(*) FROM transactions WHERE ecart_montant;` |

Les rejets se détaillent avec `SELECT motif, count(*) FROM evenements_rejetes GROUP BY 1 ORDER BY 2 DESC;`.

**Transactions par état final** : `SELECT etat, count(*) FROM transactions GROUP BY etat ORDER BY etat;`

| État | Nombre |
|---|---|
| ECHOUE | 3 270 |
| INITIE | 2 030 |
| REMBOURSE | 386 |
| REUSSI | 34 361 |
| INCOHERENT | 0 |

**Montant net encaissé** (transactions dont l'état final est REUSSI, donc hors remboursées) : `SELECT canal, count(*), sum(montant_reussi) FROM transactions WHERE etat = 'REUSSI' GROUP BY canal ORDER BY canal;`

| Canal | Transactions | Net encaissé (XOF) |
|---|---|---|
| CARTE | 5 219 | 43 278 000 |
| FLOOZ | 13 120 | 112 900 500 |
| TMONEY | 16 022 | 132 704 500 |
| **Total** | **34 361** | **288 883 000** |

**Alertes levées** : `SELECT canal, fenetre_debut, detectee_evt, termines, echecs, taux_echec FROM alertes ORDER BY canal, fenetre_debut;` donne 15 alertes (7 FLOOZ, 8 TMONEY).

| Canal | Fenêtre(s) (UTC) | Taux d'échec | Lecture |
|---|---|---|---|
| FLOOZ | 18/11, de 14:00 à 15:30 (7 fenêtres) | 55 % à 85 % | Dégradation nette et durable. Le profilage montre qu'elle ne concerne que le motif `TIMEOUT_OPERATEUR`, donc un incident côté opérateur. C'est l'incident à signaler. |
| TMONEY | 24/11, 11:00 et 11:15 | 42 % à 43 % | Épisode court, repéré au profilage (6 échecs sur 14). Probable incident bref. |
| TMONEY | 01/11 09:15, 06/11 12:15, 14/11 09:30, 17/11 17:15, 18/11 14:30, 22/11 13:00 | 42 % à 50 % | Dépassements justes au-dessus du seuil (5 ou 6 échecs sur 10 à 14). Conformes à la règle, mais isolés : nous ne pouvons pas dire s'il s'agit d'incidents réels ou de fluctuations sur de petits effectifs. Non vérifié. |

Délai de détection : l'exigence B2 est d'alerter moins de 5 minutes après le début de la dégradation. Avec la règle initiale de 10 transactions terminées minimum sur 15 minutes, la première alerte FLOOZ est levée à 14:13:42 en heure d'événement, soit environ 14 minutes après le début de l'incident (14:00 d'après le profilage). Le critère de 5 minutes n'est pas atteint. Apr avoir testé un minimum abaissé à 5 : la détection n'avance que de 4 minutes (14:09:14, donc environ 9 minutes) et le nombre d'alertes passe de 15 à 79, presque toutes des fluctuations de 3 échecs sur 5 à 7 transactions. La regle initiale est celle qui est mieux à conserver

## 5. Limites connues

- Un seul processor et un seul écrivain d'ingestion, garantis par la base (verrou sur le checkpoint, un worker). Pas de passage à l'échelle horizontal.
- Pas de haute disponibilité de PostgreSQL (un seul nœud, un seul volume).
- Garantie de livraison : *au moins une fois* de bout en bout (le simulateur renvoie un lot non acquitté), dédupliquée par `event_id`. L'effet « exactement une fois » n'existe qu'à l'intérieur de PostgreSQL.
- Conservation 5 ans (B5) : assurée par la conservation du journal brut ; partitionnement mensuel et archivage froid **décrits dans ARCHITECTURE.md mais non implémentés**.
- Débit : l'ingestion a tenu 500 lignes/s lors de nos essais (débit demandé = débit obtenu, sans échec d'envoi). Le **débit maximal n'a pas été mesuré**, ni le retard de traitement du processor : aucune extrapolation chiffrée vers 300 événements/s n'est établie.
- En cas de plusieurs événements REUSSI pour une même transaction, le premier arrivé est conservé.
- Un caractère NUL dans une ligne brute ferait échouer l'ingestion.
- Délai de détection des alertes 
- Pas de tests unitaires du normaliseur ; la validation repose sur les chiffres de contrôle et la démonstration de fiabilité.
- Bonus non réalisés : rapprochement avec le relevé TMoney, mesure de capacité, supervision du retard de traitement.