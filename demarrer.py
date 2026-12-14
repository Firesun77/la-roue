"""Démarrage de La Roue (appelé par lancer.bat).

Ce fichier se met à jour tout seul avec le reste : toute correction du démarrage
arrive donc chez tout le monde, sans retélécharger lancer.bat.
"""

import subprocess
import sys
from pathlib import Path

DOSSIER = Path(__file__).parent
PAQUETS = ["yt-dlp", "pillow", "edge-tts", "cryptography"]


def pause(message):
    print()
    print(message)
    input("Appuie sur Entrée pour fermer…")
    sys.exit(1)


def main():
    print("La Roue : vérification des composants…")
    r = subprocess.run([sys.executable, "-m", "pip", "install", "-U", "-q", "--no-cache-dir",
                        "--disable-pip-version-check", *PAQUETS])
    if r.returncode != 0:
        print("(mise à jour des composants impossible, on continue avec ceux déjà installés)")

    # mise à jour de la roue depuis GitHub (ne fait rien sur le PC de référence)
    try:
        import maj
        maj.main()
    except Exception as err:
        print(f"(mise à jour ignorée : {err})")

    try:
        import PIL  # noqa: F401  (indispensable pour dessiner la roue)
    except ImportError:
        pause("❌ Il manque un composant (Pillow). Vérifie ta connexion internet puis relance lancer.bat.\n"
              "   Si ça recommence, envoie une capture de cette fenêtre.")

    pythonw = Path(sys.executable).with_name("pythonw.exe")
    executable = str(pythonw if pythonw.exists() else sys.executable)
    erreurs = DOSSIER / "erreur-demarrage.txt"
    with erreurs.open("w", encoding="utf-8") as f:
        roue = subprocess.Popen([executable, str(DOSSIER / "roue.py")], cwd=DOSSIER, stderr=f)
    try:
        roue.wait(timeout=4)       # si la roue plante au démarrage, on l'affiche au lieu de rien
    except subprocess.TimeoutExpired:
        print("La Roue est lancée !")
        return
    if roue.returncode != 0:
        detail = erreurs.read_text(encoding="utf-8", errors="replace").strip().splitlines()[-6:]
        pause("❌ La roue n'a pas pu démarrer :\n   " + "\n   ".join(detail) +
              "\n\n   Envoie une capture de cette fenêtre.")


if __name__ == "__main__":
    main()
