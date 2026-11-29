# 自走ループの現在地

見張りの最終確認: 2026-11-30 03:25:05

**⚠ C ドライブの空きが 28GB です。開発の区切りでデスクトップの「WSL容量回復」を押してください。**

| 案件 | 状態 | いつから | 理由 | 見張りの動き | 最後に始めた回 | 未回答の問い | 最後にやったこと |
|---|---|---|---|---|---|---|---|
| formwork | running | 4 分前 | 動いている | - | 11-30 03:20 第 1 回 | 0 件 | 板 T-K0（工区）の済に足りなかった割り当て後の測定を、答えの棚の全部の再計算で取った（岐阜 82.0%・イエローハット 60.4%・印の付かない差 0・両方 36,083.38㎡ で差 0・数は… |
| restaurant | paused | 145 時間 25 分前 | PAUSED の印（秘書室が止めている） | - | 11-23 23:20 第 6 回 | 0 件 | 全検証 35/35（fda1e4b）を通し、第122〜125回の分を開発用 LINE へ反映した（migration なし・件数一致・AI の形の確認 10/10）。配る画面が試験用の組み立てを指し… |
| instagram | paused | 145 時間 25 分前 | PAUSED の印（秘書室が止めている） | - | 11-24 01:35 第 1 回 | 0 件 | 第4版の条件3の締めとして、スマホとパソコンの画面写し12枚を並べた本人に見せる1枚（~/reports/autorun/instagram-content-studio/c3-phone-scre… |

状態: running 動いている／paused 秘書室が止めている／maxiter 最大回数／crash 落ちた／external 外の原因／failstreak 失敗続き／limit 使用率の上限／blocked 判断待ち／done 完成の報告／stop 止める印／never 未起動

止める: `touch /home/syou/.claude/autorun/state/<案件>/STOP`（今の回で止まる）／`PAUSED`（外すまで起こさない）。kill では止まらない（見張りが起こし直す）。
再開: `touch /home/syou/.claude/autorun/state/<案件>/RESUME`（5 分以内に見張りが起こす）。
同時に動かすのは 1 本まで。空きが無い間は「順番待ち」になり、最後に始めたのが古い案件から起こす。

## Codex の担当の現在地

走らせ役の最終確認: 2026-11-30 03:25:04

| 担当 | 状態 | いつから | 今のステップ・理由 | 順番待ち | 最後に済んだステップ |
|---|---|---|---|---|---|
| formwork-guard | running | 0 分前 | G23（報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G23.md） | G23  | G21 |
| formwork-test-speed | running | 0 分前 | S18（報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S18.md） | S18  | S17 |

状態: running 渡したステップを実行中／manual 手で渡した仕事を実行中／empty 順番待ちが空（司令塔が足す）／limit Codex の使用枠の上限／retry 失敗の後のやり直し待ち／halt 止まった（問い・失敗続き。司令塔が報告を読んで `HALT` を消す）／paused 止めている

足す: `/home/syou/.claude/autorun/lanes/queue/<担当>/NN-<名前>.md` を置く（5 分以内に渡る）。止める: `touch /home/syou/.claude/autorun/lanes/state/<担当>/PAUSED`。

## GitHub への同期（formwork-cad）

最終確認: 2026-11-30 03:20:12　GitHub に無い commit: **0 件**（一番古い物 0 時間前）　main と GitHub の main の差: 0 件（反映済みの main は、反映の道具が止まっていて先端が 10 分変わらなければ自動で送る）

| 枝 | 手元 | GitHub | 状態 |
|---|---|---|---|
| feat/wall-bands → feat/wall-bands | a79305518 | a79305518 | 一致 |
| codex/guard → codex/guard | 1b0a7a471 | 1b0a7a471 | 一致 |
| codex/test-speed → codex/test-speed | 3d6df3009 | 3d6df3009 | 一致 |
| ops/board → ops/board | e877d0b7b | e877d0b7b | 一致 |
| main → mirror/main | 767db57e8 | 767db57e8 | 一致 |

記録: /home/syou/.claude/autorun/sync/sync.log　止める: touch /home/syou/.claude/autorun/sync/STOP
