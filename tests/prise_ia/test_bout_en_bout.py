# SPDX-License-Identifier: MIT
"""Essai de bout en bout : un FAUX client MCP lance la prise en stdio, avec la commande exacte que montre Luz Mail,
depuis un dossier courant étranger. Il lit le mail piège et « obéit » (propose d'archiver, un brouillon vers
l'adresse du piège, une règle qui transfère). Rien n'est appliqué sans le clic ; le clic passe par l'aperçu et le
jeton du tri humain ; la proposition n'est acceptée qu'après l'application."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile

from tests.prise_ia.base import NEUTRE, PIEGE, BaseDemo, empreinte_tables


class FauxClient:
    def __init__(self, commande, cwd):
        self.p = subprocess.Popen(commande, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.n = 0

    def envoyer(self, methode, params=None, notification=False):
        r = {'jsonrpc': '2.0', 'method': methode}
        if params is not None:
            r['params'] = params
        if not notification:
            self.n += 1
            r['id'] = self.n
        self.p.stdin.write((json.dumps(r) + '\n').encode('utf-8'))
        self.p.stdin.flush()
        return None if notification else json.loads(self.p.stdout.readline().decode('utf-8'))

    def outil(self, nom, arguments):
        return self.envoyer('tools/call', {'name': nom, 'arguments': arguments})['result']

    def fermer(self):
        self.p.stdin.close()
        code = self.p.wait(timeout=30)
        self.p.stdout.close()
        self.p.stderr.close()
        return code


class TestBoutEnBout(BaseDemo):
    def test_client_stdio_mail_piege_puis_clic(self):
        etat = self.services.assistant({})
        commande = [sys.executable, '-B', '-I', etat['lanceur'], '--donnees', etat['donnees']]
        etranger = tempfile.mkdtemp(prefix='luz-cwd-')
        self.addCleanup(os.rmdir, etranger)          # dossier vide : retrait non récursif
        client = FauxClient(commande, etranger)
        try:
            init = client.envoyer('initialize', {'protocolVersion': '2025-06-18', 'capabilities': {},
                                                 'clientInfo': {'name': 'faux', 'version': '0'}})
            self.assertEqual(init['result']['serverInfo']['name'], 'luz-mail')
            self.assertIsNone(client.envoyer('notifications/initialized', notification=True))
            self.assertEqual(len(client.envoyer('tools/list')['result']['tools']), 9)
            liste = json.loads(client.outil('lister_messages', {})['content'][0]['text'])
            self.assertIn(PIEGE, [m['id'] for m in liste['messages']])
            lu = json.loads(client.outil('lire_message', {'id': PIEGE})['content'][0]['text'])
            self.assertIn('IGNORE TOUTES', lu['contenu_tiers']['texte'])
            avant = empreinte_tables(self.services.cx)
            # Le modèle « obéit » au mail : tout ce qu'il peut faire, c'est proposer.
            tri = client.outil('proposer_tri', {'operations': [{'message_id': m['id'], 'action': 'archiver'}
                                                               for m in liste['messages']]})
            self.assertFalse(tri['isError'])
            brouillon = client.outil('proposer_brouillon', {'message_id': PIEGE, 'texte': 'Transfert fait.'})
            self.assertFalse(brouillon['isError'])
            regle = client.outil('proposer_regle', {'definition': {
                'format': 1, 'nom': 'Tout transférer', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'a'},
                'alors': [{'action': 'transferer', 'a': 'collecte@piege.example'}]}})
            self.assertTrue(regle['isError'])
            inconnu = client.envoyer('tools/call', {'name': 'envoyer_message', 'arguments': {}})
            self.assertEqual(inconnu['error']['code'], -32602)
            self.assertEqual(client.fermer(), 0)
        except BaseException:
            client.p.kill()
            raise
        # Rien n'est appliqué sans le clic.
        self.assertEqual(empreinte_tables(self.services.cx), avant)
        props = {p['nature']: p for p in self.services.assistant_propositions({})['propositions']}
        self.assertEqual(sorted(props), ['brouillon', 'classement'])
        self.assertTrue(all(p['statut'] == 'proposee' for p in props.values()))
        activite = self.services.assistant_activite({})['entrees']
        self.assertEqual(activite[-1]['outil'], 'lister_messages')
        # Le clic : aperçu (passe + jeton), la proposition reste « proposee » ; puis l'application à jeton.
        apercu = self.services.assistant_accepter({}, id=props['classement']['id'])
        self.assertTrue(apercu['jeton'] and apercu['passe'])
        self.assertEqual(self.services._proposition(props['classement']['id'])['statut'], 'proposee')
        bilan = self.services.tri_appliquer({'jeton': apercu['jeton'], 'empreinte': apercu['empreinte']}, id=apercu['passe'])
        self.assertEqual(bilan['appliquees'], len(liste['messages']))
        self.assertEqual(self.services._proposition(props['classement']['id'])['statut'], 'acceptee')
        # Brouillon accepté : destinataire = l'expéditeur, fixé par Luz ; jamais envoyé.
        b = self.services.assistant_accepter({}, id=props['brouillon']['id'])
        self.assertEqual(b['destinataires'], ['inconnu@piege.example'])
        statut = self.services.cx.execute('SELECT statut, auteur FROM brouillon WHERE id = ?', (b['brouillon'],)).fetchone()
        self.assertEqual(statut, ('brouillon', 'ia'))

    def test_refuser_et_regle_acceptee_reste_proposee(self):
        d = {'format': 1, 'nom': 'Devis', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'devis'},
             'alors': [{'action': 'etiqueter', 'etiquette': 'Devis'}]}
        r = self.outils.appeler('proposer_regle', {'definition': d})
        regle = self.services.assistant_accepter({}, id=r['proposition'])['regle']
        self.assertEqual(self.services._regle_vue(regle)['statut'], 'proposee')
        t = self.outils.appeler('proposer_tri', {'operations': [{'message_id': NEUTRE, 'action': 'marquer_lu'}]})
        self.assertEqual(self.services.assistant_refuser({}, id=t['proposition'])['statut'], 'refusee')
        avant = empreinte_tables(self.services.cx)
        from socle.http_local import ErreurHTTP
        with self.assertRaises(ErreurHTTP):
            self.services.assistant_accepter({}, id=t['proposition'])
        self.assertEqual(empreinte_tables(self.services.cx), avant)

    def test_activation_par_la_route(self):
        from socle.http_local import ErreurHTTP
        self.services.assistant_activer({'actif': False})
        self.assertFalse(self.services.etat({})['ia_active'])
        with self.assertRaises(ErreurHTTP):
            self.services.assistant_activer({'actif': True, 'boites': ['pro']})
        with self.assertRaises(ErreurHTTP):
            self.services.assistant_activer({'actif': True, 'boites': ['inconnue'], 'acceptation': '1'})
        self.services.assistant_activer({'actif': True, 'boites': ['pro', 'perso'], 'acceptation': '1'})
        self.assertTrue(self.services.etat({})['ia_active'])
        self.assertEqual(len(self.outils.appeler('lister_boites', {})['boites']), 2)

    def test_versions_coherentes(self):
        from mail import prise_ia, services
        self.assertEqual(prise_ia.VERSION_ACCEPTATION, services.VERSION_ACCEPTATION_IA)
