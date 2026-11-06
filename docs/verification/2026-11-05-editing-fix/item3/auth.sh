#!/bin/bash
# 認証の経路と回数制限を 3821（Next の rewrite）で確かめる。Cookie の値は出さない
UI=http://127.0.0.1:3821; PW='Audit-Local-2026!'; D=$(dirname "$0"); J=$D/cj.txt; XFF=198.51.100.71
mask(){ sed -E 's/((access_token|refresh_token)=)[^;]*/\1***/I'; }
echo "--- ログイン（http の時）"; curl -s -i -c $J -H "X-Forwarded-For: $XFF" -H 'Content-Type: application/json' -d "{\"email\":\"owner-e@audit-e.example.com\",\"password\":\"$PW\"}" $UI/api/auth/login | grep -iE '^HTTP|^set-cookie' | mask
echo "--- ログイン（https の時。ngrok が付ける X-Forwarded-Proto）"; curl -s -i -H "X-Forwarded-For: $XFF" -H 'X-Forwarded-Proto: https' -H 'Content-Type: application/json' -d "{\"email\":\"owner-e@audit-e.example.com\",\"password\":\"$PW\"}" $UI/api/auth/login | grep -iE '^HTTP|^set-cookie' | mask
echo "--- me"; curl -s -o /dev/null -w '%{http_code}\n' -b $J -H "X-Forwarded-For: $XFF" $UI/api/auth/me
echo "--- me（未ログイン）"; curl -s -w ' %{http_code}\n' -H "X-Forwarded-For: $XFF" $UI/api/auth/me | cut -c1-120
echo "--- 更新"; curl -s -i -b $J -c $J -X POST -H "X-Forwarded-For: $XFF" $UI/api/auth/refresh | grep -iE '^HTTP|^set-cookie' | mask
echo "--- 誤ったパスワード"; curl -s -w ' %{http_code}\n' -H "X-Forwarded-For: $XFF" -H 'Content-Type: application/json' -d '{"email":"owner-e@audit-e.example.com","password":"wrong"}' $UI/api/auth/login | cut -c1-160
echo "--- ログアウト"; curl -s -i -b $J -c $J -X POST -H "X-Forwarded-For: $XFF" $UI/api/auth/logout | grep -iE '^HTTP|^set-cookie' | mask
echo "--- ログアウト後の me"; curl -s -o /dev/null -w '%{http_code}\n' -b $J -H "X-Forwarded-For: $XFF" $UI/api/auth/me
echo "--- 招待の受諾"
curl -s -c $J -H "X-Forwarded-For: $XFF" -H 'Content-Type: application/json' -d "{\"email\":\"owner-e@audit-e.example.com\",\"password\":\"$PW\"}" $UI/api/auth/login >/dev/null
EM="item3-$(date +%s)@audit-e.example.com"
TOKEN=$(curl -s -b $J -H "X-Forwarded-For: $XFF" -H 'Content-Type: application/json' -d "{\"email\":\"$EM\",\"role\":\"member\"}" $UI/api/invitations | python3 -I -c 'import sys,json;print(json.load(sys.stdin)["invitation_link"].rsplit("/",1)[-1])')
curl -s -o /dev/null -w 'verify %{http_code}\n' -H "X-Forwarded-For: $XFF" $UI/api/invitations/verify/$TOKEN
curl -s -i -H "X-Forwarded-For: $XFF" -H 'Content-Type: application/json' -d "{\"token\":\"$TOKEN\",\"password\":\"$PW\",\"full_name\":\"第3項確認\"}" $UI/api/invitations/accept | grep -iE '^HTTP|^set-cookie' | mask
echo "--- 回数制限: 同じ右端で左側を変えても 11 回目で止まる（存在しないアドレス）"
for i in $(seq 1 11); do curl -s -o /dev/null -w '%{http_code} ' -H "X-Forwarded-For: 192.0.2.$i, 203.0.113.50" -H 'Content-Type: application/json' -d "{\"email\":\"nobody$i@example.com\",\"password\":\"x\"}" $UI/api/auth/login; done; echo
echo "--- 別の右端は別の枠"; curl -s -o /dev/null -w '%{http_code}\n' -H "X-Forwarded-For: 192.0.2.1, 203.0.113.51" -H 'Content-Type: application/json' -d '{"email":"nobody@example.com","password":"x"}' $UI/api/auth/login
echo "--- backend へ直接: 見出しを変えても枠は増えない（接続元の枠）"
for i in $(seq 1 11); do curl -s -o /dev/null -w '%{http_code} ' -H "X-Forwarded-For: 192.0.2.$i" -H 'Content-Type: application/json' -d "{\"email\":\"nobodyd$i@example.com\",\"password\":\"x\"}" http://127.0.0.1:8821/api/auth/login; done; echo
echo "--- メールアドレス単位: 接続元を変えても 11 回目で止まる"
for i in $(seq 1 11); do curl -s -o /dev/null -w '%{http_code} ' -H "X-Forwarded-For: 203.0.113.$((100+i))" -H 'Content-Type: application/json' -d '{"email":"item3-target@example.com","password":"x"}' $UI/api/auth/login; done; echo
