-- 1. Par fichier : lignes lues, doublons, versions écartées, rejetées, acceptées
SELECT fichier_id, nom_fichier, statut, lignes_lues, doublons_ecartes, versions_ecartees,
       lignes_rejetees, lignes_acceptees, releves_inseres, releves_mis_a_jour
FROM core.ingestion_fichiers
WHERE statut = 'charge'
ORDER BY fichier_id;

-- 2. Par fichier et par motif de rejet
SELECT f.nom_fichier, r.motif, COUNT(*) AS nb_rejets
FROM quarantaine.releves_rejetes r
JOIN core.ingestion_fichiers f USING (fichier_id)
GROUP BY f.fichier_id, f.nom_fichier, r.motif
ORDER BY f.fichier_id, r.motif;

-- 3. Chiffres de contrôle globaux
SELECT
    (SELECT SUM(doublons_ecartes) FROM core.ingestion_fichiers WHERE statut = 'charge') AS doublons_ecartes,
    (SELECT SUM(versions_ecartees + releves_mis_a_jour) FROM core.ingestion_fichiers WHERE statut = 'charge')
        AS versions_corrigees_appliquees,
    (SELECT COUNT(*) FROM quarantaine.releves_rejetes) AS total_rejets,
    (SELECT COUNT(*) FROM core.releves_prix) AS releves_valides;

-- 4. Prix médian national du maïs (XOF/kg) par mois
SELECT annee, mois,
       ROUND((PERCENTILE_CONT(0.5) WITHIN GROUP (ORDER BY prix_unite_reference))::numeric, 2) AS prix_median_national_mais
FROM core.releves_prix
WHERE produit = 'Maïs'
GROUP BY annee, mois
ORDER BY annee, mois;