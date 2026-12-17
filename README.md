# Test pratique Data Engineer : Togo Data Lab

Ce dépôt contient mes deux exercices du test de sélection des Stagiares Data Engineers du Togo Data Lab. Le test évalue la capacité à construire des pipelines de données fiables et reproductibles, à partir de données hétérogènes et imparfaites, dans un contexte proche de la production.

## Les deux exercices

| Exercice | Sujet | Pondération |
|---|---|---|
| [Exercice 1](exercice1/) | **Pipeline batch incrémental** : chargement idempotent des relevés mensuels de prix des marchés agricoles (relevés bruts nettoyés, rejets mis en quarantaine, vues analytiques), avec Docker et PostgreSQL | 40 % |
| [Exercice 2](exercice2/) | **Suivi en quasi temps réel des paiements des e-services** : réception des événements de paiement, état de chaque transaction, indicateurs par fenêtres de 15 minutes et alertes de dégradation des canaux | 60 % |

Les deux exercices sont indépendants. Chacun a son propre dossier, son propre `README.md` (démarrage, architecture, chiffres de contrôle, limites) et son propre `DECISIONS.md` (choix retenus, alternatives écartées, justifications).

## Organisation du dépôt

```text
.
├── README.md          ce fichier
├── exercice1/         pipeline batch (README.md, DECISIONS.md)
└── exercice2/         paiements en quasi temps réel (README.md, DECISIONS.md, ARCHITECTURE.md)
```

## Pour exécuter un exercice

Chaque exercice se lance avec Docker et Docker Compose uniquement. Les instructions pas à pas, y compris l'emplacement des données fournies avec le sujet, se trouvent dans le `README.md` du dossier concerné.Les differentes subtilités y sont mentionnées aussi

## Auteur

Tchaa Mèwè Angelo BILAKE (GitHub : AngeloEngineer)