"""Prépare l'environnement AVANT d'importer l'API (elle lit ses secrets au
démarrage) et fournit un client de test avec un CSV neuf pour chaque test."""
import os
import sys
import tempfile
from pathlib import Path

RACINE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RACINE))

from securite import hacher_mot_de_passe  # noqa: E402

MOT_DE_PASSE = "mot-de-passe-de-test"

CONTENU_CSV = """question;categorie;niveau;reponse;reponseA;reponseB;reponseC;reponseD;commentaire
Un nom est-il variable ?;grammaire;débutant;A;oui;non;;;Les noms varient en nombre.
Quel est le genre de « tableau » ?;grammaire;débutant;B;féminin;masculin;neutre;;
Accord du participe passé avec avoir ?;Grammaire ;Débutant;C;a;b;c;d;Règle du COD.
« Quant à » s'écrit-il ainsi ?;orthographe;débutant;A;oui;non;;;
Orthographe de « rythme » ?;orthographe;débutant;B;rithme;rythme;;;
Synonyme de « rapide » ?;vocabulaire;intermédiaire;A;vif;lent;;;
Passé simple de « aller », 3e personne ?;conjugaison;avancé;C;alla;allait;alla;;
Ligne sans catégorie ;;débutant;A;x;y;;;ligne cassée
"""

os.environ["API_SECRET_KEY"] = "cle-de-test-" + "x" * 40
os.environ["ADMIN_USERNAME"] = "admin"
os.environ["ADMIN_PASSWORD_HASH"] = hacher_mot_de_passe(MOT_DE_PASSE)

_dossier_import = tempfile.mkdtemp()
_csv_import = Path(_dossier_import) / "questions_qcm.csv"
_csv_import.write_text(CONTENU_CSV, encoding="utf-8-sig")
os.environ["QUESTIONS_CSV"] = str(_csv_import)

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import main  # noqa: E402


@pytest.fixture
def chemin_csv(tmp_path):
    chemin = tmp_path / "questions_qcm.csv"
    chemin.write_text(CONTENU_CSV, encoding="utf-8-sig")
    main.depot = main.DepotQuestions(chemin)
    return chemin


@pytest.fixture
def client(chemin_csv):
    return TestClient(main.api)


@pytest.fixture
def en_tete(client):
    reponse = client.post("/token", data={"username": "admin",
                                          "password": MOT_DE_PASSE})
    token = reponse.json()["access_token"]
    return {"Authorization": "Bearer " + token}
