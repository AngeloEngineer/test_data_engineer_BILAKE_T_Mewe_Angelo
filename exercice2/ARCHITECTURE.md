# Note d'architecture : suivi des paiements e-services

## 1. Besoin et contraintes retenues

Rendre les encaissements visibles en quasi temps réel (au lieu de J+1) et détecter vite la défaillance d'un canal de paiement. Contraintes : hébergement sur site, logiciels libres, 8 vCPU / 32 Go pour le PoC, **exploitation par deux personnes non spécialistes des systèmes distribués**.

Volumes : 80 000 événements par mois aujourd'hui ; en 2028, ×50 soit environ 4 millions par mois (≈ 1,5 événement/s en moyenne) avec des pics à 300 événements/s.

Le flux est sale : deux versions de schéma, horodatages de formes variées, doublons, désordre avec des retards de plusieurs heures, lignes illisibles. Mesuré sur le fichier fourni : 81 126 lignes, 323 illisibles ou rejetées, 2 353 doublons, 78 450 événements uniques.

## 2. Architecture retenue

PostgreSQL comme **seul magasin durable**, et deux petits services Python.

```
 simulateur --HTTP (lots de lignes)--> ingest (FastAPI) --COMMIT--> evenements_bruts   (journal)
                                                                         |
                                                              lu par id croissant
                                                                         v
                                                   processor (boucle Python, lots de 500)
                                                                         |
                          .--------------------.-----------------.-------+---------------.
                          v                    v                 v                       v
                evenements_canoniques  evenements_dupliques  evenements_rejetes     transactions
                          |                                                          (état courant)
                          v
            indicateurs_15min (vue)        alertes (B2)         processor_checkpoint
```

| Composant | Rôle |
|---|---|
| Simulateur | Rejoue le JSONL dans l'ordre du fichier, à débit paramétrable. Transmet les lignes illisibles telles quelles. Renvoie un lot non acquitté. |
| `ingest` | Reçoit un lot, écrit les lignes **brutes** sans rien interpréter, répond **après COMMIT**. Renvoyer un lot est sans effet (clé unique `run_id` + `line_no`). |
| `evenements_bruts` | Journal : ce qui est arrivé, tel quel. Source de vérité, permet de rejouer le traitement. |
| `processor` | Lit le journal par `id`, normalise v1/v2 vers le schéma canonique, trie en canoniques, doublons ou rejets, met à jour `transactions`, évalue la règle B2. |
| `processor_checkpoint` | Dernier `id` traité. Écrit dans la **même transaction** que les résultats. |
| `transactions` | Un fait par étape (initié, réussi, échoué, remboursé) ; l'état est une colonne générée. |
| `indicateurs_15min` | Vue : encaissements par fenêtre de 15 min, canal et service, en temps d'événement. |
| `alertes` | Alertes de la règle B2, consultables en SQL. |

**Principes** : (1) le journal d'abord, on n'accuse réception qu'après écriture durable ; (2) un lot de traitement = une transaction (résultats **et** checkpoint ensemble), donc un arrêt brutal n'en laisse jamais la moitié ; (3) tout est idempotent (clé primaire sur `event_id`, `COALESCE` sur les faits de `transactions`) ; (4) l'état d'une transaction se **déduit des faits**, il ne dépend pas de l'ordre d'arrivée (dans le fichier, 1 927 REUSSI et 182 ECHOUE arrivent avant leur INITIE).

**Retards.** Les indicateurs sont une vue sur `ts_utc` (temps d'événement) : un événement en retard est classé dans sa fenêtre d'origine à la lecture suivante, sans traitement spécial. Contrepartie : une fenêtre n'est jamais définitivement close ; elle ne bouge plus qu'après les retards maximaux observés (près de 6 h).

## 3. Comparaison avec les alternatives

- **A1 (retenue)** : PostgreSQL + `ingest` + `processor` Python.
- **A2** : Kafka + Flink (fenêtres et watermarks natifs) + base analytique.
- **A3** : Redpanda ou Kafka + consommateur Python + PostgreSQL.

| Critère | A1 retenue | A2 Kafka + Flink | A3 file de messages + consommateur Python |
|---|---|---|---|
| Besoins B1 à B6 | Couverts par le PoC (indicateurs et alertes en SQL, état des transactions, isolement des rejets, doublons, rétention par le journal brut) | Couverts, avec fenêtrage natif et gestion fine des retards | Couverts comme A1, le journal vit dans la file |
| Exploitation par 2 personnes | **Simple** : un SGBD que l'équipe connaît, deux conteneurs | Lourd : plusieurs composants distribués, JVM, état des opérateurs, cadence de montée de version | Moyenne : un composant de plus à superviser (brokers, offsets, rétention) |
| Panne | Arrêt du processor : le journal garde tout, reprise depuis le checkpoint (démontré, voir README). Arrêt de PostgreSQL : l'ingestion répond en erreur, le simulateur renvoie | Reprise par checkpoints Flink, mais à régler et à comprendre | Le broker absorbe l'arrêt du consommateur ; l'écriture dans Postgres doit être rendue idempotente séparément |
| Ressources | Faibles (un SGBD + deux processus Python) | Élevées (JVM, mémoire d'état) | Moyennes |
| Volume 2028 (≈ 1,5/s, pics 300/s) | Ordre de grandeur très inférieur à ce qu'un PostgreSQL sait écrire ; **pics non mesurés sur la machine cible** (ingestion tenue à 500 lignes/s en essai, débit maximal et retard de traitement non mesurés) | Largement dimensionné, bien au-delà du besoin | Dimensionné |

**Pourquoi A1.** Le besoin (≈ 1,5 événement/s en moyenne, pics de 300/s) ne justifie pas une plateforme de streaming distribuée, et l'équipe d'exploitation est de deux personnes. Une solution qu'elles comprennent et savent réparer vaut mieux qu'une solution plus puissante qu'elles ne maîtrisent pas. A2 est écartée pour sa complexité d'exploitation, A3 pour le PoC car elle ajoute un composant sans nécessité à ce volume.

## 4. Garantie de livraison

- **Au moins une fois** de bout en bout : le simulateur renvoie un lot tant qu'il n'est pas acquitté ; l'acquittement n'est donné qu'après COMMIT du journal. Un renvoi peut donc créer une copie.
- **Déduplication** : le renvoi d'un lot est neutralisé par la clé unique `run_id` + `line_no` ; les copies d'un même événement émises par la plateforme (même `event_id`) sont écartées par la clé primaire `event_id` et tracées dans `evenements_dupliques`.
- **Effet « exactement une fois »** : obtenu **uniquement à l'intérieur de PostgreSQL**, car résultats et checkpoint sont écrits dans la même transaction et les écritures sont idempotentes. Nous ne l'affirmons pas de bout en bout : entre la plateforme de paiement et nous, l'émetteur peut renvoyer, et seule la déduplication par `event_id` en neutralise l'effet.
- **Où c'est assuré concrètement** : contraintes d'unicité et transaction de lot dans PostgreSQL, verrou `SELECT ... FOR UPDATE` sur le checkpoint (un seul processor actif). Démontré par `scripts/verifier_fiabilite.sh` : après deux arrêts brutaux (SIGKILL) du processor, les comptes et les empreintes des tables sont identiques à ceux d'un passage sans incident.

## 5. Limites et seuils de changement

Les seuils ci-dessous sont des ordres de grandeur raisonnés, **non mesurés**.

- **Un seul processor et un seul écrivain d'ingestion** (garantis par la base). Si le débit soutenu approche la capacité de l'écrivain unique, ou si plusieurs sources doivent publier en parallèle, il faut passer à une file de messages partitionnée (A3) puis, seulement si des traitements à état complexes l'exigent, à un moteur de flux (A2).
- **Pas de haute disponibilité** de PostgreSQL. Si le service devient critique (disponibilité contractuelle), ajouter la réplication avec bascule automatique.
- **Rétention de 5 ans** : le journal brut est conservé, donc rien n'est perdu. À 4 millions d'événements par mois, le partitionnement mensuel des tables d'événements et l'archivage froid des anciennes partitions deviennent utiles ; ils sont **décrits mais non implémentés**.
- **Indicateurs en vue** : recalculés à chaque lecture. Au-delà de quelques dizaines de millions de lignes ou avec beaucoup de lecteurs, matérialiser les fenêtres (table agrégée alimentée par le processor).
- **Alertes** : la règle initiale (10 transactions terminées minimum sur 15 minutes) détecte l'incident FLOOZ en ≈ 14 minutes, au-dessus de l'objectif de 5 minutes. Il faudrait une règle plus réactive (seuil minimal plus bas, fenêtre plus courte), non testée.
- **Reste non traité** : plusieurs REUSSI pour une même transaction (le premier est conservé), caractère NUL dans une ligne brute, retard de traitement non supervisé, capacité maximale non mesurée.