/*Règle d'or : chaque ligne de evenements_bruts aboutit dans UNE seule table parmi
evenements_canoniques, evenements_dupliques, evenements_rejetes comme ca rien ne se perd, rien n'est compté deux fois.*/

-- Événements bruts, tels que reçus 
CREATE TABLE evenements_bruts (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,   -- ordre d'arrivée
    run_id      TEXT        NOT NULL,                              -- une exécution du simulateur
    line_no     INTEGER     NOT NULL,                              -- numéro de ligne dans le fichier
    raw_line    TEXT        NOT NULL,                              -- texte brut, même illisible
    received_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (run_id, line_no)                                       -- un renvoi du même lot ne crée pas de doublon
);

--Position de lecture du processor 
CREATE TABLE processor_checkpoint (
    name        TEXT PRIMARY KEY,
    last_raw_id BIGINT NOT NULL
);
INSERT INTO processor_checkpoint (name, last_raw_id) VALUES ('processor', 0);

-- Événements canoniques, dédupliqués. La clé primaire event_id est la déduplication.
CREATE TABLE evenements_canoniques (
    event_id       UUID PRIMARY KEY,
    raw_id         BIGINT   NOT NULL UNIQUE REFERENCES evenements_bruts(id),
    source_version SMALLINT NOT NULL CHECK (source_version IN (1, 2)),
    type           TEXT     NOT NULL CHECK (type IN ('INITIE', 'REUSSI', 'ECHOUE', 'REMBOURSE')),
    ts_utc         TIMESTAMPTZ NOT NULL,
    transaction_id TEXT     NOT NULL,
    montant_xof    INTEGER  NOT NULL CHECK (montant_xof >= 0),
    service_code   TEXT     NOT NULL,
    canal          TEXT     NOT NULL CHECK (canal IN ('TMONEY', 'FLOOZ', 'CARTE')),
    region         TEXT,                                          
    motif_echec    TEXT
);
CREATE INDEX evenements_transaction_idx ON evenements_canoniques(transaction_id);

-- Doublons écartés, tracés 
CREATE TABLE evenements_dupliques (
    raw_id       BIGINT PRIMARY KEY REFERENCES evenements_bruts(id),
    event_id     UUID   NOT NULL,
    first_raw_id BIGINT NOT NULL REFERENCES evenements_bruts(id)
);

-- Messages rejetés, isolés avec leur motif (
CREATE TABLE evenements_rejetes (
    raw_id      BIGINT PRIMARY KEY REFERENCES evenements_bruts(id),
    motif       TEXT NOT NULL,
    detail      TEXT,
    rejected_at TIMESTAMPTZ NOT NULL DEFAULT now()
);


--État courant des transactions 
/*On stocke des faits; l'état en est déduit.
L'ordre d'arrivée n'intervient donc jamais : REUSSI avant INITIE donne le même résultat.*/
CREATE TABLE transactions (
    transaction_id    TEXT PRIMARY KEY,
    service_code      TEXT NOT NULL,
    canal             TEXT NOT NULL,
    region            TEXT,
    initie_at         TIMESTAMPTZ,
    reussi_at         TIMESTAMPTZ,
    echoue_at         TIMESTAMPTZ,
    rembourse_at      TIMESTAMPTZ,
    montant_initie    INTEGER,
    montant_reussi    INTEGER,
    montant_rembourse INTEGER,
    motif_echec       TEXT,
    etat TEXT GENERATED ALWAYS AS (
        CASE
            WHEN reussi_at IS NOT NULL AND echoue_at IS NOT NULL THEN 'INCOHERENT'
            WHEN rembourse_at IS NOT NULL                        THEN 'REMBOURSE'
            WHEN reussi_at    IS NOT NULL                        THEN 'REUSSI'
            WHEN echoue_at    IS NOT NULL                        THEN 'ECHOUE'
            ELSE 'INITIE'
        END
    ) STORED,
    ecart_montant BOOLEAN GENERATED ALWAYS AS (
        montant_initie IS NOT NULL AND montant_reussi IS NOT NULL
        AND montant_initie <> montant_reussi
    ) STORED
);