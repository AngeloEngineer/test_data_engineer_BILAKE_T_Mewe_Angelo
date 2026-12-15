import csv
import hashlib
from pathlib import Path

COLONNES_RELEVES = ["releve_id", "date_releve", "code_marche", "produit", "unite", "prix", "devise", "enqueteur", "date_saisie"]
COLONNES_MARCHES = ["code_marche", "nom_marche", "prefecture", "region"]
COLONNES_CONVERSION = ["produit", "unite", "quantite_equivalente", "unite_reference"]
SEPARATEURS_POSSIBLES = [",", ";", "\t", "|"]


class ErreurFichier(Exception):
    # Fichier illisible ou non conforme : il est refusé en entier.
    pass


def calculer_empreinte(chemin):
    # Empreinte SHA-256 du contenu : sert à reconnaitre un fichier déjà chargé, même renommé.
    sha = hashlib.sha256()
    with open(chemin, "rb") as fichier:
        for bloc in iter(lambda: fichier.read(65536), b""):
            sha.update(bloc)
    return sha.hexdigest()


def detecter_encodage(octets):
    if octets.startswith(b"\xef\xbb\xbf"):
        return "utf-8-sig"  # UTF-8 avec BOM; le BOM est retiré au décodage.
    try:
        octets.decode("utf-8")
        return "utf-8"
    except UnicodeDecodeError:
        return "cp1252"  # export Windows/Excel.


def detecter_separateur(entete, colonnes_attendues):
    # Le bon séparateur est celui qui redonne exactement les colonnes attendues.
    for sep in SEPARATEURS_POSSIBLES:
        colonnes = [c.strip().lower() for c in entete.split(sep)]
        if colonnes == colonnes_attendues:
            return sep
    raise ErreurFichier(f"En-tête non conforme: {entete!r}")


def lire_csv(chemin, colonnes_attendues):
    # Retourne une liste de lignes : numéro dans le fichier, ligne brute et champs.
    chemin = Path(chemin)
    octets = chemin.read_bytes()
    texte = octets.decode(detecter_encodage(octets))

    lignes = texte.splitlines()
    if not lignes:
        raise ErreurFichier(f"{chemin.name} : fichier vide")
    separateur = detecter_separateur(lignes[0], colonnes_attendues)

    resultat = []
    for numero, ligne in enumerate(lignes[1:], start=2):
        if not ligne.strip():
            continue
        # Chaque ligne est analysée seule : un champ sur plusieurs lignes provoquera une erreur.
        champs = next(csv.reader([ligne], delimiter=separateur))
        if len(champs) != len(colonnes_attendues):
            raise ErreurFichier(
                f"{chemin.name} ligne {numero}: {len(champs)} champs au lieu de {len(colonnes_attendues)}"
            )
        resultat.append({
            "numero_ligne": numero,
            "ligne_brute": ligne,
            "champs": dict(zip(colonnes_attendues, champs))
        })
    return resultat