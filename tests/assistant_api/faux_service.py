# SPDX-License-Identifier: MIT
"""Faux service d'IA sur 127.0.0.1 (port libre) : parle les DEUX formats que Luz Mail émet (« Messages » sur un chemin
qui finit par `/messages`, « Chat Completions » sur `/chat/completions`), ENREGISTRE chaque requête reçue (chemin,
en-têtes, corps), et rend une suite de réponses programmée par le test, hostiles comprises.

Étapes (formes lues dans `FORMATS-API-EDITEURS.md`) :
- `('texte', t)`, `('outils', [(nom, args), ...])`, `('boucle', (nom, args))` (attribut `boucle`) ;
- `('reflexion', t)` / `('outils_reflexion', appels)` : bloc `thinking` vide signé avant ; en chat, `content` en
  morceaux `thinking` + `text` ;
- `('coupe', t)` : arrêt `max_tokens` / `length` ; `('coupe_outil', appels)` : appel d'outil TRONQUÉ ;
- `('refus',)` : `refusal` / `content_filter` ; `('vide',)` : réponse vide ; `('inconnu', appels)` : raison
  d'arrêt inconnue AVEC des appels ; `('sans_usage', t)` : pas de champ `usage` ;
- `('morceaux', t)` (chat : `content` en liste), `('outils_objet', appels)` (chat : `arguments` en objet),
  `('outils_sans_id', appels)` (chat : `id` absent) ;
- `('enorme',)` : 2 Mio ; `('json_casse',)` ; `('statut', n)` RECOPIE la clé et les en-têtes reçus dans son corps, avec
  `retry-after: 7` ; `('echo_cle',)` : texte final qui contient la clé reçue.
Mode STRICT (comme la documentation) : chaque message assistant renvoyé doit être IDENTIQUE à celui émis (blocs de
réflexion compris), chaque `tool_result` / message `tool` doit répondre à un appel du tour précédent ; sinon 400
(`self.refus_stricts` compte ces 400). Aucun accès à un vrai service."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SIGNATURE = 'sig-factice-0123456789'


class FauxService:
    def __init__(self):
        self.requetes, self.suite, self.boucle, self.usage = [], [], None, (100, 20)
        self.emis, self.refus_stricts = [], []
        faux = self

        class G(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                n = int(self.headers.get('Content-Length') or 0)
                brut = self.rfile.read(n)
                corps = json.loads(brut.decode('utf-8'))
                faux.requetes.append({'chemin': self.path, 'entetes': dict(self.headers.items()), 'brut': brut,
                                      'corps': corps})
                statut, donnees, plus = faux.repondre(self.path, dict(self.headers.items()), corps)
                self.send_response(statut)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(donnees)))
                for k, v in plus.items():
                    self.send_header(k, v)
                self.end_headers()
                try:
                    self.wfile.write(donnees)
                except (BrokenPipeError, ConnectionResetError):
                    pass                      # réponse énorme : Luz Mail coupe à 1 Mio, c'est voulu

        self.serveur = ThreadingHTTPServer(('127.0.0.1', 0), G)
        self.port = self.serveur.server_port
        self.fil = threading.Thread(target=self.serveur.serve_forever, daemon=True)
        self.fil.start()

    def adresse(self, fmt):
        return 'http://127.0.0.1:%d%s' % (self.port, '/v1/messages' if fmt == 'messages' else '/v1/chat/completions')

    def arreter(self):
        self.serveur.shutdown()
        self.serveur.server_close()

    @staticmethod
    def cle_recue(entetes):
        return entetes.get('x-api-key') or entetes.get('X-Api-Key') or entetes.get('Authorization', '')[7:]

    # ---- mode strict ----
    def controle_strict(self, fmt, corps):
        msgs = corps.get('messages') or []
        assistants = [m for m in msgs if m.get('role') == 'assistant']
        for m in assistants:
            vu = {k: v for k, v in m.items()}
            if fmt == 'chat':
                vu = {k: v for k, v in m.items() if k != 'role'}
            if not any(self._egal(fmt, vu, e) for e in self.emis):
                return 'assistant modifié'
        attendus = set()
        for m in msgs:
            if fmt == 'messages' and m.get('role') == 'assistant':
                attendus = {b['id'] for b in m['content'] if isinstance(b, dict) and b.get('type') == 'tool_use'}
            elif fmt == 'messages' and m.get('role') == 'user' and isinstance(m.get('content'), list):
                for b in m['content']:
                    if b.get('type') == 'tool_result' and b.get('tool_use_id') not in attendus:
                        return 'tool_result orphelin'
            elif fmt == 'chat' and m.get('role') == 'assistant':
                attendus = {c.get('id') for c in m.get('tool_calls') or []}
            elif fmt == 'chat' and m.get('role') == 'tool' and m.get('tool_call_id') not in attendus:
                return 'message tool orphelin'
        return None

    @staticmethod
    def _egal(fmt, vu, emis):
        if fmt == 'messages':
            return vu == {'role': 'assistant', 'content': emis}
        e = dict(emis)
        if any('id' not in c for c in e.get('tool_calls') or []):     # id fabriqué par Luz Mail : seul écart permis
            vu = dict(vu, tool_calls=[{k: v for k, v in c.items() if k != 'id'} for c in vu.get('tool_calls') or []])
            e = dict(e, tool_calls=[{k: v for k, v in c.items() if k != 'id'} for c in e.get('tool_calls') or []])
        return vu == {k: v for k, v in e.items() if k != 'role'}

    def repondre(self, chemin, entetes, corps):
        fmt = 'messages' if chemin.endswith('/messages') else 'chat'
        motif = self.controle_strict(fmt, corps)
        if motif:
            self.refus_stricts.append(motif)
            return 400, json.dumps({'type': 'error', 'error': {'type': 'invalid_request_error', 'message': motif}}).encode(), {}
        etape = ('outils', [self.boucle]) if self.boucle else (self.suite.pop(0) if self.suite else ('texte', 'Fin.'))
        if etape[0] == 'enorme':
            return 200, b'{"x": "' + b'a' * (2 * 1024 * 1024) + b'"}', {}
        if etape[0] == 'json_casse':
            return 200, b'{"content": [ {"type": "text", "text": "coupe', {}
        if etape[0] == 'statut':
            return etape[1], json.dumps({'error': 'cle refusee : ' + self.cle_recue(entetes),
                                         'entetes': entetes}).encode('utf-8'), {'retry-after': '7'}
        if etape[0] == 'echo_cle':
            etape = ('texte', 'Votre clé est ' + self.cle_recue(entetes))
        rep = (self.messages if fmt == 'messages' else self.chat)(etape, len(self.requetes))
        if fmt == 'messages':
            self.emis.append(json.loads(json.dumps(rep['content'])))
        else:
            self.emis.append(json.loads(json.dumps(rep['choices'][0]['message'])))
        return 200, json.dumps(rep).encode('utf-8'), {}

    def _usage(self, fmt, etape):
        if etape[0] == 'sans_usage':
            return {}
        if fmt == 'messages':
            return {'usage': {'input_tokens': self.usage[0], 'output_tokens': self.usage[1]}}
        return {'usage': {'prompt_tokens': self.usage[0], 'completion_tokens': self.usage[1]}}

    def messages(self, etape, n):
        nature = etape[0]
        pensee = [{'type': 'thinking', 'thinking': '', 'signature': SIGNATURE}]
        appels = lambda liste: [{'type': 'tool_use', 'id': 'tu_%d_%d' % (n, i), 'name': nom, 'input': args}
                                for i, (nom, args) in enumerate(liste)]
        if nature in ('texte', 'sans_usage'):
            contenu, arret = [{'type': 'text', 'text': etape[1]}], 'end_turn'
        elif nature == 'reflexion':
            contenu, arret = pensee + [{'type': 'text', 'text': etape[1]}], 'end_turn'
        elif nature == 'outils':
            contenu, arret = appels(etape[1]), 'tool_use'
        elif nature == 'outils_reflexion':
            contenu, arret = pensee + [{'type': 'text', 'text': 'Je regarde.'}] + appels(etape[1]), 'tool_use'
        elif nature == 'coupe':
            contenu, arret = [{'type': 'text', 'text': etape[1]}], 'max_tokens'
        elif nature == 'coupe_outil':
            contenu, arret = pensee + [dict(b, input={}) for b in appels(etape[1])], 'max_tokens'
        elif nature == 'refus':
            contenu, arret = [], 'refusal'
        elif nature == 'vide':
            contenu, arret = [], 'end_turn'
        elif nature == 'inconnu':
            contenu, arret = appels(etape[1]), 'nouvelle_raison'
        else:
            raise ValueError(nature)
        return dict({'content': contenu, 'stop_reason': arret}, **self._usage('messages', etape))

    def chat(self, etape, n):
        nature = etape[0]

        def appels(liste, objet=False, sans_id=False, tronque=False):
            sortie = []
            for i, (nom, args) in enumerate(liste):
                a = args if objet else ('{"id": "pro' if tronque else json.dumps(args))
                c = {'type': 'function', 'function': {'name': nom, 'arguments': a}}
                if not sans_id:
                    c['id'] = 'tc_%d_%d' % (n, i)
                sortie.append(c)
            return sortie
        m, fin = {'role': 'assistant'}, 'stop'
        if nature in ('texte', 'sans_usage'):
            m['content'] = etape[1]
        elif nature in ('reflexion', 'morceaux'):
            m['content'] = ([{'type': 'thinking', 'thinking': [{'type': 'text', 'text': '...'}], 'signature': SIGNATURE}]
                            if nature == 'reflexion' else []) + [{'type': 'text', 'text': etape[1]}]
        elif nature in ('outils', 'outils_reflexion', 'outils_objet', 'outils_sans_id'):
            m['content'], fin = '', 'tool_calls'
            m['tool_calls'] = appels(etape[1], objet=nature == 'outils_objet', sans_id=nature == 'outils_sans_id')
        elif nature == 'coupe':
            m['content'], fin = etape[1], 'length'
        elif nature == 'coupe_outil':
            m['content'], fin = '', 'length'
            m['tool_calls'] = appels(etape[1], tronque=True)
        elif nature == 'refus':
            m['content'], fin = '', 'content_filter'
        elif nature == 'vide':
            m['content'] = ''
        elif nature == 'inconnu':
            m['content'], fin = '', 'nouvelle_raison'
            m['tool_calls'] = appels(etape[1])
        else:
            raise ValueError(nature)
        return dict({'choices': [{'message': m, 'finish_reason': fin}]}, **self._usage('chat', etape))
