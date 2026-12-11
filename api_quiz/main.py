"""API Quiz - Test ton niveau de français."""
import csv
import hmac
import logging
import os
import random
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Literal, Optional

import jwt
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import OAuth2PasswordBearer, OAuth2PasswordRequestForm
from pydantic import BaseModel, Field, field_validator, model_validator

from securite import mot_de_passe_correct

logger = logging.getLogger("api_quiz")


# Configuration : les secrets viennent de l'environnement, pas du code

ALGORITHM = "HS256"
DUREE_TOKEN_MINUTES = 60
CHEMIN_PAR_DEFAUT = Path(__file__).parent / "questions_qcm.csv"

COLONNES = ["question", "categorie", "niveau", "reponse",
            "reponseA", "reponseB", "reponseC", "reponseD", "commentaire"]
CATEGORIES = ["grammaire", "orthographe", "vocabulaire", "conjugaison"]


def lire_parametre(nom):
    valeur = os.environ.get(nom)
    if not valeur:
        raise RuntimeError("Variable d'environnement manquante : " + nom)
    return valeur


SECRET_KEY = lire_parametre("API_SECRET_KEY")
if len(SECRET_KEY) < 32:
    raise RuntimeError("API_SECRET_KEY doit faire au moins 32 caractères")
ADMIN_USERNAME = lire_parametre("ADMIN_USERNAME")
ADMIN_PASSWORD_HASH = lire_parametre("ADMIN_PASSWORD_HASH")
if "$" not in ADMIN_PASSWORD_HASH:
    raise RuntimeError("ADMIN_PASSWORD_HASH invalide : "
                       "générez-le avec « python securite.py »")

# Lecture et écriture du CSV


def normaliser(texte):
    """Minuscules sans espaces autour ; une case vide (None) donne ''."""
    if texte is None:
        return ""
    return str(texte).strip().lower()


def charger_csv(chemin):
    if not Path(chemin).exists():
        raise FileNotFoundError("Fichier de questions introuvable : "
                                + str(chemin))

    questions = []
    with open(chemin, newline="", encoding="utf-8-sig") as fichier:
        lecteur = csv.DictReader(fichier, delimiter=";")
        entetes = lecteur.fieldnames or []

        manquantes = []
        for colonne in COLONNES:
            if colonne not in entetes:
                manquantes.append(colonne)
        if manquantes:
            raise ValueError("Colonnes manquantes dans le CSV : "
                             + str(manquantes))

        supplementaires = []
        for colonne in entetes:
            if colonne not in COLONNES:
                supplementaires.append(colonne)
        if supplementaires:
            logger.warning("Colonnes supplémentaires non conservées "
                           "à l'écriture : %s", supplementaires)

        for ligne in lecteur:
            question = {}
            for colonne in COLONNES:
                valeur = (ligne.get(colonne) or "").strip()
                if valeur == "":
                    valeur = None
                question[colonne] = valeur
            questions.append(question)

    return questions


def ecrire_csv(chemin, questions):
    """Écrit dans un fichier temporaire puis le renomme : si l'écriture
    échoue en cours de route, l'ancien fichier reste intact."""
    dossier = Path(chemin).parent
    descripteur, chemin_temp = tempfile.mkstemp(dir=dossier, suffix=".tmp")
    try:
        with os.fdopen(descripteur, "w", newline="",
                       encoding="utf-8-sig") as fichier:
            ecrivain = csv.DictWriter(fichier, fieldnames=COLONNES,
                                      delimiter=";")
            ecrivain.writeheader()
            for question in questions:
                ligne = {}
                for colonne in COLONNES:
                    valeur = question.get(colonne)
                    if valeur is None:
                        valeur = ""
                    ligne[colonne] = valeur
                ecrivain.writerow(ligne)
        os.replace(chemin_temp, chemin)
    except Exception:
        if os.path.exists(chemin_temp):
            os.remove(chemin_temp)
        raise


class DoublonError(Exception):
    pass


def cle_unique(question):
    return (normaliser(question["question"]),
            normaliser(question["niveau"]),
            normaliser(question["categorie"]))


class DepotQuestions:
    """Les questions en mémoire + leur fichier CSV, protégés par un verrou."""

    def __init__(self, chemin):
        self.chemin = Path(chemin)
        self.verrou = threading.Lock()
        self.toutes = charger_csv(self.chemin)

        numero = 2  # la ligne 1 du fichier est l'en-tête
        for question in self.toutes:
            if not self.est_valide(question):
                logger.warning("Ligne %d ignorée (champ obligatoire vide)",
                               numero)
            numero = numero + 1

    @staticmethod
    def est_valide(question):
        for colonne in ["question", "categorie", "niveau", "reponse"]:
            if question[colonne] is None:
                return False
        return True

    def valides(self):
        resultat = []
        for question in self.toutes:
            if self.est_valide(question):
                resultat.append(question)
        return resultat

    def ajouter(self, nouvelle):
        with self.verrou:
            cle = cle_unique(nouvelle)
            for question in self.toutes:
                if question["question"] is not None and \
                        cle_unique(question) == cle:
                    raise DoublonError()
            copie = list(self.toutes)
            copie.append(nouvelle)
            ecrire_csv(self.chemin, copie)   # d'abord le disque
            self.toutes = copie              # puis la mémoire


depot = DepotQuestions(os.environ.get("QUESTIONS_CSV", CHEMIN_PAR_DEFAUT))

# Authentification


oauth2 = OAuth2PasswordBearer(tokenUrl="token")

def creer_token(username):
    maintenant = datetime.now(timezone.utc)
    payload = {
        "sub": username,
        "iat": maintenant,
        "exp": maintenant + timedelta(minutes=DUREE_TOKEN_MINUTES),
    }
    return jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)


def verifier_token(token: str = Depends(oauth2)) -> str:
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM],
                             options={"require": ["exp", "sub"]})
    except jwt.PyJWTError:
        raise HTTPException(status_code=401,
                            detail="Token invalide ou expiré",
                            headers={"WWW-Authenticate": "Bearer"})
    return payload["sub"]


# Modèles

class TokenResponse(BaseModel):
    access_token: str
    token_type: str


class QuizRequest(BaseModel):
    level: Literal["débutant", "intermédiaire", "avancé"] = Field(
        description="Niveau de difficulté souhaité.",
        examples=["débutant"]
    )
    categories: List[str] = Field(
        min_length=1,
        description="Liste des catégories souhaitées (au moins une).",
        examples=[["grammaire", "vocabulaire"]]
    )
    number_of_questions: int = Field(
        ge=1,
        le=100,
        description="Nombre de questions à générer (entre 1 et 100).",
        examples=[3]
    )


class QuestionSortie(BaseModel):
    question: str
    categorie: str
    niveau: str
    reponse: str
    reponseA: Optional[str] = None
    reponseB: Optional[str] = None
    reponseC: Optional[str] = None
    reponseD: Optional[str] = None
    commentaire: Optional[str] = None


class QuizResponse(BaseModel):
    quiz: List[QuestionSortie]


class QuestionRequest(BaseModel):
    question: str = Field(min_length=3, description="Énoncé de la question.")
    categorie: Literal["grammaire", "orthographe", "vocabulaire",
                       "conjugaison"] = Field(
        description="Catégorie de la question.")
    niveau: Literal["débutant", "intermédiaire", "avancé"] = Field(
        description="Niveau de difficulté.")
    reponse: str = Field(
        min_length=1,
        description="Bonne réponse : une lettre (A à D) ou le texte exact "
                    "d'une proposition.")
    reponseA: str = Field(min_length=1, description="Proposition A.")
    reponseB: str = Field(min_length=1, description="Proposition B.")
    reponseC: Optional[str] = Field(None, description="Proposition C.")
    reponseD: Optional[str] = Field(None, description="Proposition D.")
    commentaire: Optional[str] = Field(
        None, description="Explication de la réponse.")

    @field_validator("question", "categorie", "niveau", "reponse",
                     "reponseA", "reponseB", "reponseC", "reponseD",
                     "commentaire", mode="before")
    @classmethod
    def nettoyer(cls, valeur, info):
        if not isinstance(valeur, str):
            return valeur
        valeur = valeur.strip()
        if info.field_name in ("categorie", "niveau"):
            valeur = valeur.lower()
        if valeur == "" and info.field_name in ("reponseC", "reponseD",
                                                "commentaire"):
            return None
        return valeur

    @model_validator(mode="after")
    def verifier_coherence(self):
        propositions = {"A": self.reponseA, "B": self.reponseB,
                        "C": self.reponseC, "D": self.reponseD}

        if self.reponseD is not None and self.reponseC is None:
            raise ValueError("reponseD fournie sans reponseC")

        valide = False
        lettre = self.reponse.upper()
        if lettre in propositions and propositions[lettre] is not None:
            valide = True
        for texte in propositions.values():
            if texte is not None and normaliser(texte) == \
                    normaliser(self.reponse):
                valide = True
        if not valide:
            raise ValueError("reponse doit être la lettre d'une proposition "
                             "existante (A, B, C, D) ou le texte exact "
                             "d'une proposition")
        return self



# Application


api = FastAPI(
    title="API Quiz - Test ton niveau de français",
    description="""
    ## Présentation

    Cette API permet de générer des quiz à partir d'une base
    de questions portant sur les sciences du langage.

    ## Fonctionnalités

    - Consulter l'état de l'API.
    - Générer un quiz selon un niveau et une ou plusieurs catégories.
    - Ajouter de nouvelles questions (réservé aux utilisateurs connectés).
    - Obtenir un token JWT avec un nom d'utilisateur et un mot de passe.

    ## Niveaux disponibles

    - débutant
    - intermédiaire
    - avancé

    ## Catégories disponibles

    - grammaire
    - orthographe
    - vocabulaire
    - conjugaison
    """,
    version="1.1.0",
)


@api.get(
    "/",
    tags=["Accueil"],
    summary="Page d'accueil",
    description="Permet de vérifier que l'API est accessible.",
    response_description="Message de bienvenue"
)
def get_index():
    """Renvoie un message de bienvenue."""
    return {"Message": "Bienvenue"}


@api.get(
    "/verify",
    tags=["Général"],
    summary="Vérifier l'état de l'API",
    description="""
    Vérifie que l'API fonctionne et renvoie :
    - Le statut de l'API.
    - Le nombre de questions utilisables.
    - Le nombre de lignes du CSV ignorées (champ obligatoire vide).
    - La liste des catégories disponibles.
    """,
    response_description="État actuel de l'API"
)
def verify():
    """Renvoie les informations sur l'état de l'API."""
    questions = depot.valides()
    categories = set()
    for question in questions:
        categories.add(normaliser(question["categorie"]))
    return {
        "status": "ok",
        "nombre_de_questions": len(questions),
        "lignes_ignorees": len(depot.toutes) - len(questions),
        "type_de_questions": sorted(categories),
    }


@api.post(
    "/token",
    tags=["Authentification"],
    summary="Obtenir un token JWT",
    description="""
    Vérifie le nom d'utilisateur et le mot de passe, puis renvoie un token
    JWT valable 60 minutes, à envoyer dans l'en-tête
    `Authorization: Bearer <token>`.
    """,
    response_model=TokenResponse,
    responses={401: {"description": "Identifiants incorrects"}},
)
def obtenir_token(formulaire: OAuth2PasswordRequestForm = Depends()):
    nom_ok = hmac.compare_digest(formulaire.username.encode("utf-8"),
                                 ADMIN_USERNAME.encode("utf-8"))
    mot_de_passe_ok = mot_de_passe_correct(formulaire.password,
                                           ADMIN_PASSWORD_HASH)
    if not (nom_ok and mot_de_passe_ok):
        raise HTTPException(status_code=401,
                            detail="Identifiants incorrects",
                            headers={"WWW-Authenticate": "Bearer"})
    return {"access_token": creer_token(formulaire.username),
            "token_type": "bearer"}


@api.post(
    "/generate_quiz",
    name="Créer un nouveau quiz",
    tags=["Quiz"],
    summary="Générer un quiz",
    description="""
    Génère un quiz aléatoire selon le niveau,
    les catégories et le nombre de questions demandés.

    Les questions sont sélectionnées dans la base de données.
    """,
    response_model=QuizResponse,
    response_description="Liste des questions du quiz",
    responses={
        400: {"description": "Catégorie inconnue"},
        404: {"description": "Aucune question disponible pour ces critères"},
        422: {"description": "Nombre de questions supérieur au nombre disponible"}
    }
)
def generate_quiz(requete: QuizRequest):
    questions = depot.valides()

    # Catégories : celles demandées doivent exister dans la base
    connues = set()
    for question in questions:
        connues.add(normaliser(question["categorie"]))

    demandees = set()
    inconnues = []
    for categorie in requete.categories:
        nom = normaliser(categorie)
        demandees.add(nom)
        if nom not in connues:
            inconnues.append(categorie)
    if inconnues:
        raise HTTPException(status_code=400,
                            detail="Catégorie inconnue : " + str(inconnues))

    # Niveau
    niveau = normaliser(requete.level)
    du_niveau = []
    for question in questions:
        if normaliser(question["niveau"]) == niveau:
            du_niveau.append(question)
    if len(du_niveau) == 0:
        raise HTTPException(status_code=404,
                            detail="Aucune question pour ce niveau.")

    # Niveau + catégories
    candidates = []
    for question in du_niveau:
        if normaliser(question["categorie"]) in demandees:
            candidates.append(question)
    if len(candidates) == 0:
        raise HTTPException(
            status_code=404,
            detail="Aucune question pour ce niveau et ces catégories.")

    if requete.number_of_questions > len(candidates):
        raise HTTPException(
            status_code=422,
            detail="Seulement " + str(len(candidates))
                   + " questions disponibles pour ce choix.")

    return {"quiz": random.sample(candidates, requete.number_of_questions)}


@api.post(
    "/create_question",
    tags=["Gestion des questions"],
    summary="Ajouter une question",
    description="""
    Ajoute une nouvelle question à la base de données CSV.
    **Réservé aux utilisateurs connectés** (token JWT obtenu via `/token`).

    La bonne réponse doit être la lettre d'une proposition existante
    ou le texte exact d'une proposition.
    """,
    status_code=201,
    response_model=QuestionSortie,
    response_description="La question ajoutée",
    responses={
        401: {"description": "Token manquant, invalide ou expiré"},
        409: {"description": "Cette question existe déjà"},
        422: {"description": "Données invalides"},
    }
)
def create_question(requete: QuestionRequest,
                    utilisateur: str = Depends(verifier_token)):
    nouvelle = requete.model_dump()
    try:
        depot.ajouter(nouvelle)
    except DoublonError:
        raise HTTPException(
            status_code=409,
            detail="Cette question existe déjà "
                   "(même énoncé, même niveau, même catégorie).")
    logger.info("Question ajoutée par %s", utilisateur)
    return nouvelle
