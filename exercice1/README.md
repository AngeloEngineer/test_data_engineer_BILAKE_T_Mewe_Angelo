# Exercice 1 : pipeline incrémental de relevés de prix

Ce pipeline charge dans PostgreSQL, mois après mois, des relevés de prix de marchés agricoles.
Il nettoie les données, garde la trace de tout ce qui est rejeté, et peut être relancé sans risque.

## Prérequis et environnement

À installer : **Git**, **Docker** et **Docker Compose v2 ou plus récent** (la commande `docker compose`, sans tiret). Rien d'autre : Python et PostgreSQL tournent dans les conteneurs.

| | |
|---|---|
| Poste de développement | Linux : Pop!_OS 24.04 LTS |
| Outils utilisés | Docker 29.9.0, Docker Compose 5.7.1, Git 2.43.0, Python 3.12.3 (notebook de profilage) |
| Dans les conteneurs | Python 3.12, PostgreSQL 16, `psycopg` 3 (version 3.2 ou plus) |
| Linux, macOS | les commandes ci-dessous s'utilisent telles quelles dans un terminal |
| Windows | les mêmes commandes dans un terminal **WSL 2** ou **Git Bash**, avec Docker Desktop lancé (non testé sous Windows) |

## Démarrage rapide

Récupérer le dépôt, puis, depuis le dossier `exercice1` :

```bash
git clone https://github.com/AngeloEngineer/test_data_engineer_BILAKE_T_Mewe_Angelo.git
cd test_data_engineer_BILAKE_T_Mewe_Angelo/exercice1
cp .env.example .env
cp donnees/releves_prix_2026-10.csv inbox/
docker compose up -d --build
docker compose logs -f ingestion
```

`up` construit l'image, démarre PostgreSQL, attend qu'elle réponde vraiment, crée les schémas et les tables, puis lance l'ingestion une fois.
Les logs sont des lignes JSON : une par événement, avec les compteurs de chaque fichier. La commande `logs -f` se termine quand l'ingestion est finie.
Le mot de passe par défaut de `.env.example` convient pour un essai local.

Variante PowerShell (Windows), pour cette étape seulement :

```powershell
cd exercice1
Copy-Item .env.example .env
Copy-Item donnees\releves_prix_2026-10.csv inbox\
docker compose up -d --build
docker compose logs -f ingestion
```

## Charger les mois suivants

Un dépôt à la fois, comme les fichiers arrivent :

```bash
cp donnees/releves_prix_2026-11.csv inbox/
docker compose run --rm ingestion
```

La même commande sert pour décembre, et pour un rejeu : un fichier déjà chargé est ignoré, même renommé.
Pour charger les trois mois d'un coup depuis un dossier neuf (après `cp .env.example .env`) :

```bash
for mois in 10 11 12; do
  cp donnees/releves_prix_2026-$mois.csv inbox/
  docker compose run --rm ingestion
done
```

Pour repartir de zéro : `docker compose down -v`.

## Chiffres de contrôle

```bash
docker compose exec -T db sh -c 'psql -P pager=off -U "$POSTGRES_USER" -d "$POSTGRES_DB"' < sql/99_controles.sql
```

La redirection `<` suppose un terminal Linux, macOS, WSL ou Git Bash.

## Vérification depuis un dépôt cloné

Ce test rejoue tout le pipeline sur un clone neuf, comme le ferait un relecteur.

```bash
cd exercice1
./scripts/verifier_from_scratch.sh
```

Si le droit d'exécution n'est pas conservé (clone sous Windows), la forme suivante fonctionne dans tous les cas :

```bash
bash scripts/verifier_from_scratch.sh
```

Le script clone la version publiée sur GitHub dans un dossier temporaire, charge les trois fichiers dans l'ordre, rejoue le chargement, puis compare à des valeurs attendues : 3 000 relevés valides, 88 rejets, 45 doublons écartés, 75 versions corrigées, 3 fichiers chargés sans échec.
Il utilise un nom de projet Docker distinct (`verif_exercice1`) et supprime ses conteneurs et ses volumes à la fin. La base de travail n'est pas touchée.

## En cas de problème

- `permission denied` sur Docker (Linux) : ajouter l'utilisateur au groupe `docker`, ou préfixer les commandes par `sudo`.
- `docker compose` introuvable : installer Docker Compose (v2 ou plus récent). L'ancienne commande `docker-compose` n'est pas compatible.
- Windows : Docker Desktop doit être lancé, avec le moteur WSL 2. Un fichier `.gitattributes` impose les fins de ligne Unix aux scripts. Si le script `.sh` échoue malgré tout avec une erreur sur `\r`, lancer `git config --global core.autocrlf input`, puis recloner le dépôt.
- Le chargement semble ignoré ou vide : `docker compose down -v`, puis recommencer depuis le démarrage rapide.

## Architecture

```
inbox/*.csv ──► ingestion (Python) ──► PostgreSQL
                  lecture                staging.releves_bruts        lignes lues, telles quelles
                  nettoyage              core.releves_prix            relevés valides, un par releve_id
                  chargement             quarantaine.releves_rejetes  lignes rejetées + motif
                                         core.ingestion_fichiers      journal : une ligne par fichier
                                         core.v_prix_mensuels         prix par mois, région, produit
                                         core.v_alertes_hausse        hausses de plus de 15 %
```

Un fichier est chargé en une seule transaction : en entier ou pas du tout.
Le fonctionnement du programme et l'histoire de ses choix sont dans `DECISIONS.md`.

```
exercice1/
├── docker-compose.yml      PostgreSQL + ingestion
├── Dockerfile              image de l'ingestion (Python 3.12)
├── .env.example            variables à copier dans .env
├── donnees/                fichiers fournis (relevés, marchés, conversions)
├── inbox/                  dossier de dépôt, monté dans le conteneur
├── sql/                    schémas, tables, vues, requêtes de contrôle
├── src/                    main, config, journalisation, lecture, nettoyage, chargement
├── notebooks/              profilage des données et règles de nettoyage
└── docs/                   schéma de main.py
```

## Règles de nettoyage

Dans l'ordre : doublons exacts, version la plus récente de chaque relevé, puis les règles ci-dessous.
Une ligne rejetée a un seul motif : le premier défaut rencontré.

| Motif | Règle |
|---|---|
| `date_absente` | date vide ou `N/A` |
| `date_invalide` | date impossible (`31/11`, mois 13, `00/00/0000`) |
| `date_future` | date du relevé postérieure à la date de saisie |
| `marche_inconnu` | code absent du référentiel, après normalisation (espaces, casse, tiret) |
| `produit_hors_perimetre` | libellé absent de la table de rattachement |
| `unite_non_convertible` | aucune règle de conversion pour ce produit et cette unité |
| `prix_absent` | prix vide |
| `prix_non_numerique` | texte à la place du prix (`NA`, `gratuit`) |
| `prix_nul_ou_negatif` | prix inférieur ou égal à zéro |
| `prix_aberrant` | voir plus bas |

Corrigées sans rejet : devise vide, `FCFA` et `F CFA` valent XOF ; l'euro est converti à 655,957 ; les variantes d'un même produit sont rattachées au produit officiel ; le prix est converti en XOF par kg ou par litre.

## Règle de détection des prix aberrants

Chaque prix, ramené en XOF par kg ou litre, est comparé à la médiane de son produit pour le mois du relevé, calculée sur le fichier en cours.
Il est aberrant s'il dépasse 5 fois cette médiane ou s'il est inférieur à la médiane divisée par 5.

Pourquoi 5 : les prix normaux restent entre 0,82 et 1,30 fois la médiane, et les 14 erreurs détectées sont à 90 à 110 fois (une erreur d'échelle d'un facteur proche de 100).
Tout multiple entre 2 et 10 donne le même résultat.

## Résultats chiffrés

Obtenus par `sql/99_controles.sql`, après les trois dépôts dans l'ordre.

| | octobre | novembre | décembre | total |
|---|---|---|---|---|
| lignes lues | 1 284 | 1 230 | 694 | 3 208 |
| doublons exacts écartés | 18 | 18 | 9 | 45 |
| versions écartées dans le fichier | 15 | 0 | 0 | 15 |
| lignes rejetées | 29 | 40 | 19 | 88 |
| lignes acceptées | 1 222 | 1 172 | 666 | 3 060 |
| relevés insérés | 1 222 | 1 172 | 606 | 3 000 |
| relevés remplacés par une correction | 0 | 0 | 60 | 60 |

- **Versions corrigées appliquées : 75** (15 dans le fichier d'octobre + 60 relevés de novembre corrigés par le fichier de décembre).
- **Relevés valides en base : 3 000.**
- **Rejets par motif :**

| Motif | oct. | nov. | déc. | total |
|---|---|---|---|---|
| `date_absente` | 2 | 1 | 0 | 3 |
| `date_future` | 1 | 4 | 2 | 7 |
| `date_invalide` | 7 | 7 | 1 | 15 |
| `marche_inconnu` | 2 | 10 | 5 | 17 |
| `prix_aberrant` | 3 | 5 | 6 | 14 |
| `prix_absent` | 3 | 2 | 0 | 5 |
| `prix_non_numerique` | 3 | 2 | 1 | 6 |
| `prix_nul_ou_negatif` | 2 | 5 | 2 | 9 |
| `produit_hors_perimetre` | 4 | 2 | 2 | 8 |
| `unite_non_convertible` | 2 | 2 | 0 | 4 |

- **Prix médian national du maïs (XOF/kg) :** octobre 238,00 ; novembre 222,05 ; décembre 216,00.

Journal après chaque dépôt (`core.ingestion_fichiers`) :

| Après le dépôt de | lignes dans le journal | relevés dans `core.releves_prix` |
|---|---|---|
| octobre | 1 (`charge`) | 1 222 |
| novembre | 2 (`charge`) | 2 394 |
| décembre | 3 (`charge`) | 3 000 |

Un rejeu ne change rien : ni le journal, ni les tables.

## Réponses aux questions de réflexion

**1. Pourquoi reconnaître un fichier par son contenu plutôt que par son nom ? Quelle limite ?**
Un fichier renommé, ou déposé une deuxième fois, aurait été rechargé si le nom avait servi de critère.
L'empreinte SHA-256 identifie le contenu exact : le fichier est ignoré sans rien écrire.
La limite : le moindre octet de différence change l'empreinte. Le même contenu réexporté (autre encodage, une ligne de plus, lignes dans un autre ordre) est considéré comme un nouveau fichier.
Les relevés ne seraient pas dupliqués pour autant : l'upsert sur `releve_id` ne remplace une ligne que par une version plus récente. Mais le journal et le staging contiendraient un fichier de plus.

**2. Et si un fichier de plusieurs millions de lignes arrivait toutes les heures ?**
- Lire le fichier par blocs au lieu de tout charger en mémoire, y compris pour l'empreinte.
- Charger avec `COPY` dans staging, puis faire le nettoyage et l'upsert en SQL (`INSERT … SELECT`), au lieu de traiter ligne par ligne en Python.
- Calculer les médianes sur un historique glissant en base, pas sur le seul fichier.
- Partitionner `core.releves_prix` par mois.
- Ajouter un verrou pour empêcher deux exécutions en même temps, un ordonnanceur, un stockage d'objets à la place du dossier partagé, et des alertes sur les échecs.
- Purger le staging après un délai.

**3. La règle des prix aberrants peut-elle rejeter un vrai choc de prix ?**
Oui, si le choc dépasse 5 fois la médiane du mois. C'est rare (une pénurie fait plutôt doubler ou tripler un prix), mais ça peut arriver.
Sur un petit lot, une médiane fragile peut aussi fausser la décision.
En production : ne pas rejeter mais marquer le relevé « à vérifier », le garder en base avec un drapeau, recouper avec les autres marchés et enquêteurs, et utiliser une médiane sur plusieurs mois.
La vue `v_alertes_hausse` signale déjà les hausses mensuelles de plus de 15 %.

## Limites connues

- Médiane calculée sur le fichier : fragile sur un lot qui contient peu de lignes pour un produit et un mois 
- Décembre est un mois partiel (694 lignes lues) : sa variation mensuelle compare un mois incomplet à des mois pleins. La vue `v_alertes_hausse` ne contient aucune alerte sur ces données.
- Une correction invalide est mise en quarantaine, et l'ancienne version valide reste en base. Aucun cas dans les données.
- Un fichier est refusé en entier si son en-tête est faux, si une ligne n'a pas le bon nombre de champs, si un `releve_id` est vide, si une `date_saisie` est illisible ou si une devise est inconnue. Aucun cas dans les données.
- Le fichier est lu en entier en mémoire : adapté à quelques milliers de lignes, pas à des millions.
- Le traitement s'arrête au premier fichier en échec. Chaque tentative échouée ajoute une ligne `echec` au journal.
- Devise vide interprétée comme XOF : c'est une hypothèse, vérifiée indirectement par l'ordre de grandeur des prix.
- Rattachement des variantes de produit (`Maïs blanc`, `Petit mil`, `Gari blanc`, `Haricot`, `Tomate`) : choix discutable, facile à inverser dans `src/nettoyage.py`.
- Aucun test automatique. Aucun bonus n'est réalisé.

