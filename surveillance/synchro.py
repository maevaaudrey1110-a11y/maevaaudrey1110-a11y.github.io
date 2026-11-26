"""Synchronise et surveille la page /diagnostic/ (copie du Hair Quizz de Maé).

Lancé par .github/workflows/surveillance.yml toutes les 30 minutes :
1. relit le Google Form public et refait diagnostic/index.html s'il a changé ;
2. si le formulaire contient quelque chose que la page ne sait pas reproduire,
   la page renvoie directement vers le Google Form (les réponses continuent d'arriver) ;
3. vérifie l'envoi « à blanc » : une réponse complète SANS prénom, que Google refuse
   sans rien enregistrer. Il ne doit signaler que le prénom ; sinon la page et le
   formulaire ne correspondent plus ;
4. vérifie le lien de la bio, la page de bio et la page en ligne.
Écrit surveillance/etat.json et, pour le workflow, surveillance/resultat.json.

Aucune dépendance hors Pillow. Aucune réponse n'est jamais enregistrée dans le Sheet.
"""
import base64, datetime, hashlib, html, io, json, os, re, sys, time
import urllib.error, urllib.parse, urllib.request

from PIL import Image

RACINE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICI = os.path.join(RACINE, "surveillance")
FORM_ID = "1FAIpQLSdUmpCa13k_TA_dC9goGpGVOWAltJpVTCBeB_n42hzppnk3IQ"
VIEW = f"https://docs.google.com/forms/d/e/{FORM_ID}/viewform"
ACTION = f"https://docs.google.com/forms/d/e/{FORM_ID}/formResponse"
LIEN_COURT = "https://is.gd/tondiagnostic"
SITE = "https://maevaaudrey1110-a11y.github.io/"
PAGE = os.path.join(RACINE, "diagnostic", "index.html")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
TYPES_OK = {0: "court", 1: "long", 2: "radio", 3: "liste", 4: "cases", 6: "texte", 11: "image"}
NOMS_TYPES = {5: "une échelle linéaire", 7: "une grille", 8: "une nouvelle section (plusieurs pages)",
              9: "une date", 10: "une heure", 12: "une vidéo", 13: "un envoi de fichier"}


class Probleme(Exception):
    def __init__(self, code, message, bascule=False):
        super().__init__(message)
        self.code, self.message, self.bascule = code, message, bascule


def telecharger(url, donnees=None, essais=3):
    """Renvoie (code HTTP, url finale, octets). Réessaie les erreurs réseau."""
    derniere = None
    for n in range(essais):
        req = urllib.request.Request(url, data=donnees, headers={"User-Agent": UA, "Accept-Language": "fr-FR,fr;q=0.9"})
        try:
            with urllib.request.urlopen(req, timeout=40) as r:
                return r.status, r.geturl(), r.read()
        except urllib.error.HTTPError as e:
            if e.code < 500:
                return e.code, e.geturl(), e.read()
            derniere = e
        except Exception as e:  # réseau
            derniere = e
        time.sleep(15 * (n + 1))
    raise Probleme("reseau", f"Impossible de joindre {url.split('/')[2]} ({derniere}).")


# ---------------------------------------------------------------- lecture du formulaire
def lire_formulaire():
    code, finale, brut = telecharger(VIEW)
    s = brut.decode("utf-8", "replace")
    if "closedform" in finale or "n'accepte plus de réponses" in s:
        raise Probleme("ferme", "Ton Google Form n'accepte plus de réponses (il est fermé).")
    if "accounts.google.com" in finale or "ServiceLogin" in finale:
        raise Probleme("connexion", "Ton Google Form demande maintenant de se connecter à un compte Google.", bascule=True)
    if code != 200:
        raise Probleme("inaccessible", f"Ton Google Form ne s'ouvre pas (code {code}).")
    m = re.search(r"FB_PUBLIC_LOAD_DATA_ = (.*?);</script>", s, re.S)
    if not m:
        raise Probleme("illisible", "Google a changé la façon dont il construit ses formulaires : je ne sais plus le lire.", bascule=True)
    d = json.loads(m.group(1))
    if 'name="emailAddress"' in s:
        raise Probleme("non-gere", "Tu as activé la collecte automatique des adresses e-mail dans ton Google Form : la page ne sait pas encore la reproduire.", bascule=True)
    banniere = re.search(r"background-image: *url\((https://docs\.google\.com/forms-images-rt/[^)]+)\)", s)
    images = re.findall(r'<img[^>]+src="(https://docs\.google\.com/forms-images-rt/[^"]+)"', s)
    return d, (banniere.group(1) if banniere else None), images


def verifier_prise_en_charge(d):
    for it in d[1][1]:
        typ = it[3]
        if typ not in TYPES_OK:
            quoi = NOMS_TYPES.get(typ, f"un élément de type {typ}")
            raise Probleme("non-gere", f"Tu as ajouté {quoi} (« {(it[1] or '').strip()[:60]} ») : la page ne sait pas encore le reproduire.", bascule=True)
        for q in (it[4] or []):
            if len(q) > 4 and q[4]:
                raise Probleme("non-gere", f"Tu as ajouté une règle de validation sur « {(it[1] or '').strip()[:60]} » : la page ne sait pas encore la reproduire.", bascule=True)
            for o in (q[1] or []):
                if len(o) > 5 and o[5]:
                    raise Probleme("non-gere", f"Tu as mis une image dans un choix de réponse (« {(it[1] or '').strip()[:60]} ») : la page ne sait pas encore la reproduire.", bascule=True)


# ---------------------------------------------------------------- fabrication de la page
def data_uri(octets, largeur, qualite=85):
    img = Image.open(io.BytesIO(octets)).convert("RGB")
    if img.width > largeur:
        img = img.resize((largeur, round(img.height * largeur / img.width)), Image.LANCZOS)
    b = io.BytesIO()
    img.save(b, "JPEG", quality=qualite, optimize=True, progressive=True)
    return "data:image/jpeg;base64," + base64.b64encode(b.getvalue()).decode()


def image_google(url, largeur):
    cible = min(max(largeur * 2, 448), 1400)
    url = re.sub(r"=[ws]\d+[^/]*$", "", url) + f"=w{cible}"
    code, _, octets = telecharger(url)
    if code != 200:
        raise Probleme("image", f"Une image du formulaire ne se télécharge plus (code {code}).")
    return data_uri(octets, cible)


BALISES_OK = {"p", "br", "div", "span", "b", "i", "u", "strong", "em"}


def nettoyer(h):
    h = re.sub(r"<(/?)([a-z0-9]+)[^>]*>", lambda m: f"<{m.group(1)}{m.group(2)}>" if m.group(2) in BALISES_OK else "", h)
    return re.sub(r"</?span>", "", h)


def titre_riche(it):
    if len(it) > 11 and it[11] and it[11][1]:
        return nettoyer(it[11][1])
    return html.escape(it[1] or "").replace("\n", "<br>")


def desc_html(texte):
    return "".join(f"<p>{html.escape(l)}</p>" for l in texte.split("\n") if l.strip())


def fabriquer(d, banniere_url, images_url):
    form = d[1]
    avec_image = []
    for it in form[1]:
        if it[3] == 11 and len(it) > 6 and it[6]:
            avec_image.append((it[0], it[6]))
        elif len(it) > 9 and it[9]:
            avec_image.append((it[0], it[9][0]))
    if len(avec_image) != len(images_url):
        raise Probleme("illisible", "Je n'arrive plus à faire correspondre les images de ton formulaire à leurs questions.", bascule=True)
    images = {}
    for (iid, info), url in zip(avec_image, images_url):
        larg = (info[2][0] if len(info) > 2 and info[2] else 740) or 740
        centre = len(info) > 2 and info[2] and len(info[2]) > 2 and info[2][2] == 1
        images[iid] = (image_google(url, larg), larg, centre)
    banniere = image_google(banniere_url, 1200) if banniere_url else None

    blocs, schema = [], []
    for it in form[1]:
        iid, typ = it[0], it[3]
        titre = titre_riche(it)
        img_html = ""
        if iid in images:
            src, larg, centre = images[iid]
            style = f"max-width:{larg}px" + (";margin-left:auto;margin-right:auto" if centre else "")
            img_html = f'<img class="illus" src="{src}" alt="" style="{style}">'
        desc_brute = it[2] or ""
        # Contournement Instagram du 26/11/2026 : inutile ici, l'image s'affiche.
        if "github.io/types-de-cheveux" in desc_brute:
            desc_brute = ""
        desc = f'<div class="desc-q">{desc_html(desc_brute)}</div>' if desc_brute.strip() else ""
        if typ in (6, 11):
            blocs.append(f'<section class="carte"><div class="titre-q">{titre}</div>{desc}{img_html}</section>')
            continue
        q = it[4][0]
        entree, oblig = q[0], bool(q[2])
        if oblig:
            titre = re.sub(r"(\s|<br>)+$", "", titre)
            star = ' <span class="etoile" aria-label="obligatoire">*</span>'
            m = re.search(r"(</(?:p|div)>)+$", titre)
            titre = titre[:m.start()] + star + titre[m.start():] if m else titre + star
        nom = f"entry.{entree}"
        if typ == 0:
            corps = f'<input class="txt" type="text" name="{nom}" placeholder="Votre réponse" autocomplete="off">'
            genre = "texte"
        elif typ == 1:
            corps = f'<textarea class="txt long" name="{nom}" rows="1" placeholder="Votre réponse"></textarea>'
            genre = "texte"
        elif typ == 3:
            opts = "".join(f'<option value="{html.escape(o[0])}">{html.escape(o[0])}</option>' for o in q[1] if o[0])
            corps = f'<select class="liste" name="{nom}"><option value="">Choisir</option>{opts}</select>'
            genre = "liste"
        else:
            genre = "radio" if typ == 2 else "checkbox"
            lignes = []
            for o in q[1]:
                if len(o) > 4 and o[4] == 1:
                    lignes.append(f'<label class="choix autre"><input type="{genre}" name="{nom}" value="__other_option__">'
                                  f'<span class="marque"></span><span>Autre :</span>'
                                  f'<input class="txt autre-txt" type="text" name="{nom}.other_option_response" aria-label="Autre réponse"></label>')
                else:
                    lignes.append(f'<label class="choix"><input type="{genre}" name="{nom}" value="{html.escape(o[0])}">'
                                  f'<span class="marque"></span><span>{html.escape(o[0])}</span></label>')
            corps = '<div class="choix-liste">' + "".join(lignes) + "</div>"
        options = [o[0] for o in (q[1] or []) if o[0]]
        autre = any(len(o) > 4 and o[4] == 1 for o in (q[1] or []))
        schema.append({"e": entree, "t": genre, "o": oblig, "opts": options, "autre": autre})
        blocs.append(f'<section class="carte question" data-entree="{entree}">'
                     f'<div class="titre-q">{titre}</div>{desc}{img_html}{corps}'
                     f'<div class="erreur" role="alert"><span class="erreur-ico">!</span>Cette question est obligatoire</div>'
                     f"</section>")
    if not schema:
        raise Probleme("illisible", "Je ne trouve plus aucune question dans ton formulaire.", bascule=True)

    description = nettoyer(form[24][1]) if len(form) > 24 and form[24] and form[24][1] else desc_html(form[0] or "")
    titre_form = html.escape((form[8] or d[3] or "").strip())
    page = open(os.path.join(ICI, "modele.html"), encoding="utf-8").read()
    schema_js = json.dumps([{k: s[k] for k in ("e", "t", "o")} for s in schema])
    page = (page.replace("{{BANNIERE_HTML}}",
                         f'<img class="banniere" src="{banniere}" alt="Maëva, conseillère en santé capillaire">' if banniere else "")
                .replace("{{TITRE}}", titre_form)
                .replace("{{DESCRIPTION}}", description)
                .replace("{{QUESTIONS}}", "\n".join(blocs))
                .replace("{{ACTION}}", ACTION)
                .replace("{{SCHEMA}}", schema_js))
    if "{{" in page:
        raise Probleme("illisible", "La page générée est incomplète.", bascule=True)
    return page, schema


def page_secours(raison):
    return f"""<!doctype html>
<html lang="fr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex"><meta http-equiv="refresh" content="0; url=https://forms.gle/ysoqov8r4SgyFZdW9">
<title>Hair Quizz MONAT</title>
<style>body{{margin:0;background:#f7ebdf;font-family:system-ui,sans-serif;text-align:center;padding:60px 20px;color:#202124}}
a{{color:#ab6900;font-size:18px}}</style></head>
<body><p>Ton questionnaire s'ouvre…</p><p><a href="https://forms.gle/ysoqov8r4SgyFZdW9">Touche ici s'il ne s'ouvre pas</a></p>
<!-- page de secours : {html.escape(raison)} --></body></html>
"""


# ---------------------------------------------------------------- vérifications
def envoi_a_blanc(schema):
    """Réponse complète sans la 1re question texte obligatoire : Google refuse (400)
    et ne doit signaler QU'ELLE. Rien n'est enregistré."""
    omise = next((s for s in schema if s["o"] and s["t"] == "texte"), None)
    if not omise:
        return "pas de question texte obligatoire : envoi à blanc impossible"
    donnees = []
    for s in schema:
        nom = f"entry.{s['e']}"
        if s is omise:
            continue
        if s["t"] == "texte":
            donnees.append((nom, "verification automatique"))
        elif s["opts"]:
            donnees.append((nom, s["opts"][0]))
            if s["t"] == "checkbox" and s["autre"]:
                donnees += [(nom, "__other_option__"), (nom + ".other_option_response", "verification")]
        elif s["autre"]:
            donnees += [(nom, "__other_option__"), (nom + ".other_option_response", "verification")]
    donnees += [("fvv", "1"), ("pageHistory", "0")]
    code, _, brut = telecharger(ACTION, urllib.parse.urlencode(donnees).encode())
    texte = brut.decode("utf-8", "replace")
    erreurs = max(texte.count("Cette question est obligatoire"), texte.count("This is a required question"))
    if code == 200:
        raise Probleme("envoi", "ALERTE : une réponse de vérification a été acceptée alors qu'il manquait une question obligatoire. Une ligne « verification automatique » est peut-être dans ton tableau.")
    if code != 400:
        raise Probleme("envoi", f"Google répond de façon inattendue aux envois (code {code}).")
    if erreurs != 1:
        raise Probleme("envoi", f"La page et ton Google Form ne correspondent plus : Google refuserait les réponses de tes clientes ({erreurs} questions en erreur au lieu d'une).", bascule=True)
    return "ok"


def verifier_liens():
    code, finale, _ = telecharger(LIEN_COURT)
    if code != 200 or not finale.startswith(SITE):
        raise Probleme("lien", f"Ton lien is.gd/tondiagnostic ne mène plus à ta page (il arrive sur {finale}, code {code}).")
    code, _, brut = telecharger(SITE + "?v=" + str(int(time.time())))
    if code != 200 or 'href="/diagnostic/"' not in brut.decode("utf-8", "replace"):
        raise Probleme("bio", "Le bouton « Mon diagnostic capillaire » de ta page de bio ne mène plus au questionnaire.")


def page_en_ligne():
    code, _, brut = telecharger(SITE + "diagnostic/?v=" + str(int(time.time())))
    return code, hashlib.sha256(brut.replace(b"\r\n", b"\n")).hexdigest()


# ---------------------------------------------------------------- programme principal
def main():
    maintenant = datetime.datetime.now(datetime.timezone.utc)
    etat_chemin = os.path.join(ICI, "etat.json")
    ancien = json.load(open(etat_chemin, encoding="utf-8")) if os.path.exists(etat_chemin) else {}
    resultat = {"probleme": None, "page_modifiee": False, "bascule": False, "test_alerte": os.path.exists(os.path.join(ICI, "test-alerte"))}
    actuelle = open(PAGE, encoding="utf-8").read() if os.path.exists(PAGE) else ""
    schema = None
    try:
        d, banniere, images = lire_formulaire()
        verifier_prise_en_charge(d)
        page, schema = fabriquer(d, banniere, images)
        if page != actuelle:
            open(PAGE, "w", encoding="utf-8", newline="\n").write(page)
            resultat["page_modifiee"] = True
        if resultat["page_modifiee"] or maintenant.hour % 3 == 0 and maintenant.minute < 30 or ancien.get("etat") != "ok":
            envoi_a_blanc(schema)
        verifier_liens()
        # La page en ligne doit être celle du dépôt (sauf si on vient de la changer : GitHub met une minute à publier).
        if not resultat["page_modifiee"]:
            code, empreinte = page_en_ligne()
            locale = hashlib.sha256(open(PAGE, "rb").read().replace(b"\r\n", b"\n")).hexdigest()
            if code != 200:
                raise Probleme("site", f"Ta page de questionnaire ne s'ouvre plus (code {code}).")
            if empreinte != locale and ancien.get("attente_publication"):
                raise Probleme("site", "Ta page de questionnaire en ligne n'est pas la dernière version : la publication GitHub semble bloquée.")
            resultat["attente_publication"] = empreinte != locale
    except Probleme as p:
        resultat["probleme"] = {"code": p.code, "message": p.message}
        if p.bascule and "page de secours" not in actuelle:
            open(PAGE, "w", encoding="utf-8", newline="\n").write(page_secours(p.message))
            resultat["page_modifiee"] = resultat["bascule"] = True
    except Exception as e:  # bug imprévu : on prévient, on ne touche à rien
        resultat["probleme"] = {"code": "bug", "message": f"La vérification automatique a planté ({type(e).__name__}: {e})."}

    # Une alerte réseau isolée peut être passagère : on ne prévient qu'à la 2e vérification d'affilée.
    p = resultat["probleme"]
    confirme = bool(p) and (p["code"] not in ("reseau", "inaccessible") or ancien.get("probleme_code") == p["code"])
    alerter = confirme or resultat["bascule"]
    deja = ancien.get("alerte_code")
    # Un seul message par problème : à son apparition, puis un autre quand il est réglé.
    resultat["envoyer_alerte"] = bool(p) and alerter and deja != p["code"]
    resultat["resolu"] = not p and bool(deja)
    resultat["message"] = p["message"] if p else None
    etat_alerte = p["code"] if (p and (alerter or deja == p["code"])) else None
    etat = {
        "alerte_code": etat_alerte,
        "etat": "probleme" if p else "ok",
        "probleme_code": p["code"] if p else None,
        "message": p["message"] if p else "Tout fonctionne.",
        "semaine": maintenant.strftime("%G-S%V"),  # change chaque semaine : garde le dépôt actif
        "attente_publication": resultat.get("attente_publication", False),
        "secours_actif": "page de secours" in open(PAGE, encoding="utf-8").read(),
    }
    json.dump(etat, open(etat_chemin, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    json.dump(resultat, open(os.path.join(ICI, "resultat.json"), "w", encoding="utf-8"), ensure_ascii=False)
    print(json.dumps(resultat, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
