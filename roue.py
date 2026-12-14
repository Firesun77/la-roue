"""La Roue - version PC (Windows).

La roue est toujours visible dans sa fenêtre (pratique sur le 2e écran).
Raccourcis (marchent même en jeu) :
  Ctrl + Alt + R  -> lancer la roue
  Ctrl + Alt + S  -> TOUCHE PANIQUE : annule tous les effets tout de suite

Les effets se règlent dans effets.txt (relu à chaque tour de roue).

Version « test sans risque » : aucun effet ne touche aux jeux. Pas de fenêtre posée
par-dessus le jeu, pas de fausses touches clavier ni de clics simulés, rien n'est
injecté dans un jeu. Uniquement des réglages Windows et des sons.
"""

import atexit
import ctypes
import ctypes.wintypes as wt
import math
import os
import queue
import random
import re
import shutil
import subprocess
import threading
import time
import tkinter as tk
import winsound
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageEnhance, ImageFont, ImageOps, ImageTk

DOSSIER = Path(__file__).parent
SONS = DOSSIER / "sons"
FICHIER_EFFETS = DOSSIER / "effets.txt"
FICHIER_FENETRE = DOSSIER / "fenetre.txt"
FICHIER_PERSO = DOSSIER / "perso.txt"         # réglages propres à ce PC (volumes…), jamais mis à jour
FICHIER_SURPRISE = DOSSIER / "surprise.txt"   # se souvient si le mode surprise était coché
FICHIER_RESTE = DOSSIER / "session-restante.txt"  # temps restant d'une session arrêtée avant la fin
DOSSIER_MES_FONDS = DOSSIER / "mes-fonds"     # images de Quentin, sources des fonds partagés (jamais sur GitHub)
FICHIER_PACK = DOSSIER / "fonds" / "fonds.pack"  # fonds partagés, CHIFFRÉS : illisibles sans le code secret
EST_AUTEUR = (DOSSIER / "AUTEUR").exists()


def cle_du_code(code, sel):
    import base64
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=sel, iterations=390_000)
    return base64.urlsafe_b64encode(kdf.derive(code.strip().encode("utf-8")))


def ouvrir_pack(code):
    """{nom: octets de l'image} si le code est bon, None sinon (ou si pas de pack)."""
    import io
    import zipfile
    from cryptography.fernet import Fernet, InvalidToken
    try:
        brut = FICHIER_PACK.read_bytes()
        if not brut.startswith(b"ROUE1"):
            return None
        sel, jeton = brut[5:21], brut[21:]
        contenu = Fernet(cle_du_code(code, sel)).decrypt(jeton)
        archive = zipfile.ZipFile(io.BytesIO(contenu))
        return {n: archive.read(n) for n in archive.namelist()}
    except (OSError, InvalidToken, ValueError, zipfile.BadZipFile):
        return None


def creer_pack(code, chemins):
    """Chiffre les images avec le code (sur le PC de Quentin) -> fonds/fonds.pack, à envoyer sur GitHub."""
    import io
    import zipfile
    from cryptography.fernet import Fernet
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w", zipfile.ZIP_STORED) as z:
        for chemin in chemins:
            z.write(chemin, chemin.name)
    sel = os.urandom(16)
    FICHIER_PACK.parent.mkdir(exist_ok=True)
    FICHIER_PACK.write_bytes(b"ROUE1" + sel + Fernet(cle_du_code(code, sel)).encrypt(tampon.getvalue()))
FICHIER_REGLAGES = DOSSIER / "reglages.txt"   # réglages de ce PC : fond, taille de l'image, bord de la roue
FORMATS_FOND = {".png", ".jpg", ".jpeg", ".webp", ".bmp", ".gif"}
FICHIER_LOG = DOSSIER / "log-video.txt"   # journal des vidéos, pour comprendre un problème
CACHE = DOSSIER / "cache"                 # son des vidéos, récupéré une seule fois puis lu en local

SURPRISE_MIN = 3   # mode surprise : délai minimum entre deux roues (minutes)
SURPRISE_MAX = 10  # mode surprise : délai maximum (minutes)
# durée d'une session de mode surprise (0 = illimitée) ; les effets « temps » la prolongent
SESSIONS = [("Illimitée", 0), ("15 min", 15), ("30 min", 30), ("45 min", 45), ("1 h", 60), ("1 h 30", 90),
            ("2 h", 120), ("2 h 30", 150), ("3 h", 180), ("4 h", 240)]
VIDEO_MAX = 30     # une vidéo s'arrête toute seule au bout de ce temps (minutes)

# Couleurs de la fenêtre
FOND = "#111318"      # fond sobre, presque noir
FOND2 = "#1c1f27"     # boutons secondaires
OR = "#ff5a5f"        # couleur d'accent (corail)
CREME = "#f2f3f7"     # texte clair
SOMBRE = "#0b0c10"
THEME = {"accent": OR, "contour": FOND2, "bord": "classique", "bouton": FOND2, "accent2": OR}  # couleurs du fond
BORDS = [("classique", "Classique"), ("vegetal", "Végétal (lianes et feuilles)"),
         ("runes", "Runes (pierre gravée)"), ("cristaux", "Cristaux")]
MARGE_ROUE = 95          # marge à gauche et à droite de la roue (place pour le décor des fonds) : fenêtre de 660 px


def melanger(c1, c2, t):
    """Mélange deux couleurs hexa (t=0 : c1, t=1 : c2) -> tuple RGB."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)] if isinstance(c1, str) else list(c1)
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)] if isinstance(c2, str) else list(c2)
    return tuple(int(x + (y - x) * t) for x, y in zip(a, b))


def dessiner_bord(cible, c, r_in, r_out, k, style):
    """Décor du bord de la roue (dessins originaux), aux couleurs du fond choisi. Dessiné sur un calque à part."""
    from PIL import ImageFilter
    img = Image.new("RGBA", cible.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    acc = THEME["accent"]
    r_mid = (r_in + r_out) / 2
    hasard = random.Random(4)
    pol = lambda r, a: (c + math.cos(a) * r, c + math.sin(a) * r)
    lueur = Image.new("RGBA", img.size, (0, 0, 0, 0))
    dl = ImageDraw.Draw(lueur)
    if style == "vegetal":
        d.ellipse((c - r_out, c - r_out, c + r_out, c + r_out), fill=melanger(THEME["contour"], "#0e2416", 0.5))
        d.ellipse((c - r_in, c - r_in, c + r_in, c + r_in), fill=(0, 0, 0, 0))
        liane = melanger("#4f8a3c", acc, 0.25)
        for phase, ep in ((0, 2.6), (math.pi, 2.0)):          # deux lianes entrelacées
            pts = [pol(r_mid + (r_out - r_in) * 0.22 * math.sin(18 * a + phase), a)
                   for a in [i * 2 * math.pi / 720 for i in range(721)]]
            d.line(pts, fill=liane, width=int(ep * k), joint="curve")
        for i in range(54):                                  # feuilles
            a = i * 2 * math.pi / 54 + hasard.uniform(-0.03, 0.03)
            cote = 1 if i % 2 else -1
            base = pol(r_mid, a)
            lg, lr = hasard.uniform(7, 10) * k, hasard.uniform(2.6, 3.6) * k
            ang = a + cote * (math.pi / 2) * 0.7 + math.pi / 2 * 0.2
            pointe = (base[0] + math.cos(ang) * lg, base[1] + math.sin(ang) * lg)
            perp = (-math.sin(ang) * lr, math.cos(ang) * lr)
            milieu = ((base[0] + pointe[0]) / 2, (base[1] + pointe[1]) / 2)
            feuille = melanger(hasard.choice(["#3f9b4c", "#5cb85c", "#2f7d3e", "#78c46a"]), acc, 0.18)
            d.polygon([base, (milieu[0] + perp[0], milieu[1] + perp[1]), pointe,
                       (milieu[0] - perp[0], milieu[1] - perp[1])], fill=feuille)
            d.line([base, pointe], fill=melanger(feuille, "#0b2010", 0.5), width=max(1, int(0.7 * k)))
        for i in range(26):                                  # lucioles / baies lumineuses
            x, y = pol(hasard.uniform(r_in + 2 * k, r_out - 2 * k), hasard.uniform(0, 2 * math.pi))
            rr = hasard.uniform(1.2, 2.2) * k
            dl.ellipse((x - rr * 3, y - rr * 3, x + rr * 3, y + rr * 3), fill=acc)
            d.ellipse((x - rr, y - rr, x + rr, y + rr), fill=melanger(acc, "#ffffff", 0.5))
    elif style == "runes":
        n = 40
        pierre = melanger(THEME["contour"], "#6b7684", 0.55)
        for i in range(n):                                   # blocs de pierre
            a0, a1 = i * 360 / n + 0.7, (i + 1) * 360 / n - 0.7
            teinte = melanger(pierre, hasard.choice(["#000000", "#ffffff"]), hasard.uniform(0, 0.12))
            d.pieslice((c - r_out, c - r_out, c + r_out, c + r_out), a0, a1, fill=teinte)
            # petites fissures
            if hasard.random() < 0.4:
                am = math.radians(hasard.uniform(a0, a1))
                d.line([pol(r_out - 1 * k, am), pol(r_out - hasard.uniform(4, 8) * k, am + 0.02)],
                       fill=melanger(teinte, "#000000", 0.4), width=max(1, int(0.8 * k)))
        d.ellipse((c - r_in, c - r_in, c + r_in, c + r_in), fill=(0, 0, 0, 0))
        for i in range(n):                                   # symboles lumineux inventés, un bloc sur deux
            if i % 2:
                continue
            am = math.radians((i + 0.5) * 360 / n)
            cx_, cy_ = pol(r_mid + 0.5 * k, am)
            g = random.Random(i * 7 + 3)
            u = (r_out - r_in) * 0.26
            grille = [(-1, -1), (0, -1), (1, -1), (-1, 0), (0, 0), (1, 0), (-1, 1), (0, 1), (1, 1)]
            traits = []
            for _ in range(g.randint(2, 3)):
                p1, p2 = g.sample(grille, 2)
                traits.append((p1, p2))
            ca, sa = math.cos(am + math.pi / 2), math.sin(am + math.pi / 2)
            vers = lambda p: (cx_ + (p[0] * ca - p[1] * sa) * u, cy_ + (p[0] * sa + p[1] * ca) * u)
            for p1, p2 in traits:
                dl.line([vers(p1), vers(p2)], fill=acc, width=int(4 * k))
                d.line([vers(p1), vers(p2)], fill=melanger(acc, "#ffffff", 0.45), width=max(1, int(1.4 * k)))
    elif style == "cristaux":
        d.ellipse((c - r_out, c - r_out, c + r_out, c + r_out), fill=melanger(THEME["contour"], "#000000", 0.3))
        d.ellipse((c - r_in, c - r_in, c + r_in, c + r_in), fill=(0, 0, 0, 0))
        for i in range(48):
            a = i * 2 * math.pi / 48 + hasard.uniform(-0.02, 0.02)
            grand = i % 2 == 0
            h = (r_out - r_in) * (0.92 if grand else 0.6)
            w = (r_out - r_in) * (0.22 if grand else 0.15)
            base_r = r_in + (r_out - r_in) * 0.06
            t = (math.cos(a), math.sin(a))
            n_ = (-t[1], t[0])
            b = (c + t[0] * base_r, c + t[1] * base_r)
            pointe = (b[0] + t[0] * h, b[1] + t[1] * h)
            epaule = lambda sgn: (b[0] + t[0] * h * 0.6 + n_[0] * w * sgn, b[1] + t[1] * h * 0.6 + n_[1] * w * sgn)
            coul = melanger(acc, hasard.choice(["#ffffff", "#000000"]), hasard.uniform(0.05, 0.3))
            d.polygon([b, epaule(1), pointe, epaule(-1)], fill=coul)
            d.polygon([b, epaule(1), pointe], fill=melanger(coul, "#ffffff", 0.35))
            if grand:
                dl.polygon([b, epaule(1), pointe, epaule(-1)], fill=acc)
    if style != "classique":
        petit = lueur.resize((lueur.width // 4, lueur.height // 4), Image.BILINEAR).filter(ImageFilter.GaussianBlur(3))
        lueur = petit.resize(lueur.size, Image.BILINEAR)
        lueur.putalpha(lueur.getchannel("A").point(lambda v: v * 7 // 10))
        img.alpha_composite(lueur)
        trou = Image.new("L", img.size, 255)                # rien ne doit déborder sur les parts
        ImageDraw.Draw(trou).ellipse((c - r_in, c - r_in, c + r_in, c + r_in), fill=0)
        img.putalpha(ImageChops.multiply(img.getchannel("A"), trou))
        cible.alpha_composite(img)


def eclaircir(hexa, f=0.25):
    r, g, b = (int(hexa[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % tuple(int(v + (255 - v) * f) for v in (r, g, b))
DISCRET = "#8a90a2"      # texte discret
PARTS = ["#ff5a5f", "#ffb400", "#00c2a8", "#3a86ff", "#ff6fb5", "#8ac926", "#ff8c42", "#5c677d"]

user32 = ctypes.windll.user32
try:
    ctypes.windll.winmm.timeBeginPeriod(1)  # minuteurs Windows précis à 1 ms : animation plus fluide
    atexit.register(lambda: ctypes.windll.winmm.timeEndPeriod(1))
except OSError:
    pass


def jouer_son(nom: str):
    winsound.PlaySound(str(SONS / f"{nom}.wav"), winsound.SND_FILENAME | winsound.SND_ASYNC)


def police(taille: int, gras=True):
    try:
        f = ImageFont.truetype("bahnschrift.ttf", taille)   # police moderne livrée avec Windows
        try:
            f.set_variation_by_name("Bold" if gras else "Regular")
        except Exception:
            pass
        return f
    except OSError:
        pass
    for nom in ("segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"):
        try:
            return ImageFont.truetype(nom, taille)
        except OSError:
            pass
    return ImageFont.load_default()


# ====================================================================== EFFETS

# ---- Couleurs : filtre d'accessibilité de Windows (API Loupe), tous les écrans ----
MATRICE = ctypes.c_float * 25
IDENTITE = [1,0,0,0,0, 0,1,0,0,0, 0,0,1,0,0, 0,0,0,1,0, 0,0,0,0,1]
GRIS = [0.3,0.3,0.3,0,0, 0.59,0.59,0.59,0,0, 0.11,0.11,0.11,0,0, 0,0,0,1,0, 0,0,0,0,1]
NEGATIF = [-1,0,0,0,0, 0,-1,0,0,0, 0,0,-1,0,0, 0,0,0,1,0, 1,1,1,0,1]

try:
    mag = ctypes.windll.magnification
    MAG_OK = bool(mag.MagInitialize())
except OSError:
    MAG_OK = False


def couleurs(matrice):
    if not MAG_OK or not mag.MagSetFullscreenColorEffect(ctypes.byref(MATRICE(*matrice))):
        raise RuntimeError("filtre de couleur indisponible")


def matrice_ligne(r, g, b):
    """Matrice 5x5 à partir des contributions de R, G et B (chaque argument = 3 valeurs de sortie)."""
    return [*r, 0, 0, *g, 0, 0, *b, 0, 0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 1]


def saturation(s_):
    w = (0.3086, 0.6094, 0.082)
    lignes = [[(1 - s_) * w[i] + (s_ if i == j else 0) for j in range(3)] for i in range(3)]
    return matrice_ligne(*lignes)


SEPIA = matrice_ligne((0.393, 0.349, 0.272), (0.769, 0.686, 0.534), (0.189, 0.168, 0.131))
NOCTURNE = matrice_ligne((0.05, 0.38, 0.05), (0.09, 0.75, 0.09), (0.02, 0.14, 0.02))
CAVE = matrice_ligne((0.28, 0, 0), (0, 0.28, 0), (0, 0, 0.28))
def depuis_sortie(m):
    """Matrice écrite « sortie = M x entrée » (lignes = R, G, B de sortie) -> format de l'API Loupe."""
    return matrice_ligne(*[tuple(m[o][i] for o in range(3)) for i in range(3)])


def teinte(degres):
    a, b = math.cos(math.radians(degres)), math.sin(math.radians(degres))
    return depuis_sortie([
        [0.213 + a * 0.787 - b * 0.213, 0.715 - a * 0.715 - b * 0.715, 0.072 - a * 0.072 + b * 0.928],
        [0.213 - a * 0.213 + b * 0.143, 0.715 + a * 0.285 + b * 0.140, 0.072 - a * 0.072 - b * 0.283],
        [0.213 - a * 0.213 - b * 0.787, 0.715 - a * 0.715 + b * 0.715, 0.072 + a * 0.928 + b * 0.072],
    ])


# Les 3 grands daltonismes (simulation)
DALTONISMES = [   # matrices de Machado et al. (2009), sévérité maximale : plus fidèles que les anciennes
    ("Protanopie : rouge et vert se confondent, le rouge s'assombrit",
     depuis_sortie([[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]])),
    ("Deutéranopie : rouge et vert se confondent en kaki",
     depuis_sortie([[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]])),
    ("Tritanopie : bleu et jaune se confondent",
     depuis_sortie([[1.255528, -0.076749, -0.178779], [-0.078411, 0.930809, 0.147602], [0.004733, 0.691367, 0.303900]])),
]
# Versions SHINY (rares) : des couleurs étranges mais jolies
SHINY = [
    ("le rouge devient bleu", depuis_sortie([[0, 0, 1], [0, 1, 0], [1, 0, 0]])),
    ("le rouge devient vert", depuis_sortie([[0, 1, 0], [1, 0, 0], [0, 0, 1]])),
    ("toutes les couleurs tournent", depuis_sortie([[0, 0, 1], [1, 0, 0], [0, 1, 0]])),
    ("teinte magique", teinte(150)),
]
CHANCE_SHINY = 0.10   # 1 daltonisme sur 10 est shiny


def daltonien_on(_, shiny=False):
    if shiny or random.random() < CHANCE_SHINY:
        nom, m = random.choice(SHINY)
        filtre_on(m)
        return f"✨ SHINY ✨ : {nom} !"
    nom, m = random.choice(DALTONISMES)
    filtre_on(m)
    return nom
SATURE = saturation(2.6)

filtre_actuel = IDENTITE[:]


def produit(a, b):
    return [sum(a[i * 5 + k] * b[k * 5 + j] for k in range(5)) for i in range(5) for j in range(5)]


def filtre_on(matrice):
    """Ajoute un filtre ; s'il y en a déjà un (double peine), les deux se combinent."""
    global filtre_actuel
    filtre_actuel = produit(filtre_actuel, matrice)
    couleurs(filtre_actuel)


def filtre_off():
    global filtre_actuel
    filtre_actuel = IDENTITE[:]
    couleurs(IDENTITE)


# ---- Voix (voix neuronale Microsoft « Denise » via edge-tts, secours : voix Windows) ----
VOIX = "fr-FR-DeniseNeural"        # autres : fr-FR-HenriNeural, fr-FR-RemyMultilingualNeural
VOIX_VITESSE = "+25%"               # plus rapide que la normale
VOIX_VOLUME = "+20%"                # un peu au-dessus du volume normal
DOSSIER_VOIX = DOSSIER / "voix"     # chaque phrase n'est générée qu'une fois


def voix_windows(phrase):
    script = ("Add-Type -AssemblyName System.Speech;"
              "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer;"
              "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -like 'fr*' } | Select-Object -First 1;"
              "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) };"
              "$s.Rate = 2; $s.Volume = 60; $s.Speak($env:PHRASE_ROUE)")
    subprocess.Popen(["powershell", "-NoProfile", "-Command", script],
                     env={**os.environ, "PHRASE_ROUE": phrase},
                     creationflags=subprocess.CREATE_NO_WINDOW)


def _dire(phrase):
    import hashlib
    fichier = DOSSIER_VOIX / (hashlib.sha1(f"{VOIX}|{VOIX_VITESSE}|{VOIX_VOLUME}|{phrase}".encode()).hexdigest()[:16] + ".mp3")
    try:
        if not fichier.exists():
            import asyncio
            import edge_tts
            DOSSIER_VOIX.mkdir(exist_ok=True)
            tmp = fichier.with_suffix(".tmp")
            asyncio.run(edge_tts.Communicate(phrase, VOIX, rate=VOIX_VITESSE, volume=VOIX_VOLUME).save(str(tmp)))
            tmp.replace(fichier)
        if not shutil.which("ffplay"):
            raise RuntimeError("ffplay absent")
        subprocess.Popen(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(fichier)],
                         creationflags=subprocess.CREATE_NO_WINDOW)
    except Exception as err:
        journal(f"voix neuronale indisponible ({err}), voix Windows utilisée")
        voix_windows(phrase)


def parler(phrases):
    choix = [p_.strip() for p_ in (phrases or "").split("|") if p_.strip()] or ["Attention, derrière toi"]
    phrase = random.choice(choix)
    threading.Thread(target=_dire, args=(phrase,), daemon=True).start()
    return phrase


# ---- Commentateur : la voix parle au hasard jusqu'à la prochaine roue ---------
stop_commentateur = threading.Event()


def commentateur_on(phrases):
    global stop_commentateur
    stop_commentateur.set()
    stop_commentateur = threading.Event()
    arret = stop_commentateur

    def boucle():
        attente = 4                              # première remarque presque tout de suite
        while not arret.wait(attente):
            parler(phrases)
            attente = random.uniform(60, 180)    # puis toutes les 1 à 3 minutes
    threading.Thread(target=boucle, daemon=True).start()


def commentateur_off():
    stop_commentateur.set()


# ---- Écran principal retourné (réglage d'affichage de Windows) ----------------
class DEVMODE(ctypes.Structure):
    _fields_ = [
        ("dmDeviceName", wt.WCHAR * 32), ("dmSpecVersion", wt.WORD), ("dmDriverVersion", wt.WORD),
        ("dmSize", wt.WORD), ("dmDriverExtra", wt.WORD), ("dmFields", wt.DWORD),
        ("dmPositionX", wt.LONG), ("dmPositionY", wt.LONG),
        ("dmDisplayOrientation", wt.DWORD), ("dmDisplayFixedOutput", wt.DWORD),
        ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short),
        ("dmTTOption", ctypes.c_short), ("dmCollate", ctypes.c_short), ("dmFormName", wt.WCHAR * 32),
        ("dmLogPixels", wt.WORD), ("dmBitsPerPel", wt.DWORD), ("dmPelsWidth", wt.DWORD),
        ("dmPelsHeight", wt.DWORD), ("dmDisplayFlags", wt.DWORD), ("dmDisplayFrequency", wt.DWORD),
        ("dmICMMethod", wt.DWORD), ("dmICMIntent", wt.DWORD), ("dmMediaType", wt.DWORD),
        ("dmDitherType", wt.DWORD), ("dmReserved1", wt.DWORD), ("dmReserved2", wt.DWORD),
        ("dmPanningWidth", wt.DWORD), ("dmPanningHeight", wt.DWORD),
    ]


def orientation(valeur: int):
    dm = DEVMODE()
    dm.dmSize = ctypes.sizeof(DEVMODE)
    if not user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm)):
        return
    if dm.dmDisplayOrientation == valeur:
        return
    dm.dmDisplayOrientation = valeur
    dm.dmFields = 0x00000080  # DM_DISPLAYORIENTATION
    user32.ChangeDisplaySettingsExW(None, ctypes.byref(dm), None, 0, None)


# ---- Fréquence de l'écran principal (Hz) ---------------------------------------
FICHIER_HZ = DOSSIER / "hz-origine.txt"   # fréquence d'origine, pour la remettre même après un plantage


def mode_actuel():
    dm = DEVMODE()
    dm.dmSize = ctypes.sizeof(DEVMODE)
    user32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm))
    return dm


def frequences_dispo():
    """Fréquences possibles à la résolution actuelle de l'écran principal."""
    cur = mode_actuel()
    res, i = set(), 0
    dm = DEVMODE()
    dm.dmSize = ctypes.sizeof(DEVMODE)
    while user32.EnumDisplaySettingsW(None, i, ctypes.byref(dm)):
        if (dm.dmPelsWidth, dm.dmPelsHeight) == (cur.dmPelsWidth, cur.dmPelsHeight) and dm.dmDisplayFrequency > 1:
            res.add(dm.dmDisplayFrequency)
        i += 1
    return sorted(res)


def regler_hz(hz):
    dm = mode_actuel()
    if dm.dmDisplayFrequency == hz:
        return
    dm.dmDisplayFrequency = hz
    dm.dmFields = 0x00400000  # DM_DISPLAYFREQUENCY
    user32.ChangeDisplaySettingsExW(None, ctypes.byref(dm), None, 0, None)


def hz_on(valeur):
    voulu = int(nombre(valeur, 60))
    dispo = frequences_dispo()
    plus_bas = [f for f in dispo if f <= voulu]
    cible = max(plus_bas) if plus_bas else min(dispo)   # la plus proche en dessous, sinon la plus basse
    if not FICHIER_HZ.exists():
        FICHIER_HZ.write_text(str(mode_actuel().dmDisplayFrequency))
    regler_hz(cible)
    return cible


def hz_off():
    try:
        origine = int(FICHIER_HZ.read_text())
    except (OSError, ValueError):
        return
    regler_hz(origine)
    FICHIER_HZ.unlink(missing_ok=True)


# ---- Vidéos YouTube (son seulement, lues en direct sans téléchargement) ------
# Plusieurs vidéos différentes peuvent jouer en même temps (VIDEOS_MAX).
# Retomber sur une vidéo qui joue déjà la prolonge de VIDEO_MAX minutes au lieu de la doubler.
VIDEOS_MAX = 3
videos = {}            # lien -> {"proc": Popen, "fin": heure d'arrêt, "debut": heure de lancement}
verrou = threading.Lock()
generation = 0         # change à chaque "tout annuler" : les chargements en cours sont abandonnés


def hms(sec):
    sec = int(sec)
    return f"{sec // 3600} h {sec % 3600 // 60:02d} min" if sec >= 3600 else f"{sec // 60} min {sec % 60:02d} s"


def videos_actives():
    with verrou:
        return {l: v for l, v in videos.items() if v["proc"].poll() is None}


def video_on(lien, hasard=True, minutes=None, volume=100):
    minutes = minutes or VIDEO_MAX
    with verrou:
        v = videos.get(lien)
        if v and v["proc"].poll() is None:
            v["fin"] += minutes * 60
            reste = v["fin"] - time.time()
            evenements.put(("etat", f"📺 Cette vidéo joue déjà : prolongée, encore {hms(reste)} 😈"))
            return
    threading.Thread(target=_video_thread, args=(lien, hasard, generation, minutes, volume), daemon=True).start()


def journal(texte):
    try:
        with FICHIER_LOG.open("a", encoding="utf-8") as f:
            f.write(f"[{time.strftime('%H:%M:%S')}] {texte}\n")
    except OSError:
        pass


def _video_thread(lien, hasard, gen, minutes=VIDEO_MAX, volume=100):
    journal(f"--- vidéo demandée : {lien}")
    CACHE.mkdir(exist_ok=True)
    dernier = [0.0]

    def progression(d):
        # affiche l'avancement de la préparation (seulement la 1re fois pour chaque vidéo)
        if d.get("status") == "downloading" and time.time() - dernier[0] > 1:
            dernier[0] = time.time()
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            pc = f"{100 * d.get('downloaded_bytes', 0) / total:.0f} %" if total else ""
            evenements.put(("etat", f"📥 Préparation de la vidéo (1re fois seulement) {pc}"))

    try:
        import yt_dlp
        options = {
            "format": "bestaudio[abr<=70]/bestaudio/best",   # qualité « voix » : fichier léger
            "outtmpl": str(CACHE / "%(id)s.%(ext)s"),
            "quiet": True, "noprogress": True, "noplaylist": True,
            "progress_hooks": [progression],
        }
        evenements.put(("etat", "📺 Chargement de la vidéo…"))
        with yt_dlp.YoutubeDL(options) as ydl:
            info = ydl.extract_info(lien, download=True)   # ne retélécharge pas si déjà en cache
            fichier = Path(ydl.prepare_filename(info))
        journal(f"son prêt : {fichier.name} ({fichier.stat().st_size // 1_000_000} Mo), durée {info.get('duration')}")
    except Exception as err:
        journal(f"ERREUR yt-dlp : {err}")
        evenements.put(("etat", f"📺 Vidéo illisible (YouTube) : {str(err)[:120]}"))
        return
    if gen != generation:
        return
    cmd = ["ffplay", "-nodisp", "-autoexit", "-loglevel", "warning"]   # jouée une fois, jamais en boucle
    if volume != 100:
        cmd += ["-af", f"volume={volume / 100:.2f}"]   # volume propre à cette vidéo (vol=250 dans effets.txt)
    duree = info.get("duration") or 0
    # départ au hasard, mais assez tôt pour que la vidéo puisse jouer toute sa durée prévue
    debut = int(random.uniform(0, duree - minutes * 60)) if hasard and duree > minutes * 60 + 60 else 0
    if debut:
        cmd += ["-ss", str(debut)]
    journal(f"ffplay lancé à {debut} s")
    try:
        log = FICHIER_LOG.open("a", encoding="utf-8")
    except OSError:
        log = subprocess.DEVNULL
    with verrou:
        # trop de vidéos en même temps : la plus ancienne laisse sa place
        actives = sorted((v["debut"], l) for l, v in videos.items() if v["proc"].poll() is None)
        while len(actives) >= VIDEOS_MAX:
            _, vieux = actives.pop(0)
            videos.pop(vieux)["proc"].terminate()
        p = subprocess.Popen(cmd + [str(fichier)], creationflags=subprocess.CREATE_NO_WINDOW,
                             stdout=subprocess.DEVNULL, stderr=log)
        videos[lien] = {"proc": p, "fin": time.time() + minutes * 60, "debut": time.time()}
    time.sleep(3)
    if gen != generation:
        return
    if p.poll() is not None:
        journal(f"ffplay s'est arrêté tout de suite (code {p.returncode})")
        evenements.put(("etat", f"📺 Le lecteur s'est arrêté tout de suite (code {p.returncode}). "
                                 "Détails dans log-video.txt"))
    else:
        journal("ffplay en lecture")
        n = len(videos_actives())
        evenements.put(("etat", f"▶ Lecture lancée à {hms(debut)} dans la vidéo (sur {hms(duree)})"
                                 + (f" - {n} vidéos en même temps !" if n > 1 else " - si c'est silencieux, c'est normal 🤫")))


def verifier_videos():
    """Arrête les vidéos arrivées au bout de leur temps."""
    with verrou:
        for lien, v in list(videos.items()):
            if v["proc"].poll() is not None:
                videos.pop(lien)
            elif time.time() >= v["fin"]:
                v["proc"].terminate()
                videos.pop(lien)


def video_off():
    global generation
    with verrou:
        generation += 1
        for v in videos.values():
            if v["proc"].poll() is None:
                v["proc"].terminate()
        videos.clear()


# type -> (début(valeur), fin)   : restent jusqu'à la prochaine roue
TYPES_LONGS = {
    "gris":        (lambda v: filtre_on(GRIS), filtre_off),
    "negatif":     (lambda v: filtre_on(NEGATIF), filtre_off),
    "sepia":       (lambda v: filtre_on(SEPIA), filtre_off),
    "nocturne":    (lambda v: filtre_on(NOCTURNE), filtre_off),
    "cave":        (lambda v: filtre_on(CAVE), filtre_off),
    "daltonien":   (daltonien_on, filtre_off),
    "sature":      (lambda v: filtre_on(SATURE), filtre_off),
    "retourne":    (lambda v: orientation(2), lambda: orientation(0)),
    "hz":          (hz_on, hz_off),
    "clics":       (lambda v: user32.SwapMouseButton(True), lambda: user32.SwapMouseButton(False)),
    "commentateur": (commentateur_on, commentateur_off),
    "video":       (lambda v: video_on(v, True), video_off),
    "video_debut": (lambda v: video_on(v, False), video_off),
}
TYPES_COURTS = {"klaxon", "jumpscare", "message", "piege", "rien", "voix", "double", "relance", "combo", "temps",
                "rafale", "poison", "surenchere", "arcenciel", "surprise", "paupiere"}
SPECIAUX = {"double", "relance", "combo", "surenchere", "arcenciel"}   # relancent la roue : jamais tirés pendant un combo


FILTRES = {"gris", "negatif", "sepia", "nocturne", "cave", "daltonien", "sature"}


def tout_annuler(garder_video=False, garder=()):
    garder = set(garder)
    if garder & FILTRES:
        garder |= FILTRES            # les filtres se partagent le même réglage : on les garde tous
    for typ, (_, fin) in TYPES_LONGS.items():
        if (garder_video and typ.startswith("video")) or typ in garder:
            continue
        try:
            fin()
        except Exception:
            pass
    winsound.PlaySound(None, 0)


atexit.register(tout_annuler)

# ====================================================================== FICHIER D'EFFETS

EFFETS_PAR_DEFAUT = """\
# ============ LES EFFETS DE LA ROUE ============
# Une ligne par effet :   Nom affiché ; type ; valeur ; rareté
# (valeur et rareté sont facultatives)
# Le fichier est relu à chaque tour de roue : modifie, enregistre, c'est pris en compte.
# Mets un # devant une ligne pour la désactiver.
#
# Effets LONGS (restent jusqu'à la prochaine roue ou Ctrl+Alt+S) :
#   gris          noir et blanc, tous les écrans
#   negatif       couleurs inversées, tous les écrans
#   sepia         vieux film
#   nocturne      vision nocturne (tout en vert)
#   cave          écran très assombri
#   daltonien     un daltonisme au hasard (rouge, vert ou bleu/jaune) ; 1 fois sur 10 : version SHINY
#   sature        couleurs saturées à fond
#   retourne      écran principal à l'envers
#   clics         clic gauche et clic droit inversés (valeur « alterne » : ils s'inversent et se remettent
#                 toutes les 30 à 60 s, jusqu'à la prochaine roue)
#   hz            écran principal bridé en fréquence (valeur = Hz voulus, ex. 60 ;
#                 si ton écran ne la propose pas, la plus proche en dessous est prise)
#   commentateur  la voix lance une phrase toutes les 1 à 3 min (valeur = phrases séparées par | )
#   video         son d'une vidéo YouTube, à un moment au hasard (valeur = le lien)
#                 -> continue même si la roue est relancée (30 min, ou Ctrl+Alt+S)
#                 -> 2 vidéos différentes se superposent (3 max) ; la même vidéo est prolongée de 30 min
#   video_debut   pareil mais depuis le début (valeur = le lien)
#                 son trop faible ? ajoute ; vol=250  (en %, 100 = normal, jusqu'à 600)
#
# Effets COURTS (une seule fois) :
#   klaxon        un coup de klaxon
#   jumpscare     cri + la fenêtre de la roue clignote (valeur = durée en secondes)
#   message       le nom en géant dans la fenêtre de la roue (valeur = durée en secondes)
#   piege         rien... puis BOUM à un moment au hasard (valeur = attente max en secondes)
#   rien          sauvé !
#   voix          Windows lit UNE phrase à voix haute (valeur = phrases séparées par | )
#   double        X2 : la roue passe en OR, avec seulement les effets qui valent le coup en double :
#                 vidéo 60 min ; klaxon, jumpscare, piège, voix : 2 fois ; message 2 fois plus long ;
#                 daltonien : forcément SHINY
#   relance       relance gratuite : la roue repart toute seule
#   temps         ajoute du temps à la session en cours (valeur = minutes, ex. 15)
#   rafale        RAFALE : 5 ou 6 effets d'affilée (15 à 30 s chacun), parfois deux en même temps
#   surenchere    la roue repart avec seulement la rareté de l'effet d'avant ET au-dessus
#                 (si l'effet d'avant était commun : directement la roue rare)
#                 si elle retombe pendant la surenchère, la roue monte d'un cran (rare -> épique -> …)
#                 et sur la roue mythique : case CHAOS = roue du chaos, 2 min de CHAOS TOTAL
#   paupiere      PAUPIÈRES LOURDES : l'écran s'assombrit petit à petit jusqu'au noir puis se rouvre,
#                 de plus en plus souvent (toutes les 60 s environ au début, jusqu'à toutes les 15 s)
#   poison        CHOIX DU POISON : 2 effets (surtout petits) proposés, 10 s pour cliquer, sinon le pire
#
# VERSION MINI : ajoute « duree=30 » à un effet long pour qu'il s'arrête tout seul après 30 s
#   ex.  Flash noir et blanc ; gris ; duree=30 ; commun
#   combo         COMBO : la roue tourne 2 fois et les 2 effets se cumulent (jamais 2 filtres)
#
# RARETÉ (plus c'est rare, plus la part est petite sur la roue) :
#   commun (par défaut)   vert     x16
#   rare                  bleu     x8    ★ sur le contour
#   epique                violet   x4    ★★
#   legendaire            or       x2    ★★★
#   mythique              rouge    x1    ★★★★   (le plus rare)

Klaxon ; klaxon ; commun
Sauvé ; rien ; commun
Noir et blanc ; gris ; commun
Négatif ; negatif ; rare
Clics inversés ; clics ; rare
Son piège ; piege ; 120 ; rare
Jumpscare ; jumpscare ; 2 ; epique
Retourné ; retourne ; legendaire
# Vidéo piège ; video ; https://www.youtube.com/watch?v=COLLE_TON_LIEN ; epique
"""


def lire_effets():
    if not FICHIER_EFFETS.exists():
        FICHIER_EFFETS.write_text(EFFETS_PAR_DEFAUT, encoding="utf-8")
    effets, erreurs = [], []
    video_dispo = shutil.which("ffplay") is not None
    for n, ligne in enumerate(FICHIER_EFFETS.read_text(encoding="utf-8-sig").splitlines(), 1):
        ligne = ligne.strip()
        if not ligne or ligne.startswith("#"):
            continue
        morceaux = [m.strip() for m in ligne.split(";")]
        nom, typ = morceaux[0], (morceaux[1].lower() if len(morceaux) > 1 else "")
        valeur, rarete, volume, duree = "", "commun", 100, 0
        for m in morceaux[2:]:
            cle = m.lower().translate(SANS_ACCENT).replace(" ", "")
            vol = re.fullmatch(r"vol(?:ume)?=?(\d+)%?", cle)
            dur = re.fullmatch(r"duree=?(\d+)s?", cle)
            if cle in RARETES:
                rarete = cle
            elif vol:
                volume = max(10, min(600, int(vol.group(1))))
            elif dur:
                duree = max(3, int(dur.group(1)))     # version « mini » : l'effet s'arrête tout seul
            elif m:
                valeur = m
        if typ not in TYPES_LONGS and typ not in TYPES_COURTS:
            erreurs.append(f"ligne {n} : type « {typ} » inconnu")
            continue
        if typ.startswith("video") and (not video_dispo or "youtu" not in valeur):
            erreurs.append(f"ligne {n} : " + ("FFmpeg absent" if not video_dispo else "lien YouTube manquant"))
            continue
        effets.append({"nom": nom, "type": typ, "valeur": valeur, "rarete": rarete, "volume": volume,
                       "duree": duree})
    # perso.txt : « Nom ; vol=XXX » pour changer le volume d'un effet sur ce PC seulement
    if FICHIER_PERSO.exists():
        for ligne in FICHIER_PERSO.read_text(encoding="utf-8-sig").splitlines():
            if ";" not in ligne or ligne.strip().startswith("#"):
                continue
            nom, reglage = (x.strip() for x in ligne.split(";", 1))
            vol = re.fullmatch(r"vol(?:ume)?=?(\d+)%?", reglage.lower().replace(" ", ""))
            for e in effets:
                if vol and e["nom"].lower() == nom.lower():
                    e["volume"] = max(10, min(600, int(vol.group(1))))
    return alterner(effets), erreurs


def nombre(v, defaut):
    try:
        return max(0.0, float(v.replace(",", ".")))
    except (ValueError, AttributeError):
        return defaut


RARETES = {  # nom -> (poids, étoiles, couleur, texte affiché)
    "commun":     (16, 0, "#43b649", "COMMUN"),
    "rare":       (8, 1, "#3b6fd4", "RARE"),
    "epique":     (4, 2, "#8a4fd6", "ÉPIQUE"),
    "legendaire": (2, 3, "#f2b705", "LÉGENDAIRE"),
    "mythique":   (1, 4, "#e0393e", "MYTHIQUE"),     # la plus rare
}
# couleur des parts selon la rareté (plusieurs nuances pour distinguer deux parts voisines)
COULEUR_RARETE = {r: v[2] for r, v in RARETES.items()}


def couleurs_parts(effets):
    return [COULEUR_RARETE[e["rarete"]] for e in effets]


def alterner(effets):
    """Range les effets pour que deux raretés identiques ne se touchent pas (quand c'est possible)."""
    restants = {}
    for e in effets:
        restants.setdefault(e["rarete"], []).append(e)
    res = []
    while any(restants.values()):
        possibles = [r for r, l in restants.items() if l and (not res or r != res[-1]["rarete"])]
        if not possibles:
            possibles = [r for r, l in restants.items() if l]
        # la rareté qui a le plus d'effets restants passe en premier
        r = max(possibles, key=lambda r: len(restants[r]))
        res.append(restants[r].pop(0))
    # évite que la dernière part ait la même couleur que la première
    if len(res) > 2 and res[-1]["rarete"] == res[0]["rarete"]:
        for i in range(1, len(res) - 1):
            if res[i]["rarete"] != res[0]["rarete"] and res[i - 1]["rarete"] != res[-1]["rarete"] \
                    and res[i + 1]["rarete"] != res[-1]["rarete"]:
                res[i], res[-1] = res[-1], res[i]
                break
    return res


SANS_ACCENT = str.maketrans("éèêëÉÈ", "eeeeee")


ORDRE_RARETES = list(RARETES)   # commun, rare, epique, legendaire, mythique


def poids_de(e):
    return e.get("poids") or RARETES[e["rarete"]][0]


def angles(effets):
    """(début, étendue) en degrés de chaque part, proportionnels à la rareté."""
    total = sum(poids_de(e) for e in effets)
    res, a = [], 0.0
    for e in effets:
        ext = 360 * poids_de(e) / total
        res.append((a, ext))
        a += ext
    return res


# ====================================================================== DESSIN DE LA ROUE

def clair(hexa):
    r, g, b = (int(hexa[i:i + 2], 16) for i in (1, 3, 5))
    return (r * 299 + g * 587 + b * 114) / 1000 > 150


def etoile(d, x, y, r, couleur):
    """Petite étincelle à 4 branches."""
    i = r * 0.28
    d.polygon([(x, y - r), (x + i, y - i), (x + r, y), (x + i, y + i),
               (x, y + r), (x - i, y + i), (x - r, y), (x - i, y - i)], fill=couleur)


ORS = ["#f2b705", "#ffd54a", "#d99a00"]
# seuls effets présents sur la roue en or : ceux pour qui un x2 change vraiment quelque chose
X2_OK = {"klaxon", "jumpscare", "piege", "voix", "message", "video", "video_debut", "daltonien", "temps"}


def etiquette_x2(e):
    """Nom adapté sur la roue en or : ce que le x2 change vraiment."""
    t = e["type"]
    if t.startswith("video"):
        return f"{e['nom']} {VIDEO_MAX * 2} MIN"
    if t == "daltonien":
        return f"{e['nom']} SHINY"
    if t == "temps":
        return f"{e['nom']} X2"          # sur la roue en or, le daltonien est forcément shiny
    return f"{e['nom']} X2"


def dessiner_roue(effets, taille, dore=False, arcenciel=False):
    """Image de la roue (lissée), sans la flèche. dore=True : roue en or de la double peine."""
    k = 3
    S = taille * k
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = S / 2
    n = len(effets)
    parts = angles(effets)
    teintes = [ORS[i % 2 if len(effets) % 2 == 0 or i < len(effets) - 1 else 2] for i in range(len(effets))] \
        if dore else couleurs_parts(effets)
    if arcenciel:
        import colorsys
        teintes = ["#%02x%02x%02x" % tuple(int(c * 255) for c in colorsys.hsv_to_rgb(i / len(effets), 0.75, 0.95))
                   for i in range(len(effets))]
    # anneau extérieur sombre + fin liseré d'accent
    d.ellipse((0, 0, S - 1, S - 1), fill=THEME["contour"])
    anneau = 22 * k
    d.ellipse((anneau - 4 * k, anneau - 4 * k, S - anneau + 4 * k, S - anneau + 4 * k),
              fill="#ffd54a" if dore else THEME["accent"])
    d.ellipse((anneau, anneau, S - anneau, S - anneau), fill=SOMBRE)
    # parts
    r_int = c - anneau - 2 * k
    for i, (a0, ext) in enumerate(parts):
        d.pieslice((c - r_int, c - r_int, c + r_int, c + r_int), a0, a0 + ext,
                   fill=teintes[i])
    # traits de séparation fins
    for a0, _ in parts:
        a = math.radians(a0)
        d.line((c, c, c + math.cos(a) * r_int, c + math.sin(a) * r_int), fill=SOMBRE, width=3 * k)
    # textes, le long des rayons
    rr = r_int * 0.57
    for i, e in enumerate(effets):
        a0, ext = parts[i]
        # la taille du texte s'adapte à la largeur de la part
        largeur = 2 * rr * math.sin(math.radians(min(ext, 90) / 2))
        coul = teintes[i]
        encre = SOMBRE if clair(coul) else "white"
        if dore:
            # roue en or : le nom, et en dessous ce que change le x2
            nom, suffixe = e["nom"].upper(), etiquette_x2(e)[len(e["nom"]) + 1:].upper()
            taille_txt = int(max(9 * k, min(16 * k, largeur * 0.36)))
        else:
            nom, suffixe = e["nom"].upper(), ""
            taille_txt = int(max(9 * k, min(17 * k, largeur * 0.5)))
        f = police(taille_txt)
        f2 = police(int(taille_txt * 0.8))
        while f.getlength(nom) > r_int * 0.76 and len(nom) > 3:
            nom = nom[:-2] + "…"
        w = int(max(f.getlength(nom), f2.getlength(suffixe) if suffixe else 0)) + 8
        h = int(taille_txt * (2.4 if suffixe else 1.5))
        couche = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        cd = ImageDraw.Draw(couche)
        y_nom = h * (0.32 if suffixe else 0.5)
        if encre == "white":
            cd.text((4 + k, y_nom + k), nom, font=f, anchor="lm", fill=(0, 0, 0, 90))
        cd.text((4, y_nom), nom, font=f, anchor="lm", fill=encre)
        if suffixe:
            cd.text((4, h * 0.76), suffixe, font=f2, anchor="lm", fill="#8a1c00")
        a = a0 + ext / 2
        couche = couche.rotate(-a, expand=True, resample=Image.BICUBIC)
        x = c + math.cos(math.radians(a)) * rr - couche.width / 2
        y = c + math.sin(math.radians(a)) * rr - couche.height / 2
        img.alpha_composite(couche, (int(x), int(y)))
    # décorations du contour : graduations fines, points aux séparations, étoiles de rareté
    rm = c - anneau / 2 - 1.5 * k
    style = "classique" if (dore or arcenciel) else THEME.get("bord", "classique")
    if style != "classique":
        dessiner_bord(img, c, c - anneau + 4 * k, c, k, style)
        # le décor ne doit pas déborder sur les parts : on redessine le liseré d'accent par-dessus
        d.ellipse((anneau - 4 * k, anneau - 4 * k, S - anneau + 4 * k, S - anneau + 4 * k),
                  outline=THEME["accent"], width=int(3 * k))
    for j in range(72 if style == "classique" else 0):
        a = math.radians(j * 5)
        r1, r2 = rm - 2.5 * k, rm + 2.5 * k
        d.line((c + math.cos(a) * r1, c + math.sin(a) * r1, c + math.cos(a) * r2, c + math.sin(a) * r2),
               fill="#3a3f4d" if THEME["accent"] == OR else THEME["accent"], width=int(1.5 * k))
    for i, (a0, ext) in enumerate(parts):
        a = math.radians(a0)
        x, y = c + math.cos(a) * rm, c + math.sin(a) * rm
        d.ellipse((x - 3.2 * k, y - 3.2 * k, x + 3.2 * k, y + 3.2 * k), fill=CREME)
        _, nb, coul, _ = RARETES[effets[i]["rarete"]]
        ecart = 4.0
        for s_ in range(nb):
            a = math.radians(a0 + ext / 2 + (s_ - (nb - 1) / 2) * ecart)
            etoile(d, c + math.cos(a) * rm, c + math.sin(a) * rm, 5.5 * k, coul)
    # moyeu
    for r, coul in ((40 * k, SOMBRE), (36 * k, FOND2), (24 * k, "#f2b705" if dore else THEME["accent"])):
        d.ellipse((c - r, c - r, c + r, c + r), fill=coul)
    etoile(d, c, c, 13 * k, "white")
    return img.resize((taille, taille), Image.LANCZOS)


def eclat_flou(img, x, y, longueur, couleur=(255, 226, 120), etirement=None, force=1.0, angle=0):
    """Éclat lumineux doux : un cœur brillant + 4 rayons fins et flous, plus ou moins étirés."""
    from PIL import ImageFilter
    eh, ev = etirement or (random.uniform(0.6, 1.6), random.uniform(0.6, 1.6))
    taille = int(longueur * 2 * max(eh, ev, 1) + longueur)
    cc = taille / 2
    m = Image.new("L", (taille, taille), 0)
    d = ImageDraw.Draw(m)
    w = longueur * 0.07
    d.polygon([(cc - longueur * eh, cc), (cc, cc - w), (cc + longueur * eh, cc), (cc, cc + w)], fill=230)
    d.polygon([(cc, cc - longueur * ev), (cc + w, cc), (cc, cc + longueur * ev), (cc - w, cc)], fill=230)
    d.ellipse((cc - longueur * 0.38, cc - longueur * 0.38, cc + longueur * 0.38, cc + longueur * 0.38), fill=70)
    flou = m.filter(ImageFilter.GaussianBlur(longueur * 0.07))
    if force != 1.0:   # plus visible sur un fond clair
        flou = flou.point(lambda v: min(255, int(v * force)))
    coeur = Image.new("L", (taille, taille), 0)
    r = longueur * 0.13
    ImageDraw.Draw(coeur).ellipse((cc - r, cc - r, cc + r, cc + r), fill=255)
    flou = Image.composite(Image.new("L", flou.size, 255), flou, coeur.filter(ImageFilter.GaussianBlur(longueur * 0.06)))
    calque = Image.new("RGBA", (taille, taille), couleur + (0,))
    calque.putalpha(flou)
    blanc = Image.new("RGBA", (taille, taille), (255, 255, 250, 0))
    blanc.putalpha(coeur.filter(ImageFilter.GaussianBlur(longueur * 0.05)))
    calque.alpha_composite(blanc)
    if angle:
        calque = calque.rotate(angle, expand=True, resample=Image.BICUBIC)
    img.alpha_composite(calque, (int(x - calque.width / 2), int(y - calque.height / 2)))


def texture_holo(S, k, eclats=13):
    """Texture holographique (argent irisé, rayons, paillettes, éclats flous étirés en hauteur), S x S."""
    import colorsys
    from PIL import ImageFilter
    c = S / 2
    holo = Image.new("RGBA", (S, S), (205, 210, 222, 255))
    bande = Image.new("RGB", (360, 1))
    bande.putdata([tuple(int(x * 255) for x in colorsys.hsv_to_rgb((i * 2.3 % 360) / 360, 0.7, 1.0)) for i in range(360)])
    irise = bande.resize((S, S), Image.BILINEAR).rotate(35, resample=Image.BICUBIC).convert("RGBA")
    irise.putalpha(175)
    holo.alpha_composite(irise)
    reflet = Image.new("L", (S, S), 0)
    rfd = ImageDraw.Draw(reflet)
    for _ in range(3):
        x0 = random.uniform(-0.3, 1.0) * S
        large = random.uniform(0.04, 0.12) * S
        rfd.polygon([(x0, 0), (x0 + large, 0), (x0 + large - S * 0.7, S), (x0 - S * 0.7, S)], fill=random.randint(90, 150))
    brillance = Image.new("RGBA", (S, S), (255, 255, 255, 0))
    brillance.putalpha(reflet.filter(ImageFilter.GaussianBlur(14 * k)))
    holo.alpha_composite(brillance)
    cercle = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    cd = ImageDraw.Draw(cercle)
    for a in range(0, 360, 2):
        coul = tuple(int(x * 255) for x in colorsys.hsv_to_rgb(a / 360, 0.6, 1.0))
        cd.pieslice((0, 0, S, S), a, a + 2.5, fill=coul + (70,))
    holo.alpha_composite(cercle)
    rayons = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    rd = ImageDraw.Draw(rayons)
    a = 0.0
    while a < 360:
        large = random.uniform(0.6, 2.2)
        rd.pieslice((0, 0, S, S), a, a + large,
                    fill=(255, 255, 255, random.randint(25, 70)) if random.random() < 0.6 else (40, 30, 60, random.randint(10, 30)))
        a += large + random.uniform(0.4, 2.5)
    holo.alpha_composite(rayons.filter(ImageFilter.GaussianBlur(1.5 * k)))
    grain = Image.effect_noise((S // 3, S // 3), 90).resize((S, S), Image.NEAREST)
    grain = grain.point(lambda v: 255 if v > 232 else 0).filter(ImageFilter.GaussianBlur(0.8 * k))
    paillettes = Image.new("RGBA", (S, S), (255, 255, 255, 0))
    paillettes.putalpha(grain)
    holo.alpha_composite(paillettes)
    for _ in range(eclats):    # éclats flous, étirés surtout en hauteur
        ang = random.uniform(0, 2 * math.pi)
        dist = (c * 0.85) * math.sqrt(random.uniform(0.1, 0.85))
        # chaque éclat a sa propre orientation ; certains sont énormément étirés, d'autres presque ronds
        long_axe = random.choice([random.uniform(1.0, 1.5), random.uniform(1.5, 2.2), random.uniform(2.5, 3.8)])
        eclat_flou(holo, c + math.cos(ang) * dist, c + math.sin(ang) * dist, random.uniform(18, 40) * k,
                   random.choice([(255, 205, 60), (255, 220, 100), (255, 190, 40)]),
                   etirement=(random.uniform(0.4, 0.9), long_axe), force=1.6, angle=random.uniform(-40, 40))
    return holo


def dans_disque(calque, S, rayon):
    masque = Image.new("L", (S, S), 0)
    ImageDraw.Draw(masque).ellipse((S / 2 - rayon, S / 2 - rayon, S / 2 + rayon, S / 2 + rayon), fill=255)
    calque.putalpha(Image.composite(calque.getchannel("A"), Image.new("L", (S, S), 0), masque))
    return calque


def texte_radial(img, texte, a, rr, c, taille_txt, fill, stroke=None, stroke_w=0):
    f = police(taille_txt)
    w, h = int(f.getlength(texte)) + 10 + 2 * stroke_w, int(taille_txt * 1.5) + 2 * stroke_w
    couche = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(couche).text((5 + stroke_w, h / 2), texte, font=f, anchor="lm", fill=fill,
                                stroke_width=stroke_w, stroke_fill=stroke)
    couche = couche.rotate(-a, expand=True, resample=Image.BICUBIC)
    img.alpha_composite(couche, (int(c + math.cos(math.radians(a)) * rr - couche.width / 2),
                                 int(c + math.sin(math.radians(a)) * rr - couche.height / 2)))


def dessiner_roue_lave(liste, taille):
    """Roue du CHAOS : ambiance pesante, roche sombre et lave. La minuscule case SURPRISE est holographique."""
    from PIL import ImageFilter
    k = 3
    S = taille * k
    c = S / 2
    anneau = 22 * k
    r_int = c - anneau - 2 * k
    parts = angles(liste)
    # roche sombre avec lueur rouge au centre
    lave = Image.new("RGBA", (S, S), (14, 8, 8, 255))
    lueur = Image.new("L", (S, S), 0)
    ld = ImageDraw.Draw(lueur)
    for j in range(20):
        r = r_int * (1 - j * 0.045)
        ld.ellipse((c - r, c - r, c + r, c + r), fill=int(8 + j * 6))
    rouge = Image.new("RGBA", (S, S), (150, 25, 5, 0))
    rouge.putalpha(lueur.filter(ImageFilter.GaussianBlur(20 * k)))
    lave.alpha_composite(rouge)
    # fissures de lave (lignes brisées, lueur floue + cœur jaune)
    fissures = Image.new("L", (S, S), 0)
    coeurs = Image.new("L", (S, S), 0)
    fd, cdr = ImageDraw.Draw(fissures), ImageDraw.Draw(coeurs)
    for _ in range(16):
        ang = random.uniform(0, 2 * math.pi)
        x, y = c + math.cos(ang) * r_int * 0.22, c + math.sin(ang) * r_int * 0.22
        pts = [(x, y)]
        for _ in range(random.randint(5, 9)):
            ang += random.uniform(-0.5, 0.5)
            pas = random.uniform(0.07, 0.14) * r_int
            x, y = x + math.cos(ang) * pas, y + math.sin(ang) * pas
            pts.append((x, y))
            if random.random() < 0.25:     # petite branche
                b_ang = ang + random.choice((-1, 1)) * random.uniform(0.6, 1.1)
                fd.line([(x, y), (x + math.cos(b_ang) * pas, y + math.sin(b_ang) * pas)], fill=200, width=int(4 * k))
        fd.line(pts, fill=255, width=int(random.uniform(5, 9) * k), joint="curve")
        cdr.line(pts, fill=255, width=int(1.6 * k), joint="curve")
    orange = Image.new("RGBA", (S, S), (255, 90, 10, 0))
    orange.putalpha(fissures.filter(ImageFilter.GaussianBlur(4 * k)))
    lave.alpha_composite(orange)
    jaune = Image.new("RGBA", (S, S), (255, 210, 90, 0))
    jaune.putalpha(coeurs.filter(ImageFilter.GaussianBlur(0.8 * k)))
    lave.alpha_composite(jaune)
    # braises
    braises = Image.new("L", (S, S), 0)
    bd = ImageDraw.Draw(braises)
    for _ in range(90):
        ang = random.uniform(0, 2 * math.pi)
        dist = r_int * math.sqrt(random.uniform(0.05, 0.95))
        x, y, r = c + math.cos(ang) * dist, c + math.sin(ang) * dist, random.uniform(1, 3) * k
        bd.ellipse((x - r, y - r, x + r, y + r), fill=random.randint(120, 255))
    braise = Image.new("RGBA", (S, S), (255, 140, 40, 0))
    braise.putalpha(braises.filter(ImageFilter.GaussianBlur(1.2 * k)))
    lave.alpha_composite(braise)
    # assombrir les bords (vignette)
    vignette = Image.new("L", (S, S), 0)
    vd = ImageDraw.Draw(vignette)
    vd.ellipse((0, 0, S, S), fill=160)
    vd.ellipse((c - r_int * 0.78, c - r_int * 0.78, c + r_int * 0.78, c + r_int * 0.78), fill=0)
    noir = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    noir.putalpha(vignette.filter(ImageFilter.GaussianBlur(25 * k)))
    lave.alpha_composite(noir)

    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((0, 0, S - 1, S - 1), fill="#0a0606")
    d.ellipse((anneau - 4 * k, anneau - 4 * k, S - anneau + 4 * k, S - anneau + 4 * k), fill="#7a1a08")
    img.alpha_composite(dans_disque(lave, S, r_int))
    d = ImageDraw.Draw(img)
    for (a0, ext), e in zip(parts, liste):
        rad = math.radians(a0)
        d.line((c, c, c + math.cos(rad) * r_int, c + math.sin(rad) * r_int), fill=(0, 0, 0, 200), width=2 * k)
    gemme = None
    for (a0, ext), e in zip(parts, liste):
        if e["type"] == "surprise":
            # la case surprise : un éclat holographique au milieu des ténèbres
            holo = texture_holo(S, k, eclats=4)
            masque = Image.new("L", (S, S), 0)
            ImageDraw.Draw(masque).pieslice((c - r_int, c - r_int, c + r_int, c + r_int), a0, a0 + ext, fill=255)
            holo.putalpha(masque)
            # aura lumineuse autour du fil pour qu'on la repère dans le noir
            aura = Image.new("L", (S, S), 0)
            ImageDraw.Draw(aura).pieslice((c - r_int, c - r_int, c + r_int, c + r_int), a0 - 2, a0 + ext + 2, fill=200)
            halo = Image.new("RGBA", (S, S), (255, 230, 255, 0))
            halo.putalpha(dans_disque(Image.merge("RGBA", [aura] * 4), S, r_int).getchannel("A")
                          .filter(ImageFilter.GaussianBlur(6 * k)))
            img.alpha_composite(halo)
            img.alpha_composite(holo)
            d = ImageDraw.Draw(img)
            d.pieslice((c - r_int, c - r_int, c + r_int, c + r_int), a0, a0 + ext, outline="#ffffff", width=k)
            gemme = math.radians(a0 + ext / 2)     # gemme arc-en-ciel dessinée plus bas, sur le contour
            texte_radial(img, "?", a0 + ext / 2, r_int * 0.86, c, 14 * k, "white", (20, 4, 2), 2 * k)
        else:
            texte_radial(img, "CHAOS", a0 + ext / 2, r_int * 0.6, c, 19 * k, "#ff7a1a", (20, 4, 2), 2 * k)
    d = ImageDraw.Draw(img)
    rm = c - anneau / 2 - 1.5 * k
    for j in range(48):
        a = math.radians(j * 7.5)
        x, y = c + math.cos(a) * rm, c + math.sin(a) * rm
        t = (3.0 if j % 2 else 2.0) * k
        d.ellipse((x - t, y - t, x + t, y + t), fill="#ff5a1a" if j % 2 else "#5a1206")
    for r, coul in ((40 * k, "#050303"), (36 * k, "#7a1a08"), (24 * k, "#1a0805"), (9 * k, "#ff5a1a")):
        d.ellipse((c - r, c - r, c + r, c + r), fill=coul)
    if gemme is not None:
        import colorsys
        gx, gy = c + math.cos(gemme) * (c - anneau / 2 - 1.5 * k), c + math.sin(gemme) * (c - anneau / 2 - 1.5 * k)
        for i, rg in enumerate((9, 7, 5, 3)):
            col = tuple(int(v * 255) for v in colorsys.hsv_to_rgb(i * 0.22, 0.6, 1))
            d.ellipse((gx - rg * k, gy - rg * k, gx + rg * k, gy + rg * k), fill=col)
    return img.resize((taille, taille), Image.LANCZOS)


# montant, rareté, poids (le 500 € a une rareté de fou)
JACKPOT = [(50, "commun", 16), (75, "rare", 8), (100, "rare", 8), (150, "epique", 4), (200, "legendaire", 2),
           (250, "mythique", 1), (500, "mythique", 0.2)]


def dessiner_roue_jackpot(liste, taille):
    """Roue du JACKPOT : holographique façon carte rare, éclats dorés, montants en euros."""
    k = 3
    S = taille * k
    c = S / 2
    anneau = 22 * k
    r_int = c - anneau - 2 * k
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((0, 0, S - 1, S - 1), fill=FOND2)
    d.ellipse((anneau - 4 * k, anneau - 4 * k, S - anneau + 4 * k, S - anneau + 4 * k), fill="#ffd54a")
    img.alpha_composite(dans_disque(texture_holo(S, k), S, r_int))
    d = ImageDraw.Draw(img)
    parts = angles(liste)
    for (a0, ext), e in zip(parts, liste):
        rad = math.radians(a0)
        d.line((c, c, c + math.cos(rad) * r_int, c + math.sin(rad) * r_int), fill=(255, 255, 255, 200), width=2 * k)
    for (a0, ext), e in zip(parts, liste):
        texte_radial(img, e["nom"], a0 + ext / 2, r_int * 0.62, c, int(max(12, min(26, ext * 0.9))) * k,
                     "#111318", (255, 255, 255, 220), 2 * k)
    d = ImageDraw.Draw(img)
    rm = c - anneau / 2 - 1.5 * k
    for j in range(48):
        a = math.radians(j * 7.5)
        x, y = c + math.cos(a) * rm, c + math.sin(a) * rm
        t = (3.2 if j % 2 else 2.2) * k
        d.ellipse((x - t, y - t, x + t, y + t), fill="#ffe9a8" if j % 2 else "white")
    for r, coul in ((40 * k, SOMBRE), (36 * k, "#ffd54a"), (24 * k, "#fff3c4")):
        d.ellipse((c - r, c - r, c + r, c + r), fill=coul)
    d.text((c, c), "€", font=police(18 * k), anchor="mm", fill="#111318")
    return img.resize((taille, taille), Image.LANCZOS)


def dessiner_fleche():
    k = 3
    w, h = 44 * k, 60 * k
    img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    r = w / 2 - 3 * k
    cx, cy = w / 2, r + 3 * k
    # ombre
    d.ellipse((cx - r + 2 * k, cy - r + 4 * k, cx + r + 2 * k, cy + r + 4 * k), fill=(0, 0, 0, 90))
    # épingle : rond + pointe
    d.polygon([(cx - r * 0.72, cy + r * 0.62), (cx + r * 0.72, cy + r * 0.62), (cx, h - 3 * k)], fill=CREME)
    d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=CREME)
    d.polygon([(cx - r * 0.55, cy + r * 0.62), (cx + r * 0.55, cy + r * 0.62), (cx, h - 9 * k)], fill=THEME["accent"])
    d.ellipse((cx - r + 4 * k, cy - r + 4 * k, cx + r - 4 * k, cy + r - 4 * k), fill=THEME["accent"])
    d.ellipse((cx - 5 * k, cy - 5 * k, cx + 5 * k, cy + 5 * k), fill="white")
    return img.resize((w // k, h // k), Image.LANCZOS)


# ====================================================================== RACCOURCIS

evenements = queue.Queue()


# raccourcis clavier globaux (marchent même en jeu) : modifiables dans le menu ⚙, gardés dans reglages.txt
MOD_ALT, MOD_CTRL, MOD_SHIFT = 0x0001, 0x0002, 0x0004
RACCOURCIS_DEFAUT = {"roue": "Ctrl+Alt+R", "panique": "Ctrl+Alt+S"}
RACCOURCIS = dict(RACCOURCIS_DEFAUT)
FIL_RACCOURCIS = {"id": None}
WM_REENREGISTRER, WM_SUSPENDRE = 0x8001, 0x8002


def lire_raccourci(texte):
    """« Ctrl+Alt+R » -> (modificateurs, code de touche Windows), ou None si invalide."""
    mods, touche = 0, None
    for morceau in texte.split("+"):
        m = morceau.strip().lower()
        if m in ("ctrl", "control"):
            mods |= MOD_CTRL
        elif m == "alt":
            mods |= MOD_ALT
        elif m in ("maj", "shift"):
            mods |= MOD_SHIFT
        elif len(m) == 1 and m.isalnum():
            touche = ord(m.upper())
        elif m.startswith("f") and m[1:].isdigit() and 1 <= int(m[1:]) <= 12:
            touche = 0x6F + int(m[1:])
        else:
            return None
    # au moins Ctrl ou Alt : un raccourci ne doit jamais « voler » une touche normale du jeu
    if touche is None or not mods & (MOD_CTRL | MOD_ALT):
        return None
    return mods, touche


def ecouter_raccourcis():
    FIL_RACCOURCIS["id"] = ctypes.windll.kernel32.GetCurrentThreadId()

    def enregistrer():
        for i, action in enumerate(("roue", "panique"), start=1):
            user32.UnregisterHotKey(None, i)
            r = lire_raccourci(RACCOURCIS[action]) or lire_raccourci(RACCOURCIS_DEFAUT[action])
            if not user32.RegisterHotKey(None, i, r[0] | 0x4000, r[1]):     # 0x4000 : pas de répétition
                evenements.put(("etat", f"⌨ {RACCOURCIS[action]} est déjà utilisé par un autre programme : "
                                        "choisis-en un autre dans ⚙"))
    enregistrer()
    msg = wt.MSG()
    while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
        if msg.message == 0x0312:  # WM_HOTKEY
            evenements.put("roue" if msg.wParam == 1 else "panique")
        elif msg.message == WM_REENREGISTRER:
            enregistrer()
        elif msg.message == WM_SUSPENDRE:
            user32.UnregisterHotKey(None, 1)
            user32.UnregisterHotKey(None, 2)


def prevenir_fil_raccourcis(message):
    if FIL_RACCOURCIS["id"]:
        user32.PostThreadMessageW(FIL_RACCOURCIS["id"], message, 0, 0)


# ====================================================================== INTERFACE

class Appli:
    ROUE = 470

    def __init__(self):
        # si le programme avait été coupé brutalement : on remet tout d'aplomb
        tout_annuler()
        try:
            journal(f"écran principal : {mode_actuel().dmPelsWidth}x{mode_actuel().dmPelsHeight}, "
                    f"{mode_actuel().dmDisplayFrequency} Hz ; fréquences possibles : {frequences_dispo()}")
        except Exception:
            pass
        subprocess.run(["taskkill", "/f", "/im", "ffplay.exe"], capture_output=True,
                       creationflags=subprocess.CREATE_NO_WINDOW)
        self.root = tk.Tk()
        self.root.title("La Roue")
        self.root.configure(bg=FOND)
        self.root.resizable(False, False)
        try:
            self.root.geometry(FICHIER_FENETRE.read_text().strip())
        except (OSError, tk.TclError):
            pass
        self.en_cours = False
        self.minuteurs = []
        self.prochaine_surprise = None
        self.angle = 0.0

        self.titre = tk.Label(self.root, text="LA ROUE", bg=FOND, fg=CREME, font=("Bahnschrift SemiBold", 30))
        self.titre.pack(pady=(14, 4))                 # (les raccourcis sont dans le menu ⚙)
        self.chrono = tk.Label(self.root, text="", bg=FOND, fg="#ffd54a", font=("Bahnschrift SemiBold", 13))
        self.chrono.pack(pady=(0, 4))
        self.fin_session = None
        self.debut_session = None       # heure (corrigée) du début : temps total = maintenant - debut_session
        self.duree_base = 0             # durée choisie au départ (s)
        self.ajouts = 0                 # temps ajouté par +15 min, +30 min, +2 h… (s)

        t = self.ROUE
        self.canvas = tk.Canvas(self.root, width=t, height=t + 24, bg=FOND, highlightthickness=0)
        self.canvas.pack(padx=MARGE_ROUE)
        self.img_roue = None
        self.img_fond = None
        self.fond = None                  # image de fond (PIL, déjà assombrie) ou None = fond sobre
        self.id_fond = self.canvas.create_image(0, 0, anchor="nw")
        self.fond_fenetre = tk.Label(self.root, bd=0, bg=FOND)   # image de fond de toute la fenêtre
        self.source_fond = None
        self.photos_fond = {}
        self.signature_fond = None
        self.id_roue = self.canvas.create_image(t / 2, t / 2 + 24)
        self.img_fleche = ImageTk.PhotoImage(dessiner_fleche())
        self.id_fleche = self.canvas.create_image(t / 2, 32, image=self.img_fleche)
        self.id_flash = None

        self.resultat = tk.Label(self.root, text="Prête à tourner", bg=FOND, fg=CREME,
                                 font=("Bahnschrift SemiBold", 20))
        self.resultat.pack(pady=(10, 8))

        barre = tk.Label(self.root, bg=FOND)
        barre.pack(pady=(0, 6))
        self.bouton(barre, "LANCER", self.lancer, gros=True).pack(side="left", padx=6)
        self.bouton(barre, "Tout annuler", self.panique).pack(side="left", padx=6)

        # MODE TEST caché (Ctrl + Maj + F12 dans la fenêtre) : bouton Effets + forcer le résultat
        self.panneau_test = tk.Label(self.root, bg=FOND)
        ligne_force = tk.Label(self.panneau_test, bg=FOND)
        ligne_force.pack(side="left")
        self.bouton(self.panneau_test, "Effets", self.ouvrir_effets).pack(side="left", padx=(10, 0))
        tk.Label(ligne_force, text="Forcer l'effet :", bg=FOND, fg=CREME,
                 font=("Bahnschrift", 10, "bold")).pack(side="left", padx=(0, 6))
        self.force = tk.StringVar(value="Aucun (hasard)")
        self.menu_force = tk.OptionMenu(ligne_force, self.force, "Aucun (hasard)")
        self.menu_force.config(bg=FOND2, fg=CREME, activebackground="#272b36", activeforeground=CREME,
                               highlightthickness=0, bd=0, relief="flat", font=("Bahnschrift", 10),
                               width=22, cursor="hand2")
        self.menu_force["menu"].config(bg=FOND2, fg=CREME, activebackground=OR, font=("Bahnschrift", 10))
        self.menu_force.pack(side="left")
        self.force.trace_add("write", lambda *_: self.etat.config(
            text="" if self.force.get().startswith("Aucun") else f"🎯 La roue tombera sur « {self.force.get()} »"))

        self.surprise = tk.BooleanVar(value=False)
        ligne_surprise = tk.Label(self.root, bg=FOND)
        ligne_surprise.pack(pady=(4, 2))
        self.case_surprise = tk.Label(ligne_surprise, bg=FOND, fg=CREME, cursor="hand2",
                                      font=("Bahnschrift", 10, "bold"))
        self.case_surprise.pack(side="left")

        def cocher(_=None):
            self.surprise.set(not self.surprise.get())
            self.basculer_surprise()

        def montrer(*_):
            self.case_surprise.config(text=("☑" if self.surprise.get() else "☐")
                                      + f" Mode surprise ({SURPRISE_MIN} à {SURPRISE_MAX} min)")
        self.case_surprise.bind("<Button-1>", cocher)
        self.surprise.trace_add("write", montrer)
        montrer()
        tk.Label(ligne_surprise, text="   Session :", bg=FOND, fg=CREME,
                 font=("Bahnschrift", 10, "bold")).pack(side="left")
        self.duree_session = tk.StringVar(value="1 h")
        self.nb_roues = 0
        menu = self.menu_session = tk.OptionMenu(ligne_surprise, self.duree_session, *[n for n, _ in SESSIONS])
        menu.config(bg=FOND2, fg=CREME, activebackground="#272b36", activeforeground=CREME,
                    highlightthickness=0, bd=0, relief="flat", font=("Bahnschrift", 10), cursor="hand2")
        menu["menu"].config(bg=FOND2, fg=CREME, activebackground=OR, font=("Bahnschrift", 10))
        menu.pack(side="left", padx=(4, 0))
        reglages = tk.Label(self.root, text="⚙", bg=FOND, fg=DISCRET, cursor="hand2",
                            font=("Segoe UI Symbol", 18))
        reglages.place(relx=1.0, x=-12, y=8, anchor="ne")      # paramètres en haut à droite
        reglages.bind("<Enter>", lambda e: reglages.config(fg=CREME))
        reglages.bind("<Leave>", lambda e: reglages.config(fg=DISCRET))
        reglages.bind("<Button-1>", lambda e: self.menu_reglages(e))
        self.reglages = self.lire_reglages()
        THEME["bord"] = self.reglages.get("bord", "classique")
        self.fonds_partages = {}
        if self.reglages.get("code") and FICHIER_PACK.exists():
            self.fonds_partages = ouvrir_pack(self.reglages["code"]) or {}
        self.choisir_fond(self.reglages.get("fond", ""), sauver=False)
        self.bouton_reprendre = tk.Label(self.root, text="", bg=THEME["bouton"], fg="#ffd54a", cursor="hand2",
                                         font=("Bahnschrift SemiBold", 10), padx=12, pady=6)
        self.bouton_reprendre.bind("<Button-1>", lambda e: self.reprendre_session())
        self.bouton_reprendre.opaque = True
        try:
            morceaux = FICHIER_SURPRISE.read_text().split()
            fin = float(morceaux[1]) if len(morceaux) > 1 else 0
            if morceaux and morceaux[0] == "1" and (fin == 0 or fin > time.time()):
                self.surprise.set(True)
                self.fin_session = fin or None          # on reprend la session là où elle en était
                self.nb_roues = int(morceaux[2]) if len(morceaux) > 2 else 0
                self.debut_session = float(morceaux[3]) if len(morceaux) > 3 and float(morceaux[3]) else time.time()
                self.duree_base = float(morceaux[4]) if len(morceaux) > 4 else 0
                self.ajouts = float(morceaux[5]) if len(morceaux) > 5 else 0
                self.root.after(500, lambda: self.programmer_surprise())
        except (OSError, ValueError):
            pass
        self.etat = tk.Label(self.root, text="", bg=FOND, fg=DISCRET, font=("Bahnschrift", 9),
                             wraplength=480)
        self.etat.pack(pady=(0, 12))
        self.remplir_menu_session()
        self.root.bind("<Control-Shift-F12>", lambda e: self.basculer_mode_test())
        self.root.bind("<Configure>", self.plus_tard_habiller, add="+")   # fond d'image : suit la mise en page
        self.root.after(300, self.habiller)

        self.effets, erreurs = lire_effets()
        if erreurs:
            self.etat.config(text="effets.txt : " + " / ".join(erreurs[:3]))
        self.preparer_roue()

        self.root.protocol("WM_DELETE_WINDOW", self.fermer)
        for action in RACCOURCIS:
            if lire_raccourci(self.reglages.get(f"raccourci_{action}", "")):
                RACCOURCIS[action] = self.reglages[f"raccourci_{action}"]
        threading.Thread(target=ecouter_raccourcis, daemon=True).start()
        self.root.after(100, self.boucle)
        self.root.after(1500, self.surveiller_fichier)

    def bouton(self, parent, texte, action, gros=False):
        b = tk.Label(parent, text=texte, cursor="hand2",
                     bg=THEME["accent"] if gros else THEME["bouton"],
                     fg=(SOMBRE if clair(THEME["accent"]) else "white") if gros else CREME,
                     font=("Bahnschrift SemiBold", 15) if gros else ("Bahnschrift", 11, "bold"),
                     padx=26 if gros else 16, pady=9 if gros else 11)
        b.opaque = True                               # les boutons gardent leur couleur sur un fond d'image
        b.bind("<Button-1>", lambda e: action())
        def survol(actif):
            if self.source_fond is not None and getattr(b, "img_normal", None):
                b.config(image=b.img_survol if actif else b.img_normal)
            elif gros:
                b.config(bg=eclaircir(THEME["accent"]) if actif else THEME["accent"])
            else:
                b.config(bg=eclaircir(THEME["bouton"], 0.1) if actif else THEME["bouton"])
        b.bind("<Enter>", lambda e: survol(True))
        b.bind("<Leave>", lambda e: survol(False))
        if gros:
            self.boutons_accent = getattr(self, "boutons_accent", []) + [b]
        else:
            self.boutons_secondaires = getattr(self, "boutons_secondaires", []) + [b]
        return b

    # ---------------------------------------------------------------- roue
    def remplir_menu_force(self):
        menu = self.menu_force["menu"]
        menu.delete(0, "end")
        noms = ["Aucun (hasard)"] + [e["nom"] for e in self.effets]
        for nom in noms:
            menu.add_command(label=nom, command=lambda n=nom: self.force.set(n))
        if self.force.get() not in noms:
            self.force.set("Aucun (hasard)")

    def preparer_roue(self, dore=False, liste=None):
        if not dore and liste is None:
            self.remplir_menu_force()
        self.roue_doree = dore
        self.roue_speciale = liste is not None        # roue réduite (surenchère) : à redessiner ensuite
        roue = dessiner_roue(liste if liste is not None else (self.effets_or if dore else self.effets), self.ROUE, dore)
        self.base_rgba = roue                            # gardée pour poser la roue sur une image de fond
        self.base = Image.new("RGB", roue.size, FOND)   # image opaque : rotation et affichage plus rapides
        self.base.paste(roue, (0, 0), roue)
        if self.img_roue is None:
            self.img_roue = ImageTk.PhotoImage(self.base)  # une seule image Tk, réutilisée à chaque frame
            self.canvas.itemconfig(self.id_roue, image=self.img_roue)
        self.afficher()

    def afficher(self, rapide=False):
        filtre = Image.BILINEAR if rapide else Image.BICUBIC
        if self.fond is None:
            img = self.base.rotate(self.angle, resample=filtre, fillcolor=FOND)
        else:                                            # la roue tourne, le fond derrière reste immobile
            tournee = self.base_rgba.rotate(self.angle, resample=filtre)
            img = self.fond.crop((0, 24, self.ROUE, 24 + self.ROUE))
            img.paste(tournee, (0, 0), tournee)
        self.img_roue.paste(img)

    # ---------- fond d'écran de la roue (réglage propre à ce PC) ----------
    def menu_reglages(self, evenement):
        """Menu ⚙ (en haut à droite) : réglages propres à ce PC."""
        style = dict(tearoff=0, bg=FOND2, fg=CREME, activebackground=OR, activeforeground=FOND,
                     font=("Bahnschrift", 10))
        menu = tk.Menu(self.root, **style)
        fonds = tk.Menu(menu, **style)
        actuel = getattr(self, "nom_fond", "")
        fonds.add_command(label=("✔  " if not actuel else "     ") + "Sobre (par défaut)",
                          command=lambda: self.choisir_fond(""))
        if self.fonds_partages:
            fonds.add_separator()
            for nom in sorted(self.fonds_partages):
                chemin = f"partage/{nom}"
                fonds.add_command(label=("✔  " if chemin == actuel else "     ") + nom.rsplit(".", 1)[0],
                                  command=lambda c=chemin: self.choisir_fond(c))
        elif FICHIER_PACK.exists():
            fonds.add_separator()
            fonds.add_command(label="🔒  Débloquer les fonds (code secret)…", command=self.debloquer_fonds)
        if EST_AUTEUR:                                  # sur le PC de Quentin seulement
            DOSSIER_MES_FONDS.mkdir(exist_ok=True)
            images = sorted(f.name for f in DOSSIER_MES_FONDS.iterdir()
                            if f.suffix.lower() in FORMATS_FOND and not f.name.lower().startswith("gabarit"))
            fonds.add_separator()
            for nom in images:
                chemin = f"mes-fonds/{nom}"
                fonds.add_command(label=("✔  " if chemin == actuel else "     ") + nom.rsplit(".", 1)[0],
                                  command=lambda c=chemin: self.choisir_fond(c))
            fonds.add_separator()
            fonds.add_command(label="📦  Préparer les fonds partagés (chiffrés)…", command=self.preparer_pack)
        menu.add_cascade(label="🖼  Fond de la roue", menu=fonds)
        if self.fonds_partages and not EST_AUTEUR:
            menu.add_command(label="🔒  Changer de code…", command=self.debloquer_fonds)
        bords = tk.Menu(menu, **style)
        for cle, titre in BORDS:
            bords.add_command(label=("✔  " if cle == THEME["bord"] else "     ") + titre,
                              command=lambda c=cle: self.choisir_bord(c))
        menu.add_cascade(label="⭕  Bord de la roue", menu=bords)
        raccourcis = tk.Menu(menu, **style)
        for action, titre in (("roue", "Lancer la roue"), ("panique", "Tout annuler")):
            raccourcis.add_command(label=f"{titre} :  {RACCOURCIS[action]}   (changer…)",
                                   command=lambda a=action, t=titre: self.changer_raccourci(a, t))
        raccourcis.add_separator()
        raccourcis.add_command(label="Remettre Ctrl+Alt+R / Ctrl+Alt+S", command=self.raccourcis_par_defaut)
        menu.add_cascade(label="⌨  Raccourcis clavier", menu=raccourcis)
        menu.tk_popup(evenement.x_root, evenement.y_root)

    def raccourcis_par_defaut(self):
        for action, defaut in RACCOURCIS_DEFAUT.items():
            RACCOURCIS[action] = defaut
            self.sauver_reglage(f"raccourci_{action}", defaut)
        prevenir_fil_raccourcis(WM_REENREGISTRER)
        self.etat.config(text="⌨ Raccourcis remis : Ctrl+Alt+R lance la roue, Ctrl+Alt+S annule tout")

    def changer_raccourci(self, action, titre):
        """Petite fenêtre : on appuie sur la nouvelle combinaison (avec Ctrl ou Alt). Échap pour annuler."""
        prevenir_fil_raccourcis(WM_SUSPENDRE)       # sinon l'ancien raccourci se déclencherait pendant la saisie
        fen = tk.Toplevel(self.root)
        fen.title("Raccourci")
        fen.configure(bg=FOND)
        fen.resizable(False, False)
        fen.transient(self.root)
        tk.Label(fen, text=f"Nouveau raccourci pour « {titre} »", bg=FOND, fg=CREME,
                 font=("Bahnschrift SemiBold", 12)).pack(padx=24, pady=(18, 4))
        info = tk.Label(fen, text="Appuie sur la combinaison voulue (avec Ctrl ou Alt)\nÉchap pour annuler",
                        bg=FOND, fg=DISCRET, font=("Bahnschrift", 10), justify="center")
        info.pack(padx=24, pady=(0, 18))

        def fermer(_=None):
            prevenir_fil_raccourcis(WM_REENREGISTRER)
            fen.destroy()

        def touche(ev):
            if ev.keysym == "Escape":
                return fermer()
            if ev.keysym in ("Control_L", "Control_R", "Alt_L", "Alt_R", "Shift_L", "Shift_R", "Meta_L", "Meta_R"):
                return
            morceaux = []
            if ev.state & 0x4:
                morceaux.append("Ctrl")
            if ev.state & (0x20000 | 0x8):                # Alt (Windows : 0x20000)
                morceaux.append("Alt")
            if ev.state & 0x1:
                morceaux.append("Maj")
            nom = ev.keysym.upper() if len(ev.keysym) == 1 else ev.keysym
            texte = "+".join(morceaux + [nom])
            autre = "panique" if action == "roue" else "roue"
            if not lire_raccourci(texte):
                info.config(text=f"« {texte} » ne marche pas : il faut Ctrl ou Alt + une lettre, un chiffre ou F1-F12",
                            fg="#ff8a80")
                return
            if lire_raccourci(texte) == lire_raccourci(RACCOURCIS[autre]):
                info.config(text=f"« {texte} » sert déjà à l'autre action", fg="#ff8a80")
                return
            RACCOURCIS[action] = texte
            self.sauver_reglage(f"raccourci_{action}", texte)
            self.etat.config(text=f"⌨ {titre} : {texte}")
            fermer()

        fen.bind("<KeyPress>", touche)
        fen.protocol("WM_DELETE_WINDOW", fermer)
        fen.grab_set()
        fen.focus_force()

    def demander_code(self, titre, texte):
        from tkinter import simpledialog
        return simpledialog.askstring(titre, texte, show="•", parent=self.root)

    def debloquer_fonds(self):
        code = self.demander_code("Fonds de la roue", "Code secret pour débloquer les fonds :")
        if not code:
            return
        fonds = ouvrir_pack(code)
        if fonds is None:
            self.etat.config(text="🔒 Mauvais code : fonds toujours verrouillés")
            return
        self.fonds_partages = fonds
        self.sauver_reglage("code", code.strip())     # gardé sur ce PC : plus besoin de le retaper
        self.etat.config(text=f"🔓 {len(fonds)} fond{'s' if len(fonds) > 1 else ''} débloqué"
                              f"{'s' if len(fonds) > 1 else ''} ! Choisis-en un dans ⚙")

    def preparer_pack(self):
        images = sorted(f for f in DOSSIER_MES_FONDS.iterdir()
                        if f.suffix.lower() in FORMATS_FOND and not f.name.lower().startswith("gabarit"))
        if not images:
            self.etat.config(text="📦 Aucune image dans mes-fonds")
            return
        code = self.demander_code("Fonds partagés", f"{len(images)} image(s) à partager.\n"
                                                    "Code secret (à donner à tes potes) :")
        if not code or len(code.strip()) < 6:
            self.etat.config(text="📦 Annulé (le code doit faire au moins 6 caractères)")
            return
        creer_pack(code, images)
        self.fonds_partages = ouvrir_pack(code) or {}
        self.sauver_reglage("code", code.strip())
        self.etat.config(text=f"📦 {len(images)} fond(s) chiffré(s) dans fonds/fonds.pack - prêt à envoyer sur GitHub")

    # ---------- réglages de ce PC (reglages.txt : une ligne « clé=valeur » par réglage) ----------
    @staticmethod
    def lire_reglages():
        reglages = {}
        try:
            for ligne in FICHIER_REGLAGES.read_text(encoding="utf-8").splitlines():
                if "=" in ligne:
                    cle, valeur = ligne.split("=", 1)
                    reglages[cle.strip()] = valeur.strip()
        except OSError:
            pass
        return reglages

    def sauver_reglage(self, cle, valeur):
        self.reglages[cle] = str(valeur)
        try:
            FICHIER_REGLAGES.write_text("".join(f"{c}={v}\n" for c, v in self.reglages.items()), encoding="utf-8")
        except OSError:
            pass

    def choisir_bord(self, cle):
        THEME["bord"] = cle
        self.sauver_reglage("bord", cle)
        if getattr(self, "base", None) is not None and not self.en_cours:
            self.preparer_roue(dore=getattr(self, "roue_doree", False))

    @staticmethod
    def mesurer_cercle_vide(img):
        """Cercle noir dessiné dans l'image pour la roue : (centre x, centre y, rayon) en pixels de l'image,
        ajusté précisément sur son bord (moindres carrés). None si l'image n'a pas de cercle vide au centre."""
        from PIL import ImageFilter
        p = img.convert("L").resize((img.width // 2, img.height // 2)).filter(ImageFilter.GaussianBlur(1))
        W, H = p.size
        if p.getpixel((W // 2, H // 2)) > 30:
            return None
        pts = []
        for i in range(72):
            a = i * 2 * math.pi / 72
            r = 10
            while True:
                x, y = W / 2 + math.cos(a) * r, H / 2 + math.sin(a) * r
                if not (0 <= x < W and 0 <= y < H):
                    break
                if p.getpixel((int(x), int(y))) > 25:
                    pts.append((x * 2, y * 2))
                    break
                r += 1
        if len(pts) < 24:
            return None
        n = len(pts)
        mx, my = sum(x for x, _ in pts) / n, sum(y for _, y in pts) / n
        u = [x - mx for x, _ in pts]
        v = [y - my for _, y in pts]
        suu, svv, suv = sum(a * a for a in u), sum(b * b for b in v), sum(a * b for a, b in zip(u, v))
        suuu, svvv = sum(a ** 3 for a in u), sum(b ** 3 for b in v)
        suvv, svuu = sum(a * b * b for a, b in zip(u, v)), sum(b * a * a for a, b in zip(u, v))
        det = suu * svv - suv ** 2
        if not det:
            return None
        uc = (0.5 * (suuu + suvv) * svv - 0.5 * (svvv + svuu) * suv) / det
        vc = (0.5 * (svvv + svuu) * suu - 0.5 * (suuu + suvv) * suv) / det
        return mx + uc, my + vc, math.sqrt(uc * uc + vc * vc + (suu + svv) / n)

    def composer_fond(self, L, H, centre):
        """L'image remplit la fenêtre. Si elle a un cercle noir prévu pour la roue, ce cercle est mis exactement à la
        taille et à la place de la roue, quelle que soit la hauteur de la fenêtre ; s'il manque un bout d'image sur
        un bord, il est prolongé en flou (les bords de ces images sont sombres : ça ne se voit pas)."""
        from PIL import ImageFilter
        src = self.source_fond
        couvrir = max(L / src.width, H / src.height)
        if not self.rayon_vide:
            w, h = round(src.width * couvrir), round(src.height * couvrir)
            x0 = int(min(max(w / 2 - centre[0], 0), w - L))
            y0 = int(min(max(h / 2 - centre[1], 0), h - H))
            return src.resize((w, h), Image.LANCZOS).crop((x0, y0, x0 + L, y0 + H))
        cx_img, cy_img, r = self.rayon_vide
        e = (self.ROUE / 2 + 1) / r
        w, h = round(src.width * e), round(src.height * e)
        x0, y0 = round(centre[0] - cx_img * e), round(centre[1] - cy_img * e)   # position exacte de l'image
        # fond de secours : la même image, couvrante, très floue et assombrie
        flou = ImageOps.fit(src, (max(1, L // 8), max(1, H // 8)), Image.BILINEAR).filter(ImageFilter.GaussianBlur(4))
        fond = ImageEnhance.Brightness(flou.resize((L, H), Image.BICUBIC)).enhance(0.6)
        image = src.resize((w, h), Image.LANCZOS)
        masque = Image.new("L", (w, h), 255)
        marge = 40
        manque = (x0 > 0, y0 > 0, x0 + w < L, y0 + h < H)      # bords de l'image visibles dans la fenêtre
        if any(manque):
            masque = Appli.fondu_cotes(masque, marge, manque)
        fond.paste(image, (x0, y0), masque)
        return fond

    @staticmethod
    def couleurs_du_fond(img):
        """Couleur d'accent (la plus vive de l'image) et contour sombre teinté, pour habiller la roue."""
        import colorsys
        pixels = list(img.convert("RGB").resize((64, 64)).getdata())
        hsv = [(colorsys.rgb_to_hsv(*(v / 255 for v in p)), p) for p in pixels]
        vifs = sorted((h for h in hsv if h[0][1] > 0.35 and h[0][2] > 0.4), key=lambda h: -h[0][1] * h[0][2])
        if len(vifs) > len(pixels) * 0.02:
            choix = [p for _, p in vifs[:max(8, len(vifs) // 8)]]
        else:                                         # image presque en noir et blanc : accent argenté
            choix = [p for _, p in sorted(hsv, key=lambda h: -h[0][2])[:len(pixels) // 20]]
        moy = [sum(p[i] for p in choix) / len(choix) for i in range(3)]
        h, sat, v = colorsys.rgb_to_hsv(*(x / 255 for x in moy))
        accent = colorsys.hsv_to_rgb(h, min(1, sat * 1.15), max(0.85, v))
        contour = colorsys.hsv_to_rgb(h, min(0.5, sat * 0.6), 0.16)
        hexa = lambda c: "#%02x%02x%02x" % tuple(int(x * 255) for x in c)
        # 2e couleur : la teinte vive la plus présente, assez éloignée de la 1re (ex. Valorant : orange + turquoise)
        accent2 = accent
        if len(vifs) > len(pixels) * 0.02:
            cases = [0.0] * 12
            for (hh, ss, vv), _ in vifs:
                cases[int(hh * 12) % 12] += ss * vv
            principale = int(h * 12) % 12
            loin = [i for i in range(12) if min(abs(i - principale), 12 - abs(i - principale)) >= 3]
            meilleure = max(loin, key=lambda i: cases[i]) if loin else None
            if meilleure is not None and cases[meilleure] > sum(cases) * 0.12:
                sel = [p for (hh, _, _), p in vifs if int(hh * 12) % 12 == meilleure]
                m2 = [sum(p[i] for p in sel) / len(sel) for i in range(3)]
                h2, s2, v2 = colorsys.rgb_to_hsv(*(x / 255 for x in m2))
                accent2 = colorsys.hsv_to_rgb(h2, min(1, s2 * 1.15), max(0.85, v2))
        return hexa(accent), hexa(contour), hexa(accent2)

    def choisir_fond(self, nom, sauver=True):
        """Image de fond de TOUTE la fenêtre ; la roue, la flèche et le bouton LANCER prennent ses couleurs."""
        self.source_fond, self.nom_fond, self.rayon_vide = None, "", None
        if nom:
            chemin = DOSSIER / nom if "/" in nom else DOSSIER_MES_FONDS / nom
            try:
                if nom.startswith("partage/"):
                    import io
                    img = Image.open(io.BytesIO(self.fonds_partages[nom[8:]])).convert("RGB")
                else:
                    img = Image.open(chemin).convert("RGB")      # (GIF : première image)
                moyenne = sum(img.convert("L").resize((32, 32)).getdata()) / 1024
                # on n'assombrit que les images claires : une image déjà sombre reste telle quelle
                self.source_fond = ImageEnhance.Brightness(img).enhance(min(1.0, max(0.55, 70 / max(moyenne, 1))))
                self.nom_fond = nom
                THEME["accent"], THEME["contour"], THEME["accent2"] = self.couleurs_du_fond(self.source_fond)
                self.rayon_vide = self.mesurer_cercle_vide(self.source_fond)
            except (OSError, ValueError, KeyError):
                if sauver:
                    self.etat.config(text=f"🖼 Impossible d'ouvrir l'image « {nom} »")
        if self.source_fond is None:
            THEME["accent"], THEME["contour"], THEME["accent2"] = OR, FOND2, OR
        if sauver:
            self.sauver_reglage("fond", self.nom_fond)
        # couleurs : flèche, bouton LANCER, roue
        self.img_fleche = ImageTk.PhotoImage(dessiner_fleche())
        self.canvas.itemconfig(self.id_fleche, image=self.img_fleche)
        for b in getattr(self, "boutons_accent", []):
            b.config(bg=THEME["accent"], fg=SOMBRE if clair(THEME["accent"]) else "white")
        # autres boutons : sombres, légèrement teintés de la couleur du fond, avec un fin liseré
        avec_fond = self.source_fond is not None
        THEME["bouton"] = "#%02x%02x%02x" % melanger(melanger(THEME["contour"], "#000000", 0.25), THEME["accent"], 0.12) \
            if avec_fond else FOND2
        liseré = dict(highlightthickness=1, highlightbackground=THEME["accent"], highlightcolor=THEME["accent"]) \
            if avec_fond else dict(highlightthickness=0)
        for b in getattr(self, "boutons_secondaires", []) + [getattr(self, "bouton_reprendre", None)]:
            if b is not None:
                b.config(bg=THEME["bouton"], **liseré)
        self.menu_session.config(bg=THEME["bouton"], activebackground=eclaircir(THEME["bouton"], 0.1), **liseré)
        if getattr(self, "base", None) is not None and not self.en_cours:
            self.preparer_roue(dore=getattr(self, "roue_doree", False))
        self.signature_fond = None
        self.habiller()

    def widgets_a_habiller(self, parent=None):
        for w in (parent or self.root).winfo_children():
            if w in (self.canvas, self.fond_fenetre) or isinstance(w, (tk.Toplevel, tk.Menu, tk.Menubutton)) \
                    or getattr(w, "opaque", False) or not w.winfo_ismapped():
                continue
            yield w
            yield from self.widgets_a_habiller(w)

    @staticmethod
    def fondu_cotes(masque, marge, cotes):
        """Comme fondu_bords, mais seulement sur les côtés demandés (gauche, haut, droite, bas)."""
        w, h = masque.size
        rampe = Image.new("L", (w, h), 255)
        d = ImageDraw.Draw(rampe)
        g, hh, dr, b = cotes
        for i in range(marge):
            v = int(255 * (i + 1) / marge)
            if g:
                d.line([(i, 0), (i, h)], fill=v)
            if dr:
                d.line([(w - 1 - i, 0), (w - 1 - i, h)], fill=v)
        if hh or b:
            rampe2 = Image.new("L", (w, h), 255)
            d2 = ImageDraw.Draw(rampe2)
            for i in range(marge):
                v = int(255 * (i + 1) / marge)
                if hh:
                    d2.line([(0, i), (w, i)], fill=v)
                if b:
                    d2.line([(0, h - 1 - i), (w, h - 1 - i)], fill=v)
            rampe = ImageChops.multiply(rampe, rampe2)
        return ImageChops.multiply(masque, rampe)

    @staticmethod
    def fondu_bords(masque, marge):
        """Masque ramené à zéro sur les bords : un effet ne se coupe jamais net au bord de sa zone."""
        w, h = masque.size
        bords = Image.new("L", (w, h), 0)
        d = ImageDraw.Draw(bords)
        for i in range(marge):
            d.rectangle((i, i, w - 1 - i, h - 1 - i), outline=int(255 * (i + 1) / marge))
        d.rectangle((marge, marge, w - 1 - marge, h - 1 - marge), fill=255)
        return ImageChops.multiply(masque, bords)

    @staticmethod
    def vitre(img, couleur, force, bord):
        """Bouton en verre : le fond derrière, teinté de la couleur, coins arrondis et liseré fin."""
        w, h = img.size
        teinte = Image.new("RGB", (w, h), melanger(couleur, couleur, 0))
        forme = Image.new("L", (w, h), 0)
        ImageDraw.Draw(forme).rounded_rectangle((0, 0, w - 1, h - 1), radius=6, fill=int(255 * force))
        out = Image.composite(teinte, img.convert("RGB"), forme)
        ImageDraw.Draw(out).rounded_rectangle((0, 0, w - 1, h - 1), radius=6, outline=melanger(bord, bord, 0), width=1)
        return out

    @staticmethod
    def halo_sombre(img, force=0.55):
        """Assombrit doucement le milieu (là où est le texte), sans bord visible : le texte ressort."""
        from PIL import ImageFilter
        w, h = img.size
        masque = Image.new("L", (w, h), 0)
        ImageDraw.Draw(masque).ellipse((w * 0.12, h * 0.05, w * 0.88, h * 0.95), fill=int(255 * force))
        masque = masque.filter(ImageFilter.GaussianBlur(max(4, h / 3)))
        masque = Appli.fondu_bords(masque, max(3, min(w, h) // 4))
        return Image.composite(Image.new("RGB", (w, h), (0, 0, 0)), img, masque)

    @staticmethod
    def dessiner_titre(img):
        """« LA ROUE » stylisé sur l'image : dégradé de la couleur du fond, contour sombre, légère lueur."""
        from PIL import ImageFilter
        w, h = img.size
        f = police(46)
        texte = "LA ROUE"
        masque = Image.new("L", (w, h), 0)
        ImageDraw.Draw(masque).text((w / 2, h / 2), texte, font=f, anchor="mm", fill=255)
        lueur = Appli.fondu_bords(masque.filter(ImageFilter.GaussianBlur(9)).point(lambda v: int(v * 0.8)), 16)
        fond = img.convert("RGB")
        fond = Image.composite(Image.new("RGB", (w, h), melanger(THEME["accent"], "#000000", 0.2)), fond, lueur)
        contour = Image.new("L", (w, h), 0)
        ImageDraw.Draw(contour).text((w / 2, h / 2), texte, font=f, anchor="mm", fill=255,
                                     stroke_width=3, stroke_fill=255)
        fond = Image.composite(Image.new("RGB", (w, h), (8, 8, 12)), fond, contour)
        haut, bas = melanger(THEME["accent"], "#ffffff", 0.7), melanger(THEME["accent2"], "#ffffff", 0.1)
        degrade = Image.new("RGB", (w, h))
        dd = ImageDraw.Draw(degrade)
        for y in range(h):
            dd.line([(0, y), (w, y)], fill=melanger(haut, bas, y / max(1, h - 1)))
        return Image.composite(degrade, fond, masque)

    def habiller(self, *_):
        """Pose le morceau d'image qui se trouve derrière chaque texte : la fenêtre entière a l'image en fond."""
        if not hasattr(self, "etat"):                  # fenêtre pas encore construite : on le fera juste après
            return
        if self.source_fond is None:
            for w in (self.chrono, self.resultat, self.etat, self.titre):
                if getattr(w, "taille_zone", None):
                    w.taille_zone = None
                    padx, pady = getattr(w, "pad_origine", (1, 1))
                    w.config(image="", padx=padx, pady=pady, bg=FOND)
            if self.titre.cget("text") != "LA ROUE":
                self.titre.config(text="LA ROUE")
            for b in getattr(self, "boutons_accent", []) + getattr(self, "boutons_secondaires", []) \
                    + [self.bouton_reprendre]:
                if getattr(b, "img_normal", None):
                    b.img_normal = b.img_survol = None
                    padx, pady = getattr(b, "pad_origine", (16, 11))
                    b.config(image="", padx=padx, pady=pady, bg=THEME["accent"] if b in getattr(self, "boutons_accent", []) else THEME["bouton"])
            if self.photos_fond:
                for w in list(self.photos_fond):
                    if isinstance(w, str) or getattr(w, "opaque", False):    # les boutons sont remis à part
                        continue
                    try:
                        w.config(image="", bg=FOND)
                    except tk.TclError:
                        pass
                self.photos_fond.clear()
                self.fond_fenetre.place_forget()
                self.canvas.itemconfig(self.id_fond, image="")
                self.fond = None
                if getattr(self, "base", None) is not None:
                    self.afficher()
            return
        self.root.update_idletasks()
        L = self.root.winfo_width()
        # textes qui changent (compteur, résultat, message) : une zone fixe de toute la largeur, sans cadre visible
        import tkinter.font as tkfont
        for w in (self.chrono, self.resultat, self.etat):
            if not hasattr(w, "pad_origine"):
                w.pad_origine = (w.cget("padx"), w.cget("pady"))
            texte = w.cget("text") or " "
            f = tkfont.Font(font=w.cget("font"))
            lignes = 0
            wrap = int(float(w.cget("wraplength") or 0))
            for morceau in texte.split("\n"):
                lignes += 1 + (int(f.measure(morceau) // wrap) if wrap else 0)
            haut = lignes * f.metrics("linespace") + 6 if w.cget("text") else 2
            taille = (L - 30, haut)
            if getattr(w, "taille_zone", None) != taille:
                w.taille_zone = taille
                w.zone_vide = tk.PhotoImage(width=taille[0], height=taille[1])
                w.config(image=w.zone_vide, compound="center", padx=0, pady=0, bd=0, highlightthickness=0)
        if getattr(self.titre, "taille_zone", None) is None:
            self.titre.taille_zone = (460, 80)
            self.titre.zone_vide = tk.PhotoImage(width=460, height=80)
            self.titre.config(image=self.titre.zone_vide, text="", padx=0, pady=0, bd=0, highlightthickness=0)
        self.root.update_idletasks()
        widgets = list(self.widgets_a_habiller())
        for w in widgets:                              # pas de bordure : la taille reste stable
            if isinstance(w, tk.Label) and (int(float(w.cget("bd"))) or int(float(w.cget("highlightthickness")))):
                w.config(bd=0, highlightthickness=0)
        self.root.update_idletasks()
        rx, ry = self.root.winfo_rootx(), self.root.winfo_rooty()
        L, H = self.root.winfo_width(), self.root.winfo_height()
        geo = lambda w: (w.winfo_rootx() - rx, w.winfo_rooty() - ry, w.winfo_width(), w.winfo_height())
        boutons = [b for b in getattr(self, "boutons_accent", []) + getattr(self, "boutons_secondaires", [])
                   + [self.bouton_reprendre] if b.winfo_ismapped()]
        signature = (L, H, self.nom_fond, THEME["accent"],
                     tuple((str(w), geo(w)) for w in widgets + boutons + [self.canvas]))
        if signature == self.signature_fond:
            return
        self.signature_fond = signature
        cx, cy, cw, ch = geo(self.canvas)
        cle = (L, H, cx, cy, self.nom_fond)
        if getattr(self, "cache_fond", (None,))[0] != cle:     # on ne recompose l'image que si la fenêtre a bougé
            self.cache_fond = (cle, self.composer_fond(L, H, (cx + self.ROUE / 2, cy + 24 + self.ROUE / 2)))
        complet = self.cache_fond[1]
        photos = {"fenetre": ImageTk.PhotoImage(complet)}
        self.fond_fenetre.config(image=photos["fenetre"])
        self.fond_fenetre.place(x=0, y=0, relwidth=1, relheight=1)
        self.fond_fenetre.lower()
        for w in widgets:
            x, y, lw, lh = geo(w)
            if isinstance(w, tk.Checkbutton):          # case à cocher : simple couleur moyenne derrière
                moy = complet.crop((x, y, x + lw, y + lh)).resize((1, 1), Image.BOX).getpixel((0, 0))
                w.config(bg="#%02x%02x%02x" % moy, activebackground="#%02x%02x%02x" % moy, highlightthickness=0)
                photos[w] = None
                continue
            px, py = int(float(w.cget("padx"))), int(float(w.cget("pady")))
            box = (x + px, y + py, x + lw - px, y + lh - py)
            if box[2] - box[0] < 1 or box[3] - box[1] < 1:
                continue
            morceau = complet.crop(box)
            if w is self.titre:
                morceau = self.dessiner_titre(morceau)
            elif w in (self.chrono, self.resultat, self.etat) and w.cget("text"):
                morceau = self.halo_sombre(morceau)
            moy = "#%02x%02x%02x" % morceau.resize((1, 1), Image.BOX).getpixel((0, 0))
            photos[w] = ImageTk.PhotoImage(morceau)
            w.config(image=photos[w], compound="center", bg=moy)    # le bord éventuel se fond dans l'image
        # boutons « en verre » : l'image du fond derrière, teintée, avec un fin liseré (aucun cadre opaque)
        for b in boutons:
            x, y, lw, lh = geo(b)
            if not hasattr(b, "pad_origine"):
                b.pad_origine = (b.cget("padx"), b.cget("pady"))
            px, py = int(float(b.cget("padx"))), int(float(b.cget("pady")))
            lw, lh = lw - 2 * px, lh - 2 * py              # le verre prend tout le bouton : plus de marge opaque
            x, y = x + px, y + py
            if px or py:
                x, y, lw, lh = x - px, y - py, lw + 2 * px, lh + 2 * py
            morceau = complet.crop((x, y, x + lw, y + lh))
            gros = b in getattr(self, "boutons_accent", [])
            couleur = THEME["accent"] if gros else melanger(THEME["contour"], "#000000", 0.35)
            bord = eclaircir(THEME["accent"], 0.3) if gros else THEME["accent2"]
            b.img_normal = ImageTk.PhotoImage(self.vitre(morceau, couleur, 0.72 if gros else 0.62, bord))
            b.img_survol = ImageTk.PhotoImage(self.vitre(morceau, eclaircir(couleur, 0.15) if gros else
                                                          melanger(couleur, THEME["accent2"], 0.25),
                                                          0.85 if gros else 0.75, bord))
            b.config(image=b.img_normal, compound="center", bd=0, highlightthickness=0, padx=0, pady=0,
                     bg="#%02x%02x%02x" % melanger(couleur, "#000000", 0.2))
            photos[b] = b.img_normal
        cx, cy, cw, ch = geo(self.canvas)
        self.fond = complet.crop((cx, cy, cx + cw, cy + ch))
        self.img_fond = ImageTk.PhotoImage(self.fond)
        self.canvas.itemconfig(self.id_fond, image=self.img_fond)
        self.photos_fond = photos
        # les widgets posés dans une ligne (menu Session…) se redessinent par-dessus l'image de leur ligne
        for w in self.root.winfo_children():
            for enfant in w.winfo_children() if not isinstance(w, (tk.Toplevel, tk.Menu)) else []:
                try:
                    enfant.config(bg=enfant.cget("bg"))
                except tk.TclError:
                    pass
        if getattr(self, "base", None) is not None and not self.en_cours:
            self.afficher()

    def plus_tard_habiller(self, _=None):
        """La mise en page a changé (texte plus long, bouton qui apparaît…) : on recolle le fond, sans s'emballer."""
        if self.source_fond is None:
            return
        if getattr(self, "attente_habiller", None):
            self.root.after_cancel(self.attente_habiller)
        self.attente_habiller = self.root.after(120, self.habiller)

    def surveiller_fichier(self):
        """Redessine la roue dès que effets.txt est enregistré."""
        try:
            m = FICHIER_EFFETS.stat().st_mtime
            if getattr(self, "mtime", None) not in (None, m) and not self.en_cours:
                self.effets, erreurs = lire_effets()
                if len(self.effets) >= 2:
                    self.preparer_roue()
                self.etat.config(text="effets.txt : " + " / ".join(erreurs[:3]) if erreurs
                                 else "Effets mis à jour ✔")
            self.mtime = m
        except OSError:
            pass
        self.root.after(1500, self.surveiller_fichier)

    def lancer(self, interne=False):
        """interne=True : relance automatique (relance gratuite, surenchère, X2, chaos…) — ne compte pas comme une roue."""
        if self.en_cours:
            return
        effets, erreurs = lire_effets()
        if len(effets) < 2:
            self.etat.config(text="Il faut au moins 2 effets valides dans effets.txt.")
            return
        dore = getattr(self, "mode_or", False)
        arc = getattr(self, "mode_arc", False)
        combo = getattr(self, "combo_restant", 0) > 0
        if combo:
            self.combo_restant -= 1      # combo : on garde l'effet déjà tombé
        elif not dore:
            # les effets x2 survivent à une roue de plus
            survie = getattr(self, "survie", {})
            garder = {t for t, n in survie.items() if n > 0}
            self.survie = {t: n - 1 for t, n in survie.items() if n > 1}
            self.panique(silencieux=True, garder_video=True, garder=garder)
        if effets != self.effets:
            self.effets = effets
            if not dore:
                self.preparer_roue()
        if dore:
            # roue en or : tous les effets sauf double peine / relance, en version x2
            self.effets_or = [e for e in effets if e["type"] in X2_OK] or [{"nom": "Sauvé", "type": "rien",
                                                                             "valeur": "", "rarete": "commun"}]
            self.preparer_roue(dore=True)
        min_rang = getattr(self, "min_rang", 0)
        self.min_rang = 0
        liste = self.effets_or if dore else effets
        jackpot = getattr(self, "mode_jackpot", False)
        if jackpot:
            liste = [{"nom": f"{montant} €", "type": "jackpot", "valeur": str(montant), "rarete": r, "poids": w}
                     for montant, r, w in JACKPOT]
            self.roue_speciale = True
            roue = dessiner_roue_jackpot(liste, self.ROUE)
            self.base_rgba = roue
            self.base = Image.new("RGB", roue.size, FOND)
            self.base.paste(roue, (0, 0), roue)
            arc = True          # même mise en scène : longue, tremblante
        elif arc:
            # roue arc-en-ciel : tous les vrais effets, aux couleurs de l'arc-en-ciel
            # 8 cases CHAOS + une minuscule case SURPRISE (≈ 0,8 %)… sauf si la chaîne vient d'un effet forcé
            liste = [{"nom": "CHAOS", "type": "arcenciel", "valeur": "", "rarete": "commun"}] * 8
            if not getattr(self, "triche", False):
                liste = liste + [{"nom": "Surprise !", "type": "surprise", "valeur": "", "rarete": "mythique", "poids": 1}]
            self.roue_speciale = True
            roue = dessiner_roue_lave(liste, self.ROUE)
            self.base_rgba = roue
            self.base = Image.new("RGB", roue.size, FOND)
            self.base.paste(roue, (0, 0), roue)
        elif min_rang and not dore:
            # surenchère : seulement la rareté de l'effet précédent et au-dessus…
            reduite = [e for e in effets if ORDRE_RARETES.index(e["rarete"]) >= min_rang and e["type"] != "surenchere"]
            # …plus une Surenchère, un cran plus rare que la roue : si elle retombe, la roue monte encore
            modele = next((e for e in effets if e["type"] == "surenchere"), None)
            if modele and min_rang < len(ORDRE_RARETES) - 1:
                reduite.append({**modele, "rarete": ORDRE_RARETES[min_rang]})   # même rareté que la roue
            elif modele:   # roue mythique : la case ultime
                reduite.append({**modele, "nom": "Chaos", "type": "arcenciel", "rarete": "mythique"})
            if reduite:
                liste = alterner(reduite)
                self.preparer_roue(liste=liste)
        elif not dore and (getattr(self, "roue_doree", False) or getattr(self, "roue_speciale", False)):
            self.preparer_roue()    # retour à la roue normale (sans écraser la roue en or qu'on vient de dessiner)
        self.liste_tour = liste
        if self.surprise.get() and not interne:
            self.nb_roues += 1
            self.sauver_surprise()
        self.en_cours = True
        self.etat.config(text="effets.txt : " + " / ".join(erreurs[:3]) if erreurs else "")
        self.resultat.config(text="💶 ROUE DU JACKPOT 💶" if jackpot else "🔥 ROUE DU CHAOS 🔥" if arc else "✨ ROUE EN OR : tout est x2 ✨" if dore else
                             (f"🔗 COMBO {3 - self.combo_restant - 1}/2…" if combo else
                              (f"⬆ SURENCHÈRE : {RARETES[ORDRE_RARETES[min_rang]][3].lower()} ou mieux…" if min_rang
                               else "La roue tourne…")),
                             fg="#ffd54a" if dore else (RARETES[ORDRE_RARETES[min_rang]][2] if min_rang else CREME))
        n = len(liste)
        poids = [poids_de(e) for e in liste]
        if combo:
            # pas d'effet spécial, pas deux fois le même, et jamais deux filtres de couleur
            deja = getattr(self, "combo_tires", [])
            poids = [0 if e["type"] in SPECIAUX or e["nom"] in [d["nom"] for d in deja]
                     or (e["type"] in FILTRES and any(d["type"] in FILTRES for d in deja)) else w
                     for e, w in zip(liste, poids)]
            if not any(poids):
                poids = [1 if e["type"] not in SPECIAUX else 0 for e in liste] or [1] * n
        self.choix = random.choices(range(n), weights=poids)[0]
        forces = [i for i, e in enumerate(liste) if e["nom"] == self.force.get()]
        normale = not (dore or combo or arc or jackpot or min_rang or getattr(self, "niveau_surenchere", None) is not None)
        if forces and normale:
            self.choix = forces[0]  # mode test : effet forcé (seulement sur la roue normale)
            self.triche = True      # tout ce qui découle d'un forçage ne pourra jamais mener à la Surprise
        a0, ext = angles(liste)[self.choix]
        # point d'arrêt n'importe où dans la part (comme une vraie roue) : parfois à un cheveu du voisin
        marge = min(0.03, 0.6 / max(ext, 1))     # juste assez pour que la flèche ne tombe pas pile sur la ligne
        cible = a0 + ext * random.uniform(marge, 1 - marge) - 270
        self.depart = self.angle
        self.total = (cible - self.depart) % 360 + 360 * (14 if arc else 7 if dore else 5)
        self.t0 = time.time()
        self.duree = 11 if arc else 4.6 if dore else 3.75    # la roue du chaos prend son temps…
        jouer_son("roue")
        self.animer()

    def animer(self):
        debut_frame = time.perf_counter()
        p = min(1.0, (time.time() - self.t0) / self.duree)
        arc = getattr(self, "mode_arc", False) or getattr(self, "mode_jackpot", False)
        self.angle = (self.depart + self.total * (1 - (1 - p) ** (5 if arc else 3))) % 360
        self.afficher(rapide=p < 1)
        if arc:   # la roue du chaos tremble de plus en plus fort vers la fin
            t = self.ROUE
            amp = 0 if p >= 1 else 1.5 + 7 * p ** 2
            self.canvas.coords(self.id_roue, t / 2 + random.uniform(-amp, amp), t / 2 + 24 + random.uniform(-amp, amp))
        if p < 1:
            # vise ~120 images/s : on n'attend que le temps restant après le dessin
            ecoule = (time.perf_counter() - debut_frame) * 1000
            self.root.after(max(1, int(8 - ecoule)), self.animer)
        else:
            if getattr(self, "mode_jackpot", False):
                self.resultat.config(text=f"💶 {self.liste_tour[self.choix]['nom']} 💶", fg="#ffd54a")
            elif getattr(self, "mode_arc", False):
                if self.liste_tour[self.choix]["type"] == "surprise":
                    self.resultat.config(text="🎁 SURPRISE ! 🎁", fg="#ffd54a")
                else:
                    self.resultat.config(text="🔥 CHAOS TOTAL 🔥", fg="#ff7a1a")
            elif getattr(self, "mode_or", False):
                e = self.effets_or[self.choix]
                self.resultat.config(text=f"➜ {etiquette_x2(e)} !", fg="#ffd54a")
            else:
                e = self.liste_tour[self.choix]
                _, _, coul, texte = RARETES[e["rarete"]]
                self.resultat.config(text=f"➜ {e['nom']}" + ("" if e["rarete"] == "commun" else f"  ·  {texte} !"),
                                     fg=coul)
            self.root.after(600, self.appliquer)

    def appliquer(self):
        self.en_cours = False
        if getattr(self, "mode_jackpot", False):
            self.mode_jackpot = False
            self.en_cours = False
            self.gagner_jackpot(int(self.liste_tour[self.choix]["valeur"]))
            return
        if getattr(self, "mode_arc", False):
            self.mode_arc = False
            self.en_cours = False
            self.niveau_surenchere = None
            if self.liste_tour[self.choix]["type"] == "surprise":
                self.surprise_ultime()
            else:
                self.chaos()
            return
        x2 = getattr(self, "mode_or", False)
        self.mode_or = False
        e = (self.effets_or if x2 else getattr(self, "liste_tour", self.effets))[self.choix]
        typ, val = e["type"], e["valeur"]
        precedent = getattr(self, "dernier_rang", 0)
        if typ != "surenchere":
            self.niveau_surenchere = None          # la chaîne de surenchères s'arrête
        if typ not in SPECIAUX:
            self.triche = False                    # chaîne terminée : le prochain tour repart « propre »
        if typ not in SPECIAUX and typ != "poison":
            self.dernier_rang = ORDRE_RARETES.index(e["rarete"])   # pour une future surenchère
        try:
            if typ.startswith("video"):
                video_on(val, typ == "video", VIDEO_MAX * (2 if x2 else 1), e.get("volume", 100))
                if x2:
                    self.etat.config(text=f"📺 Vidéo x2 : {VIDEO_MAX * 2} minutes !")
            elif typ == "daltonien" and x2:
                info = daltonien_on(val, shiny=True)
                self.etat.config(text=f"{info} - jusqu'à la prochaine roue")
                self.resultat.config(text=f"➜ {e['nom']} ✨ SHINY GARANTI ✨", fg="#ffd54a")
            elif typ in TYPES_LONGS and e.get("duree") and not x2:
                # version mini : s'arrête toute seule au bout de quelques secondes
                info = TYPES_LONGS[typ][0](val)
                self.plus_tard(e["duree"] * 1000, lambda f=TYPES_LONGS[typ][1]: (f(), self.etat.config(text="Effet terminé.")))
                detail = f"{info} - " if isinstance(info, str) and not info.startswith("✨") else ""
                self.etat.config(text=f"⏱ {detail}pendant {e['duree']} s")
                if isinstance(info, str) and info.startswith("✨"):
                    self.resultat.config(text=f"➜ {e['nom']} ✨ SHINY ✨", fg="#ffd54a")
            elif typ == "clics" and val.lower().startswith("altern") and not x2:
                self.clics_alternes()
            elif typ in TYPES_LONGS:
                info = TYPES_LONGS[typ][0](val)
                if x2:
                    self.survie = {**getattr(self, "survie", {}), typ: 1}
                    self.etat.config(text="✨ x2 : l'effet dure pendant 2 roues !")
                elif isinstance(info, str):
                    self.etat.config(text=f"{info} - jusqu'à la prochaine roue")
                    if info.startswith("✨"):
                        self.resultat.config(text=f"➜ {e['nom']} ✨ SHINY ✨", fg="#ffd54a")
                    elif typ == "daltonien":     # ex. « ➜ Daltonien (Tritanopie) · RARE ! »
                        court = info.split(":")[0].strip()
                        self.resultat.config(text=self.resultat.cget("text").replace(
                            f"➜ {e['nom']}", f"➜ {e['nom']} ({court})", 1))
                else:
                    self.etat.config(text="Actif jusqu'à la prochaine roue")
            elif typ == "klaxon":
                jouer_son("klaxon")
                if x2:
                    self.plus_tard(1900, lambda: jouer_son("klaxon"))
            elif typ == "jumpscare":
                jouer_son("cri")
                self.flash("BOUH !", nombre(val, 2))
                if x2:  # le 2e arrive quand on ne s'y attend plus
                    self.plus_tard(random.uniform(8, 25) * 1000,
                                   lambda: (jouer_son("cri"), self.flash("ENCORE !", nombre(val, 2))))
            elif typ == "message":
                self.flash(e["nom"] + (" X2" if x2 else ""), nombre(val, 3) * (2 if x2 else 1))
            elif typ == "voix":
                phrase = parler(val)
                self.etat.config(text=f"🗣 « {phrase} »")
                if x2:
                    self.plus_tard(4500, lambda: self.etat.config(text=f"🗣 « {parler(val)} »"))
            elif typ == "double":
                self.mode_or = True
                self.etat.config(text="✨ X2 : la roue passe en or !")
                self.plus_tard(1800, lambda: self.lancer(interne=True))
            elif typ == "rafale":
                self.rafale()
            elif typ == "paupiere":
                self.paupieres_lourdes()
            elif typ == "poison":
                self.choix_du_poison()
            elif typ == "temps":
                self.ajouter_temps(nombre(val, 15) * (2 if x2 else 1))
            elif typ == "arcenciel":
                self.mode_arc = True
                self.etat.config(text="🔥🔥🔥 SURENCHÈRE ULTIME : LA ROUE DU CHAOS ! 🔥🔥🔥")
                self.plus_tard(2000, lambda: self.lancer(interne=True))
            elif typ == "surenchere":
                chaine = getattr(self, "niveau_surenchere", None)
                # 1re surenchère : rareté de l'effet d'avant ; si elle retombe pendant la surenchère : un cran au-dessus
                # (un effet commun avant ? on part directement sur la roue rare)
                niveau = max(precedent, 1) if chaine is None else min(chaine + 1, len(ORDRE_RARETES) - 1)
                self.niveau_surenchere = niveau
                self.min_rang = niveau
                cran = RARETES[ORDRE_RARETES[niveau]][3].lower()
                if chaine is not None:
                    self.etat.config(text=f"⬆⬆ ENCORE UNE SURENCHÈRE ! La roue monte : {cran} ou mieux !")
                elif niveau:
                    self.etat.config(text=f"⬆ SURENCHÈRE : la roue repart, {cran} ou mieux !")
                self.plus_tard(1600, lambda: self.lancer(interne=True))
            elif typ == "relance":
                self.etat.config(text="🔄 Relance gratuite !")
                self.plus_tard(1500, lambda: self.lancer(interne=True))
            elif typ == "combo":
                self.combo_restant = 2
                self.combo_tires = []
                self.etat.config(text="🔗 COMBO : deux effets d'un coup !")
                self.plus_tard(1600, lambda: self.lancer(interne=True))
            elif typ == "piege":
                self.etat.config(text="… 🤫")
                attente = max(3.0, nombre(val, 120))
                for _ in range(2 if x2 else 1):
                    self.plus_tard(random.uniform(2, attente) * 1000,
                                   lambda: (jouer_son("cri"), self.flash("BOUM", 1.2)))
        except Exception as err:
            self.etat.config(text=f"{e['nom']} indisponible : {err}")
        if getattr(self, "combo_restant", 0) > 0 and typ != "combo":
            self.combo_tires = getattr(self, "combo_tires", []) + [e]
            self.plus_tard(1500, lambda: self.lancer(interne=True))   # 2e effet du combo
        elif self.surprise.get() and typ not in SPECIAUX:
            self.programmer_surprise(discret=True)

    # ---------------------------------------------------------------- choix du poison
    POIDS_POISON = {"commun": 16, "rare": 8, "epique": 2, "legendaire": 0.5, "mythique": 0}  # surtout des petits
    ORDRE = ["commun", "rare", "epique", "legendaire", "mythique"]

    def choix_du_poison(self, secondes=10):
        """2 effets proposés : on clique sur celui qu'on préfère subir, sinon le pire tombe."""
        exclus = SPECIAUX | {"poison", "rafale"}
        candidats = [e for e in self.effets if e["type"] not in exclus]
        poids = [self.POIDS_POISON.get(e["rarete"], 0) for e in candidats]
        if sum(1 for w in poids if w) < 2:
            return
        a = random.choices(candidats, weights=poids)[0]
        reste = [(e, w) for e, w in zip(candidats, poids) if e is not a and w]
        b = random.choices([e for e, _ in reste], weights=[w for _, w in reste])[0]
        self.poison = (a, b)
        t = self.ROUE
        c = self.canvas
        self.id_poison = [c.create_rectangle(0, 0, t, t + 24, fill=SOMBRE, stipple="gray75", outline="")]
        self.id_poison.append(c.create_text(t / 2, 70, text="☠ CHOIX DU POISON ☠", fill=CREME,
                                            font=("Bahnschrift SemiBold", 22)))
        self.id_poison.append(c.create_text(t / 2, 105, text="Clique sur l'effet que tu préfères subir",
                                            fill=DISCRET, font=("Bahnschrift", 12)))
        self.boutons_poison = []
        for i, e in enumerate((a, b)):
            coul = RARETES[e["rarete"]][2]
            bouton = tk.Label(c, text=f"{e['nom']}\n{RARETES[e['rarete']][3]}", bg=coul,
                              fg=SOMBRE if clair(coul) else "white", font=("Bahnschrift SemiBold", 15),
                              width=14, height=3, cursor="hand2")
            bouton.bind("<Button-1>", lambda _e, e=e: self.poison_choisi(e))
            self.boutons_poison.append(bouton)
            self.id_poison.append(c.create_window(t / 2 + (-1 if i == 0 else 1) * 105, t / 2 + 20, window=bouton))
        self.id_compte = c.create_text(t / 2, t - 40, text="", fill="#ffd54a", font=("Bahnschrift SemiBold", 18))
        self.id_poison.append(self.id_compte)
        self.root.lift()
        self.compte_poison(secondes)

    def compte_poison(self, reste):
        if not getattr(self, "poison", None):
            return
        if reste <= 0:
            a, b = self.poison
            pire = max((a, b), key=lambda e: (self.ORDRE.index(e["rarete"]), random.random()))
            self.etat.config(text="⏰ Trop tard : la roue choisit le pire !")
            self.poison_choisi(pire)
            return
        self.canvas.itemconfig(self.id_compte, text=f"{reste} s… sinon c'est le pire 😈")
        self.plus_tard(1000, lambda: self.compte_poison(reste - 1))

    def fermer_poison(self):
        for i in getattr(self, "id_poison", []):
            self.canvas.delete(i)
        for b in getattr(self, "boutons_poison", []):
            b.destroy()
        self.id_poison, self.boutons_poison, self.poison = [], [], None

    def poison_choisi(self, e):
        if not getattr(self, "poison", None):
            return
        self.fermer_poison()
        self.mode_or = False
        self.liste_tour = self.effets
        self.choix = self.effets.index(e)
        _, _, coul, texte = RARETES[e["rarete"]]
        self.resultat.config(text=f"☠ {e['nom']}" + ("" if e["rarete"] == "commun" else f"  ·  {texte} !"), fg=coul)
        self.appliquer()

    def surprise_ultime(self):
        """Case SURPRISE de la roue du chaos : on évite le chaos… et la roue du jackpot se lance."""
        self.etat.config(text="🎁🎁🎁 SURPRISE ! Tu évites le chaos… et ce n'est pas tout ! 🎁🎁🎁")
        self.mode_jackpot = True
        self.plus_tard(3000, lambda: self.lancer(interne=True))

    def gagner_jackpot(self, montant):
        """Le gros lot : Quentin offre la somme. On la note dans un fichier, comme preuve."""
        self.resultat.config(text=f"💶 JACKPOT : {montant} € ! 💶", fg="#ffd54a")
        self.etat.config(text=f"🏆 Quentin t'offre {montant} € ! Fais une capture d'écran 📸")
        quand = time.strftime("%d/%m/%Y à %H:%M:%S")
        try:
            with (DOSSIER / "JACKPOT.txt").open("a", encoding="utf-8") as f:
                f.write(f"{quand} : JACKPOT de {montant} € gagné sur le PC « {os.environ.get('COMPUTERNAME', '?')} »\n")
        except OSError:
            pass
        journal(f"JACKPOT {montant} €")
        if self.surprise.get():
            self.programmer_surprise(discret=True)

    # ---------------------------------------------------------------- chaos (roue arc-en-ciel)
    def chaos(self, duree=120):
        """2 minutes où tout s'active et se désactive au hasard, en restant lisible (un seul filtre à la fois)."""
        filtres = ([("Noir et blanc", GRIS), ("Négatif", NEGATIF), ("Sépia", SEPIA), ("Vision nocturne", NOCTURNE),
                    ("Mode cave", CAVE), ("Saturé", SATURE)] + DALTONISMES + SHINY)
        phrases = " | ".join(e["valeur"] for e in self.effets if e["type"] in ("voix", "commentateur") and e["valeur"])
        liens = [e for e in self.effets if e["type"].startswith("video")]
        etat = {"retourne": False, "clics": False}
        fin = time.time() + duree
        self.prochaine_surprise = None     # pas de roue surprise pendant le chaos (reprogrammée à la fin)

        def action():
            choix = random.choices(["filtre", "sans_filtre", "retourne", "clics", "voix", "video"],
                                   weights=[5, 1, 2, 2, 2, 1 if liens else 0])[0]
            if choix == "filtre":
                nom, m = random.choice(filtres)
                filtre_off()
                filtre_on(m)
                return f"🎨 {nom.split(':')[0].strip()}"
            if choix == "sans_filtre":
                filtre_off()
                return "🎨 couleurs normales… pour l'instant"
            if choix == "retourne":
                etat["retourne"] = not etat["retourne"]
                orientation(2 if etat["retourne"] else 0)
                return "🙃 écran retourné" if etat["retourne"] else "🙂 écran remis"
            if choix == "clics":
                etat["clics"] = not etat["clics"]
                user32.SwapMouseButton(etat["clics"])
                return "🖱 clics inversés" if etat["clics"] else "🖱 clics normaux"
            if choix == "voix":
                return f"🗣 « {parler(phrases)} »"
            e = random.choice(liens)
            video_on(e["valeur"], True, 3, e.get("volume", 100))
            return f"📺 {e['nom']}"

        def tic():
            reste = fin - time.time()
            if reste <= 0:
                tout_annuler()
                self.resultat.config(text="🔥 Tu as survécu au chaos !", fg="#ff7a1a")
                self.etat.config(text="Tout est revenu à la normale. Respect.")
                if self.surprise.get():
                    self.programmer_surprise(discret=True)
                return
            faits = [action() for _ in range(random.choice((1, 1, 2)))]
            self.resultat.config(text=f"🔥 CHAOS TOTAL 🔥  {int(reste) // 60}:{int(reste) % 60:02d}", fg="#ff7a1a")
            self.etat.config(text="  ·  ".join(faits))
            self.plus_tard(random.uniform(3, 6) * 1000, tic)

        tic()

    # ---------------------------------------------------------------- paupières lourdes
    def clics_alternes(self, etat=True):
        """Clics inversés qui se remettent / s'inversent toutes les 30 à 60 s : impossible de s'habituer."""
        user32.SwapMouseButton(etat)
        self.etat.config(text="🖱 Clics INVERSÉS… pour l'instant" if etat else "🖱 Clics normaux… pour l'instant")
        self.plus_tard(random.uniform(30, 60) * 1000, lambda: self.clics_alternes(not etat))

    def paupieres_lourdes(self):
        """Jusqu'à la prochaine roue : l'écran s'assombrit petit à petit (les yeux se ferment), reste fermé un instant,
        puis se rouvre. De plus en plus souvent : 1re fois après 20 à 40 s, puis toutes les 60 s environ, -12 % à chaque
        fois, jamais moins de 15 s."""
        etat = {"intervalle": 60.0}

        def niveau(lum):
            try:
                couleurs(produit(filtre_actuel, matrice_ligne((lum, 0, 0), (0, lum, 0), (0, 0, lum))))
            except RuntimeError:
                pass

        def fermer(etape=0, total=None):
            total = total or random.randint(18, 30)          # 18 à 30 étapes de 60 ms : 1 à 2 s pour se fermer
            lum = 1 - (etape / total) ** 1.6 * 0.96
            niveau(lum)
            if etape < total:
                self.plus_tard(60, lambda: fermer(etape + 1, total))
            else:
                self.plus_tard(random.uniform(0.4, 0.9) * 1000, lambda: ouvrir(0))

        def ouvrir(etape):
            niveau(0.04 + 0.96 * min(1, etape / 5))         # on rouvre vite (5 étapes)
            if etape < 5:
                self.plus_tard(50, lambda: ouvrir(etape + 1))
            else:
                etat["intervalle"] = max(15.0, etat["intervalle"] * 0.88)
                self.plus_tard(etat["intervalle"] * random.uniform(0.8, 1.2) * 1000, fermer)

        self.etat.config(text="😴 Paupières lourdes… jusqu'à la prochaine roue")
        self.plus_tard(random.uniform(20, 40) * 1000, fermer)

    def rafale(self, nombre_effets=None):
        """RAFALE : 5 ou 6 effets à la suite (15 à 30 s chacun), parfois deux en même temps."""
        nombre_effets = nombre_effets or random.choice((5, 6))
        filtres = [("Noir et blanc", GRIS), ("Négatif", NEGATIF), ("Saturé", SATURE), ("Vision nocturne", NOCTURNE),
                   ("Mode cave", CAVE)] + [(n.split(":")[0].strip(), m) for n, m in DALTONISMES]
        phrases = " | ".join(e["valeur"] for e in self.effets if e["type"] in ("voix", "commentateur") and e["valeur"])
        debut = 0.0
        for i in range(nombre_effets):
            duree = random.uniform(15, 30)

            def un_effet(i=i, duree=duree):
                tout_annuler(garder_video=True)            # on enlève l'effet précédent de la rafale
                faits = []
                genre = random.choices(["filtre", "clics", "retourne", "combo"], weights=[5, 2, 1, 2])[0]
                if genre in ("filtre", "combo"):
                    nom, m = random.choice(filtres)
                    filtre_on(m)
                    faits.append(nom)
                if genre == "clics" or (genre == "combo" and random.random() < 0.5):
                    user32.SwapMouseButton(True)
                    faits.append("Clics inversés")
                elif genre == "retourne" or genre == "combo":
                    orientation(2)
                    faits.append("Écran retourné")
                if phrases and random.random() < 0.4:
                    parler(phrases)
                self.etat.config(text=f"💥 RAFALE {i + 1}/{nombre_effets} : {' + '.join(faits)} - {int(duree)} s")

            self.plus_tard(debut * 1000, un_effet)
            debut += duree
        self.plus_tard(debut * 1000, lambda: (tout_annuler(garder_video=True),
                                              self.etat.config(text="💥 Rafale terminée !")))

    def flash(self, texte, secondes):
        """Grand texte clignotant DANS la fenêtre de la roue (jamais par-dessus le jeu)."""
        self.cacher_flash()
        t = self.ROUE
        coul = random.choice(["#000000", OR, "#ffb400"])
        self.id_flash = [
            self.canvas.create_rectangle(0, 0, t, t + 24, fill=coul, outline=""),
            self.canvas.create_text(t / 2, t / 2 + 12, text=texte, width=t - 30, justify="center",
                                    fill=SOMBRE if coul == "#ffb400" else "white", font=("Bahnschrift SemiBold", 52)),
        ]
        self.plus_tard(max(0.3, secondes) * 1000, self.cacher_flash)

    def cacher_flash(self):
        if self.id_flash:
            for i in self.id_flash:
                self.canvas.delete(i)
            self.id_flash = None

    # ---------------------------------------------------------------- divers
    def plus_tard(self, ms, f):
        self.minuteurs.append(self.root.after(int(ms), f))

    def basculer_mode_test(self):
        if self.panneau_test.winfo_ismapped():
            self.panneau_test.pack_forget()
            self.force.set("Aucun (hasard)")      # rien ne reste forcé une fois le mode test caché
            self.etat.config(text="")
        else:
            self.panneau_test.pack(pady=(2, 4), before=self.etat)
            self.etat.config(text="🔧 Mode test (Ctrl+Maj+F12 pour cacher)")

    def tester_son(self):
        """Joue le klaxon avec ffplay, le même lecteur que les vidéos."""
        if not shutil.which("ffplay"):
            self.etat.config(text="🔇 ffplay introuvable : FFmpeg n'est pas installé ou pas encore détecté.")
            return
        subprocess.Popen(["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", str(SONS / "klaxon.wav")],
                         creationflags=subprocess.CREATE_NO_WINDOW)
        self.etat.config(text="🔊 Tu entends un klaxon ? Alors le son des vidéos marche : "
                              "tu es juste tombé sur un passage silencieux.")

    def ouvrir_effets(self):
        lire_effets()
        os.startfile(FICHIER_EFFETS)

    def boucle(self):
        while not evenements.empty():
            ev = evenements.get()
            if isinstance(ev, tuple):
                self.etat.config(text=ev[1])
            elif ev == "roue":
                self.lancer()
            else:
                self.panique()
        verifier_videos()
        self.surveiller_session()
        if self.surprise.get() and self.prochaine_surprise and time.time() >= self.prochaine_surprise:
            self.prochaine_surprise = None
            if self.en_cours:
                self.prochaine_surprise = time.time() + 20   # une roue tourne déjà : on réessaie juste après
            else:
                self.lancer()
                if not self.en_cours:                         # la roue n'a pas pu partir : on reprogramme
                    self.programmer_surprise(discret=True)
        self.root.after(100, self.boucle)

    def lire_reste(self):
        """(secondes restantes, roues déjà lancées) de la dernière session arrêtée avant la fin."""
        try:
            morceaux = FICHIER_RESTE.read_text().split()
            return (float(morceaux[0]), int(morceaux[1]), (float(morceaux[2]) if len(morceaux) > 2 else 0),
                    (float(morceaux[3]) if len(morceaux) > 3 else 0), (float(morceaux[4]) if len(morceaux) > 4 else 0))
        except (OSError, ValueError, IndexError):
            return 0, 0, 0, 0, 0

    def remplir_menu_session(self):
        """Le menu ne contient que les durées ; la reprise a son propre bouton (pour ne pas se tromper)."""
        reste = self.lire_reste()[0]
        if reste > 60 and not self.surprise.get():
            h, r = divmod(int(reste), 3600)
            self.bouton_reprendre.config(text=f"⏯ Reprendre la session ({h} h {r // 60:02d})" if h
                                         else f"⏯ Reprendre la session ({r // 60} min)")
            if not self.bouton_reprendre.winfo_ismapped():
                self.bouton_reprendre.pack(pady=(2, 2), before=self.etat)
        elif self.bouton_reprendre.winfo_ismapped():
            self.bouton_reprendre.pack_forget()

    def reprendre_session(self):
        reste, nb, passe, base, ajouts = self.lire_reste()
        if reste <= 60:
            return
        self.duree_base, self.ajouts = base, ajouts
        self.fin_session = time.time() + reste
        self.debut_session = time.time() - passe
        self.nb_roues = nb
        FICHIER_RESTE.unlink(missing_ok=True)
        self.surprise.set(True)
        self.remplir_menu_session()
        self.programmer_surprise()

    def basculer_surprise(self):
        """Case cochée : nouvelle session (ou reprise). Décochée : fin de la session (le temps restant est gardé)."""
        if self.surprise.get():
            minutes = dict(SESSIONS).get(self.duree_session.get(), 0)
            self.fin_session = time.time() + minutes * 60 if minutes else None
            self.debut_session = time.time()
            self.duree_base, self.ajouts = minutes * 60, 0
            self.nb_roues = 0
        else:
            if self.fin_session and self.fin_session - time.time() > 60:
                # session arrêtée avant la fin : on garde le temps restant (+15 min, +2 h… compris)
                try:
                    FICHIER_RESTE.write_text(f"{self.fin_session - time.time():.0f} {self.nb_roues} "
                                             f"{time.time() - (self.debut_session or time.time()):.0f} "
                                             f"{self.duree_base:.0f} {self.ajouts:.0f}")
                except OSError:
                    pass
            self.bilan_session("⏸ Session en pause")
            self.fin_session = None
        self.remplir_menu_session()
        self.programmer_surprise()

    def sauver_surprise(self):
        try:
            FICHIER_SURPRISE.write_text(f"{1 if self.surprise.get() else 0} {self.fin_session or 0} {self.nb_roues} "
                                        f"{self.debut_session or 0} {self.duree_base:.0f} {self.ajouts:.0f}")
        except OSError:
            pass

    def ajouter_temps(self, minutes):
        if not (self.surprise.get() and self.fin_session):
            self.etat.config(text="⏳ Pas de session limitée en cours : rien à ajouter")
            return
        self.fin_session += minutes * 60
        self.ajouts += minutes * 60
        self.sauver_surprise()
        ajout = f"{minutes / 60:g} h" if minutes >= 60 else f"{minutes:g} min"
        self.etat.config(text=f"⏳ +{ajout} de roue ! 😈")

    @staticmethod
    def hms_court(sec):
        h, r = divmod(int(max(0, sec)), 3600)
        return f"{h}:{r // 60:02d}:{r % 60:02d}" if h else f"{r // 60:02d}:{r % 60:02d}"

    @staticmethod
    def duree_lisible(sec):
        h, m = divmod(int(round(sec / 60)), 60)
        return f"{h} h {m:02d}" if h and m else (f"{h} h" if h else f"{m} min")

    def detail_duree(self):
        """« Session 1 h + ajouts 30 min = total 1 h 30 » (vide pour une session illimitée)."""
        if not self.duree_base:
            return ""
        if not self.ajouts:
            return f"Session {self.duree_lisible(self.duree_base)} (aucun ajout)"
        return (f"Session {self.duree_lisible(self.duree_base)} + ajouts {self.duree_lisible(self.ajouts)}"
                f" = total {self.duree_lisible(self.duree_base + self.ajouts)}")

    def bilan_session(self, titre):
        """Ce qui reste affiché quand la session s'arrête : temps total joué + nombre de roues + durée avec ajouts."""
        passe = time.time() - (self.debut_session or time.time())
        detail = self.detail_duree()
        self.chrono.config(text=f"{titre} · ⏱ {self.hms_court(passe)} jouées · 🎡 {self.nb_roues} roue"
                                f"{'s' if self.nb_roues > 1 else ''}" + (f"\n{detail}" if detail else ""))
        self.debut_session = None

    def surveiller_session(self):
        if not self.surprise.get():
            return                                  # le bilan de la dernière session reste affiché
        compteur = f"🎡 {self.nb_roues} roue{'s' if self.nb_roues > 1 else ''}"
        passe = f"⏱ {self.hms_court(time.time() - (self.debut_session or time.time()))}"
        if not self.fin_session:
            self.chrono.config(text=f"{passe}  ·  {compteur}")
            return
        reste = self.fin_session - time.time()
        if reste > 0:
            self.chrono.config(text=f"⏳ reste {self.hms_court(reste)}  ·  {passe}  ·  {compteur}\n{self.detail_duree()}")
            return
        # fin de la session : on arrête tout
        self.surprise.set(False)
        self.fin_session = None
        self.prochaine_surprise = None
        self.sauver_surprise()
        self.panique(silencieux=True)
        self.bilan_session("🏁 Terminée")
        self.resultat.config(text="🏁 Session terminée !", fg="#ffd54a")
        self.etat.config(text=f"{self.nb_roues} roues lancées. Tous les effets sont annulés. Bien joué 👏")
        FICHIER_RESTE.unlink(missing_ok=True)
        self.remplir_menu_session()
        jouer_son("victoire")

    def programmer_surprise(self, discret=False):
        self.sauver_surprise()
        if self.surprise.get():
            self.prochaine_surprise = time.time() + random.uniform(SURPRISE_MIN, SURPRISE_MAX) * 60
            if not discret:
                self.etat.config(text="Mode surprise activé… 👀")
        else:
            self.prochaine_surprise = None
            if not discret:
                self.etat.config(text="Mode surprise coupé.")

    def panique(self, silencieux=False, garder_video=False, garder=()):
        if not silencieux:
            self.mode_or = False
            self.mode_arc = False
            self.mode_jackpot = False
            self.niveau_surenchere = None
            self.min_rang = 0
            self.survie = {}
            self.combo_restant = 0
        for m in self.minuteurs:
            self.root.after_cancel(m)
        self.minuteurs = []
        self.cacher_flash()
        self.fermer_poison()
        tout_annuler(garder_video, garder)
        if not silencieux:
            self.resultat.config(text="Tout est annulé", fg=CREME)
            self.etat.config(text="")

    def fermer(self):
        try:
            FICHIER_FENETRE.write_text(f"+{self.root.winfo_x()}+{self.root.winfo_y()}")
        except OSError:
            pass
        self.panique(silencieux=True)
        self.root.destroy()


if __name__ == "__main__":
    Appli().root.mainloop()
