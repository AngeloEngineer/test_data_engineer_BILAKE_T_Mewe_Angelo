"""Ecriture dans la base de données: referentiels, journal des fichiers ainsique les couches staging , quarantaine et core"""

def charger_referentiels(connexion, lignes_marches, lignes_conversion):
    #copie les 2 referentiels dans la base. Rejouable: une ligne existante est simplement mise a jour
    marches = [{k: v.strip() for k, v in l["champs"].items()} for l in lignes_marches]
    conversions = [{k: v.strip() for k, v in l["champs"].items()} for l in lignes_conversion]

    with connexion.transaction(), connexion.cursor() as curseur:
        curseur.executemany(
            """
        INSERT INTO core.marches (code_marche, nom_marche, prefecture, region)
        VALUES (%(code_marche)s, %(nom_marche)s, %(prefecture)s, %(region)s)
        ON CONFLICT (code_marche) DO UPDATE
        SET nom_marche = EXCLUDED.nom_marche,
        prefecture = EXCLUDED.prefecture,
        region = EXCLUDED.region
            """,
        marches
        )

        curseur.executemany(
                    """
                INSERT INTO core.conversions_unites (produit, unite, quantite_equivalente, unite_reference)
                VALUES (%(produit)s, %(unite)s, %(quantite_equivalente)s, %(unite_reference)s)
                ON CONFLICT (produit, unite) DO UPDATE
                SET quantite_equivalente = EXCLUDED.quantite_equivalente,
                unite_reference= EXCLUDED.unite_reference
                    """,
                conversions
                )

        
def fichier_deja_charge(connexion, empreinte):
    #Nom sous lequel ce contenu a déja été chargé, sinon None
    ligne = connexion.execute(
                        """
                SELECT nom_fichier 
                FROM core.ingestion_fichiers
                WHERE empreinte_sha256 = %s AND statut = 'charge'
                        """,
                     (empreinte, )
                         ).fetchone()
    return ligne[0] if ligne else None


def enregistrer_echec(connexion, nom_fichier, empreinte, message):
    connexion.execute(
                        """
                INSERT INTO core.ingestion_fichiers (nom_fichier, empreinte_sha256, statut, message_erreur)
                VALUES (%s, %s, 'echec', %s)
                        """,
                (nom_fichier, empreinte, message)
                    )

    
def separer_nouveaux_et_corriges(curseur, releves):
    #Compare les relevés du lot à la base de donnée, Un relevé déja en base avec une version identique ou plus recente n'est ni inséré ,ni remplacé
    curseur.execute(
                """
        SELECT releve_id, date_saisie
        FROM core.releves_prix
        WHERE releve_id = ANY(%s)
                """,
        ([r["releve_id"] for r in releves],)
                    )
    saisie_en_base = dict(curseur.fetchall())
    nouveaux = [r for r in releves if r["releve_id"] not in saisie_en_base]
    corriges = [r for r in releves if r["releve_id"] in saisie_en_base and r["date_saisie"] > saisie_en_base[r["releve_id"]]]
    return nouveaux, corriges



def charger_fichier(connexion, nom_fichier, empreinte, lignes, resultat):
    
    #Écrit tout dans une transaction : si une étape échoue, rien n'est conservé. (Acidité)
    with connexion.transaction(), connexion.cursor() as curseur:
        nouveaux, corriges = separer_nouveaux_et_corriges(curseur, resultat["acceptes"])

        #Journal : une ligne par fichier, avec tous les compteurs
        curseur.execute(
            """
        INSERT INTO core.ingestion_fichiers (nom_fichier, empreinte_sha256, statut, lignes_lues, doublons_ecartes, versions_ecartees, lignes_rejetees, lignes_acceptees, releves_inseres, releves_mis_a_jour)
        VALUES (%s, %s, 'charge', %s, %s, %s, %s, %s, %s, %s)
        RETURNING fichier_id
            """,
        (nom_fichier, empreinte, resultat["lignes_lues"], resultat["doublons_exacts"], resultat["versions_ecartees"], len(resultat["rejets"]), len(resultat["acceptes"]), len(nouveaux), len(corriges))
                      )
        fichier_id = curseur.fetchone()[0]

        #Staging : toutes les lignes lues, telles quelles, avec leur origine
        curseur.executemany(
            """
        INSERT INTO staging.releves_bruts (fichier_id, nom_fichier, numero_ligne, releve_id, date_releve, code_marche, produit, unite, prix, devise, enqueteur, date_saisie)
        VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
        [(fichier_id, nom_fichier, l["numero_ligne"], *l["champs"].values()) for l in lignes],
                           )

        #Quarantaine : les lignes rejetées avec leur motif
        curseur.executemany(
            """
        INSERT INTO quarantaine.releves_rejetes (fichier_id, nom_fichier, numero_ligne, ligne_brute, motif)
        VALUES (%s, %s, %s, %s, %s)
            """,
        [(fichier_id, nom_fichier, r["numero_ligne"], r["ligne_brute"], r["motif"]) for r in resultat["rejets"]],
                           )

        # Core : upsert. Un relevé corrigé remplace l'ancienne version même releve_id
        curseur.executemany(
            """
            
        INSERT INTO core.releves_prix (releve_id, date_releve, code_marche, region, produit, unite_saisie, prix_saisi, devise_saisie, prix_unite_reference, unite_reference, enqueteur, date_saisie, fichier_id)
        VALUES (%(releve_id)s, %(date_releve)s, %(code_marche)s, %(region)s, %(produit)s, %(unite_saisie)s, %(prix_saisi)s, %(devise_saisie)s, %(prix_unite_reference)s, %(unite_reference)s, %(enqueteur)s, %(date_saisie)s, %(fichier_id)s)
        ON CONFLICT (releve_id) DO 
        UPDATE SET date_releve = EXCLUDED.date_releve, 
        code_marche = EXCLUDED.code_marche,
        region = EXCLUDED.region, 
        produit = EXCLUDED.produit, 
        unite_saisie = EXCLUDED.unite_saisie,
        prix_saisi = EXCLUDED.prix_saisi, 
        devise_saisie = EXCLUDED.devise_saisie,
        prix_unite_reference = EXCLUDED.prix_unite_reference,
        unite_reference = EXCLUDED.unite_reference, 
        enqueteur = EXCLUDED.enqueteur,
        date_saisie = EXCLUDED.date_saisie, 
        fichier_id = EXCLUDED.fichier_id
        
            """,
         [{**r, "fichier_id": fichier_id} for r in nouveaux + corriges],
        )

    return {"inseres": len(nouveaux), "mis_a_jour": len(corriges)}