"""Envoie les alertes à Maé par le formulaire Google « ⚠️ ALERTE Hair Quizz » (compte mae.richard11).

Ses notifications sont activées : chaque réponse lui arrive par e-mail, dans la boîte qu'elle lit,
comme les réponses de ses clientes. Lit surveillance/resultat.json écrit par synchro.py.
"""
import json, os, urllib.parse, urllib.request

ICI = os.path.dirname(os.path.abspath(__file__))
URL = "https://docs.google.com/forms/d/e/1FAIpQLSfDdVDrDvbGXapp0jd6oT6WE-2evyOn_A5IuCfvQscV2S3ANA/formResponse"
CHAMP = "entry.719275030"
CONSIGNE = " Ouvre VS Code sur MONAT et dis à Claude : « regarde l'alerte du Hair Quizz »."

r = json.load(open(os.path.join(ICI, "resultat.json"), encoding="utf-8"))
messages = []
if r.get("test_alerte"):
    messages.append("TEST : ceci est un essai, tout va bien. Si tu lis ce message, les alertes du Hair Quizz fonctionnent.")
if r.get("envoyer_alerte"):
    m = "PROBLÈME : " + r["message"]
    if r.get("bascule"):
        m += (" Pour que tes clientes puissent quand même répondre, le bouton de ta bio les envoie directement"
              " sur ton Google Form (sans les images dans Instagram). Ça redeviendra normal tout seul.")
    messages.append(m + CONSIGNE)
if r.get("resolu"):
    messages.append("C'EST RÉGLÉ : ton questionnaire fonctionne de nouveau normalement. Tu n'as rien à faire.")

for m in messages:
    donnees = urllib.parse.urlencode({CHAMP: m}).encode()
    with urllib.request.urlopen(urllib.request.Request(URL, data=donnees), timeout=40) as rep:
        print("alerte envoyée", rep.status, m[:70])
if not messages:
    print("rien à signaler")
