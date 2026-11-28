# 自走ループの現在地

見張りの最終確認: 2026-11-29 01:10:06

**⚠ C ドライブの空きが 28GB です。開発の区切りでデスクトップの「WSL容量回復」を押してください。**

| 案件 | 状態 | いつから | 理由 | 見張りの動き | 最後に始めた回 | 未回答の問い | 最後にやったこと |
|---|---|---|---|---|---|---|---|
| formwork | running | 3 時間 59 分前 | 動いている | - | 11-29 00:13 第 5 回 | 1 件（C-021） | W5 の (7) として、見張りの学びのうち図面を読めば済む 4 つ（断面の図の腰壁・立上り、梁のせいの和、独立基礎の縦横、鉄骨の下の基礎柱）を読取の共通の知識（版 2）に足し、全部の読取に送るよう… |
| restaurant | paused | 119 時間 10 分前 | PAUSED の印（秘書室が止めている） | - | 11-23 23:20 第 6 回 | 0 件 | 全検証 35/35（fda1e4b）を通し、第122〜125回の分を開発用 LINE へ反映した（migration なし・件数一致・AI の形の確認 10/10）。配る画面が試験用の組み立てを指し… |
| instagram | paused | 119 時間 10 分前 | PAUSED の印（秘書室が止めている） | - | 11-24 01:35 第 1 回 | 0 件 | 第4版の条件3の締めとして、スマホとパソコンの画面写し12枚を並べた本人に見せる1枚（~/reports/autorun/instagram-content-studio/c3-phone-scre… |

状態: running 動いている／paused 秘書室が止めている／maxiter 最大回数／crash 落ちた／external 外の原因／failstreak 失敗続き／limit 使用率の上限／blocked 判断待ち／done 完成の報告／stop 止める印／never 未起動

止める: `touch /home/syou/.claude/autorun/state/<案件>/STOP`（今の回で止まる）／`PAUSED`（外すまで起こさない）。kill では止まらない（見張りが起こし直す）。
再開: `touch /home/syou/.claude/autorun/state/<案件>/RESUME`（5 分以内に見張りが起こす）。
同時に動かすのは 1 本まで。空きが無い間は「順番待ち」になり、最後に始めたのが古い案件から起こす。

## Codex の担当の現在地

走らせ役の最終確認: 2026-11-29 01:10:05

| 担当 | 状態 | いつから | 今のステップ・理由 | 順番待ち | 最後に済んだステップ |
|---|---|---|---|---|---|
| formwork-guard | empty | 8 時間 23 分前 | 順番待ちが空。司令塔が報告を確かめて次を足す | （空） | G17 |
| formwork-test-speed | empty | 7 時間 22 分前 | 順番待ちが空。司令塔が報告を確かめて次を足す | （空） | S14 |

状態: running 渡したステップを実行中／manual 手で渡した仕事を実行中／empty 順番待ちが空（司令塔が足す）／limit Codex の使用枠の上限／retry 失敗の後のやり直し待ち／halt 止まった（問い・失敗続き。司令塔が報告を読んで `HALT` を消す）／paused 止めている

足す: `/home/syou/.claude/autorun/lanes/queue/<担当>/NN-<名前>.md` を置く（5 分以内に渡る）。止める: `touch /home/syou/.claude/autorun/lanes/state/<担当>/PAUSED`。

## GitHub への同期（formwork-cad）

最終確認: 2026-11-29 01:00:27　GitHub に無い commit: **1 件**（一番古い物 0 時間前）　main と GitHub の main の差: 0 件（反映済みの main は、反映の道具が止まっていて先端が 10 分変わらなければ自動で送る）

| 枝 | 手元 | GitHub | 状態 |
|---|---|---|---|
| feat/wall-bands → feat/wall-bands | 000924833 | 000924833 | 一致 |
| codex/guard → codex/guard | fec0b0ad3 | fec0b0ad3 | 一致 |
| codex/test-speed → codex/test-speed | e67a3caf3 | e67a3caf3 | 一致 |
| ops/board → ops/board | cb18d936c | 01d999e2c | 未同期 |
| main → mirror/main | ec2dcda2f | ec2dcda2f | 一致 |

記録: /home/syou/.claude/autorun/sync/sync.log　止める: touch /home/syou/.claude/autorun/sync/STOP
