# 自走ループの現在地

見張りの最終確認: 2026-11-28 16:45:02

| 案件 | 状態 | いつから | 理由 | 見張りの動き | 最後に始めた回 | 未回答の問い | 最後にやったこと |
|---|---|---|---|---|---|---|---|
| formwork | running | 16 時間 24 分前 | 動いている | - | 11-28 16:34 第 17 回 | 0 件 | W5 の (2) として、全部の頁に行き先を付ける台帳を作り、見張り「拾う物」の頁の数えをそれに置き換えて公開環境へ反映した（997ee28・全体試験 6,960 passed・予行 8/8・事後 … |
| restaurant | paused | 110 時間 45 分前 | PAUSED の印（秘書室が止めている） | - | 11-23 23:20 第 6 回 | 0 件 | 全検証 35/35（fda1e4b）を通し、第122〜125回の分を開発用 LINE へ反映した（migration なし・件数一致・AI の形の確認 10/10）。配る画面が試験用の組み立てを指し… |
| instagram | paused | 110 時間 45 分前 | PAUSED の印（秘書室が止めている） | - | 11-24 01:35 第 1 回 | 0 件 | 第4版の条件3の締めとして、スマホとパソコンの画面写し12枚を並べた本人に見せる1枚（~/reports/autorun/instagram-content-studio/c3-phone-scre… |

状態: running 動いている／paused 秘書室が止めている／maxiter 最大回数／crash 落ちた／external 外の原因／failstreak 失敗続き／limit 使用率の上限／blocked 判断待ち／done 完成の報告／stop 止める印／never 未起動

止める: `touch /home/syou/.claude/autorun/state/<案件>/STOP`（今の回で止まる）／`PAUSED`（外すまで起こさない）。kill では止まらない（見張りが起こし直す）。
再開: `touch /home/syou/.claude/autorun/state/<案件>/RESUME`（5 分以内に見張りが起こす）。
同時に動かすのは 1 本まで。空きが無い間は「順番待ち」になり、最後に始めたのが古い案件から起こす。

## Codex の担当の現在地

走らせ役の最終確認: 2026-11-28 16:45:01

| 担当 | 状態 | いつから | 今のステップ・理由 | 順番待ち | 最後に済んだステップ |
|---|---|---|---|---|---|
| formwork-guard | running | 0 分前 | G17（報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G17.md） | G17  | G16 |
| formwork-test-speed | running | 0 分前 | S14（報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S14.md） | S14  | S13 |

状態: running 渡したステップを実行中／manual 手で渡した仕事を実行中／empty 順番待ちが空（司令塔が足す）／limit Codex の使用枠の上限／retry 失敗の後のやり直し待ち／halt 止まった（問い・失敗続き。司令塔が報告を読んで `HALT` を消す）／paused 止めている

足す: `/home/syou/.claude/autorun/lanes/queue/<担当>/NN-<名前>.md` を置く（5 分以内に渡る）。止める: `touch /home/syou/.claude/autorun/lanes/state/<担当>/PAUSED`。

## GitHub への同期（formwork-cad）

最終確認: 2026-11-28 16:40:21　GitHub に無い commit: **0 件**（一番古い物 0 時間前）　main と GitHub の main の差: 4 件（反映済みの main は、反映の道具が止まっていて先端が 10 分変わらなければ自動で送る）

| 枝 | 手元 | GitHub | 状態 |
|---|---|---|---|
| feat/wall-bands → feat/wall-bands | 748648164 | 748648164 | 一致 |
| codex/guard → codex/guard | fec0b0ad3 | fec0b0ad3 | 一致 |
| codex/test-speed → codex/test-speed | 1c7af68f9 | 1c7af68f9 | 一致 |
| ops/board → ops/board | 03185d7fe | 03185d7fe | 一致 |
| main → mirror/main | 997ee2875 | d37c261fd | 未同期 |

記録: /home/syou/.claude/autorun/sync/sync.log　止める: touch /home/syou/.claude/autorun/sync/STOP
