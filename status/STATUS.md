# 自走ループの現在地

見張りの最終確認: 2026-11-30 20:30:04

**⚠ C ドライブの空きが 18GB です。開発の区切りでデスクトップの「WSL容量回復」を押してください。**

| 案件 | 状態 | いつから | 理由 | 見張りの動き | 最後に始めた回 | 未回答の問い | 最後にやったこと |
|---|---|---|---|---|---|---|---|
| formwork | running | 7 時間 35 分前 | 動いている | - | 11-30 20:18 第 14 回 | 0 件 | 門の見直しは「続ける・順は変えない」と判定し見込みを decided.md に書いた。T-M0 の (2) の 1 まとまり目として、図ごとの読みの壁の厚さ・長さ・高さを出どころつきの値の契約にし、… |
| restaurant | running | 4 時間 13 分前 | 動いている | - | 11-30 20:15 第 6 回 | 0 件 | 優先 0' c：デモの実在の店の版のデスラーの判断の流れの図（勤怠の訂正・押し忘れ・知らせ・人の登録・店の運営の決まりを新しく描き、店／会社の設定で変わる分岐に印）を ~/reports/autor… |
| instagram | paused | 162 時間 30 分前 | PAUSED の印（秘書室が止めている） | - | 11-24 01:35 第 1 回 | 0 件 | 第4版の条件3の締めとして、スマホとパソコンの画面写し12枚を並べた本人に見せる1枚（~/reports/autorun/instagram-content-studio/c3-phone-scre… |

状態: running 動いている／paused 秘書室が止めている／maxiter 最大回数／crash 落ちた／external 外の原因／failstreak 失敗続き／limit 使用率の上限／blocked 判断待ち／done 完成の報告／stop 止める印／never 未起動

止める: `touch /home/syou/.claude/autorun/state/<案件>/STOP`（今の回で止まる）／`PAUSED`（外すまで起こさない）。kill では止まらない（見張りが起こし直す）。
再開: `touch /home/syou/.claude/autorun/state/<案件>/RESUME`（5 分以内に見張りが起こす）。
同時に動かすのは 2 本まで。空きが無い間は「順番待ち」になり、最後に始めたのが古い案件から起こす。

## Codex の担当の現在地

走らせ役の最終確認: 2026-11-30 20:30:04

| 担当 | 状態 | いつから | 今のステップ・理由 | 順番待ち | 最後に済んだステップ |
|---|---|---|---|---|---|
| formwork-guard | halt | 6 時間 57 分前 | G27 が問いで止まった。報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G27.md を読み、答えを次のステップに書いてから HALT を消す  | （空） | G27 |
| formwork-test-speed | empty | 6 時間 42 分前 | 順番待ちが空。司令塔が報告を確かめて次を足す | （空） | S20 |

状態: running 渡したステップを実行中／manual 手で渡した仕事を実行中／empty 順番待ちが空（司令塔が足す）／limit Codex の使用枠の上限／retry 失敗の後のやり直し待ち／halt 止まった（問い・失敗続き。司令塔が報告を読んで `HALT` を消す）／paused 止めている

足す: `/home/syou/.claude/autorun/lanes/queue/<担当>/NN-<名前>.md` を置く（5 分以内に渡る）。止める: `touch /home/syou/.claude/autorun/lanes/state/<担当>/PAUSED`。

## GitHub への同期（formwork-cad）

最終確認: 2026-11-30 20:20:17　GitHub に無い commit: **0 件**（一番古い物 0 時間前）　main と GitHub の main の差: 0 件（反映済みの main は、反映の道具が止まっていて先端が 10 分変わらなければ自動で送る）

| 枝 | 手元 | GitHub | 状態 |
|---|---|---|---|
| feat/wall-bands → feat/wall-bands | e8c85c7ef | e8c85c7ef | 一致 |
| codex/guard → codex/guard | 08cbe8a0e | 08cbe8a0e | 一致 |
| codex/test-speed → codex/test-speed | 4648701fe | 4648701fe | 一致 |
| ops/board → ops/board | be2a8eb75 | be2a8eb75 | 一致 |
| main → mirror/main | e08181b20 | e08181b20 | 一致 |

記録: /home/syou/.claude/autorun/sync/sync.log　止める: touch /home/syou/.claude/autorun/sync/STOP
