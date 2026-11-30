# 自走ループの現在地

見張りの最終確認: 2026-11-30 15:25:04

**⚠ C ドライブの空きが 23GB です。開発の区切りでデスクトップの「WSL容量回復」を押してください。**

| 案件 | 状態 | いつから | 理由 | 見張りの動き | 最後に始めた回 | 未回答の問い | 最後にやったこと |
|---|---|---|---|---|---|---|---|
| formwork | running | 2 時間 29 分前 | 動いている | - | 11-30 15:22 第 8 回 | 0 件 | 板 T-D2 の済の記録に残っていた「未測定」を埋めた（黄金の図の組 正しく 16・黙って 1,700・誤って言い切った 5＝同じ指示での AI の揺れ、イエローハット 元請比 0.591→0.60… |
| restaurant | running | 14 分前 | 動いている | - | 11-30 15:24 第 2 回 | 1 件（L-007） | 優先0：デモの店の出退勤の権限を決定15の7項目と突き合わせました。一致は5つ、違いと要確認の3つ（責任者への LINE の知らせ・話し方・責任者が自分で始めた訂正）は問 L-007 に出しました。… |
| instagram | paused | 157 時間 25 分前 | PAUSED の印（秘書室が止めている） | - | 11-24 01:35 第 1 回 | 0 件 | 第4版の条件3の締めとして、スマホとパソコンの画面写し12枚を並べた本人に見せる1枚（~/reports/autorun/instagram-content-studio/c3-phone-scre… |

状態: running 動いている／paused 秘書室が止めている／maxiter 最大回数／crash 落ちた／external 外の原因／failstreak 失敗続き／limit 使用率の上限／blocked 判断待ち／done 完成の報告／stop 止める印／never 未起動

止める: `touch /home/syou/.claude/autorun/state/<案件>/STOP`（今の回で止まる）／`PAUSED`（外すまで起こさない）。kill では止まらない（見張りが起こし直す）。
再開: `touch /home/syou/.claude/autorun/state/<案件>/RESUME`（5 分以内に見張りが起こす）。
同時に動かすのは 2 本まで。空きが無い間は「順番待ち」になり、最後に始めたのが古い案件から起こす。

## Codex の担当の現在地

走らせ役の最終確認: 2026-11-30 15:25:03

| 担当 | 状態 | いつから | 今のステップ・理由 | 順番待ち | 最後に済んだステップ |
|---|---|---|---|---|---|
| formwork-guard | halt | 1 時間 52 分前 | G27 が問いで止まった。報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G27.md を読み、答えを次のステップに書いてから HALT を消す  | （空） | G27 |
| formwork-test-speed | empty | 1 時間 37 分前 | 順番待ちが空。司令塔が報告を確かめて次を足す | （空） | S20 |

状態: running 渡したステップを実行中／manual 手で渡した仕事を実行中／empty 順番待ちが空（司令塔が足す）／limit Codex の使用枠の上限／retry 失敗の後のやり直し待ち／halt 止まった（問い・失敗続き。司令塔が報告を読んで `HALT` を消す）／paused 止めている

足す: `/home/syou/.claude/autorun/lanes/queue/<担当>/NN-<名前>.md` を置く（5 分以内に渡る）。止める: `touch /home/syou/.claude/autorun/lanes/state/<担当>/PAUSED`。

## GitHub への同期（formwork-cad）

最終確認: 2026-11-30 15:20:10　GitHub に無い commit: **0 件**（一番古い物 0 時間前）　main と GitHub の main の差: 0 件（反映済みの main は、反映の道具が止まっていて先端が 10 分変わらなければ自動で送る）

| 枝 | 手元 | GitHub | 状態 |
|---|---|---|---|
| feat/wall-bands → feat/wall-bands | 910152721 | 910152721 | 一致 |
| codex/guard → codex/guard | 08cbe8a0e | 08cbe8a0e | 一致 |
| codex/test-speed → codex/test-speed | 4648701fe | 4648701fe | 一致 |
| ops/board → ops/board | 15eac2e4a | 15eac2e4a | 一致 |
| main → mirror/main | 767db57e8 | 767db57e8 | 一致 |

記録: /home/syou/.claude/autorun/sync/sync.log　止める: touch /home/syou/.claude/autorun/sync/STOP
