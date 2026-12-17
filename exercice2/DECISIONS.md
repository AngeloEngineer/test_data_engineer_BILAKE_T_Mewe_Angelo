# Décisions d'architecture : exercice 2

Chaque décision indique l'option retenue, l'alternative écartée et la justification. Le contexte est dans [ARCHITECTURE.md](ARCHITECTURE.md).

## PostgreSQL seul comme magasin durable, deux services Python

- **Retenu** : PostgreSQL + service d'ingestion FastAPI + boucle Python de traitement.
- **Écarté** : Kafka + Flink + base analytique (A2) ; Redpanda/Kafka + consommateur Python + PostgreSQL (A3). parceque environ 1,5 événement/seconndes en moyenne en 2028 (pics 300/s) ; équipe de deux personnes non spécialistes. A2 impose JVM et état distribué à exploiter ; A3 ajoute un composant à superviser et oblige à rendre l'écriture dans PostgreSQL idempotente séparément.

##  Journal brut d'abord, réponse après COMMIT

- **process** : l'ingestion écrit la ligne brute sans l'interpréter et ne répond qu'après COMMIT ; un seul écrivain pour que les `id` soient validés dans l'ordre.
- j'ai écarté la normalisation dans le service d'ingestion avant d'écrire.
- **Pourquoi** : on ne perd jamais une ligne, même illisible ou de version inconnue ; on peut rejouer le traitement si une règle change ; un arrêt de l'ingestion ne corrompt rien. Le renvoi d'un lot est idempotent (clé unique `run_id` + `line_no`).

## Un lot de traitement = une transaction, checkpoint compris

- **Retenu** : événements, doublons, rejets, transactions **et** checkpoint écrits dans la même transaction (500 lignes) ; `SELECT ... FOR UPDATE` sur le checkpoint.
- **Écarté** : checkpoint écrit à part, ou commit ligne par ligne.
- **Pourquoi** : après un arrêt brutal, soit le lot entier est là, soit il n'y est pas, jamais à moitié. Le verrou empêche deux processors de traiter le même lot. Démontré par `scripts/verifier_fiabilite.sh`.

##  Déduplication par clé primaire `event_id`

- `event_id` clé primaire des événements canoniques ; la copie va dans `evenements_dupliques`.
- Un cache de déduplication en mémoire du processor a été evité parceque la déduplication survit au redémarrage, ce que demande le sujet. Garantie assumée : au moins une fois de bout en bout, effet « exactement une fois » uniquement dans PostgreSQL.

##  État d'une transaction déduit des faits 

- une ligne par transaction avec un fait par étape (dates et montants) ; `etat` en colonne générée (`INCOHERENT` si réussi et échoué coexistent, sinon `REMBOURSE` > `REUSSI` > `ECHOUE` > `INITIE`).
- J'ai écarté l'écrasement d'un champ `etat` à chaque événement reçu car les événements arrivent dans le désordre par exemple des REUSSI avant leur INITIE ; l'état déduit des faits ne dépend pas de l'ordre. Le traitement reste idempotent. `ecart_montant` signale les montants réussi et initié différents.

##  Indicateurs en vue, en temps d'événement

- vue SQL `indicateurs_15min` sur `ts_utc`, recalculée à la lecture.
- **Écarté** : fenêtres calculées et figées au fil de l'eau avec un watermark.
- **Pourquoi** : un événement en retard retombe tout seul dans sa fenêtre d'origine, sans mécanisme de rattrapage. Contrepartie : une fenêtre n'est jamais close ; à matérialiser si les volumes l'exigent.

##  Rejets typés, rien de silencieux

- **principe** : tout message non conforme va dans `evenements_rejetes` avec un motif (et le champ en détail pour `champ_manquant`). Un message qui ferait échouer l'écriture (montant hors borne) est rejeté, pas ignoré. Une région absente n'est jamais un rejet.
- **Écarté** : ignorer les lignes illisibles, ou bloquer le lot sur la première erreur.
- **Pourquoi** : un flux sale ne doit ni bloquer le traitement, ni perdre de données sans trace ; l'invariant bruts = canoniques + doublons + rejets se vérifie par une requête.

## Périmètre : bonus abandonnés

- **Retenu** : exigences obligatoires du sujet, plus la démonstration de fiabilité.
- **Écarté** : rapprochement TMoney, mesure de capacité, supervision du retard, tests unitaires du normaliseur.
