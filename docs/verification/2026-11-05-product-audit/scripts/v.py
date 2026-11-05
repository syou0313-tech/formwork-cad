#!/usr/bin/env python3
"""主担当の裏取り（隔離環境 3811/8811 専用）。稼働環境には送らない。"""
import json, subprocess, sys, time, urllib.request, urllib.error, http.cookiejar, io, uuid, re
UI='http://127.0.0.1:3811'; API='http://127.0.0.1:8811'
XFF='198.51.100.30'
PW='Audit-Local-2026!'
for u in (UI,API):
    assert re.search(r':(3811|8811)$',u)

class C:
    def __init__(s, base=API, xff=XFF):
        s.base=base; s.xff=xff; s.jar=http.cookiejar.CookieJar()
        s.op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(s.jar))
    def req(s,m,p,js=None,data=None,headers=None,timeout=120,base=None):
        b=(base or s.base)
        assert re.search(r':(3811|8811)$',b)
        h={'X-Forwarded-For':s.xff}
        if headers: h.update(headers)
        body=None
        if js is not None:
            body=json.dumps(js).encode(); h['Content-Type']='application/json'
        elif data is not None:
            body=data
        r=urllib.request.Request(b+p,data=body,headers=h,method=m)
        t=time.time()
        try:
            with s.op.open(r,timeout=timeout) as x:
                raw=x.read(); code=x.status
        except urllib.error.HTTPError as e:
            raw=e.read(); code=e.code
        d=time.time()-t
        try: j=json.loads(raw)
        except Exception: j=raw[:200].decode('utf-8','replace')
        return code,j,round(d,2)
    def login(s,email):
        c,j,_=s.req('POST','/api/auth/login',{'email':email,'password':PW})
        assert c==200,(c,j)
        return j

def multipart(fields,files):
    bd='----v'+uuid.uuid4().hex
    out=io.BytesIO()
    for k,v in fields.items():
        out.write(f'--{bd}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    for k,(fn,ct,bytes_) in files.items():
        out.write(f'--{bd}\r\nContent-Disposition: form-data; name="{k}"; filename="{fn}"\r\nContent-Type: {ct}\r\n\r\n'.encode())
        out.write(bytes_); out.write(b'\r\n')
    out.write(f'--{bd}--\r\n'.encode())
    return out.getvalue(),{'Content-Type':f'multipart/form-data; boundary={bd}'}

def sh(cmd,inp=None):
    return subprocess.run(cmd,shell=True,capture_output=True,text=True,input=inp)
