import json
import logging
import sys
from datetime import datetime, timezone

class FormatJson(logging.Formatter):
    #Une ligne JSON par message: horodotage, niveau, message, puis les champs fournis

    def format(self, record):
        entree = { 
            "horodotage": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "niveau": record.levelname,
            "message": record.getMessage()
                 }
        entree.update(getattr(record, "champs", {}))
        return json.dumps(entree, ensure_ascii=False, default=str)
    

def configurer_journalisation():
    gestionnaire = logging.StreamHandler(sys.stdout)
    gestionnaire.setFormatter(FormatJson())
    racine = logging.getLogger()
    racine.handlers = [gestionnaire]
    racine.setLevel(logging.INFO)


def journaliser(niveau, message, **champs):
        logging.log(niveau, message, extra={"champs": champs})