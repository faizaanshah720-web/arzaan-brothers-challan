#!/usr/bin/env python3
"""Arzaan Brothers Challan shared sync server (Python standard library only)."""
from http.server import ThreadingHTTPServer, SimpleHTTPRequestHandler
from pathlib import Path
import sqlite3, json, os, secrets, hashlib, hmac, time, threading, webbrowser, socket
from http.cookies import SimpleCookie
from urllib.parse import urlparse

BASE=Path(__file__).resolve().parent
DATA_DIR=Path(os.environ.get('CHALLAN_DATA_DIR', str(BASE)))
DATA_DIR.mkdir(parents=True, exist_ok=True)
DB=DATA_DIR/'challan-shared.sqlite3'
CRED=DATA_DIR/'server-credentials.json'
PORT=int(os.environ.get('PORT', os.environ.get('CHALLAN_PORT','8765')))
SECURE_COOKIE=os.environ.get('CHALLAN_SECURE_COOKIE','false').lower() in ('1','true','yes')
SESSIONS={}
LOCK=threading.RLock()

def init():
    if not CRED.exists():
        user=os.environ.get('CHALLAN_USER','admin')
        password=os.environ.get('CHALLAN_PASSWORD') or secrets.token_urlsafe(12)
        salt=secrets.token_bytes(16)
        digest=hashlib.pbkdf2_hmac('sha256',password.encode(),salt,240000)
        CRED.write_text(json.dumps({'user':user,'salt':salt.hex(),'hash':digest.hex()}),encoding='utf8')
        # Credentials are stored only as a salted PBKDF2 hash; never write plaintext passwords to disk.
        if not os.environ.get('CHALLAN_PASSWORD'):
            print('WARNING: generated password is shown once below; save it securely.')
            print(f'Initial login username: {user}\nInitial login password: {password}')
    con=sqlite3.connect(DB)
    con.execute('CREATE TABLE IF NOT EXISTS challans (id TEXT PRIMARY KEY, no TEXT, challan_date TEXT, updated_at TEXT, deleted INTEGER, payload TEXT)')
    con.execute('CREATE TABLE IF NOT EXISTS parties (id TEXT PRIMARY KEY, updated_at TEXT, deleted INTEGER, payload TEXT)')
    con.commit(); con.close()

def authenticated(handler):
    raw=handler.headers.get('Cookie','')
    c=SimpleCookie();
    try: c.load(raw)
    except Exception: pass
    morsel=c.get('challan_session')
    token=morsel.value if morsel else ''
    with LOCK: return SESSIONS.get(token)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*a,**kw): super().__init__(*a,directory=str(BASE),**kw)
    def log_message(self,fmt,*args): print('[%s] %s'%(self.log_date_time_string(),fmt%args))
    def send_json(self,status,obj,extra=None):
        data=json.dumps(obj,ensure_ascii=False).encode()
        self.send_response(status); self.send_header('Content-Type','application/json; charset=utf-8'); self.send_header('Cache-Control','no-store'); self.send_header('Content-Length',str(len(data)))
        for k,v in (extra or {}).items(): self.send_header(k,v)
        self.end_headers(); self.wfile.write(data)
    def body(self):
        n=int(self.headers.get('Content-Length','0'))
        if n>8_000_000: raise ValueError('Request too large')
        return json.loads(self.rfile.read(n) or b'{}')
    def do_GET(self):
        path=urlparse(self.path).path
        if path == '/':
            self.send_response(302); self.send_header('Location','/index.html'); self.end_headers(); return
        # Never expose server code, credentials, database files, or directory listings.
        if path.endswith('/') or Path(path).name in {'server-credentials.json','challan-shared.sqlite3','LOGIN-DETAILS.txt','sync-server.py'} or path.endswith(('.py','.sqlite','.sqlite3','.db')):
            return self.send_error(404) 
        if path=='/api/auth/session':
            user=authenticated(self); return self.send_json(200,{'required':True,'authenticated':bool(user),'user':user or None})
        if path=='/api/health': return self.send_json(200,{'ok':True,'service':'Arzaan Challan Sync'})
        if path=='/functions/v1/app/api/challans':
            if not authenticated(self): return self.send_json(401,{'error':'Login required'})
            con=sqlite3.connect(DB); con.row_factory=sqlite3.Row
            rows=con.execute('SELECT * FROM challans').fetchall(); parties=con.execute('SELECT * FROM parties').fetchall(); con.close()
            def cv(r): return {'id':r['id'],'no':r['no'],'challan_date':r['challan_date'],'updated_at':r['updated_at'],'deleted':bool(r['deleted']),'payload':json.loads(r['payload'] or '{}')}
            def pv(r): return {'id':r['id'],'updated_at':r['updated_at'],'deleted':bool(r['deleted']),'payload':json.loads(r['payload'] or '{}')}
            return self.send_json(200,{'items':[cv(r) for r in rows],'parties':[pv(r) for r in parties]})
        return super().do_GET()
    def do_POST(self):
        path=urlparse(self.path).path
        if path=='/api/auth/login':
            try: data=self.body(); cred=json.loads(CRED.read_text(encoding='utf8'))
            except Exception: return self.send_json(400,{'error':'Invalid request'})
            user=str(data.get('username','')).strip(); password=str(data.get('password',''))
            digest=hashlib.pbkdf2_hmac('sha256',password.encode(),bytes.fromhex(cred['salt']),240000).hex()
            if user.casefold()!=cred['user'].casefold() or not hmac.compare_digest(digest,cred['hash']): return self.send_json(401,{'error':'Invalid username or password'})
            token=secrets.token_urlsafe(32)
            with LOCK: SESSIONS[token]=cred['user']
            return self.send_json(200,{'user':cred['user']},{'Set-Cookie':f'challan_session={token}; Path=/; HttpOnly; SameSite=Lax; Max-Age=2592000' + ('; Secure' if SECURE_COOKIE else '')})
        if path=='/api/auth/logout':
            raw=self.headers.get('Cookie',''); c=SimpleCookie()
            try: c.load(raw)
            except Exception: pass
            m=c.get('challan_session')
            if m:
                with LOCK: SESSIONS.pop(m.value,None)
            return self.send_json(200,{'ok':True},{'Set-Cookie':'challan_session=; Path=/; HttpOnly; SameSite=Lax; Max-Age=0' + ('; Secure' if SECURE_COOKIE else '')})
        return self.send_json(404,{'error':'Not found'})
    def do_PUT(self):
        path=urlparse(self.path).path
        if path not in ('/functions/v1/app/api/challans','/functions/v1/app/api/parties'): return self.send_json(404,{'error':'Not found'})
        if not authenticated(self): return self.send_json(401,{'error':'Login required'})
        try:
            d=self.body(); ident=str(d.get('id','')); stamp=str(d.get('updatedAt',''))
            if not ident or not stamp: return self.send_json(400,{'error':'Missing id or updatedAt'})
            deleted=1 if d.get('deleted') else 0
            payload=json.dumps(d.get('payload') or {},ensure_ascii=False,separators=(',',':'))
            con=sqlite3.connect(DB)
            if path.endswith('/challans'):
                con.execute('INSERT INTO challans VALUES (?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET no=excluded.no, challan_date=excluded.challan_date, updated_at=excluded.updated_at, deleted=excluded.deleted, payload=excluded.payload WHERE excluded.updated_at > challans.updated_at',(ident,str(d.get('no','')),str(d.get('date','')),stamp,deleted,payload))
            else:
                con.execute('INSERT INTO parties VALUES (?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET updated_at=excluded.updated_at, deleted=excluded.deleted, payload=excluded.payload WHERE excluded.updated_at > parties.updated_at',(ident,stamp,deleted,payload))
            con.commit(); con.close(); return self.send_json(200,{'ok':True,'id':ident})
        except Exception as e: return self.send_json(400,{'error':str(e)})

if __name__=='__main__':
    init()
    host='0.0.0.0'
    print('\nArzaan Brothers Challan Sync Server')
    print(f'Computer: http://127.0.0.1:{PORT}/index.html')
    try:
        s=socket.socket(socket.AF_INET,socket.SOCK_DGRAM); s.connect(('8.8.8.8',80)); ip=s.getsockname()[0]; s.close()
        print(f'Phone (same Wi-Fi): http://{ip}:{PORT}/index.html')
    except Exception: print(f'Phone: use this computer LAN IP, port {PORT}')
    print('Keep this window open while using the app. Ctrl+C stops sync server.\n')
    ThreadingHTTPServer((host,PORT),Handler).serve_forever()
