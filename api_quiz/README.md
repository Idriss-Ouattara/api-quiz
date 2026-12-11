# API Quiz — Test ton niveau de français

API FastAPI qui génère des quiz à partir d'une base de questions (CSV) et
permet à un utilisateur connecté d'en ajouter.

## Installation

```bash
pip install -r requirements.txt
```

Placez votre `questions_qcm.csv` à côté de `main.py` (séparateur `;`, colonnes
`question, categorie, niveau, reponse, reponseA, reponseB, reponseC, reponseD,
commentaire`), ou indiquez son chemin avec la variable `QUESTIONS_CSV`.

## Configuration (variables d'environnement)

Les secrets ne sont plus écrits dans le code.

| Variable | Rôle |
|---|---|
| `API_SECRET_KEY` | clé de signature des tokens, au moins 32 caractères |
| `ADMIN_USERNAME` | nom d'utilisateur autorisé à obtenir un token |
| `ADMIN_PASSWORD_HASH` | empreinte du mot de passe (voir ci-dessous) |
| `QUESTIONS_CSV` | (optionnel) chemin du CSV |

```bash
python -c "import secrets; print(secrets.token_hex(32))"   # une clé aléatoire
python securite.py                                         # empreinte du mot de passe
```

Linux / macOS :
```bash
export API_SECRET_KEY="..."
export ADMIN_USERNAME="admin"
export ADMIN_PASSWORD_HASH="..."
uvicorn main:api --reload
```
Windows PowerShell : `$env:API_SECRET_KEY="..."` (même principe pour les autres).

La documentation interactive est sur http://127.0.0.1:8000/docs ; le bouton
« Authorize » permet de se connecter avec le mot de passe.

## Utilisation

```bash
# Obtenir un token (60 minutes)
curl -X POST localhost:8000/token -d "username=admin&password=VOTRE_MOT_DE_PASSE"

# Générer un quiz (public)
curl -X POST localhost:8000/generate_quiz -H "Content-Type: application/json" \
     -d '{"level":"débutant","categories":["grammaire"],"number_of_questions":3}'

# Ajouter une question (token obligatoire)
curl -X POST localhost:8000/create_question \
     -H "Authorization: Bearer LE_TOKEN" -H "Content-Type: application/json" \
     -d '{"question":"Pluriel de cheval ?","categorie":"orthographe",
          "niveau":"débutant","reponse":"B","reponseA":"chevals","reponseB":"chevaux"}'
```

## Tests

```bash
pytest
```

24 tests : authentification (mauvais mot de passe, token falsifié, token
expiré), protection de `/create_question`, doublons, cohérence de la bonne
réponse, écritures simultanées, cases vides du CSV, génération de quiz.

## Limites connues

- Les questions sont gardées en mémoire et réécrites dans le CSV à chaque
  ajout, sous un verrou : prévu pour **un seul processus** (`uvicorn` sans
  `--workers`). Avec plusieurs processus, passer à une base (SQLite).
- Un seul compte administrateur, défini par l'environnement.
- Pas de limitation du nombre de tentatives de connexion.
- Le quiz renvoie la bonne réponse avec chaque question ; il n'y a pas encore
  d'endpoint de correction côté serveur.
- Les colonnes supplémentaires éventuelles du CSV ne sont pas conservées à
  l'écriture (un avertissement est journalisé).
