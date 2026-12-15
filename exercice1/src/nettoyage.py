import re
import unicodedata
from collections import defaultdict
from datetime import datetime, date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from statistics import median

from lecture import ErreurFichier

TAUX_EUR_XOF = Decimal("655.957")
SEUIL_ABERRANT = 5 #Aberrant si hors de la zone [mediane/5 ; mediane*5]
PRODUITS_AU_VOLUME = {"Huile de palme"} #La ligne "*" de la table de conversion ne les concerne pas

#Clé de comparaison sans accents, minuscules -> produit officiel
PRODUITS = {
    "mais": "Maïs", 
    "mais blanc": "Maïs",
    "riz importe": "Riz importé",
    "riz local": "Riz local",
    "sorgho": "Sorgho",
    "mil": "Mil", 
    "petit mil": "Mil",
    "haricot": "Haricot (niébé)", 
    "haricot (niebe)": "Haricot (niébé)",
    "niebe": "Haricot (niébé)", 
    "haricot niebe": "Haricot (niébé)",
    "gari": "Gari", 
    "gari blanc": "Gari",
    "igname": "Igname", 
    "ignames": "Igname",
    "huile de palme": "Huile de palme", 
    "huile palme": "Huile de palme",
    "tomate": "Tomate fraîche", 
    "tomate fraiche": "Tomate fraîche",
}

DEVISES = {
    "": "XOF", 
    "xof": "XOF", 
    "fcfa": "XOF", 
    "f cfa": "XOF", 
    "eur": "EUR"
}

MOIS = {
    "janv": 1, 
    "janvier": 1, 
    "fevr": 2, 
    "fevrier": 2, 
    "mars": 3, 
    "avr": 4, 
    "avril": 4,
    "mai": 5, 
    "juin": 6, 
    "juil": 7, 
    "juillet": 7, 
    "aout": 8, 
    "sept": 9, 
    "septembre": 9,
    "oct": 10, 
    "octobre": 10, 
    "nov": 11, 
    "novembre": 11, 
    "dec": 12, 
    "decembre": 12
}

VALEURS_ABSENTES = {"", "n/a", "na", "null", "none", "-"}


#1.Normalisation champ par champ

def cle_texte(texte):
    #Minuscules, sans accents, espaces simplifiés : sert à comparer des libellés.
    texte = unicodedata.normalize("NFD", texte)
    texte = "".join(c for c in texte if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", texte).strip().lower()


def lire_date(texte):
    #Cette fonction va retourner soit (date, None) soit (None, motif de rejet)
    cle = cle_texte(texte).replace(".", "")
    if cle in VALEURS_ABSENTES:
        return None, "date_absente"
    try:
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", cle):
            return datetime.strptime(cle, "%Y-%m-%d").date(), None #Format AAAA-MM-JJ
        if re.fullmatch(r"\d{1,2}/\d{1,2}/\d{4}", cle):
            return datetime.strptime(cle, "%d/%m/%Y").date(), None #Format JJ/MM/AAAA (voir le profilage dans notebooks/....ipynb)
        
        texte_mois = re.fullmatch(r"(\d{1,2}) ([a-z]+) (\d{4})", cle) # Par exemple '2 Oct 2026'
        if texte_mois:
            return date(int(texte_mois.group(3)), MOIS[texte_mois.group(2)], int(texte_mois.group(1))), None
        
    except (ValueError, KeyError): ##31/11 , mois 13, 00/00/0000, mois texte inconnu
        pass
    return None, "date_invalide"


def lire_date_saisie(texte, numero_ligne):
    #date_saisie est indispensable au choix de la version : si elle est illisible, le fichier est refusé
    try:
        return datetime.fromisoformat(texte.strip())
    except ValueError:
        raise ErreurFichier(f"ligne {numero_ligne} : date_saisie illisible ({texte!r})")


def normaliser_code_marche(texte):
    brut = texte.strip().upper().replace(" ", "")
    correspondance = re.fullmatch(r"([A-Z]{3})-?(\d{2})", brut)     # "LOM03" -> "LOM-03"
    return f"{correspondance.group(1)}-{correspondance.group(2)}" if correspondance else brut


def lire_prix(texte):
    #Retourne (Decimal, None) ou (None, motif de rejet)
    texte = texte.strip()
    if texte == "":
        return None, "prix_absent"
    # on retire seulement la devise collée au montant, les espaces (milliers) et on passe à la virgule décimale
    nombre = re.sub(r"(?i)f\s?cfa|xof|eur|€|\s", "", texte).replace(",", ".")
    try:
        prix = Decimal(nombre)
    except InvalidOperation:
        return None, "prix_non_numerique" #"NA", "gratuit"
    if not prix.is_finite():
        return None, "prix_non_numerique"
    if prix <= 0:
        return None, "prix_nul_ou_negatif"
    return prix, None


def lire_devise(texte):
    devise = DEVISES.get(cle_texte(texte))
    if devise is None:
        raise ErreurFichier(f"devise inconnue : {texte!r}")
    return devise


def cle_unite(texte):
    return cle_texte(texte).replace(" ", "")  # "sac 50 kg", "SAC50KG" -> "sac50kg"


#2. Référentiels
def construire_marches(lignes):
    #code_marche -> région.
    return {l["champs"]["code_marche"].strip(): l["champs"]["region"].strip() for l in lignes}


def construire_facteurs(lignes):
    # tuple (produit ou "*", clé d'unité) -> quantité équivalente en unité de référence.
    facteurs = {}
    for ligne in lignes:
        champs = ligne["champs"]
        produit = champs["produit"].strip()
        if produit != "*":
            produit = PRODUITS.get(cle_texte(produit))
            if produit is None:
                raise ErreurFichier(f"unites_conversion ligne {ligne['numero_ligne']} : produit inconnu")
        facteurs[(produit, cle_unite(champs["unite"]))] = {
            "unite": champs["unite"].strip(),
            "quantite": Decimal(champs["quantite_equivalente"].strip()),
            "unite_reference": champs["unite_reference"].strip(),
        }
    return facteurs


def trouver_facteur(produit, unite, facteurs):
    cle = cle_unite(unite)
    if (produit, cle) in facteurs:
        return facteurs[(produit, cle)]             # la règle propre au produit passe d'abord
    if produit not in PRODUITS_AU_VOLUME:
        return facteurs.get(("*", cle))             # "*" : produits vendus au poids
    return None


# Traitement d'un lot (= un fichier)

def ecarter_doublons_exacts(lignes):
    vues = set()
    uniques = []
    for ligne in lignes:
        signature = tuple(ligne["champs"].values())
        if signature not in vues:
            vues.add(signature)
            uniques.append(ligne)
    return uniques


def garder_versions_recentes(lignes):
    #Une seule ligne par releve_id : celle dont la date_saisie est la plus récente.
    retenues = {}
    for ligne in lignes:
        releve_id = ligne["champs"]["releve_id"].strip()
        if releve_id == "":
            raise ErreurFichier(f"ligne {ligne['numero_ligne']} : releve_id vide")
        date_saisie = lire_date_saisie(ligne["champs"]["date_saisie"], ligne["numero_ligne"])
        courante = retenues.get(releve_id)
        # à date_saisie égale, la ligne la plus basse du fichier l'emporte
        if courante is None or date_saisie >= courante[1]:
            retenues[releve_id] = (ligne, date_saisie)
    return list(retenues.values())


def valider_ligne(ligne, date_saisie, marches, facteurs):
    #Retourne (relevé nettoyé, None) ou (None, motif). Le premier défaut rencontré donne le motif.
    champs = ligne["champs"]

    date_releve, motif = lire_date(champs["date_releve"])
    if motif:
        return None, motif
    if date_releve > date_saisie.date():
        return None, "date_future"

    code_marche = normaliser_code_marche(champs["code_marche"])
    if code_marche not in marches:
        return None, "marche_inconnu"

    produit = PRODUITS.get(cle_texte(champs["produit"]))
    if produit is None:
        return None, "produit_hors_perimetre"

    facteur = trouver_facteur(produit, champs["unite"], facteurs)
    if facteur is None:
        return None, "unite_non_convertible"

    prix, motif = lire_prix(champs["prix"])
    if motif:
        return None, motif
    devise = lire_devise(champs["devise"])

    prix_xof = prix * TAUX_EUR_XOF if devise == "EUR" else prix
    prix_reference = (prix_xof / facteur["quantite"]).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)

    return {
        "releve_id": champs["releve_id"].strip(),
        "date_releve": date_releve,
        "code_marche": code_marche,
        "region": marches[code_marche],
        "produit": produit,
        "unite_saisie": facteur["unite"],
        "prix_saisi": prix,
        "devise_saisie": devise,
        "prix_unite_reference": prix_reference,
        "unite_reference": facteur["unite_reference"],
        "enqueteur": champs["enqueteur"].strip() or None,
        "date_saisie": date_saisie,
        "numero_ligne": ligne["numero_ligne"],
        "ligne_brute": ligne["ligne_brute"],
    }, None


def separer_aberrants(releves):
    #Compare chaque prix à la médiane de son produit et de son mois, calculée sur le lot.
    prix_par_groupe = defaultdict(list)
    for releve in releves:
        prix_par_groupe[cle_groupe(releve)].append(releve["prix_unite_reference"])
    medianes = {groupe: median(prix) for groupe, prix in prix_par_groupe.items()}

    normaux, aberrants = [], []
    for releve in releves:
        mediane = medianes[cle_groupe(releve)]
        prix = releve["prix_unite_reference"]
        if prix > mediane * SEUIL_ABERRANT or prix < mediane / SEUIL_ABERRANT:
            aberrants.append(releve)
        else:
            normaux.append(releve)
    return normaux, aberrants


def cle_groupe(releve):
    return (releve["produit"], releve["date_releve"].year, releve["date_releve"].month)


def faire_rejet(ligne, releve_id, date_saisie, motif):
    return {
        "numero_ligne": ligne["numero_ligne"],
        "ligne_brute": ligne["ligne_brute"],
        "releve_id": releve_id,
        "date_saisie": date_saisie,
        "motif": motif,
    }


def traiter_lot(lignes, marches, facteurs):
    #Nettoie un fichier lu. Aucun accès à la base.
    sans_doublons = ecarter_doublons_exacts(lignes)
    versions = garder_versions_recentes(sans_doublons)

    candidats, rejets = [], []
    for ligne, date_saisie in versions:
        releve, motif = valider_ligne(ligne, date_saisie, marches, facteurs)
        if motif:
            rejets.append(faire_rejet(ligne, ligne["champs"]["releve_id"].strip(), date_saisie, motif))
        else:
            candidats.append(releve)

    acceptes, aberrants = separer_aberrants(candidats)
    for releve in aberrants:
        rejets.append({
            "numero_ligne": releve["numero_ligne"],
            "ligne_brute": releve["ligne_brute"],
            "releve_id": releve["releve_id"],
            "date_saisie": releve["date_saisie"],
            "motif": "prix_aberrant",
        })

    resultat = {
        "lignes_lues": len(lignes),
        "doublons_exacts": len(lignes) - len(sans_doublons),
        "versions_ecartees": len(sans_doublons) - len(versions),
        "acceptes": acceptes,
        "rejets": rejets,
    }
    # Contrôle de cohérence : chaque ligne lue a un et un seul sort
    assert resultat["lignes_lues"] == (resultat["doublons_exacts"] + resultat["versions_ecartees"] + len(rejets) + len(acceptes))
    return resultat



