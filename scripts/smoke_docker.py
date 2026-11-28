"""Authenticated Docker/MariaDB smoke test using only synthetic data and stdlib."""
import http.cookiejar
import re
import urllib.parse
import urllib.request
from pathlib import Path

base='http://127.0.0.1:8080'
opener=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
page=opener.open(base+'/login').read().decode()
token=re.search(r'name="csrf_token" value="([^"]+)"',page).group(1)
password=Path('.secrets/bootstrap_admin_password').read_text().strip()
body=urllib.parse.urlencode({'username':'admin@example.test','password':password,'csrf_token':token}).encode()
response=opener.open(base+'/login',body)
assert response.url.endswith('/index'), response.url
for path in ['/patients','/config','/templateforms','/dicomconversion','/dicomsettings','/users','/users/new','/profile']:
    response=opener.open(base+path)
    assert response.status==200 and '/login' not in response.url, path
print('Docker login and clinic pages passed')
