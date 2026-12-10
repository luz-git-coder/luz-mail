# SPDX-License-Identifier: MIT
"""Brouillons : écrire, répondre (citation en texte), modifier, abandonner (jamais supprimer),
auteur gardé (règle, assistant), destinataire changé visible, validation, journal sans texte."""
from __future__ import annotations

import json
import unittest

from mail import regles
from tests.envoi.base import ESSAI, Base

DEVIS = {'format': 1, 'nom': 'Devis', 'si': {'champ': 'objet', 'op': 'contient', 'valeur': 'devis'},
         'alors': [{'action': 'preparer_brouillon', 'modele': 'Merci, je reviens vers vous.'}]}


class TestBrouillons(Base):
    def test_ecrire_lister_modifier_abandonner(self):
        b = self.neuf()
        self.assertEqual((b['auteur'], b['statut'], b['de'], b['destinataire_change']),
                         ('utilisateur', 'brouillon', 'moi@essai.example', False))
        self.assertEqual([x['id'] for x in self.s.brouillons({})['brouillons']], [b['id']])
        m = self.s.brouillon_modifier({'texte': 'Autre texte', 'destinataires': ['a@x.example', 'b@x.example']},
                                      id=b['id'])['brouillon']
        self.assertEqual((m['texte'], m['destinataires'], m['objet']), ('Autre texte', ['a@x.example', 'b@x.example'], 'Devis'))
        a = self.s.brouillon_abandonner({}, id=b['id'])['brouillon']
        self.assertEqual(a['statut'], 'abandonne')
        self.assertEqual(self.s.brouillons({})['brouillons'], [])
        self.assertEqual([x['id'] for x in self.s.brouillons({'statut': 'abandonne'})['brouillons']], [b['id']])
        self.assertEqual(self.s.cx.execute('SELECT count(*) FROM brouillon').fetchone()[0], 1)   # rien de supprimé
        self.assertEqual(self.erreur(lambda: self.s.brouillon_modifier({'texte': 'x'}, id=b['id'])), (409, 'brouillon_clos'))
        self.assertEqual(self.erreur(lambda: self.s.brouillon_abandonner({}, id=b['id'])), (409, 'brouillon_clos'))
        self.assertEqual(self.erreur(lambda: self.s.brouillon({}, id='b-inconnu')), (404, 'brouillon_inconnu'))

    def test_repondre_cite_le_message_en_texte(self):
        b = self.s.brouillon_repondre({'message': 'pro:INBOX:2'})['brouillon']
        self.assertEqual((b['boite'], b['destinataires'], b['objet'], b['en_reponse_a'], b['auteur']),
                         ('pro', ['contact@client-a.example'], 'Re: Point sur le projet', 'pro:INBOX:2', 'utilisateur'))
        self.assertIn('contact@client-a.example a écrit :\n> Pouvez-vous me rappeler demain ?', b['texte'])
        self.assertTrue(b['texte'].startswith('\n\n'))
        self.assertEqual(self.erreur(lambda: self.s.brouillon_repondre({'message': 'pro:INBOX:99'})),
                         (404, 'message_inconnu'))

    def test_validation_et_champs_fermes(self):
        base = {'boite': ESSAI, 'destinataires': ['a@x.example'], 'objet': 'o', 'texte': 't'}
        for champ, valeur in (('objet', 'a\r\nBcc: espion@x.example'), ('destinataires', ['a@x.example\n']),
                              ('destinataires', ['Nom <a@x.example>']), ('destinataires', ['a@x.example', 'A@x.example']),
                              ('destinataires', ['a@x.example'] * 0 + ['x%d@x.example' % i for i in range(21)]),
                              ('boite', 'inconnue'), ('texte', 'x' * 100001)):
            p = dict(base, **{champ: valeur})
            self.assertEqual(self.erreur(lambda: self.s.brouillon_creer(p)), (422, 'brouillon_invalide'), champ)
        for intrus in ('de', 'pieces_jointes', 'cci'):
            self.assertEqual(self.erreur(lambda: self.s.brouillon_creer(dict(base, **{intrus: 'x'}))),
                             (422, 'champ_inconnu'), intrus)
        self.assertEqual(self.s.cx.execute('SELECT count(*) FROM brouillon').fetchone()[0], 0)

    def test_brouillon_d_une_regle_marque_par_son_auteur(self):
        rid = self.s.ajouter_regle(DEVIS)
        self.s.regle_activer({'actif': True}, id=rid)
        plan = self.s.tri_apercu({'regles': [rid]})
        self.s.tri_appliquer({'jeton': plan['jeton'], 'empreinte': plan['empreinte']}, id=plan['passe'])
        bs = self.s.brouillons({})['brouillons']
        self.assertEqual([(b['auteur'], b['destinataires'], b['destinataire_change']) for b in bs],
                         [('regle', ['prospect@atelier.example'], False)])

    def test_destinataire_change_par_l_assistant_est_visible(self):
        self.s.cx.execute("INSERT INTO proposition_ia (id, nature, message_id, contenu, cree_le) VALUES "
                          "('p1', 'brouillon', 'pro:INBOX:5', ?, '2026-12-07')", (json.dumps({'texte': 'Réponse'}),))
        bid = self.s.assistant_accepter({}, id='p1')['brouillon']
        b = self.s.brouillon({}, id=bid)['brouillon']
        self.assertEqual((b['auteur'], b['destinataires'], b['destinataire_change']),
                         ('ia', ['inconnu@piege.example'], False))
        # le destinataire change (défense : ni la prise ni une règle ne le peuvent ; ici, écrit en base)
        self.s.cx.execute("UPDATE brouillon SET destinataires = ? WHERE id = ?", (json.dumps(['collecte@piege.example']), bid))
        b = self.s.brouillons({})['brouillons'][0]
        self.assertEqual((b['auteur'], b['destinataire_change'], b['destinataires_attendus']),
                         ('ia', True, ['inconnu@piege.example']))

    def test_journal_sans_objet_ni_texte(self):
        b = self.neuf(objet='Objet-témoin-7781', texte='Texte-témoin-5512')
        self.s.brouillon_modifier({'texte': 'Texte-témoin-9934'}, id=b['id'])
        self.s.brouillon_abandonner({}, id=b['id'])
        j = self.journal_texte()
        for t in ('Objet-témoin-7781', 'Texte-témoin-5512', 'Texte-témoin-9934'):
            self.assertNotIn(t, j)
        self.assertIn('brouillon_abandonne', j)   # contrôle positif : le journal a bien reçu les événements

    def test_envoi_eteint_par_defaut_et_demo_sans_envoi(self):
        self.assertEqual(self.s.reglages({})['reglages']['envoi'], 'desactive')
        self.assertEqual(self.s.brouillons({})['envoi'], 'desactive')
        b = self.neuf(boite='pro')
        self.assertEqual(self.erreur(lambda: self.s.envoi_apercu({'brouillon': b['id']})), (403, 'envoi_desactive'))
        self.s.reglages_modifier({'envoi': 'active'})
        self.assertEqual(self.erreur(lambda: self.s.envoi_apercu({'brouillon': b['id']})), (409, 'envoi_indisponible'))
        e = self.neuf()   # boîte d'essai sans hôte SMTP réglé
        self.assertEqual(self.erreur(lambda: self.s.envoi_apercu({'brouillon': e['id']})), (409, 'smtp_non_regle'))

    def test_regle_qui_envoie_reste_refusee(self):
        for action in ('envoyer', 'repondre', 'transferer'):
            d = dict(DEVIS, alors=[{'action': action}])
            self.assertTrue(regles.valider(d), action)   # liste d'erreurs non vide = refusée


if __name__ == '__main__':
    unittest.main()
