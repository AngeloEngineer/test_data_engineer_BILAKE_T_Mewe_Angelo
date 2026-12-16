# Décisions de l'exercice 1

Ce fichier suit les choix dans l'ordre
Le raisonnement sur les données est détaillé dans `notebooks/profilage_et_regles_de_nettoyage.ipynb`.

---

## 1. Cadrage

### Les exigences d'abord, les bonus après
- **Constat :** le sujet propose quatre bonus. Mais on va prioriser les taches demandées et l'efficacité


### Une étape, une preuve
un script qui tourne sans erreur ne dit pas que les données sont justes.
donc à chaque étape, quatre vérifications : le script s'exécute, il fait ce qui est demandé, les chiffres sont exacts, un second passage donne le même résultat. Les chiffres viennent toujours d'une vraie exécution.

on attend la fin pour tout valider à la fin.

---

## 2. Mise en place

### Arborescence
le sujet demande un dépôt avec un dossier par exercice, chacun lançable seul avec Docker.
- **Arborescence Retenu :**
  ```
  exercice1/
  ├── docker-compose.yml, Dockerfile, .env.example, requirements.txt
  ├── donnees/      fichiers fournis 
  ├── inbox/        dossier de dépôt monté dans le conteneur
  ├── sql/          01_schemas, 02_tables, 03_vues, 99_controles
  ├── src/          main + 5 modules
  ├── notebooks/    profilage et règles de nettoyage
  └── docs/         schéma de main.py
  ```
- **Écarté :** un dossier `tests/` , un `src/` partagé entre exercices afin que chacun doit rester autonome.

### Versions et bibliothèques
Il fallait fixer l'image Python, la base et le pilote.
- **Retenu :** `python:3.12-slim` (stable, légère), `postgres:16` (colonnes générées, `PERCENTILE_CONT`, bien documentée), `psycopg` 3 en version binaire (pas de compilation dans l'image slim, transactions natives), borné à `>=3.2,<4` pour éviter une rupture de version majeure.
- **Écarté :** `latest` parceque le résultat pourrait changer d'un jour à l'autre, `psycopg2` ;ancienne interface, un ORM :cinq tables, aucun besoin, un orchestrateur type Airflow : Bonne idée mais pourquoi pas dans une version future.
- **Pandas :** utilisé seulement dans le notebook de profilage. Dans le pipeline, il convertit des valeurs sans le dire (`NA` devient vide) et fait perdre la ligne brute.

### Un lancement par dépôt, pas un service permanent
- les fichiers arrivent un par mois, l'un après l'autre.
- l'ingestion traite `inbox/`, puis s'arrête. `docker compose up` au premier lancement, `docker compose run --rm ingestion` ensuite.
- **Écarté :** un service qui surveille le dossier en boucle. Plus de code, plus d'états à gérer, rien de gagné ici.

### Démarrer dans le bon ordre
- **Constat :** sans précaution, l'ingestion peut démarrer avant que la base soit prête.
- **Retenu :** un healthcheck sur la base et `depends_on` avec `condition: service_healthy`. Le healthcheck se connecte (`pg_isready -h 127.0.0.1`). Au premier démarrage, l'image lance d'abord un serveur temporaire qui n'écoute pas en TCP. Avec une connexion locale, la base aurait paru prête avant d'avoir ses tables.
- **Écarté :** une pause fixe ou une boucle de reconnexion dans le code ; un `depends_on` simple, qui n'attend que le démarrage du conteneur.

### Configuration et secrets
tout passe par des variables d'environnement lues dans `.env`. `.env.example` est versionné avec des valeurs factices, `.env` est ignoré par Git. Un volume nommé garde les données de la base. On va eviter de codr endure certaines variables secretes

### 2.6 Création des tables
- les tables doivent exister avant la première ingestion.
- les scripts `sql/01`, `sql/02` et `sql/03` sont montés un par un dans `docker-entrypoint-initdb.d`. Ils s'exécutent à la première création du volume. Pour les rejouer : `docker compose down -v`.
- **Écarté :** monter tout le dossier , conséquence: il aurait exécuté aussi `99_controles.sql` ; créer les tables depuis Python (on mélangerait infrastructure et logique d'ingestion).
- **Compromis :** changer le schéma impose `down -v`. je l'a fait une fois, pour ajouter la colonne `versions_ecartees` 

---

## 3. Modèle de données

###  Trois schémas
- `staging` : lignes lues telles quelles, `core` :relevés valides, `quarantaine` : lignes rejetées. Le journal des fichiers est dans `core`.

### Table des relevés
- **Retenu :** clé primaire `releve_id`. Prix en `NUMERIC`. `annee`, `mois` et `semaine_iso` sont des colonnes générées par PostgreSQL. Un `CHECK` sur la liste des dix produits. Une clé étrangère vers les marchés. On garde le prix, l'unité et la devise saisis à côté du prix standardisé, pour pouvoir contrôler les conversions. Deux index : `(annee, mois, region, produit)` pour les vues, et `code_marche`.
- **Écarté :** `FLOAT` peut causer facilement des erreurs d'arrondi ; calculer l'année ou la semaine en Python mais risque d'incohérence ; une table `produits` : dix valeurs fixes, un `CHECK` suffit ; le partitionnement dès maintenant (c'est un bonus, et la clé primaire devrait alors inclure la date, ce qui compliquerait l'upsert quand une correction change la date) mais ce n'est pas écarté, si j'ai le temps je le ferai.

### Staging brut, quarantaine complète
-`staging` ne contient que du texte, avec le fichier et le numéro de ligne. `quarantaine` garde la ligne brute d'origine, le motif : liste fermée par un `CHECK`) et une clé unique `(fichier, ligne)`.
- On va écarter tout ce qui est staging typé. Il aurait fait échouer le chargement dès la première date illisible.

###  Le journal des fichiers
- **Retenu :** une ligne par fichier : nom, empreinte SHA-256, horodatage, compteurs, statut (`charge` ou `echec`). L'index d'unicité sur l'empreinte est partiel : il ne vaut que pour les fichiers `charge`. **Pourquoi partiel ?:** un fichier en échec doit pouvoir être relancé après correction.
- **Écarté :** l'unicité sur le nom du fichier.
- **Ajout en cours de route :** la colonne `versions_ecartees`. En voulant que les comptes « bouclent » (lignes lues = doublons + versions écartées + rejetées + acceptées), on s'est aperçu qu'une colonne manquait.

---

## 4. Règles de nettoyage

J'ai pris le temps de profiler et explorer avant d'écrire du code voir: (`../notebooks`)

### Lire en texte brut, détecter le format
- **Constat :** octobre en UTF-8 avec `,`, novembre en UTF-8 avec BOM et `,`, décembre en `cp1252` avec `;`.
- **Retenu :** détection de l'encodage (BOM, UTF-8 strict, sinon `cp1252`) et du séparateur ; celui qui redonne exactement les 9 colonnes attendues. Tout est lu comme du texte et la ligne brute est conservée.
- **Écarté :** un paramétrage en dur par fichier , conséquence le prochain fichier changera encore de format ; les conversions automatiques de pandas.

### Devise vide = XOF
- **Constat :** 153 lignes sans devise, environ 5 % des données.
- **Retenu :** on les lit comme du XOF. Vérification après coup : aucun de ces prix n'est 650 fois trop bas, ce qui serait le cas s'ils étaient en euros.
- **Écarté :** rejeter les 153 lignes.

### Doublons et corrections
- **Constat :** 45 doublons exacts, tous dans le même fichier. 75 relevés ont deux versions : 15 en octobre, 60 de novembre corrigés dans le fichier de décembre. Dans le même fichier, la version la plus récente est placée avant l'autre 7 fois sur 15.
- **Retenu :** doublon exact : on garde une ligne. Plusieurs versions : celle dont la `date_saisie` est la plus récente fait foi, quel que soit son rang dans le fichier. Une version remplacée n'est pas un rejet.
- **Écarté :** garder la dernière ligne du fichier ce qui est faux dans 7 cas sur 15 ; valider chaque ligne puis dédoublonner ; des lignes simplement remplacées compteraient comme des erreurs.

### Dates
- **Constat :** trois formats (ISO, `jj/mm/aaaa`, texte français comme `3 oct. 2026`). 18 dates illisibles. 7 relevés datés de 2027 alors qu'ils sont saisis en 2026. Le fichier de décembre contient 60 relevés de novembre.
- **Retenu :** un lecteur pour les trois formats, avec une table des mois écrite à la main. Trois motifs : absente (vide, `N/A`), invalide (`31/11`, mois 13, `00/00/0000`), future (date du relevé postérieure à la date de saisie). Le mois d'un relevé vient de sa date, pas du nom du fichier.
- **Écarté :** comparer à la date du jour (résultat différent selon le jour de l'exécution, alors qu'ici on trouve les mêmes 7 lignes) ; supposer `mm/jj` (le premier nombre monte à 31, le second ne dépasse jamais 12) ; la locale du système pour les mois.
- **Doute :** séparer « absente » et « invalide » est une lecture. Le total des rejets ne change pas.

### Marchés
- **Constat :** des variantes d'un même code (`LOM03`, `lom-03`, ` LOM-03`). Restent inconnus après nettoyage : vide (5), `TOGO` (4), `KAR-12` (3), `LOM-09` (3), `XXX-99` (2).
- **Retenu :** on normalise (espaces, majuscules, tiret) puis on vérifie dans le référentiel. Sinon, rejet.
- **Écarté :** deviner un marché proche. `KAR-12` et `LOM-09` ont une forme correcte mais n'existent pas.

###  Produits
- **Constat :** des libellés qui varient (casse, accents, abréviations). Cinq variantes désignent un produit voisin : `Maïs blanc`, `Petit mil`, `Gari blanc`, `Haricot`, `Tomate` : 118 lignes brutes, environ 4 %. Trois produits sont hors périmètre : Arachide, Soja, Manioc frais.
- **Retenu :** une table de rattachement écrite à la main, où les cinq variantes sont rattachées. Tout libellé absent de la table est rejeté.
- **Écarté :** un rapprochement approximatif ; impossible à justifier ligne par ligne ; rejeter les cinq variantes.
- **Doute :** `Maïs blanc` est une variété, et seul `Maïs` figure dans la table de conversion. Le choix se renverse en retirant une ligne de la table.

### Unités et conversion
- **Constat :** des écritures variables comme `sac100kg`et  `SAC 100 KG`par exmple. Quatre lignes avec une unité sans règle : `panier`, `tas`, `tine`.
- **Retenu :** une clé d'unité sans casse ni espaces. On cherche d'abord la règle propre au produit, puis la ligne `*`. L'huile de palme, vendue au litre, n'hérite pas de `*`. Sans règle : rejet.
- **Écarté :** deviner le poids d'un `tas` ou d'un `panier`.

### Prix
- **Constat :** espaces de milliers, virgule ou point décimal, devise collée au montant ex:`610 FCFA`. Pas de point comme séparateur de milliers : aucune ambiguïté.
- **Retenu :** on retire seulement la devise connue et les espaces, la virgule devient un point, le calcul se fait en `Decimal`. Le prix standardisé est arrondi à 4 décimales.
- **Écarté :** `float` ; retirer toutes les lettres ex: `1e5` deviendrait `15` et c'est très grave.

### Prix aberrants
- **Constat :** une fois les prix ramenés au kg ou au litre, presque tous sont entre 0,82 et 1,30 fois la médiane. Quatorze sont entre 90 et 110 fois : des erreurs d'échelle.
- **Retenu :** aberrant au-delà de 5 fois la médiane ou en dessous d'un cinquième. La médiane est celle du produit et du mois, calculée sur le fichier en cours. Le seuil tombe loin des deux groupes, donc le résultat ne dépend pas de ce choix.
- **Écarté :** un seuil serré ; 2 ou 3 fois qui rejetterait une vraie flambée de prix ; la moyenne (tirée par les erreurs elles-mêmes) ; une médiane sur toute la base (le résultat dépendrait de l'état de la base).
- **Limite :** sur un lot qui contient peu de lignes pour un produit et un mois, la médiane est fragile. Une médiane glissante serait la suite logique.

### Un seul motif par ligne
- le premier défaut rencontré donne le motif, dans cet ordre : date, marché, produit, unité, prix, aberrance. Chaque ligne lue a ainsi un seul sort : doublon, version écartée, rejet ou acceptée.
- J'ai écarté le fait de noter tous les défauts d'une ligne sinon la table de quarantaine serait plus lourde pour peu de gain.

### Les erreurs de structure refusent le fichier
- **Retenu :** un fichier est refusé en entier si son en-tête est faux, si une ligne n'a pas le bon nombre de champs, si un `releve_id` est vide, si une `date_saisie` est illisible ou si une devise est inconnue.
- **Écarté :** mettre ces lignes en quarantaine une à une. Sans `date_saisie`, on ne sait même pas quelle version garder.
- **Limite :** aucun de ces cas n'existe dans les données, donc ces règles n'ont pas été éprouvées sur du réel.

---

## 5. Le code de `src/`

### On part sur `main` comme baseline
Avant d'écrire un module, j'ai posé sur le papier ce que `main` devait faire à peu près. 

![Schéma de main.py et des modules qui s'y branchent](docs/schema.jpg)

- `while True: surveiller inbox` est barré : un lancement par dépôt.
- « déjà vu ? » devait comparer les noms de fichiers. Un fichier renommé aurait été rechargé : on est passé au contenu (voir 5.4).
- « ça casse → noter » devait continuer avec le fichier suivant. On s'arrête (voir 5.5).

Les pattes du schéma sont les modules que `main` importe :
- `config.py` : lit l'environnement. Au départ, la seule connexion. Les deux dossiers `inbox` et `donnees` sont venus quand on a branché le chargement.
- `journalisation.py` : une ligne JSON par message.
- `lecture.py` : lecture des CSV, empreinte du contenu. L'empreinte est arrivée avec la décision 5.4.
- `nettoyage.py` : tout ce qui décide si une ligne est bonne, sans accès à la base.
- `chargement.py` : tout ce qui écrit en base.
- `psycopg` : la connexion en `autocommit`, avec une transaction ouverte explicitement par fichier.

### Cinq modules plutôt qu'un script
- **Constat :** lecture, nettoyage et écriture ont des raisons différentes de changer.
- **Retenu :** un module par tâche. `nettoyage.py` ne touche pas à la base. On a pu vérifier les chiffres du nettoyage (lignes lues, doublons, rejets) avant d'avoir branché PostgreSQL, avec un script provisoire qu'on a supprimé ensuite.
- **Écarté :** un seul `main.py` le code peut Être toufu est compliqué à maintenir; des classes : des fonctions suffisent.

### Ordre du traitement d'un fichier
- **Retenu :** doublons exacts, puis une version par relevé, puis validation, puis détection des aberrants. Un contrôle (`assert`) vérifie que chaque ligne lue a exactement un sort. **Pourquoi cet ordre ? :** une version remplacée ne doit pas compter comme erreur (voir 4.3), et la médiane des aberrants doit porter sur des lignes déjà valides.

### Reconnaître un fichier par son contenu
- le sujet demande qu'un fichier renommé ne soit pas rechargé.
- **Retenu :** une empreinte SHA-256 du contenu, comparée aux fichiers `charge` du journal. Un fichier déjà chargé est ignoré sans rien écrire, pas même une ligne de journal : c'est ce qui rend le rejeu sans effet.
- **Écarté :** le nom du fichier ; la date de modification.
- **Limite :** le même contenu exporté autrement a une autre empreinte

### Une transaction par fichier, arrêt au premier échec
- journal, staging, quarantaine et core s'écrivent dans une seule transaction. En cas d'erreur, tout est annulé, une ligne `echec` est écrite à part, et le programme s'arrête avec un code de sortie 1.

- **Écarté :** valider table par table (un état à moitié chargé serait possible) ; continuer avec les fichiers suivants (décembre corrige novembre : sauter un fichier fausserait le résultat).
- **Constaté en route :** trois tentatives ratées pendant la mise au point (des erreurs de saisie dans le code) ont laissé trois lignes `echec` dans le journal. Les chiffres finaux étaient pourtant exacts : aucune donnée partielle n'était restée.

### La version la plus récente gagne
- **Retenu :** un relevé en base n'est remplacé que par une version de `date_saisie` plus récente (`ON CONFLICT … DO UPDATE`). Une correction invalide est mise en quarantaine, l'ancienne version valide reste.
- **Écarté :** supprimer la version valide quand sa correction est invalide. C'était la première idée, abandonnée parce qu'elle ne concerne aucune ligne dans les données : on aurait écrit du code qu'on ne peut pas éprouver.
- **Limite :** si une correction invalide existait, on conserverait l'ancienne valeur sans le dire autrement que par la quarantaine.


### Journalisation
- **Retenu :** une ligne JSON par événement (horodatage, niveau, message, champs). Les compteurs de chaque fichier sont dans la ligne « fichier chargé ».
- **Écarté :** du texte libre, difficile à relire ou à analyser.

### 5.9 Référentiels recopiés à chaque exécution
- **Retenu :** marchés et conversions sont recopiés depuis `donnees/` au début de chaque exécution (`ON CONFLICT … DO UPDATE`). La base ne peut pas dériver des fichiers.
- **Écarté :** les charger une seule fois, au risque d'oublier un changement.

---

## 6. Analyse et contrôles

### Variation mensuelle
- **Constat :** `LAG` compare à la ligne précédente, pas forcément au mois précédent. Avec un mois manquant, on comparerait octobre à décembre.
- **Retenu :** la variation n'est calculée que si le mois précédent du calendrier existe ; sinon elle est vide. Elle est calculée sur la médiane non arrondie.
- Ce qui été donc ecarté ici c'est `LAG` seul.

### Médiane, moyenne et alerte
- **Retenu :** la vue donne la moyenne et la médiane, l'alerte porte sur la médiane ---> hausse de plus de 15 %.
- **Écarté :** la moyenne seule.

### Définition des chiffres de contrôle
- **Retenu :**
  - doublons écartés : les doublons exacts (45) ;
  - versions corrigées appliquées : les versions remplacées dans un même fichier (15) plus les relevés remplacés par un fichier suivant (60), soit 75 ;
  - rejets : les lignes de la quarantaine (88) ;
  - relevés valides : les lignes de `core.releves_prix` (3 000).
- Tous ces chiffres sortent de `sql/99_controles.sql`.

---

## Ce qui n'est pas fait
- Aucun bonus : pas de partitionnement, de tableau de bord, de contrôles dbt, de tests automatiques.
- Pas de verrou contre deux exécutions en même temps.
- Fichiers lus en entier en mémoire.
- Les autres limites sont listées dans le README.