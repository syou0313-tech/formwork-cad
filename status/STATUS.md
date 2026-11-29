# 自走ループの現在地

見張りの最終確認: 2026-11-29 21:55:02

**⚠ C ドライブの空きが 24GB です。開発の区切りでデスクトップの「WSL容量回復」を押してください。**

| 案件 | 状態 | いつから | 理由 | 見張りの動き | 最後に始めた回 | 未回答の問い | 最後にやったこと |
|---|---|---|---|---|---|---|---|
| formwork | running | 12 時間 29 分前 | 動いている | - | 11-29 21:38 第 14 回 | 0 件 | 板 T-K0 の (4): 人が拾う工区を 1 つ選んだ後の取込で、境の向こうの次の通り芯より先の符号を AI に聞かず、件数を取込の記録と知らせに残した（判断表 ER-SRC-28・関係の試験 1… |
| restaurant | paused | 139 時間 55 分前 | PAUSED の印（秘書室が止めている） | - | 11-23 23:20 第 6 回 | 0 件 | 全検証 35/35（fda1e4b）を通し、第122〜125回の分を開発用 LINE へ反映した（migration なし・件数一致・AI の形の確認 10/10）。配る画面が試験用の組み立てを指し… |
| instagram | paused | 139 時間 55 分前 | PAUSED の印（秘書室が止めている） | - | 11-24 01:35 第 1 回 | 0 件 | 第4版の条件3の締めとして、スマホとパソコンの画面写し12枚を並べた本人に見せる1枚（~/reports/autorun/instagram-content-studio/c3-phone-scre… |

状態: running 動いている／paused 秘書室が止めている／maxiter 最大回数／crash 落ちた／external 外の原因／failstreak 失敗続き／limit 使用率の上限／blocked 判断待ち／done 完成の報告／stop 止める印／never 未起動

止める: `touch /home/syou/.claude/autorun/state/<案件>/STOP`（今の回で止まる）／`PAUSED`（外すまで起こさない）。kill では止まらない（見張りが起こし直す）。
再開: `touch /home/syou/.claude/autorun/state/<案件>/RESUME`（5 分以内に見張りが起こす）。
同時に動かすのは 1 本まで。空きが無い間は「順番待ち」になり、最後に始めたのが古い案件から起こす。

## Codex の担当の現在地

走らせ役の最終確認: 2026-11-29 21:55:02

| 担当 | 状態 | いつから | 今のステップ・理由 | 順番待ち | 最後に済んだステップ |
|---|---|---|---|---|---|
| formwork-guard | empty | 3 時間 25 分前 | 順番待ちが空。司令塔が報告を確かめて次を足す | （空） | G20 |
| formwork-test-speed | empty | 7 時間 20 分前 | 順番待ちが空。司令塔が報告を確かめて次を足す | （空） | S15 |

状態: running 渡したステップを実行中／manual 手で渡した仕事を実行中／empty 順番待ちが空（司令塔が足す）／limit Codex の使用枠の上限／retry 失敗の後のやり直し待ち／halt 止まった（問い・失敗続き。司令塔が報告を読んで `HALT` を消す）／paused 止めている

足す: `/home/syou/.claude/autorun/lanes/queue/<担当>/NN-<名前>.md` を置く（5 分以内に渡る）。止める: `touch /home/syou/.claude/autorun/lanes/state/<担当>/PAUSED`。

## GitHub への同期（formwork-cad）

最終確認: 2026-11-29 21:50:10　GitHub に無い commit: **0 件**（一番古い物 0 時間前）　main と GitHub の main の差: 0 件（反映済みの main は、反映の道具が止まっていて先端が 10 分変わらなければ自動で送る）

| 枝 | 手元 | GitHub | 状態 |
|---|---|---|---|
| feat/wall-bands → feat/wall-bands | ea751ae55 | ea751ae55 | 一致 |
| codex/guard → codex/guard | e8a349889 | e8a349889 | 一致 |
| codex/test-speed → codex/test-speed | b06953abd | b06953abd | 一致 |
| ops/board → ops/board | d19e25851 | d19e25851 | 一致 |
| main → mirror/main | dd14509a0 | dd14509a0 | 一致 |

記録: /home/syou/.claude/autorun/sync/sync.log　止める: touch /home/syou/.claude/autorun/sync/STOP
