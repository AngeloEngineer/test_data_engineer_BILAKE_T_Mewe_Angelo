-- Aide à la recherche des 15 dernières minutes d'un canal
CREATE INDEX evenements_canal_ts_idx ON evenements_canoniques (canal, ts_utc);

-- B1 : encaissements par fenêtre de 15 minutes, canal et service, en TEMPS D'ÉVÉNEMENT.
-- C'est une vue : elle se recalcule à chaque lecture depuis les événements canoniques.
-- Un événement arrivé en retard retombe donc automatiquement dans sa fenêtre d'origine.
CREATE VIEW indicateurs_15min AS
SELECT date_bin('15 minutes', ts_utc, TIMESTAMPTZ '2000-01-01 00:00:00+00') AS fenetre_debut, canal, service_code,
       count(*) FILTER (WHERE type = 'INITIE') AS nb_initie,
       count(*) FILTER (WHERE type = 'REUSSI') AS nb_reussi,
       count(*) FILTER (WHERE type = 'ECHOUE') AS nb_echoue,
       count(*) FILTER (WHERE type = 'REMBOURSE') AS nb_rembourse,
       COALESCE(sum(montant_xof) FILTER (WHERE type = 'REUSSI'), 0) AS montant_reussi,
       COALESCE(sum(montant_xof) FILTER (WHERE type = 'REMBOURSE'), 0) AS montant_rembourse
FROM evenements_canoniques
GROUP BY 1, 2, 3;

-- B2 : alertes levées. Une ligne par canal et par fenêtre de 15 minutes (première détection).
CREATE TABLE alertes (
    canal         TEXT        NOT NULL,
    fenetre_debut TIMESTAMPTZ NOT NULL,   -- début de la fenêtre fixe de 15 min qui contient la détection
    detectee_evt  TIMESTAMPTZ NOT NULL,   -- heure d'événement à laquelle la règle est vraie
    raw_id        BIGINT      NOT NULL REFERENCES evenements_bruts (id),  -- ligne brute qui a déclenché
    termines      INTEGER     NOT NULL,   -- transactions terminées sur les 15 minutes
    echecs        INTEGER     NOT NULL,
    taux_echec    NUMERIC(5,1) NOT NULL,  -- en pourcentage
    detectee_a    TIMESTAMPTZ NOT NULL DEFAULT now(),  -- heure de traitement
    PRIMARY KEY (canal, fenetre_debut)
);