"""Tests de l'API Quiz :  pytest"""
import threading
from datetime import datetime, timedelta, timezone

import jwt

import main
from securite import hacher_mot_de_passe, mot_de_passe_correct

NOUVELLE_QUESTION = {
    "question": "Quel est le pluriel de « cheval » ?",
    "categorie": "orthographe",
    "niveau": "débutant",
    "reponse": "B",
    "reponseA": "chevals",
    "reponseB": "chevaux",
    "commentaire": "Pluriel en -aux.",
}


# ---------------- état de l'API ----------------

def test_accueil(client):
    assert client.get("/").json() == {"Message": "Bienvenue"}


def test_verify_ignore_la_ligne_cassee_au_lieu_de_planter(client):
    reponse = client.get("/verify")
    assert reponse.status_code == 200
    corps = reponse.json()
    assert corps["nombre_de_questions"] == 7
    assert corps["lignes_ignorees"] == 1
    assert corps["type_de_questions"] == ["conjugaison", "grammaire",
                                          "orthographe", "vocabulaire"]


def test_documentation_openapi_generee(client):
    assert client.get("/openapi.json").status_code == 200


# ---------------- authentification ----------------

def test_token_avec_bons_identifiants(client):
    reponse = client.post("/token", data={"username": "admin",
                                          "password": "mot-de-passe-de-test"})
    assert reponse.status_code == 200
    assert reponse.json()["token_type"] == "bearer"


def test_token_refuse_si_mauvais_mot_de_passe(client):
    reponse = client.post("/token", data={"username": "admin",
                                          "password": "faux"})
    assert reponse.status_code == 401


def test_token_refuse_si_mauvais_utilisateur(client):
    reponse = client.post("/token", data={"username": "intrus",
                                          "password": "mot-de-passe-de-test"})
    assert reponse.status_code == 401


def test_hachage_du_mot_de_passe():
    empreinte = hacher_mot_de_passe("secret")
    assert empreinte != hacher_mot_de_passe("secret")      # sel aléatoire
    assert mot_de_passe_correct("secret", empreinte)
    assert not mot_de_passe_correct("Secret", empreinte)


# ---------------- protection de create_question ----------------

def test_create_question_sans_token_refuse(client):
    reponse = client.post("/create_question", json=NOUVELLE_QUESTION)
    assert reponse.status_code == 401


def test_create_question_token_falsifie_refuse(client):
    faux = jwt.encode({"sub": "admin",
                       "exp": datetime.now(timezone.utc) + timedelta(hours=1)},
                      "une-autre-cle-" + "y" * 40, algorithm="HS256")
    reponse = client.post("/create_question", json=NOUVELLE_QUESTION,
                          headers={"Authorization": "Bearer " + faux})
    assert reponse.status_code == 401


def test_create_question_token_expire_refuse(client):
    expire = jwt.encode({"sub": "admin",
                         "exp": datetime.now(timezone.utc)
                         - timedelta(minutes=1)},
                        main.SECRET_KEY, algorithm="HS256")
    reponse = client.post("/create_question", json=NOUVELLE_QUESTION,
                          headers={"Authorization": "Bearer " + expire})
    assert reponse.status_code == 401


def test_create_question_ok_et_persistee(client, en_tete, chemin_csv):
    reponse = client.post("/create_question", json=NOUVELLE_QUESTION,
                          headers=en_tete)
    assert reponse.status_code == 201
    assert reponse.json()["question"] == NOUVELLE_QUESTION["question"]

    texte = chemin_csv.read_text(encoding="utf-8-sig")
    assert "chevaux" in texte
    assert "ligne cassée" in texte      # la ligne ignorée n'est pas détruite
    assert "« tableau »" in texte       # accents et guillemets conservés

    # la question est immédiatement disponible pour les quiz
    assert client.get("/verify").json()["nombre_de_questions"] == 8


def test_create_question_doublon_refuse(client, en_tete):
    client.post("/create_question", json=NOUVELLE_QUESTION, headers=en_tete)
    deuxieme = dict(NOUVELLE_QUESTION)
    deuxieme["question"] = "  quel est le PLURIEL de « cheval » ?  "
    reponse = client.post("/create_question", json=deuxieme, headers=en_tete)
    assert reponse.status_code == 409


def test_create_question_reponse_incoherente_refusee(client, en_tete):
    mauvaise = dict(NOUVELLE_QUESTION)
    mauvaise["reponse"] = "D"          # il n'y a pas de proposition D
    reponse = client.post("/create_question", json=mauvaise, headers=en_tete)
    assert reponse.status_code == 422


def test_create_question_reponse_en_texte_acceptee(client, en_tete):
    texte = dict(NOUVELLE_QUESTION)
    texte["reponse"] = "chevaux"
    reponse = client.post("/create_question", json=texte, headers=en_tete)
    assert reponse.status_code == 201


def test_create_question_categorie_inconnue_refusee(client, en_tete):
    mauvaise = dict(NOUVELLE_QUESTION)
    mauvaise["categorie"] = "cuisine"
    reponse = client.post("/create_question", json=mauvaise, headers=en_tete)
    assert reponse.status_code == 422


def test_create_question_nettoie_majuscules_et_espaces(client, en_tete):
    sale = dict(NOUVELLE_QUESTION)
    sale["categorie"] = "  Orthographe "
    sale["reponseC"] = ""
    reponse = client.post("/create_question", json=sale, headers=en_tete)
    assert reponse.status_code == 201
    assert reponse.json()["categorie"] == "orthographe"
    assert reponse.json()["reponseC"] is None


def test_ecritures_simultanees_sans_perte(chemin_csv):
    def ajouter(numero):
        question = dict(NOUVELLE_QUESTION)
        question["question"] = "Question numéro " + str(numero) + " ?"
        main.depot.ajouter(question)

    fils = []
    for numero in range(20):
        fil = threading.Thread(target=ajouter, args=(numero,))
        fils.append(fil)
        fil.start()
    for fil in fils:
        fil.join()

    relu = main.charger_csv(chemin_csv)
    assert len(relu) == 8 + 20


# ---------------- generate_quiz ----------------

def demande(**champs):
    corps = {"level": "débutant", "categories": ["grammaire"],
             "number_of_questions": 2}
    corps.update(champs)
    return corps


def test_quiz_ok(client):
    reponse = client.post("/generate_quiz", json=demande())
    assert reponse.status_code == 200
    quiz = reponse.json()["quiz"]
    assert len(quiz) == 2
    for question in quiz:
        assert question["niveau"].strip().lower() == "débutant"


def test_quiz_avec_question_a_deux_propositions(client):
    # 3 questions de grammaire débutant, dont 2 avec cases C/D vides
    reponse = client.post("/generate_quiz",
                          json=demande(number_of_questions=3))
    assert reponse.status_code == 200
    vides = 0
    for question in reponse.json()["quiz"]:
        if question["reponseC"] is None:
            vides = vides + 1
    assert vides == 1


def test_quiz_categorie_inconnue(client):
    reponse = client.post("/generate_quiz", json=demande(categories=["cuisine"]))
    assert reponse.status_code == 400


def test_quiz_categories_vides(client):
    reponse = client.post("/generate_quiz", json=demande(categories=[]))
    assert reponse.status_code == 422


def test_quiz_niveau_sans_question_pour_la_categorie(client):
    reponse = client.post("/generate_quiz",
                          json=demande(level="avancé",
                                       categories=["grammaire"]))
    assert reponse.status_code == 404


def test_quiz_trop_de_questions(client):
    reponse = client.post("/generate_quiz", json=demande(number_of_questions=50))
    assert reponse.status_code == 422
    assert "disponibles" in reponse.json()["detail"]


def test_quiz_nombre_hors_limites(client):
    assert client.post("/generate_quiz",
                       json=demande(number_of_questions=0)).status_code == 422
    assert client.post("/generate_quiz",
                       json=demande(number_of_questions=101)).status_code == 422
