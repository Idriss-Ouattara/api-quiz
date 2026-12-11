"""Hachage des mots de passe (bibliothèque standard uniquement).

Pourquoi ne jamais stocker un mot de passe en clair : si le fichier de
configuration fuit, l'attaquant ne doit pas pouvoir se connecter. On stocke
donc une empreinte « sel$hash » : le sel (aléatoire) rend deux mots de passe
identiques différents, et les 600 000 itérations ralentissent chaque essai
d'un attaquant (environ 0,3 s par tentative).

Pour fabriquer l'empreinte de votre mot de passe :
    python securite.py
"""
import getpass
import hashlib
import hmac
import secrets

ITERATIONS_HASH = 600000


def hacher_mot_de_passe(mot_de_passe, sel_hex=None):
    if sel_hex is None:
        sel_hex = secrets.token_hex(16)
    empreinte = hashlib.pbkdf2_hmac(
        "sha256",
        mot_de_passe.encode("utf-8"),
        bytes.fromhex(sel_hex),
        ITERATIONS_HASH,
    )
    return sel_hex + "$" + empreinte.hex()


def mot_de_passe_correct(mot_de_passe, empreinte_attendue):
    sel_hex = empreinte_attendue.split("$")[0]
    calculee = hacher_mot_de_passe(mot_de_passe, sel_hex)
    # compare_digest : durée de comparaison constante (pas de fuite par le temps)
    return hmac.compare_digest(calculee.encode("utf-8"),
                               empreinte_attendue.encode("utf-8"))


if __name__ == "__main__":
    mot_de_passe = getpass.getpass("Mot de passe à hacher : ")
    print(hacher_mot_de_passe(mot_de_passe))
