# Décisions de l'exercice 1

Le document va retracer, dans l'ordre où ils ont été pris, les choix techniques de l'exercice 1 
L'observation détaillée des données est dans `notebooks/profilage_et_regles_de_nettoyage.ipynb`.

## 1. Point de départ

Le sujet demande un dépôt unique avec un dossier par exercice, chacun lançable avec Docker et Docker Compose seuls.
Je fais passer les exigences obligatoires avant les bonus donc il est possible (ou non) de voir des éléments que je n'ai pas eu le temps d'integrer. Aucun des quatre bonus n'est réalisé à ce jour. S'il reste du temps , le partitionnement mensuel et le tableau de bord Metabase seront les premiers candidats ; les contrôles dbt et les tests unitaires ne sont pas prévus.

Les chiffres du README viennent d'exécutions réelles, jamais d'estimations.

## 2. Arborescence et outils

```
exercice1/
├── docker-compose.yml, Dockerfile, .env.example, requirements.txt
├── donnees/      fichiers fournis, versionnés car la démonstration en dépend
├── inbox/        dossier de dépôt, monté dans le conteneur
├── sql/          01_schemas, 02_tables, 03_vues, 99_controles
├── src/          main et cinq modules
├── scripts/      vérification depuis un clone neuf
├── notebooks/    profilage et règles de nettoyage
└── docs/         schéma de main.py
```

Un dossier `tests/` n'existe pas, faute de tests automatiques.
Le fichier `.env` est ignoré par Git. Seul `.env.example`, avec des valeurs factices, est versionné.

| Élément | Retenu | Écarté | Raison |
|---|---|---|---|
| Image Python | `python:3.12-slim` | image complète, `latest` | légère, et version fixée : le résultat ne change pas d'un jour à l'autre |
| Base | `postgres:16` | `latest` | colonnes générées et `PERCENTILE_CONT` disponibles, version stable et bien documentée |
| Pilote | `psycopg` 3 binaire, `>=3.2,<4` | `psycopg2` | transactions natives ; la version binaire évite une compilation dans l'image slim ; la borne évite une rupture de version majeure |
| Lecture des CSV | module `csv`, ligne par ligne | `pandas` | pandas convertit en silence (`NA` devient vide) et fait perdre la ligne brute. Il reste utilisé dans le notebook de profilage |
| Orchestration | aucune | Airflow, ORM | un job et cinq tables : rien à orchestrer |

Le poste de développement est sous Linux (Pop!_OS 24.04, Docker 29.9, Compose 5.7, Python 3.12.3) en plus la version de Python locale correspond à celle de l'image.

## 3. Docker

L'ingestion est un job : elle traite `inbox/` puis s'arrête. `docker compose up` sert au premier lancement, `docker compose run --rm ingestion` aux dépôts suivants.
Un service qui surveille le dossier en boucle a été écarté parceque plus de code et plus d'états à gérer, pour des fichiers qui arrivent un par mois.

L'ingestion ne doit pas démarrer avant la base. Un `depends_on` simple ou une pause fixe ne suffisent pas : le premier attend le conteneur, la seconde est arbitraire. Le choix s'est porté sur un healthcheck et `condition: service_healthy`.
Le healthcheck se connecte en TCP (`pg_isready -h 127.0.0.1`). Au premier démarrage, l'image lance d'abord un serveur temporaire qui n'écoute pas en TCP : par une connexion locale, la base aurait paru prête avant d'avoir ses tables.

La configuration passe par `.env`, et les données de la base par un volume nommé.
Les scripts SQL sont montés un par un dans `docker-entrypoint-initdb.d`, ce qui évite d'exécuter aussi `99_controles.sql`. Créer les tables depuis Python aurait mélangé infrastructure et ingestion.
Le compromis : tout changement de schéma impose `docker compose down -v`. Il a été nécessaire une fois.

## 4. Modèle de données

Le sujet impose trois schémas : `staging` ; les lignes lues telles qu'elles sont, `core` :relevés valides et `quarantaine` :lignes rejetées. Le journal des fichiers est rangé dans `core`, un quatrième schéma contrevenant à la consigne.

La table `core.releves_prix` a pour clé `releve_id`. Les prix sont en `NUMERIC` (le `FLOAT` laisse des erreurs d'arrondi), et `annee`, `mois` et `semaine_iso` sont des colonnes générées par PostgreSQL plutôt que calculées en Python, donc toujours cohérentes avec la date.
Le prix, l'unité et la devise tels que saisis sont gardés à côté du prix standardisé, pour pouvoir contrôler les conversions.
Une table `produits` aurait ajouté un objet et un chargement pour dix valeurs fixes : un `CHECK` suffit. Le partitionnement n'est pas fait : la clé primaire devrait inclure la date, ce qui compliquerait l'upsert quand une correction change la date d'un relevé.

`staging` ne contient que du texte, avec le fichier et le numéro de ligne : un staging typé échouerait dès la première date illisible. `quarantaine` garde la ligne brute d'origine, le motif fermée par un `CHECK` et une clé unique sur le couple fichier-ligne.

Le journal garde une ligne par fichier : nom, empreinte SHA-256, horodatage, compteurs et statut (`charge` ou `echec`). L'unicité de l'empreinte est partielle : elle ne vaut que pour les fichiers `charge`, pour qu'un fichier en échec puisse être relancé après correction. Une unicité sur le nom du fichier a été écartée.
Une colonne a été ajoutée en cours de route, `versions_ecartees` : en voulant que les comptes soient :lignes lues = doublons + versions écartées + rejetées + acceptées, il en manquait une.

## 5. Observation des données

Le profilage s'est fait en deux passes. La première a regardé les formats, les doublons, les dates et les valeurs. La seconde a repris cinq questions précises : les produits, les dates, les corrections, les devises et les prix aberrants. Mais tout est dans un seul fichier `.ipynb`

**Formats.** Octobre est en UTF-8 avec `,`, novembre en UTF-8 avec BOM et `,`, décembre en `cp1252` avec `;`. L'encodage (BOM, UTF-8 strict, sinon `cp1252`) et le séparateur (celui qui redonne exactement les neuf colonnes) sont donc détectés à chaque fichier. Un réglage en dur par fichier échouerait au prochain. Tout est lu comme du texte, la ligne brute est conservée.

**Doublons et corrections.** Le fichier contient 45 doublons exacts, tous dans le même fichier, et 75 relevés présents en deux versions : 15 en octobre, 60 de novembre corrigés dans le fichier de décembre. Dans un même fichier, la version la plus récente est placée avant l'autre 7 fois sur 15.
Le critère est donc la `date_saisie`, non l'ordre des lignes. Une version remplacée n'est pas un rejet : valider chaque ligne avant de dédoublonner aurait fait compter comme erreurs des lignes simplement remplacées.

**Dates.** Trois formats coexistent : ISO, `jj/mm/aaaa` et texte français (`3 oct. 2026`). Le premier nombre des dates à barres monte à 31 et le second ne dépasse jamais 12 : le jour vient en premier. Les mois en texte passent par une table écrite à la main, sans dépendre de la locale du système.
Dix-huit dates sont illisibles et sept relevés sont datés de 2027 alors que leur saisie est de 2026. Une date « future » est donc définie comme postérieure à la date de saisie, et non à la date du jour : le résultat ne varie pas selon le jour de l'exécution, et les deux méthodes donnent ici les mêmes sept lignes. Le mois d'un relevé vient de sa date, jamais du nom du fichier, puisque décembre contient 60 relevés de novembre.
Séparer « absente » (vide, `N/A`) et « invalide » (`31/11`, mois 13) est une lecture, qui ne change pas le total des rejets.

**Autres défauts.** Les règles suivantes sont les plus directes :

| Défaut observé | Règle retenue | Écarté |
|---|---|---|
| 153 devises vides (5 %) | lues comme XOF ; vérifié ensuite : aucun de ces prix n'est 650 fois trop bas, ce qui serait le cas s'ils étaient en euros | rejeter les 153 lignes |
| codes marché variables (`LOM03`, `lom-03`) ; vide, `TOGO`, `KAR-12`, `LOM-09`, `XXX-99` inconnus | espaces, majuscules et tiret normalisés, puis contrôle dans le référentiel, sinon rejet | deviner un marché proche ; rejeter les variantes |
| libellés de produits variables ; cinq variantes proches (118 lignes) ; trois produits hors périmètre | table de rattachement écrite à la main ; variantes rattachées, le reste rejeté | rapprochement approximatif ; rejeter les variantes (4 % des données) |
| unités variables ; `panier`, `tas`, `tine` sans règle | clé normalisée ; règle du produit d'abord, puis `*` ; l'huile de palme, vendue au litre, exclue de `*` ; sinon rejet | deviner le poids d'un tas |
| prix avec espaces, virgule, devise collée (`610 FCFA`) | nettoyage ciblé, calcul en `Decimal`, 4 décimales | `float` ; retirer toutes les lettres (`1e5` deviendrait `15`) |

Le rattachement de `Maïs blanc` laisse un doute : c'est une variété, et seul `Maïs` figure dans la table de conversion. Le choix se renverse en retirant une ligne de la table.

**Prix aberrants.** Une fois ramenés au kg ou au litre, presque tous les prix sont entre 0,82 et 1,30 fois la médiane de leur produit pour le mois. Quatorze sont entre 90 et 110 fois : des erreurs d'échelle.
Un prix est donc aberrant au-delà de 5 fois la médiane ou en dessous d'un cinquième. Tout multiple de 2 à 10 isole les mêmes quatorze relevés, ce qui rend le choix peu sensible. Un seuil serré (2 ou 3 fois) aurait rejeté une vraie flambée de prix ; la moyenne est tirée par les erreurs elles-mêmes.
La médiane est calculée sur le fichier en cours, et non sur toute la base, dont l'état aurait influencé le résultat. La limite : sur un lot qui contient peu de lignes pour un produit et un mois, la médiane est fragile. Une médiane glissante serait la suite logique.

**Un seul motif par ligne.** Une ligne a plusieurs défauts possibles, mais un seul sort : le premier défaut dans l'ordre date, marché, produit, unité, prix, aberrance donne le motif.
Quelques erreurs de structure refusent le fichier entier : en-tête faux, nombre de champs incorrect, `releve_id` vide, `date_saisie` illisible, devise inconnue. Sans `date_saisie`, il est impossible de choisir une version. Aucun de ces cas n'existe dans les données : ces règles n'ont pas été éprouvées sur du réel.

## 6. Le code de `src/`

Le travail a commencé par `main.py`. Avant d'écrire un module, son déroulement a été posé en neuf lignes : lire la configuration, charger les référentiels, traiter chaque fichier de `inbox/` (déjà vu ? lire et nettoyer, écrire, noter l'erreur), puis dresser le bilan. Ce premier jet a changé sur trois points :

![Schéma de main.py et des modules qui s'y branchent](docs/schema.jpg)

- Une boucle qui surveille `inbox/` a été abandonnée au profit d'un lancement par dépôt (voir 3).
- Le test « déjà vu ? » devait comparer les noms de fichiers. Un fichier renommé aurait été rechargé : la comparaison porte sur une empreinte SHA-256 du contenu. Les fichiers renommés sont ainsi reconnus ; la limite est qu'un contenu réexporté autrement a une autre empreinte (voir le README).
- Après une erreur, le premier jet continuait avec le fichier suivant. Le traitement s'arrête, car décembre corrige novembre : sauter un fichier fausserait le résultat.

Chaque patte du schéma est un module importé par `main.py` :
- `config.py` lit l'environnement. Il ne contenait au départ que la connexion ; les dossiers `inbox` et `donnees` s'y sont ajoutés avec le chargement.
- `journalisation.py` écrit une ligne JSON par événement (horodatage, niveau, message, compteurs), plus facile à relire et à analyser que du texte libre.
- `lecture.py` lit les CSV et calcule l'empreinte.
- `nettoyage.py` décide si une ligne est bonne, sans accès à la base. Les chiffres du nettoyage (lignes lues, doublons, rejets) ont ainsi été vérifiés avant de brancher PostgreSQL, à l'aide d'un script provisoire supprimé ensuite.
- `chargement.py` écrit en base.
- `psycopg` ouvre la connexion en `autocommit`, avec une transaction explicite par fichier.

Un fichier se traite dans cet ordre : doublons exacts, une version par relevé, validation, détection des aberrants. Une version remplacée ne doit pas compter comme une erreur, et la médiane des aberrants doit porter sur des lignes déjà valides. Un `assert` vérifie que chaque ligne lue a un seul sort.

Journal, staging, quarantaine et core sont écrits dans une seule transaction. En cas d'erreur, tout est annulé, une ligne `echec` est écrite à part et le programme s'arrête avec le code 1. Valider table par table aurait permis un état à moitié chargé.
Pendant la mise au point, trois lancements ont échoué sur des erreurs de saisie dans le code. Le journal a gardé trois lignes `echec`, aucune donnée partielle n'est restée en base, et les chiffres finaux sont exacts.

Pour les corrections, un relevé n'est remplacé que par une version dont la `date_saisie` est plus récente (`ON CONFLICT … DO UPDATE`). Une correction invalide est mise en quarantaine et l'ancienne version valide reste en base. La première idée était de supprimer l'ancienne version : elle a été abandonnée parce qu'aucune ligne des données n'est concernée, et que ce code n'aurait jamais pu être éprouvé.

La première version de `chargement.py` (143 lignes) rassemblait sept requêtes en tête de fichier, écrivait le journal puis le mettait à jour, et construisait à la main des tuples de 13 valeurs. Elle était trop longue à lire et à expliquer. La seconde (110 lignes) place chaque requête à côté du code qui l'utilise, écrit le journal en une fois avec tous ses compteurs et utilise des paramètres nommés. Générer le SQL par du code aurait été plus court, mais moins lisible.
Les référentiels (marchés, conversions) sont recopiés depuis `donnees/` au début de chaque exécution, pour que la base ne s'écarte pas des fichiers.

## 7. Vues et contrôles

Pour la variation mensuelle, `LAG` compare à la ligne précédente, pas forcément au mois précédent : avec un mois manquant, octobre serait comparé à décembre. La vue ne calcule donc la variation que si le mois précédent du calendrier existe, et elle utilise la médiane non arrondie.
La vue donne la moyenne et la médiane ; l'alerte porte sur la médiane, avec une hausse de plus de 15 %.

Les chiffres de contrôle sont définis ainsi, et tous sortent de `sql/99_controles.sql` :
- doublons écartés : les doublons exacts (45) ;
- versions corrigées appliquées : les versions remplacées dans un même fichier (15) plus les relevés remplacés par un fichier suivant (60), soit 75 ;
- rejets : les lignes de la quarantaine (88) ;
- relevés valides : les lignes de `core.releves_prix` (3 000).

## 8. Git et livraison

Les deux exercices partagent un dépôt, une branche (`main`) et un historique linéaire. Les commits suivent le format `type(portée): description` et regroupent des ensembles cohérents, ce qui exclut un commit unique en fin de projet. Le dépôt reste privé jusqu'à la remise.
Le `.gitignore` exclut `.env`, les caches Python et les volumes Docker. Les fichiers `.pyc` commités par erreur au début ont été retirés du suivi, sans réécrire l'historique. Les fichiers déposés dans `inbox/` ne sont pas versionnés, car ce sont des copies de `donnees/`.
Un fichier `.gitattributes` impose les fins de ligne Unix aux scripts, au `.env.example` et au SQL, pour qu'un clone sous Windows n'altère pas leur contenu.

Le script `scripts/verifier_from_scratch.sh` clone le dépôt depuis GitHub, rejoue les trois fichiers sous un nom de projet Docker distinct, puis compare six valeurs attendues. Une procédure écrite dans le README prouverait moins : le script teste ce qu'un relecteur obtiendrait réellement.

## 9. Limites

- Aucun bonus, aucun test automatique.
- Médiane des aberrants calculée sur le fichier : fragile sur de petits lots.
- Fichiers lus en entier en mémoire.
- Pas de verrou contre deux exécutions simultanées.
- Une correction invalide laisse l'ancienne version en base. Aucun cas dans les données.
