-- Prix par mois, région et produit, avec la variation du prix médian par rapport au mois précédent.
CREATE OR REPLACE VIEW core.v_prix_mensuels AS
WITH mensuel AS (
    SELECT
        annee,
        mois,
        make_date(annee, mois, 1) AS debut_mois,
        region,
        produit,
        AVG(prix_unite_reference) AS prix_moyen,
        (PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY prix_unite_reference))::numeric AS prix_median,
        COUNT(*) AS nb_releves
    FROM core.releves_prix
    GROUP BY annee, mois, region, produit
),

avec_precedent AS (
    SELECT
        *,
        LAG(prix_median) OVER fenetre AS prix_median_precedent,
        LAG(debut_mois)  OVER fenetre AS debut_mois_precedent
    FROM mensuel
    WINDOW fenetre AS (PARTITION BY region, produit ORDER BY debut_mois)
)


SELECT
    annee,
    mois,
    region,
    produit,
    ROUND(prix_moyen, 2)   AS prix_moyen,
    ROUND(prix_median, 2)  AS prix_median,
    nb_releves,
    -- NULL si le mois précédent est absent : on ne compare pas avec un mois plus ancien
    CASE WHEN debut_mois_precedent = (debut_mois - INTERVAL '1 month')::date
         THEN ROUND(100 * (prix_median - prix_median_precedent) / prix_median_precedent, 2)
    END AS variation_pct
FROM avec_precedent;

-- Couples région x produit dont le prix médian a augmenté de plus de 15 % d'un mois sur l'autre.
CREATE OR REPLACE VIEW core.v_alertes_hausse AS
SELECT annee, mois, region, produit, prix_median, variation_pct
FROM core.v_prix_mensuels
WHERE variation_pct > 15;