-- core : référentiels
CREATE TABLE IF NOT EXISTS core.marches (
    code_marche  TEXT PRIMARY KEY,
    nom_marche   TEXT NOT NULL,
    prefecture   TEXT NOT NULL,
    region       TEXT NOT NULL
);
-- Un produit "*" vaut pour tous les produits vendus au poids
CREATE TABLE IF NOT EXISTS core.conversions_unites (
    produit               TEXT NOT NULL,
    unite                 TEXT NOT NULL,
    quantite_equivalente  NUMERIC(10, 4) NOT NULL CHECK (quantite_equivalente > 0),
    unite_reference       TEXT NOT NULL CHECK (unite_reference IN ('kg', 'l')),
    PRIMARY KEY (produit, unite)
);


-- core : journal des chargements (un fichier = une ligne)

--GENERATED ALWAYS demande à la base de données de remplir automatiquement une colonne, en m'interdisant d'y saisir une valeur moi même

CREATE TABLE IF NOT EXISTS core.ingestion_fichiers (
    fichier_id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    nom_fichier         TEXT NOT NULL,
    empreinte_sha256    CHAR(64) NOT NULL,
    horodatage          TIMESTAMPTZ NOT NULL DEFAULT now(),
    lignes_lues         INTEGER NOT NULL DEFAULT 0,
    doublons_ecartes    INTEGER NOT NULL DEFAULT 0,
    versions_ecartees   INTEGER NOT NULL DEFAULT 0,
    lignes_rejetees     INTEGER NOT NULL DEFAULT 0,
    lignes_acceptees    INTEGER NOT NULL DEFAULT 0,
    releves_inseres     INTEGER NOT NULL DEFAULT 0,
    releves_mis_a_jour  INTEGER NOT NULL DEFAULT 0,
    statut              TEXT NOT NULL CHECK (statut IN ('charge', 'echec')),
    message_erreur      TEXT
);

-- Un contenu ne peut être chargé avec succès qu'une seule fois, quel que soit le nom du fichier.
-- Les échecs ne bloquent pas un nouvel essai; l'unicité ne porte que sur les chargements réussis.
CREATE UNIQUE INDEX IF NOT EXISTS uq_ingestion_empreinte_charge
    ON core.ingestion_fichiers (empreinte_sha256)
    WHERE statut = 'charge';


-- core : relevés validés (une ligne par releve_id)
CREATE TABLE IF NOT EXISTS core.releves_prix (
    releve_id             TEXT PRIMARY KEY,
    date_releve           DATE NOT NULL,
    annee                 SMALLINT GENERATED ALWAYS AS (EXTRACT(YEAR FROM date_releve)::SMALLINT) STORED,
    mois                  SMALLINT GENERATED ALWAYS AS (EXTRACT(MONTH FROM date_releve)::SMALLINT) STORED,
    semaine_iso           SMALLINT GENERATED ALWAYS AS (EXTRACT(WEEK FROM date_releve)::SMALLINT) STORED,
    code_marche           TEXT NOT NULL REFERENCES core.marches (code_marche),
    region                TEXT NOT NULL,
    produit               TEXT NOT NULL CHECK (produit IN (
                              'Maïs', 'Riz importé', 'Riz local', 'Sorgho', 'Mil',
                              'Haricot (niébé)', 'Gari', 'Igname', 'Huile de palme', 'Tomate fraîche')),
    -- valeurs telles que saisies, après normalisation
    unite_saisie          TEXT NOT NULL,
    prix_saisi            NUMERIC(14, 2) NOT NULL CHECK (prix_saisi > 0),
    devise_saisie         TEXT NOT NULL CHECK (devise_saisie IN ('XOF', 'EUR')),
    -- valeur standardisée : XOF par kg ou par litre
    prix_unite_reference  NUMERIC(14, 4) NOT NULL CHECK (prix_unite_reference > 0),
    unite_reference       TEXT NOT NULL CHECK (unite_reference IN ('kg', 'l')),
    enqueteur             TEXT,
    date_saisie           TIMESTAMP NOT NULL,
    fichier_id            BIGINT NOT NULL REFERENCES core.ingestion_fichiers (fichier_id)
);

-- Agrégations mensuelles par région et produit 
CREATE INDEX IF NOT EXISTS idx_releves_mois_region_produit
    ON core.releves_prix (annee, mois, region, produit);

-- Index sur la clé étrangère vers les marchés
CREATE INDEX IF NOT EXISTS idx_releves_marche
    ON core.releves_prix (code_marche);


-- staging : lignes telles que lues, avec leur origine
CREATE TABLE IF NOT EXISTS staging.releves_bruts (
    fichier_id    BIGINT NOT NULL REFERENCES core.ingestion_fichiers (fichier_id),
    nom_fichier   TEXT NOT NULL,
    numero_ligne  INTEGER NOT NULL,
    releve_id     TEXT,
    date_releve   TEXT,
    code_marche   TEXT,
    produit       TEXT,
    unite         TEXT,
    prix          TEXT,
    devise        TEXT,
    enqueteur     TEXT,
    date_saisie   TEXT,
    PRIMARY KEY (fichier_id, numero_ligne)
);


-- quarantaine : lignes rejetées, avec leur motif
CREATE TABLE IF NOT EXISTS quarantaine.releves_rejetes (
    rejet_id      BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    fichier_id    BIGINT NOT NULL REFERENCES core.ingestion_fichiers (fichier_id),
    nom_fichier   TEXT NOT NULL,
    numero_ligne  INTEGER NOT NULL,
    ligne_brute   TEXT NOT NULL,
    motif         TEXT NOT NULL CHECK (motif IN (
                      'date_absente', 'date_invalide', 'date_future',
                      'marche_inconnu', 'produit_hors_perimetre', 'unite_non_convertible',
                      'prix_absent', 'prix_non_numerique', 'prix_nul_ou_negatif', 'prix_aberrant')),
    UNIQUE (fichier_id, numero_ligne)
);

CREATE INDEX IF NOT EXISTS idx_rejets_fichier_motif
    ON quarantaine.releves_rejetes (fichier_id, motif);