#!/usr/bin/env python3
"""
A fake Laravel app for the load-testing k6 tests. Stdlib only.

  /login                 Breeze-style form login (_token, email, password)
  /admin/login           Filament-style Livewire login. The page carries BOTH a misleading
                         "uri":"\\/admin\\/login" and the real data-update-uri, like stock
                         Filament v5, so a client that picks the wrong one fails.
  /livewire-abc/update   the Livewire update endpoint
  /dashboard /admin /orders/<n> /reports   need a session, else 302 to /login
  /public                no session needed
  /build/assets/app.css  static floor
  /limited               always 429
  anything else          404

Users: admin@x, cust@x (password "secret"); 2fa@x (password "secret", 2FA enabled).
Usage: python3 -I fake_app.py <port>
"""

import html
import json
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

CSRF = 'tok123'
USERS = {'admin@x': 'secret', 'cust@x': 'secret', '2fa@x': 'secret'}
TWO_FA = {'2fa@x'}
SESSIONS = {}
PROTECTED = ('/dashboard', '/admin', '/reports')


def snapshot(email=None, password=None, mfa=None):
    return json.dumps({
        'data': {'data': [{'email': email, 'password': password, 'remember': False}, {'s': 'arr'}],
                 'userUndertakingMultiFactorAuthentication': mfa},
        'memo': {'id': 'abc', 'name': 'Filament\\Auth\\Pages\\Login', 'path': 'admin/login'},
        'checksum': 'x',
    })


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def session_email(self):
        for part in (self.headers.get('Cookie') or '').split(';'):
            k, _, v = part.strip().partition('=')
            if k == 'sess' and v in SESSIONS:
                return SESSIONS[v]
        return None

    def send(self, status, body='', ctype='text/html', headers=None):
        data = body.encode()
        self.send_response(status)
        self.send_header('Content-Type', ctype)
        self.send_header('Content-Length', str(len(data)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def new_session(self, email):
        token = secrets.token_hex(8)
        SESSIONS[token] = email
        return {'Set-Cookie': 'sess={}; Path=/; HttpOnly'.format(token)}

    def body(self):
        n = int(self.headers.get('Content-Length') or 0)
        return self.rfile.read(n).decode() if n else ''

    def do_GET(self):
        path = self.path.split('?', 1)[0]
        if path == '/login':
            return self.send(200, '<html><head><meta name="csrf-token" content="{0}">'
                                  '<link rel="stylesheet" href="/build/assets/app.css"></head>'
                                  '<body><form method="POST" action="/login">'
                                  '<input type="hidden" name="_token" value="{0}"></form></body></html>'.format(CSRF))
        if path == '/admin/login':
            snap = html.escape(snapshot(), quote=True)
            return self.send(200, '<html><head><meta name="csrf-token" content="{0}"></head><body>'
                                  '<script>window.filamentData = {{"uri":"\\/admin\\/login"}}</script>'
                                  '<div wire:snapshot="{1}" wire:id="abc"><form wire:submit="authenticate"></form></div>'
                                  '<script src="/livewire-abc/livewire.js" data-csrf="{0}" '
                                  'data-update-uri="/livewire-abc/update"></script></body></html>'.format(CSRF, snap))
        if path == '/build/assets/app.css':
            return self.send(200, 'body{}', 'text/css')
        if path == '/limited':
            return self.send(429, 'Too Many Requests')
        if path == '/public':
            return self.send(200, '<html>public</html>')
        if path in PROTECTED or path.startswith('/orders/'):
            if self.session_email():
                return self.send(200, '<html>page {}</html>'.format(path))
            return self.send(302, '', headers={'Location': '/login'})
        return self.send(404, 'Not Found')

    def do_POST(self):
        path = self.path.split('?', 1)[0]
        raw = self.body()
        if path == '/login':
            form = {k: v[0] for k, v in parse_qs(raw).items()}
            if form.get('_token') != CSRF:
                return self.send(419, 'Page Expired')
            email, pw = form.get('email'), form.get('password')
            if USERS.get(email) != pw:
                return self.send(302, '', headers={'Location': '/login'})
            if email in TWO_FA:
                return self.send(302, '', headers={'Location': '/two-factor-challenge'})
            headers = self.new_session(email)
            headers['Location'] = '/dashboard'
            return self.send(302, '', headers=headers)
        if path == '/livewire-abc/update':
            if self.headers.get('X-CSRF-TOKEN') != CSRF:
                return self.send(419, 'Page Expired')
            try:
                comp = json.loads(raw)['components'][0]
                snap = json.loads(comp['snapshot'])
            except (ValueError, KeyError, IndexError):
                return self.send(400, 'bad payload')
            if snap.get('memo', {}).get('name') != 'Filament\\Auth\\Pages\\Login':
                return self.send(404, 'component not found')
            updates = comp.get('updates', {})
            email, pw = updates.get('data.email'), updates.get('data.password')
            method = (comp.get('calls') or [{}])[0].get('method')
            if method != 'authenticate' or USERS.get(email) != pw:
                out = {'components': [{'snapshot': snapshot(email), 'effects': {'html': '<div>bad</div>'}}]}
                return self.send(200, json.dumps(out), 'application/json')
            if email in TWO_FA:
                out = {'components': [{'snapshot': snapshot(email, mfa=email), 'effects': {'html': '<div>code</div>'}}]}
                return self.send(200, json.dumps(out), 'application/json')
            out = {'components': [{'snapshot': snapshot(email), 'effects': {'redirect': '/admin'}}]}
            return self.send(200, json.dumps(out), 'application/json', self.new_session(email))
        return self.send(405 if path == '/admin/login' else 404, 'no')


if __name__ == '__main__':
    server = ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), Handler)
    print('ready', flush=True)
    server.serve_forever()
