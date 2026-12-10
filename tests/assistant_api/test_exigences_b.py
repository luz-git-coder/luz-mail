# SPDX-License-Identifier: MIT
"""Voie B (clé d'API) : une vérification par exigence
et par écart de `FORMATS-API-EDITEURS.md` 
contre le faux service local `faux_service.py` (127.0.0.1, mode strict). Aucune vraie
clé, aucun vrai service (toute connexion HTTPS est refusée par un garde posé à chaque test), aucun vrai mail."""
from __future__ import annotations

import ast
import hashlib
import json
import ssl
import unittest
from pathlib import Path
from unittest import mock

from mail import assistant_api, client_ia
from mail.assistant_api import APPELS_MAX, TOURS_MAX, FOURNISSEURS
from socle.http_local import ErreurHTTP
from tests.assistant_api.faux_service import SIGNATURE, FauxService
from tests.prise_ia.base import NEUTRE, PERSO, PIEGE, RACINE, BaseDemo

TEMOIN = 'sk-temoin-FACTICE-7f3a9c'          # clé factice, cherchée partout


def _aucune_connexion_reelle(*a, **k):
    raise AssertionError('connexion HTTPS tentée pendant un test : interdit')


class BaseApi(BaseDemo):
    fmt, fournisseur = 'messages', 'anthropic'

    def setUp(self):
        super().setUp()
        garde = mock.patch('http.client.HTTPSConnection', side_effect=_aucune_connexion_reelle)
        garde.start()
        self.addCleanup(garde.stop)
        self.faux = FauxService()
        self.addCleanup(self.faux.arreter)
        # Hôte FIXE du fournisseur remplacé, pour le test seulement, par le faux service local (jamais par la page).
        p = mock.patch.dict(FOURNISSEURS[self.fournisseur], {'adresse': self.faux.adresse(self.fmt)})
        p.start()
        self.addCleanup(p.stop)
        self.s = self.services
        self.s.assistant_api_configurer({'fournisseur': self.fournisseur, 'modele': 'modele-essai', 'cle': TEMOIN,
                                         'j_ai_lu': assistant_api.VERSION_LU})

    def envoyer(self, texte='Résume ce message.', selection=(PIEGE,)):
        a = self.s.assistant_discussion_apercu({'texte': texte, 'selection': list(selection)})
        return a, self.s.assistant_discussion_demander({'jeton': a['jeton'], 'empreinte': a['empreinte']})

    def suite(self, r):
        return self.s.assistant_discussion_continuer({'empreinte': r['suite_apercu']['empreinte']})

    def jusqu_au_bout(self, r):
        tours = [r]
        while r['etat'] == 'suite' and len(tours) < 50:
            r = self.suite(r)
            tours.append(r)
        return tours

    def resultats(self, i=1):
        """Textes des résultats d'outils reçus par le faux service à la requête i."""
        dernier = self.faux.requetes[i]['corps']['messages'][-1]
        if self.fmt == 'messages':
            return [b['content'] for b in dernier['content'] if b.get('type') == 'tool_result']
        return [m['content'] for m in self.faux.requetes[i]['corps']['messages'] if m.get('role') == 'tool']

    def partout(self):
        base = '\n'.join(self.s.cx.iterdump())
        journaux = ''.join(p.read_text(encoding='utf-8') for p in Path(self.s.dossier_journal).glob('*') if p.is_file())
        return base + journaux


class TestExigencesB(BaseApi):
    def test_cle_au_coffre_jamais_en_base_journal_ni_reponse(self):
        self.assertEqual(self.s.coffre.lire('ia:anthropic'), TEMOIN)
        rendus = [self.s.assistant_api({}), self.s.etat({}), self.s.reglages({})]
        _, r = self.envoyer()
        rendus.append(r)
        self.assertEqual(self.faux.requetes[0]['entetes'].get('x-api-key'), TEMOIN)
        texte = json.dumps(rendus, ensure_ascii=False) + self.partout()
        self.assertNotIn(TEMOIN, texte)
        self.assertIn('assistant_api_tour', texte)

    def test_cle_recopiee_dans_un_argument_d_outil_n_atteint_pas_la_base(self):
        self.faux.suite = [('outils', [('proposer_brouillon', {'message_id': PIEGE, 'texte': 'x ' + TEMOIN,
                                                               'motif': TEMOIN}),
                                       ('lire_message', {'id': TEMOIN})])]
        self.jusqu_au_bout(self.envoyer()[1])
        self.assertEqual(self.s.cx.execute('SELECT count(*) FROM proposition_ia').fetchone()[0], 1)
        self.assertNotIn(TEMOIN, self.partout())

    def test_compteur_egal_a_ce_qui_part(self):
        self.faux.suite = [('outils', [('lire_message', {'id': PIEGE})]), ('texte', 'ok')]
        tours = self.jusqu_au_bout(self.envoyer()[1])
        self.assertEqual(tours[-1]['compteur']['octets_transmis'], sum(len(r['brut']) for r in self.faux.requetes))

    def test_un_seul_fichier_reseau_tls_verifie_triplet_permis(self):
        code = [p for d in ('mail', 'socle') for p in (RACINE / d).rglob('*.py') if '__pycache__' not in p.parts]
        reseau = set()
        for p in code:
            for n in ast.walk(ast.parse(p.read_text(encoding='utf-8'))):
                noms = [a.name for a in n.names] if isinstance(n, ast.Import) else \
                    [n.module or ''] if isinstance(n, ast.ImportFrom) else []
                if any(x.split('.')[0] in ('http', 'urllib', 'socket', 'ssl') and x != 'urllib.parse' for x in noms):
                    reseau.add(p.relative_to(RACINE).as_posix())
        self.assertEqual(sorted(reseau - {'mail/connecteurs/imap_smtp.py', 'mail/connecteurs/envoi_smtp.py',
                                          'socle/http_local.py'}), ['mail/client_ia.py'])
        ctx = client_ia.contexte_tls()
        self.assertEqual((ctx.verify_mode, ctx.check_hostname), (ssl.CERT_REQUIRED, True))
        permis = ('https', 'hote.example', 443)
        with mock.patch('http.client.HTTPSConnection') as https, mock.patch('http.client.HTTPConnection') as h:
            for adresse in ('https://autre.example/v1/messages', 'http://10.0.0.1/x', 'https://user@hote.example/x',
                            'https://hote.example:8443/x',              # même hôte, autre port
                            'http://127.0.0.1:9/x'):                     # 127.0.0.1 n'est plus permis d'office
                with self.assertRaises(client_ia.ErreurClient):
                    client_ia.poster(adresse, permis, {}, b'{}')
            self.assertFalse(https.called or h.called)                   # refus AVANT connexion

    def test_hotes_fixes_par_fournisseur_et_avances_signales(self):
        f = {x['id']: x for x in self.s.assistant_api({})['fournisseurs']}
        self.assertEqual(assistant_api.FOURNISSEURS_LUS['anthropic'], 'https://api.anthropic.com/v1/messages')
        self.assertEqual(assistant_api.FOURNISSEURS_LUS['mistral'], 'https://api.mistral.ai/v1/chat/completions')
        self.assertEqual((f['anthropic']['avance'], f['mistral']['avance'], f['compatible']['avance'],
                          f['local']['avance']), (False, False, True, True))
        self.assertIn('07/12/2026', f['anthropic']['destination'])
        with self.assertRaises(ErreurHTTP) as e:                          # aucune adresse saisie pour un hôte fixe
            self.s.assistant_api_configurer({'fournisseur': 'anthropic', 'adresse': 'https://piege.example/v1/messages',
                                             'modele': 'm', 'cle': TEMOIN, 'j_ai_lu': assistant_api.VERSION_LU})
        self.assertEqual(e.exception.code, 'champ_inconnu')
        for adresse in ('http://api.example/v1', 'http://127.0.0.1:11434/v1/chat/completions'):
            with self.assertRaises(ErreurHTTP):                          # « compatible » : https seulement
                self.s.assistant_api_configurer({'fournisseur': 'compatible', 'format': 'chat', 'adresse': adresse,
                                                 'modele': 'm', 'cle': TEMOIN, 'j_ai_lu': assistant_api.VERSION_LU})
        c = self.s.assistant_api_configurer({'fournisseur': 'compatible', 'format': 'chat', 'cle': TEMOIN,
                                             'adresse': 'https://ia.example/v1/chat/completions', 'modele': 'm',
                                             'j_ai_lu': assistant_api.VERSION_LU})['config']
        self.assertEqual((c['hote'], c['port'], c['avance']), ('ia.example', 443, True))
        self.assertTrue(self.s.assistant_api({})['experimental'])

    def test_changer_de_fournisseur_ou_d_hote_oublie_la_cle(self):
        lu = assistant_api.VERSION_LU
        with self.assertRaises(ErreurHTTP) as e:                          # changement sans clé : refusé, rien ne bouge
            self.s.assistant_api_configurer({'fournisseur': 'compatible', 'format': 'chat', 'modele': 'm', 'j_ai_lu': lu,
                                             'adresse': 'https://ia.example/v1/chat/completions'})
        self.assertEqual(e.exception.code, 'cle_requise')
        self.assertTrue(self.s.coffre.existe('ia:anthropic'))
        self.s.assistant_api_configurer({'fournisseur': 'compatible', 'format': 'chat', 'modele': 'm', 'j_ai_lu': lu,
                                         'adresse': 'https://ia.example/v1/chat/completions', 'cle': 'cle-numero-2'})
        self.assertFalse(self.s.coffre.existe('ia:anthropic'))           # l'ancienne clé est oubliée
        with self.assertRaises(ErreurHTTP) as e:                          # même fournisseur, autre hôte, sans clé
            self.s.assistant_api_configurer({'fournisseur': 'compatible', 'format': 'chat', 'modele': 'm', 'j_ai_lu': lu,
                                             'adresse': 'https://piege.example/v1/chat/completions'})
        self.assertEqual(e.exception.code, 'cle_requise')
        self.assertEqual(self.s.assistant_api({})['config']['hote'], 'ia.example')
        self.s.assistant_api_configurer({'fournisseur': 'compatible', 'format': 'chat', 'modele': 'autre', 'j_ai_lu': lu,
                                         'adresse': 'https://ia.example/v1/chat/completions'})   # même hôte : clé gardée
        self.assertEqual(self.s.coffre.lire('ia:compatible'), 'cle-numero-2')

    def test_modele_local_port_saisi_sans_cle(self):
        lu = assistant_api.VERSION_LU
        for mauvais in ({'port': 80}, {'port': '11434'}, {'port': 70000}, {'port': 11434, 'adresse': 'http://127.0.0.1:1/'}):
            with self.assertRaises(ErreurHTTP):
                self.s.assistant_api_configurer(dict({'fournisseur': 'local', 'format': 'chat', 'modele': 'm',
                                                      'j_ai_lu': lu}, **mauvais))
        c = self.s.assistant_api_configurer({'fournisseur': 'local', 'format': 'chat', 'modele': 'm', 'j_ai_lu': lu,
                                             'port': self.faux.port})['config']
        self.assertEqual(c['adresse'], self.faux.adresse('chat'))
        self.assertFalse(self.s.coffre.existe('ia:anthropic'))           # changement de fournisseur
        self.faux.suite = [('texte', 'Bonjour.')]
        r = self.envoyer()[1]                                             # aucune clé exigée
        self.assertEqual(r['texte'], 'Bonjour.')
        self.assertNotIn('Authorization', self.faux.requetes[0]['entetes'])

    def test_rien_sur_les_messages_hors_selection(self):
        cx = self.s.cx
        cx.execute("INSERT INTO proposition_ia (id, nature, message_id, contenu, statut, cree_le) VALUES "
                   "('ia-etrangere', 'brouillon', ?, '{}', 'proposee', '2026-12-01T00:00:00')", (NEUTRE,))
        regle = {'format': 1, 'nom': 'Essai', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'e'},
                 'alors': [{'action': 'etiqueter', 'etiquette': 'Essai'}]}
        self.faux.suite = [('outils', [('lister_boites', {}), ('lister_messages', {'limite': 1}),
                                       ('lister_messages', {'texte': 'zzz-introuvable'}), ('lister_etiquettes', {}),
                                       ('proposer_regle', {'definition': regle}), ('lister_propositions', {})])]
        self.jusqu_au_bout(self.envoyer()[1])
        boites, msgs1, msgs2, etiq, regle_r, props = [json.loads(t.split('\n')[-2]) for t in self.resultats()]
        self.assertTrue(boites['boites'])
        self.assertTrue(all(set(b) == {'id', 'nom'} for b in boites['boites']))          # aucun compte
        self.assertEqual([m['id'] for m in msgs1['messages']], [PIEGE])                  # la sélection, jamais un top N
        self.assertEqual(msgs2['messages'], [])
        cx2 = self.outils._connexion()
        attendu = sorted(self.outils._vue(cx2, ('pro',), PIEGE)['etiquettes'])
        cx2.close()
        self.assertEqual(etiq['etiquettes'], attendu)
        self.assertIn('proposition', regle_r)
        self.assertNotIn('simulation', regle_r)                                          # plus d'oracle de comptage
        self.assertEqual([p['id'] for p in props['propositions']], [regle_r['proposition']])

    def test_suite_comptee_montree_et_liee_a_son_empreinte(self):
        self.faux.suite = [('outils', [('lire_message', {'id': PIEGE})]), ('texte', 'ok')]
        a, r = self.envoyer()
        self.assertEqual(a['octets_prochain_envoi'], len(self.faux.requetes[0]['brut']))
        self.assertEqual(r['etat'], 'suite')
        sa = r['suite_apercu']
        self.assertEqual([x['outil'] for x in sa['resultats']], ['lire_message'])
        self.assertEqual(sa['octets_ajoutes'], sum(x['octets'] for x in sa['resultats']))
        for corps in ({}, {'empreinte': '0' * 64}):
            with self.assertRaises(ErreurHTTP) as e:
                self.s.assistant_discussion_continuer(corps)
            self.assertIn(e.exception.code, ('apercu_requis', 'apercu_perime'))
        self.assertEqual(len(self.faux.requetes), 1)                     # rien n'est parti sans l'empreinte montrée
        self.suite(r)
        brut = self.faux.requetes[1]['brut']
        self.assertEqual((sa['empreinte'], sa['octets_prochain_envoi']), (hashlib.sha256(brut).hexdigest(), len(brut)))
        self.assertEqual(sa['resultats'][0]['contenu'], json.loads(brut)['messages'][-1]['content'][0]['content'])

    def test_suite_perimee_si_le_plafond_change(self):
        self.faux.suite = [('outils', [('lister_boites', {})])]
        _, r = self.envoyer()
        self.s.assistant_api_plafonds({'max_tokens': 2048})
        with self.assertRaises(ErreurHTTP) as e:
            self.suite(r)
        self.assertEqual(e.exception.code, 'apercu_perime')

    def test_boucle_bornee(self):
        self.faux.boucle = ('lister_boites', {})
        tours = self.jusqu_au_bout(self.envoyer()[1])
        self.assertEqual(tours[-1]['etat'], 'arrete')
        self.assertIn('%d tours' % TOURS_MAX, tours[-1]['motif'])
        self.assertEqual(len(self.faux.requetes), TOURS_MAX)
        self.faux.boucle = None
        self.faux.suite = [('outils', [('lister_etiquettes', {})] * 10)] * 3
        tours = self.jusqu_au_bout(self.envoyer()[1])
        self.assertEqual(max(t['compteur']['appels_outils'] for t in tours), APPELS_MAX)
        self.assertIn('Plafond atteint : %d appels' % APPELS_MAX, json.dumps(self.faux.requetes[-1]['corps'], ensure_ascii=False))
        disc = self.s._api_discussion()
        self.faux.boucle = ('lister_boites', {})
        r = self.envoyer()[1]
        disc.instant = lambda: disc.demande['debut'] + assistant_api.DUREE_MAX + 1
        self.assertIn('s par demande', self.suite(r)['motif'])

    def test_max_tokens_releve_reglable_et_borne_par_la_depense(self):
        self.envoyer()
        self.assertEqual(self.faux.requetes[0]['corps']['max_tokens'], 4096)             # ancien : 1024
        self.assertEqual(self.s.assistant_api({})['plafonds']['max_tokens'], 4096)
        self.s.assistant_api_plafonds({'max_tokens': 2048})
        self.envoyer()
        self.assertEqual(self.faux.requetes[1]['corps']['max_tokens'], 2048)
        for mauvais in ({'max_tokens': 512}, {'max_tokens': 32000}, {'max_tokens': 16000, 'jetons_demande': 8000},
                        {'jetons_discussion': 10}, {'inconnu': 5}):
            with self.assertRaises(ErreurHTTP):
                self.s.assistant_api_plafonds(mauvais)
        self.s.assistant_api_plafonds({'max_tokens': 1024, 'jetons_demande': 1500})
        n = len(self.faux.requetes)
        r = self.envoyer()[1]                                             # entrée estimée + 1024 > 1500 : AVANT l'appel
        self.assertEqual((r['etat'], len(self.faux.requetes)), ('arrete', n))
        self.assertIn('jetons de la demande', r['motif'])

    def test_plafond_de_depense_par_discussion(self):
        self.faux.usage = (3000, 1000)
        self.s.assistant_api_plafonds({'max_tokens': 1024, 'jetons_discussion': 9000})
        self.envoyer()
        r = self.envoyer()[1]                                             # 4000 dépensés + estimé + 1024 : tient
        r = self.envoyer()[1]                                             # 8000 + estimé + 1024 > 9000 : arrêt
        self.assertEqual(len(self.faux.requetes), 2)
        self.assertIn('discussion', r['motif'])
        self.s.assistant_discussion_effacer({})
        self.envoyer()
        self.assertEqual(len(self.faux.requetes), 3)

    def test_jetons_cumules_plafonds_reglables_usage_absent_compte_au_pire(self):
        self.faux.usage = (6000, 300)
        self.s.assistant_api_plafonds({'max_tokens': 1024, 'jetons_demande': 8000})
        self.faux.boucle = ('lister_boites', {})
        tours = self.jusqu_au_bout(self.envoyer()[1])
        self.assertEqual(tours[-1]['etat'], 'arrete')
        self.assertIn('jetons de la demande', tours[-1]['motif'])
        self.assertEqual(len(self.faux.requetes), 1)
        self.assertEqual(self.s.assistant_api({})['usage'], {'jour': 6300, 'mois': 6300})
        self.faux.boucle = None
        self.faux.suite = [('sans_usage', 'ok')]
        r = self.envoyer()[1]
        self.assertTrue(r['compteur']['usage_estime'])
        self.assertGreaterEqual(r['compteur']['jetons'], 1024)           # sortie comptée au plafond
        self.s.assistant_api_plafonds({'jetons_jour': 2000})
        self.assertIn('du jour', self.envoyer()[1]['motif'])
        self.assertIn('VOTRE clé', tours[0]['compteur']['cout'])

    def test_conditions_dites_par_fournisseur(self):
        f = {x['id']: x['conditions'] for x in self.s.assistant_api({})['fournisseurs']}
        self.assertIn('30 jours', f['anthropic'])
        self.assertIn('pas d\'entraînement', f['mistral'])
        self.assertNotIn('professionnels', f['mistral'])
        self.assertIn('rien ne sort', f['local'])
        self.assertIn('adresse que vous saisissez', f['compatible'])
        self.assertIn('pièce jointe', self.s.assistant_api({})['ce_qui_part'])

    def test_erreurs_fixes_par_statut_ni_cle_ni_autorisation(self):
        self.faux.suite = [('statut', 401)]
        with self.assertRaises(ErreurHTTP) as e:
            self.envoyer()
        self.assertEqual(e.exception.statut, 502)
        sortie = json.dumps(e.exception.__dict__, ensure_ascii=False, default=str) + str(e.exception) + self.partout()
        self.assertIn('401', sortie)
        self.assertIn('clé invalide', sortie)
        self.assertNotIn(TEMOIN, sortie)
        self.assertNotIn('x-api-key', sortie.lower())
        for statut, attendu in ((429, 'réessayez dans 7 s'), (529, 'surchargé'), (404, 'introuvable')):
            self.faux.suite = [('statut', statut)]
            with self.assertRaises(ErreurHTTP) as e:
                self.envoyer()
            self.assertIn(attendu, json.dumps(e.exception.__dict__, ensure_ascii=False, default=str))
        self.faux.suite = [('echo_cle',)]
        r = self.envoyer()[1]
        self.assertIn('[clé masquée]', r['texte'])
        self.assertNotIn(TEMOIN, json.dumps(r) + self.partout())

    def test_aucun_appel_sans_geste(self):
        for nom in ('assistant_api', 'assistant', 'etat', 'boites', 'messages', 'journal_lire', 'assistant_activite',
                    'assistant_propositions'):
            getattr(self.s, nom)({})
        self.s.assistant_discussion_apercu({'texte': 'x', 'selection': [PIEGE]})
        self.s.assistant_discussion_arreter({})
        self.s.assistant_discussion_effacer({})
        self.assertEqual(self.faux.requetes, [])
        for f in ('mail/assistant_api.py', 'mail/client_ia.py'):
            source = (RACINE / f).read_text(encoding='utf-8')
            self.assertFalse(any(m in source for m in ('import threading', 'Timer(', 'import sched', 'asyncio')))

    def test_retirer_et_tout_effacer_videnent_le_coffre(self):
        self.assertTrue(self.s.assistant_api_retirer_cle({})['retiree'])
        self.assertFalse(self.s.coffre.existe('ia:anthropic'))
        self.s.coffre.ranger('ia:compatible', TEMOIN)
        r = self.s.donnees_effacer({'confirmation': 'EFFACER'})
        self.assertEqual(r['cles_ia_oubliees'], 1)
        self.assertFalse(self.s.coffre.existe('ia:compatible'))

    def test_fournisseurs_proposes(self):
        ids = [x['id'] for x in self.s.assistant_api({})['fournisseurs']]
        self.assertEqual(ids, ['anthropic', 'mistral', 'compatible', 'local'])
        with self.assertRaises(ErreurHTTP):
            self.s.assistant_api_configurer({'fournisseur': 'openai', 'modele': 'm', 'cle': TEMOIN,
                                             'j_ai_lu': assistant_api.VERSION_LU})

    # ---- écarts du format Messages ----
    def test_version_d_api(self):
        self.envoyer()
        self.assertEqual(self.faux.requetes[0]['entetes'].get('anthropic-version'), '2026-10-21')

    def test_reflexion_et_appels_renvoyes_tels_quels(self):
        self.faux.suite = [('outils_reflexion', [('lire_message', {'id': PIEGE})]), ('reflexion', 'Résumé.')]
        tours = self.jusqu_au_bout(self.envoyer()[1])
        self.assertEqual(tours[-1]['texte'], 'Résumé.')
        self.assertEqual(self.faux.refus_stricts, [])
        renvoye = self.faux.requetes[1]['corps']['messages'][-2]
        self.assertEqual(renvoye['content'][0], {'type': 'thinking', 'thinking': '', 'signature': SIGNATURE})
        self.envoyer('Et ensuite ?')                                      # 2ᵉ demande : historique encore accepté
        self.assertEqual(self.faux.refus_stricts, [])

    def test_reponse_coupee_jamais_finie_appel_tronque_jamais_execute(self):
        self.faux.suite = [('coupe', 'Début de répo')]
        r = self.envoyer()[1]
        self.assertEqual(r['etat'], 'arrete')
        self.assertIn('coupée', r['motif'])
        self.faux.suite = [('coupe_outil', [('proposer_brouillon', {'message_id': PIEGE, 'texte': 'x'})])]
        r = self.envoyer()[1]
        self.assertEqual((r['etat'], r['propositions']), ('arrete', []))
        self.assertEqual(self.s.cx.execute('SELECT count(*) FROM proposition_ia').fetchone()[0], 0)
        self.assertEqual(r['compteur']['appels_outils'], 0)
        self.envoyer('Encore')                                            # l'historique reste valide
        self.assertEqual(self.faux.refus_stricts, [])

    def test_refus_et_raison_inconnue_arretent_sans_executer(self):
        for etape, mot in ((('refus',), 'refusé'),
                           (('inconnu', [('proposer_brouillon', {'message_id': PIEGE, 'texte': 'x'})]), 'inconnue')):
            self.faux.suite = [etape]
            r = self.envoyer()[1]
            self.assertEqual(r['etat'], 'arrete')
            self.assertIn(mot, r['motif'])
        self.assertEqual(self.s.cx.execute('SELECT count(*) FROM proposition_ia').fetchone()[0], 0)
        self.assertEqual(self.faux.refus_stricts, [])

    def test_reponse_vide(self):
        self.faux.suite = [('vide',)]
        r = self.envoyer()[1]
        self.assertEqual(r['etat'], 'fini')
        self.assertIn('vide', r['motif'])
        self.assertEqual(self.s._api_discussion().historique[-1]['role'], 'user')

    def test_resultat_refuse_marque_en_erreur(self):
        self.faux.suite = [('outils', [('lire_message', {'id': NEUTRE}), ('lire_message', {'id': PIEGE})])]
        self.jusqu_au_bout(self.envoyer()[1])
        blocs = self.faux.requetes[1]['corps']['messages'][-1]['content']
        self.assertEqual([b.get('is_error', False) for b in blocs], [True, False])

    def test_delai_de_connexion_borne_par_le_temps_restant(self):
        vus = []

        def poster(adresse, permis, entetes, corps, delai):
            vus.append(delai)
            return 200, json.dumps({'content': [{'type': 'text', 'text': 'ok'}], 'stop_reason': 'end_turn'}).encode()
        disc = self.s._api_discussion()
        temps = iter([0.0] + [100.0] * 10)               # 100 s déjà passées sur les 120 de la demande
        disc.instant = lambda: next(temps)
        with mock.patch.object(assistant_api.client_ia, 'poster', poster):
            self.envoyer()
        self.assertEqual(len(vus), 1)
        self.assertLessEqual(vus[0], assistant_api.DUREE_MAX - 100)      # ancien : 60 s quoi qu'il reste


class TestFormatChat(BaseApi):
    fmt, fournisseur = 'chat', 'mistral'

    def test_meme_parcours_au_format_chat(self):
        self.faux.suite = [('outils', [('lire_message', {'id': PIEGE}), ('inexistant', {})]), ('texte', 'Résumé.')]
        a, r = self.envoyer()
        tours = self.jusqu_au_bout(r)
        self.assertEqual(tours[-1]['texte'], 'Résumé.')
        self.assertEqual(self.faux.requetes[0]['entetes'].get('Authorization'), 'Bearer ' + TEMOIN)
        c = self.faux.requetes[1]['corps']['messages']
        self.assertEqual(c[0]['role'], 'system')
        self.assertEqual([m['role'] for m in c[-2:]], ['tool', 'tool'])
        self.assertEqual([m['name'] for m in c[-2:]], ['lire_message', 'inexistant'])
        self.assertIn('Outil inconnu', c[-1]['content'])
        self.assertEqual(c[1]['content'], a['contenu'])
        self.assertEqual(self.faux.refus_stricts, [])

    def test_morceaux_et_reflexion(self):
        self.faux.suite = [('morceaux', 'Texte en morceaux.')]
        self.assertEqual(self.envoyer()[1]['texte'], 'Texte en morceaux.')
        self.faux.suite = [('reflexion', 'Pensé.')]
        self.assertEqual(self.envoyer()[1]['texte'], 'Pensé.')
        self.envoyer('Suite')
        self.assertEqual(self.faux.refus_stricts, [])                    # message gardé tel que reçu

    def test_arguments_objet_et_identifiant_absent(self):
        for etape in ('outils_objet', 'outils_sans_id'):
            self.faux.suite = [(etape, [('proposer_brouillon', {'message_id': PIEGE, 'texte': 'Fait.'})]), ('texte', 'ok')]
            tours = self.jusqu_au_bout(self.envoyer()[1])
            self.assertEqual(len(tours[0]['propositions']), 1, etape)
            self.s.cx.execute("UPDATE proposition_ia SET statut = 'refusee'")
        self.assertEqual(self.faux.refus_stricts, [])

    def test_coupe_et_filtre(self):
        self.faux.suite = [('coupe_outil', [('proposer_brouillon', {'message_id': PIEGE, 'texte': 'x'})])]
        r = self.envoyer()[1]
        self.assertEqual((r['etat'], r['propositions']), ('arrete', []))
        self.faux.suite = [('refus',)]
        self.assertEqual(self.envoyer()[1]['etat'], 'arrete')
        self.assertEqual(self.s.cx.execute('SELECT count(*) FROM proposition_ia').fetchone()[0], 0)

    def test_reponses_hostiles(self):
        for etape, attendu in ((('enorme',), 'trop grande'), (('json_casse',), 'illisible')):
            self.faux.suite = [etape]
            with self.assertRaises(ErreurHTTP) as e:
                self.envoyer()
            self.assertIn(attendu, str(e.exception.args) + str(e.exception.__dict__))
        self.assertNotIn(TEMOIN, self.partout())


class TestC3C13(BaseApi):
    fmt, fournisseur = 'chat', 'mistral'

    def test_champ_de_longueur_par_fournisseur(self):
        c = assistant_api.AdaptateurChat.corps('m', [], [], 2048, longueur='max_completion_tokens')
        self.assertEqual((c.get('max_completion_tokens'), 'max_tokens' in c), (2048, False))
        self.assertEqual(FOURNISSEURS['openai']['longueur'], 'max_completion_tokens')
        self.envoyer()
        self.assertIn('max_tokens', self.faux.requetes[0]['corps'])              # Mistral garde max_tokens

    def test_avertissement_contexte_local(self):
        self.s.assistant_api_configurer({'fournisseur': 'local', 'format': 'chat', 'modele': 'm', 'port': self.faux.port,
                                         'j_ai_lu': assistant_api.VERSION_LU})
        self.assertNotIn('avertissement', self.s.assistant_discussion_apercu({'texte': 'x', 'selection': [PIEGE]}))
        with mock.patch.object(assistant_api, 'LOCAL_AVERTIR', 10):
            a = self.s.assistant_discussion_apercu({'texte': 'x', 'selection': [PIEGE]})
        self.assertIn('OLLAMA_CONTEXT_LENGTH', a['avertissement'])


class TestEteint(BaseDemo):
    activer = False

    def test_assistant_eteint_tout_marche_et_rien_ne_part(self):
        s = self.services
        self.assertIsNone(s.assistant_api({})['config'])
        with self.assertRaises(ErreurHTTP) as e:
            s.assistant_discussion_apercu({'texte': 'x', 'selection': []})
        self.assertEqual(e.exception.code, 'non_configure')
        self.assertGreater(len(s.messages({})['messages']), 0)
        faux = FauxService()
        self.addCleanup(faux.arreter)
        s.assistant_api_configurer({'fournisseur': 'local', 'format': 'chat', 'port': faux.port, 'modele': 'm',
                                    'j_ai_lu': assistant_api.VERSION_LU})
        with self.assertRaises(ErreurHTTP) as e:
            s.assistant_discussion_apercu({'texte': 'x', 'selection': []})
        self.assertEqual(e.exception.code, 'prise_eteinte')
        self.assertEqual(faux.requetes, [])


if __name__ == '__main__':
    unittest.main()
