# SPDX-License-Identifier: MIT
"""Interface de Luz Mail (`mail/web/`).

Contrôles STATIQUES (fonction `controles`, rejouée sur des copies piégées pour prouver qu'elle mord) :
aucun script ni style en ligne, aucune ressource externe, aucune insertion de HTML, accords écrits
proprement (pas de « (s) »), couleurs dans le seul bloc de thème, textes clés présents.
Cohérence : chaque route citée par `app.js` existe dans `mail/routes.py` (relu à l'exécution).
Syntaxe : `node --check app.js` (sauté, donc NON contrôlé, si `node` est absent).
Session : aucun jeton dans la page ni dans le script, `X-Luz-Requete: 1` sur les
écritures, `credentials: 'same-origin'`, message sur 401.
Mise en page : liste et lecture dans deux pistes distinctes de la grille ; ni la lecture ni le panneau
de l'assistant ne sont posés par-dessus (aucun `position: fixed|absolute` sur eux).
Service : la page, `app.js` et `style.css` servis par le vrai lanceur avec la session par cookie (aide commune
`tests/session_http.py`), 401 sans cookie, politique de sécurité exacte ; puis le parcours Node `parcours.cjs`."""
from __future__ import annotations

import http.client
import os
import re
import shutil
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests import session_http
from tests.lanceur.test_serveur import demarrer

RACINE = Path(__file__).resolve().parents[2]
WEB = RACINE / 'mail' / 'web'
FICHIERS = ('index.html', 'style.css', 'app.js')

CSP = "default-src 'self'; frame-ancestors 'none'"
SESSION_FERMEE = 'Session fermée : rouvrez Luz Mail depuis son lanceur'
TEXTES_CLES = (
    'Boîte unifiée', 'Outils', 'Raccourcis clavier', 'Tout sélectionner', 'Tris proposés', 'Règles', 'Journal', 'Boîtes', 'Assistant IA', 'Réglages',
    'Contenu reçu d’un tiers', 'Appliquer ce plan', 'Annuler le dernier tri', 'Confirmer l’annulation',
    'Activité de l’assistant', 'Ce qu’il pourra faire seul', 'Ce qui demandera votre clic', 'Comment le brancher',
    'Brancher votre IA', 'Tout effacer',   # « Bientôt » retiré : la prise est branchée
)
# Mots techniques qui ne doivent jamais apparaître dans le texte visible de la page.
JARGON = ('empreinte', 'jeton', '/api/', 'identifiant', 'JSON', 'HTTP')

INTERDITS_JS = (r'\binnerHTML\b', r'\bouterHTML\b', r'insertAdjacentHTML', r'document\.write', r'\beval\s*\(',
                r'new\s+Function', r"setAttribute\(\s*['\"]style", r'\.style\.', r'\bimport\s*\(', r'XMLHttpRequest')


def lire(dossier, nom):
    return (Path(dossier) / nom).read_text(encoding='utf-8')


def controles(dossier):
    """Rend la liste des problèmes trouvés dans les trois fichiers de `dossier` (vide = conforme)."""
    pb = []
    html, css, js = (lire(dossier, n) for n in FICHIERS)
    for nom, texte in zip(FICHIERS, (html, css, js)):
        if 'SPDX-License-Identifier: MIT' not in texte[:300]:
            pb.append('%s : en-tête SPDX absent' % nom)
        if '(s)' in texte or '(es)' in texte:
            pb.append('%s : accord écrit « (s) »' % nom)
        for motif in (r'https?:', r'''(?:src|href)\s*=\s*["']//''', r'@import', r'\burl\s*\('):
            if re.search(motif, texte, re.I):
                pb.append('%s : ressource externe ou chargée (%s)' % (nom, motif))
    # HTML : les textes puis l'application, externes ; aucun style ni gestionnaire en ligne.
    scripts = re.findall(r'<script\b[^>]*>', html, re.I)
    if scripts != ['<script src="/textes.js" defer>', '<script src="/app.js" defer>']:
        pb.append('index.html : scripts inattendus %r' % scripts)
    if re.search(r'<script\b[^>]*>\s*(?!</script>)\S', html, re.I):
        pb.append('index.html : script en ligne')
    if re.search(r'<style\b', html, re.I) or re.search(r'\sstyle\s*=', html, re.I):
        pb.append('index.html : style en ligne')
    if re.search(r'\son[a-z]+\s*=', html, re.I):
        pb.append('index.html : gestionnaire d’événement en ligne')
    if 'href="/style.css"' not in html:
        pb.append('index.html : feuille de style absente')
    # Session : aucun jeton de session dans la page ni dans le script ; en-tête d'écriture ; message sur 401.
    for nom, texte in (('index.html', html), ('app.js', js)):
        for motif in ('luz-jeton', '__LUZ_JETON__', 'X-Luz-Jeton'):
            if motif.lower() in texte.lower():
                pb.append('%s : jeton de session présent (%s)' % (nom, motif))
    if not re.search(r"'X-Luz-Requete':\s*'1'", js):
        pb.append('app.js : en-tête X-Luz-Requete absent')
    if js.count("credentials: 'same-origin'") < 2:
        pb.append('app.js : credentials same-origin absent')
    if SESSION_FERMEE not in js or 'status === 401' not in js:
        pb.append('app.js : message sur 401 absent')
    # Mise en page : liste et lecture dans deux pistes distinctes ; rien par-dessus.
    def regle(selecteur):
        m = re.search(r'(?m)^' + re.escape(selecteur) + r'\s*\{([^}]*)\}', css)
        return m.group(1) if m else ''
    zone_liste = re.search(r'grid-area:\s*([\w-]+)', regle('.colonne-liste'))
    zone_lecture = re.search(r'grid-area:\s*([\w-]+)', regle('.colonne-lecture'))
    zones = re.search(r'(?s)\.vue-courrier\s*\{[^}]*grid-template-areas:\s*"([^"]+)"', css)
    if not (zone_liste and zone_lecture and zones and zone_liste.group(1) != zone_lecture.group(1)
            and {zone_liste.group(1), zone_lecture.group(1)} <= set(zones.group(1).split())):
        pb.append('style.css : liste et lecture pas dans deux pistes distinctes de la grille')
    for selecteur in ('.colonne-lecture', '.activite', '.lecteur', '.lecteur-message'):
        for m in re.finditer(r'(?m)^[^{}]*' + re.escape(selecteur) + r'\b[^{}]*\{([^}]*)\}', css):
            if re.search(r'position:\s*(fixed|absolute)', m.group(1)):
                pb.append('style.css : %s posé par-dessus le reste' % selecteur)
    if 'activite' not in (re.search(r'(?s)\.cadre\.activite-ouverte\s*\{([^}]*)\}', css) or [''])[0]:
        pb.append('style.css : le panneau de l’assistant n’a pas sa colonne dans la grille')
    # Texte visible (balises et commentaires retirés) : textes clés présents, aucun jargon.
    visible = re.sub(r'<!--.*?-->', ' ', html, flags=re.S)
    visible = re.sub(r'<[^>]+>', ' ', visible)
    for t in TEXTES_CLES:
        if t not in visible:
            pb.append('index.html : texte clé absent « %s »' % t)
    for mot in JARGON:
        if mot.lower() in visible.lower():
            pb.append('index.html : jargon visible « %s »' % mot)
    # JS : insertions en texte seulement.
    for motif in INTERDITS_JS:
        if re.search(motif, js):
            pb.append('app.js : interdit %s' % motif)
    if js.count('textContent') < 5:
        pb.append('app.js : textContent absent (contrôle positif)')
    # CSS : couleurs dans le seul bloc de thème, accent bleu ardoise, thème sombre.
    coupe = css.find('fin du thème')
    if coupe < 0:
        pb.append('style.css : bloc de thème non délimité')
    elif re.search(r'#[0-9a-fA-F]{3,8}\b|\brgba?\(', css[coupe:]):
        pb.append('style.css : couleur hors du bloc de thème')
    for attendu in ('--accent: #2b4f7a', ':root[data-theme="sombre"]', 'prefers-color-scheme: dark', '@media (max-width: 760px)'):
        if attendu not in css:
            pb.append('style.css : absent « %s »' % attendu)
    return pb


def routes_appelees(js):
    bloc = re.search(r'const ROUTES = \{(.*?)\n\};', js, re.S)
    return re.findall(r"'(/api/[^']*)'", bloc.group(1)) if bloc else []


class TestInterfaceStatique(unittest.TestCase):
    def test_conforme(self):
        self.assertEqual(controles(WEB), [])

    def test_les_controles_mordent(self):
        """Chaque piège posé dans une COPIE doit être vu (sinon le test ci-dessus ne prouve rien)."""
        pieges = (
            ('index.html', '</body>', '<script>alert(1)</script></body>', 'script'),
            ('index.html', '<main ', '<main onclick="x()" ', 'gestionnaire'),
            ('index.html', '<main ', '<main style="color:red" ', 'style en ligne'),
            ('index.html', '</head>', '<link rel="stylesheet" href="https://police.example/a.css"></head>', 'externe'),
            ('index.html', 'Tris proposés</span>', 'Tri(s) proposé(s)</span>', '(s)'),
            ('index.html', '>Raccourcis clavier</h2>', '>Aide</h2>', 'texte clé'),
            ('index.html', '<h1 tabindex="-1">Journal</h1>', '<h1 tabindex="-1">Journal</h1><p>empreinte du plan</p>', 'jargon'),
            ('app.js', "'use strict';", "'use strict'; document.body.innerHTML = '';", 'innerHTML'),
            ('app.js', "'use strict';", "'use strict'; fetch('http://exemple.example');", 'externe'),
            ('style.css', '* { box-sizing', 'body { color: #ff0000; }\n* { box-sizing', 'hors du bloc'),
            ('style.css', '/* SPDX-License-Identifier: MIT */', '/* licence */', 'SPDX'),
            ('index.html', '</head>', '<meta name="luz-jeton" content="__LUZ_JETON__"></head>', 'jeton de session'),
            ('app.js', "'use strict';", "'use strict'; const J = {'X-Luz-Jeton': 1};", 'jeton de session'),
            ('app.js', "'X-Luz-Requete': '1'", "'X-Autre': '1'", 'X-Luz-Requete'),
            ('app.js', "reponse.status === 401", "reponse.status === 499", '401'),
            ('style.css', '.colonne-lecture { grid-area: lecture;', '.colonne-lecture { grid-area: liste;', 'pistes distinctes'),
            ('style.css', '.colonne-lecture { grid-area: lecture;', '.colonne-lecture { position: absolute; grid-area: lecture;', 'par-dessus'),
            ('style.css', '.activite { display: flex;', '.activite { position: fixed; display: flex;', 'par-dessus'),
        )
        for nom, avant, apres, attendu in pieges:
            with self.subTest(piege=attendu), tempfile.TemporaryDirectory() as d:
                for f in FICHIERS:
                    shutil.copy(str(WEB / f), d)
                texte = lire(d, nom)
                self.assertIn(avant, texte)
                (Path(d) / nom).write_text(texte.replace(avant, apres, 1), encoding='utf-8')
                pb = controles(d)
                self.assertTrue(any(attendu in p for p in pb), (attendu, pb))

    def test_routes_existent(self):
        from mail.routes import ROUTES
        from socle.http_local import ID
        servies = {chemin.replace(ID, '{id}') for _, chemin, _ in ROUTES}
        appelees = routes_appelees(lire(WEB, 'app.js'))
        self.assertGreaterEqual(len(appelees), 10)  # contrôle positif : la table a bien été lue
        self.assertEqual(sorted(set(appelees) - servies), [])

    def test_syntaxe_node(self):
        node = shutil.which('node')
        if not node:
            self.skipTest('node absent : syntaxe de app.js NON contrôlée')
        for nom in ('app.js', 'textes.js'):
            r = subprocess.run([node, '--check', str(WEB / nom)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
            self.assertEqual(r.returncode, 0, nom + ' : ' + r.stderr.decode(errors='replace'))


def obtenir(port, chemin, session=True):
    statut, entetes, corps, envoyes = session_http.requete_brute(
        port, 'GET', chemin, entetes={'Cookie': session_http.entete_cookie(port)} if session else None)
    return statut, {k.lower(): v for k, v in entetes}, corps, envoyes


def arreter(proc):
    if proc.poll() is None:
        os.kill(proc.pid, signal.SIGTERM)
        proc.wait(timeout=10)
    proc.stdout.close()
    proc.stderr.close()


@unittest.skipIf(os.name == 'nt', 'POSIX seulement (SIGTERM, select)')
class TestInterfaceServie(unittest.TestCase):
    def test_fichiers_servis(self):
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                # Sans cookie : 401 partout, aucune donnée, aucun jeton ; prouvé par les en-têtes envoyés.
                for chemin in ('/', '/app.js', '/textes.js', '/style.css', '/api/etat'):
                    statut, entetes, corps, envoyes = obtenir(port, chemin, session=False)
                    self.assertNotIn('Cookie', envoyes)
                    self.assertEqual(statut, 401, chemin)
                    self.assertEqual(entetes.get('content-security-policy'), CSP, chemin)
                    self.assertNotIn(b'Bo\xc3\xaete unifi\xc3\xa9e', corps, chemin)
                # Avec la session : la page servie telle quelle (aucun jeton substitué), les deux fichiers à l'octet près.
                statut, entetes, page, _ = obtenir(port, '/')
                self.assertEqual(statut, 200)
                self.assertEqual(page, (WEB / 'index.html').read_bytes())
                self.assertNotIn(b'luz-jeton', page)
                self.assertEqual(entetes.get('content-security-policy'), CSP)
                for chemin, nom in (('/app.js', 'app.js'), ('/textes.js', 'textes.js'), ('/style.css', 'style.css')):
                    statut, entetes, corps, _ = obtenir(port, chemin)
                    self.assertEqual(statut, 200, chemin)
                    self.assertEqual(corps, (WEB / nom).read_bytes(), chemin)
                    self.assertEqual(entetes.get('content-security-policy'), CSP)
            finally:
                arreter(proc)

    def test_parcours_sans_navigateur(self):
        """app.js joué dans Node (faux document) contre le vrai serveur de démonstration, avec le cookie de session :
        chaque écran, boîtes, filtres, clavier, action groupée, tri, journal, règles, thème, 401. Ne prouve rien du
        rendu visuel."""
        node = shutil.which('node')
        if not node:
            self.skipTest('node absent : parcours de l’interface NON contrôlé')
        with tempfile.TemporaryDirectory() as d:
            proc, port = demarrer(d, demo=True)
            try:
                r = subprocess.run([node, str(Path(__file__).with_name('parcours.cjs')), str(port), str(WEB / 'app.js'),
                                    str(WEB / 'index.html'), session_http.entete_cookie(port)],
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
                sortie = r.stdout.decode(errors='replace') + r.stderr.decode(errors='replace')
                self.assertEqual(r.returncode, 0, sortie)
                self.assertIn('PARCOURS COMPLET', sortie)
            finally:
                arreter(proc)


if __name__ == '__main__':
    unittest.main()
