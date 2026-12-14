"""Mise à jour automatique de La Roue depuis GitHub (lancée par lancer.bat).

- Sur le PC de Quentin (fichier AUTEUR présent) : ne fait rien, c'est lui la version de référence.
- Chez les autres : télécharge la dernière version si elle a changé.
  Les fichiers personnels (cache, voix, position de la fenêtre, journal) ne sont jamais touchés.
- Sans internet : la roue se lance quand même avec la version déjà installée.
"""

import io
import json
import urllib.request
import zipfile
from pathlib import Path

DEPOT = "Firesun77/la-roue"   # dépôt GitHub de la roue
BRANCHE = "main"
DOSSIER = Path(__file__).parent

# seuls ces fichiers sont mis à jour (lancer.bat et installer.bat restent tels quels)
A_METTRE_A_JOUR = {"roue.py", "maj.py", "demarrer.py", "effets.txt", "requirements.txt", "LISEZMOI.md"}
DOSSIERS_A_METTRE_A_JOUR = {"sons", "illustrations"}


def lire(url):
    req = urllib.request.Request(url, headers={"User-Agent": "la-roue"})
    with urllib.request.urlopen(req, timeout=15) as r:
        return r.read()


def main():
    if (DOSSIER / "AUTEUR").exists():
        return
    try:
        sha = json.loads(lire(f"https://api.github.com/repos/{DEPOT}/commits/{BRANCHE}"))["sha"]
        fichier_version = DOSSIER / "version.txt"
        complet = all((DOSSIER / d).is_dir() for d in DOSSIERS_A_METTRE_A_JOUR)   # nouveau dossier ? on le récupère
        if complet and fichier_version.exists() and fichier_version.read_text().strip() == sha:
            print("La Roue est déjà à jour.")
            return
        print("Nouvelle version de La Roue, mise à jour…")
        archive = zipfile.ZipFile(io.BytesIO(lire(f"https://codeload.github.com/{DEPOT}/zip/refs/heads/{BRANCHE}")))
        for nom in archive.namelist():
            relatif = Path(*Path(nom).parts[1:])        # enlève le dossier racine de l'archive
            if not relatif.parts or nom.endswith("/"):
                continue
            if str(relatif) in A_METTRE_A_JOUR or relatif.parts[0] in DOSSIERS_A_METTRE_A_JOUR:
                cible = DOSSIER / relatif
                cible.parent.mkdir(parents=True, exist_ok=True)
                cible.write_bytes(archive.read(nom))
        fichier_version.write_text(sha)
        print("Mise à jour terminée.")
    except Exception as err:
        print(f"Mise à jour impossible ({err}) : la roue se lance avec la version actuelle.")


if __name__ == "__main__":
    main()
