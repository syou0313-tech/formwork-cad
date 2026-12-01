# 自走ループの現在地

見張りの最終確認: 2026-12-02 02:35:05

**⚠ C ドライブの空きが 4GB です。開発の区切りでデスクトップの「WSL容量回復」を押してください。**

| 案件 | 状態 | いつから | 理由 | 見張りの動き | 最後に始めた回 | 未回答の問い | 最後にやったこと |
|---|---|---|---|---|---|---|---|
| formwork | paused | 9 時間 31 分前 | PAUSED の印（秘書室が止めている） | - | 12-01 12:33 第 8 回 | 0 件 | 読取のハーネス v2 の S2 に、工区の手 2-6〜2-9（Q4 で工区の候補・人が I3 で確かめる・境の上の部材は片方の工区だけ・拾う工区の外の図に範囲外の印）を試験 14 件つきで入れ、S0… |
| restaurant | blocked | 26 時間 57 分前 | 翔さんの判断待ち（決定16「補助の質を測る」の道具（時給の登録・勤怠の訂正を各6通りの言い方で LINE の受け口から通す）を作り、本物の AI で12通り中12が同じ登録（時給を読む規則の読み落とし2通りを直した）。全検証35/35の後… | 知らせ済み | 11-30 21:46 第 8 回 | 0 件 | 決定16「補助の質を測る」の道具（時給の登録・勤怠の訂正を各6通りの言い方で LINE の受け口から通す）を作り、本物の AI で12通り中12が同じ登録（時給を読む規則の読み落とし2通りを直した）… |
| instagram | paused | 192 時間 35 分前 | PAUSED の印（秘書室が止めている） | - | 11-24 01:35 第 1 回 | 0 件 | 第4版の条件3の締めとして、スマホとパソコンの画面写し12枚を並べた本人に見せる1枚（~/reports/autorun/instagram-content-studio/c3-phone-scre… |

状態: running 動いている／paused 秘書室が止めている／maxiter 最大回数／crash 落ちた／external 外の原因／failstreak 失敗続き／limit 使用率の上限／blocked 判断待ち／done 完成の報告／stop 止める印／never 未起動

止める: `touch /home/syou/.claude/autorun/state/<案件>/STOP`（今の回で止まる）／`PAUSED`（外すまで起こさない）。kill では止まらない（見張りが起こし直す）。
再開: `touch /home/syou/.claude/autorun/state/<案件>/RESUME`（5 分以内に見張りが起こす）。
同時に動かすのは 2 本まで。空きが無い間は「順番待ち」になり、最後に始めたのが古い案件から起こす。

## Codex の担当の現在地

走らせ役の最終確認: 2026-12-02 02:35:05

| 担当 | 状態 | いつから | 今のステップ・理由 | 順番待ち | 最後に済んだステップ |
|---|---|---|---|---|---|
| formwork-ahead1 | running | 11 分前 | T-V2-C8F（報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C8F.md） | T-V2-C8F  | T-V2-C9 |
| formwork-audit | running | 2 分前 | T-V2-FLOW4-A（報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-FLOW4-A.md） | T-V2-FLOW4-A  | T-V2-C9-A |
| formwork-guard | halt | 37 時間 2 分前 | G27 が問いで止まった。報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G27.md を読み、答えを次のステップに書いてから HALT を消す  | （空） | G27 |
| formwork-sol | running | 7 分前 | T-V2-FLOW5（報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW5.md） | T-V2-FLOW5  | T-V2-FLOW4 |
| formwork-test-speed | empty | 36 時間 47 分前 | 順番待ちが空。司令塔が報告を確かめて次を足す | （空） | S20 |
| formwork-v2prep | running | 7 分前 | T-V2-PERF1（報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PERF1.md） | T-V2-PERF1  | T-V2-PRE15 |

状態: running 渡したステップを実行中／manual 手で渡した仕事を実行中／empty 順番待ちが空（司令塔が足す）／limit Codex の使用枠の上限／retry 失敗の後のやり直し待ち／halt 止まった（問い・失敗続き。司令塔が報告を読んで `HALT` を消す）／paused 止めている

足す: `/home/syou/.claude/autorun/lanes/queue/<担当>/NN-<名前>.md` を置く（5 分以内に渡る）。止める: `touch /home/syou/.claude/autorun/lanes/state/<担当>/PAUSED`。

## GitHub への同期（formwork-cad）

最終確認: 2026-12-02 02:30:19　GitHub に無い commit: **54 件**（一番古い物 19 時間前）　main と GitHub の main の差: 0 件（反映済みの main は、反映の道具が止まっていて先端が 10 分変わらなければ自動で送る）

| 枝 | 手元 | GitHub | 状態 |
|---|---|---|---|
| feat/wall-bands → feat/wall-bands | 9ba0a16c5 | 9ba0a16c5 | 一致 |
| codex/guard → codex/guard | 08cbe8a0e | 08cbe8a0e | 一致 |
| codex/test-speed → codex/test-speed | 4648701fe | 4648701fe | 一致 |
| ops/board → ops/board | 0bdad7e0a | 0bdad7e0a | 一致 |
| main → mirror/main | e08181b20 | e08181b20 | 一致 |

要対応:
- GitHub に無い commit が 54 件（基準 20 件）

記録: /home/syou/.claude/autorun/sync/sync.log　止める: touch /home/syou/.claude/autorun/sync/STOP
