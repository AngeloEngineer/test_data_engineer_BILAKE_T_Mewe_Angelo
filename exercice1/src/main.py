import logging
import sys

import psycopg

from config import ErreurConfiguration, chaine_connexion

REQUETE_TABLES = """
    SELECT table_schema, table_name
    FROM information_schema.tables
    WHERE table_schema IN ('staging', 'core', 'quarantaine')
    ORDER BY table_schema, table_name
"""


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

    try:
        with psycopg.connect(chaine_connexion()) as connexion:
            tables = connexion.execute(REQUETE_TABLES).fetchall()
    except ErreurConfiguration as erreur:
        logging.error("Configuration invalide : %s", erreur)
        return 1
    except psycopg.Error as erreur:
        logging.error("Connexion ou requête PostgreSQL impossible : %s", erreur)
        return 1

    logging.info("Connexion PostgreSQL établie, %d tables trouvées", len(tables))
    for schema, table in tables:
        logging.info("  %s.%s", schema, table)
    return 0


if __name__ == "__main__":
    sys.exit(main())