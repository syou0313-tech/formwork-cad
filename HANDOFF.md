## 2026-11-11 14:45 JST: 段階 2（構造図の読取）を公開環境へ反映（計画の追記 2・確認 1）

- branch `codex/cad-preflight-bottom-audit` = `feat/real-reading-2` = `267298a`（早送り統合。記録の commit はこの後に続く）。API・処理担当のイメージは不変（`e56384681c74`）。画面は `formwork-cad-frontend:real-reading-2-d53ef53`（`sha256:f3057afc34f9…`）。戻し先はコード `a45e556`・画面 `formwork-cad-frontend:real-reading-3dd46a5`。
- **承認**: 翔さんが plan mode で計画の追記 2 を承認（14:19 JST。`docs/plans/2026-11-11-real-reading-plan.md` の末尾に写し）。確認 1＝段階 2 の反映と push／確認 2＝計算を最後まで通す（1 部材の失敗で止めない・積算の時間の上限・伏図の柱と壁の階の選択）／確認 3＝区分を足せる仕組み（DB の変更 1 件）／答え合わせを 2 回に分ける。**確認 2・3 の公開環境への反映は、検証の後に改めて確認を取る**。完成の線の決定書（`~/.company/ceo/decisions/2026-11-11-formwork-cad-completion-line.md`）に追記を 1 節足した。
- **反映の前の確認**（隔離環境 G・反映するコード `cfe946c`＝製品のコードは `d53ef53` と同じ）: 小さい図面の基礎伏図 1 枚（符号表なし。檀社長が今使っている流れ）を実際の AI で通し、69 部材・556 秒（朝の基準は 66 部材・571 秒。柱 20・基礎 20 は同じ、基礎梁 26 対 25、床 3 対 1。悪化なし）。案内画面の実画面確認は、小さい図面 1 枚の流れ 8 項目・構造図 71 頁の流れ 7 項目とも合格（1366・1920・page error 0・意図しない書込 0。画面も裏側も反映するコード）。隔離環境は片付け済み（残り 0）。
- **反映**（14:36〜14:38 JST・`docs/verification/2026-11-11-real-reading/deploy_stage2.py`）: 直前に DB を退避（非公開 `/home/syou/backups/formwork-cad/real-reading-2-20261111/pre-deploy-20261111T053449Z.sql.gz`・1.85MB・終端行と主要 6 表を確認）→ 待ち 0・直近 10 分の利用 0（最後の操作は 13:00 の取込の中止）→ API → 処理担当の順に停止 → 早送り統合 → 起動（**API の停止 29.7 秒**）→ 画面を実画面で確かめたイメージへ。事後確認 16 項目すべて真。DB の移行なし・数量は変わらない（要再計算の印は 14 件のまま）。
- **公開環境で変わったこと**: 頁の多い PDF は、頁の種類（伏図・断面リスト・柱の符号の図）と階が図名から最初から入る（図名で決まらない頁だけ AI に聞く）。案件に無い階は取込の案内画面で作れる（高さは伏図の注記から候補が入る）。断面リストは階ごとの断面・表の見出しでの種類・鉄骨の区別を読む。符号表にある符号が 1 頁に 90 個以上ある伏図は、符号の一覧を使う読み方で読む（床板は梁で囲まれた区画から作る）。伏図が 1 枚だけ・符号表なしの図面は、これまでの読み方・これまでの画面のまま。
- 反映の後に別のコマンドで確認: 公開 URL の `/api/health`・`/login` が 200、処理担当の応答あり、db/redis/ngrok は作り直されていない、DB の版が不変（案件 15・部材 3,333・要再計算 14）、動いている API と処理担当に段階 2 の部品が読み込まれている。
- **残っている制約（檀社長へ大きな図面一式の取込を案内する前に）**: 6 階ぶんの積算は、公開環境ではまだ最後まで通らない見込み（積算の上限 30 分・1 部材の形の失敗で全体が止まる）。確認 2 として `feat/real-reading-3`（worktree `~/worktrees/formwork-cad/real-reading-3`）で直している（未反映）。従来の読み方の待ち時間は 1 頁 7〜10 分のまま。
- 未確認: 公開 URL にログインした画面での実際の取込（顧客の案件を変えないため未実施）。別の設計事務所の図面・文字の層が無い図面。
- お知らせの下書き `docs/customer-materials/notice-update-2026-11-11.md` に「■頁の多い図面の取込について」と、送る前のメモを足した（送信は翔さん）。
- 費用の目安: 反映の前の確認で約 3.4 米ドル。朝からの合計は約 61 米ドル。
- 次の一手: 確認 2（計算を最後まで通す）→ 答え合わせ 1 回目（全体の面積を元請の合計 44,008.4㎡ と比べる）→ 確認 3（区分）→ 答え合わせ 2 回目。

## 2026-11-11 12:30 JST: 段階 2（構造図を読めるようにする）を実装し、実際の AI で伏図 6 枚を通した（公開環境へは未反映）

- branch `feat/real-reading-2`（起点 `feat/real-reading` = `a45e556`・worktree `~/worktrees/formwork-cad/real-reading-2`）。公開環境・本体の作業ツリーは段階 1 のまま（`a45e556`）。記録の入口 `docs/verification/2026-11-11-real-reading/README.md`「段階 2」。
- **結果**（製品の一括取込・実 HTTP → 処理担当・実際の AI・隔離環境）:
  - 伏図 6 枚＋断面リスト 7 頁＋柱芯線図を 1 回の一括取込で実行（47 分 6 秒・部材 1,796 件）。図面の RC の符号 1,424 個のうち **1,399 個（98.2%）** が、正しい符号・種類・通り芯上の位置で部材になった（基礎 94.5%・1F 100%・2F 99.0%・3F 98.5%・4F 98.8%・RF 98.7%。完了条件は 95% 以上）。部材にならなかった 25 個のうち 13 個は通り芯の範囲の外（凡例・別の小さな図の文字）。
  - 断面リストは、柱リスト 32 マス・大梁リスト 85 マス（符号 × 階）がすべて図面と一致（図面の文字の位置だけから作った正解と照合）。
  - 頁の仕分けは 71 頁を 60 秒（56 頁は図名で決まり、AI に聞くのは 15 頁）。柱芯線図の柱の符号 81 個はすべて通り芯の交点へ割り当て。
  - 取込の案内画面は、実画面 1366・1920 で 7 項目とも合格（役割と階が最初から入る・足りない階を高さの候補つきで作れる・対象外の 57 頁を畳む）。
  - 床板・壁・高さまで入れた版（`31db547`）で 2 階・3 階を通し、立体計算まで完了（39 分 34 秒・部材 904 件・図面の RC の符号 548 個のうち 542 個＝98.9% が部材に）。床板は梁で囲まれた区画から 278 枚（符号の無い区画は注記の既定の S15）、高さの基準が未解決の部材は 2 本だけ。
- **作ったもの**（commit `6fe0028`〜）: 図名での頁の仕分け／断面リストの階・種類・鉄骨／柱の符号の図（役割 `COLUMN_KEY`・案件の設定 `column_marks`）／符号の一覧を使う伏図の読取（`label_anchored_extraction_service.py`）と、符号の文字の位置での点検・読み直し／梁で囲まれた区画から作る床板（`slab_bays.py`）・AI による床の無い区画と符号の無い壁の確認／伏図の注記からの梁の天端・床板と壁の既定の符号（`drawing_text_reading.py`）／高さの既定値／伏図に書かれた柱・独立基礎の符号／読み方の選び方（符号表にある符号が 1 頁 90 個以上・従来の読取が上限で切れた時の読み直し）／取込の案内画面の初期値（`pagePlan.ts`）／費用の歯止め（1 頁 1,200 個）。
- **実測で見つけて直したもの**: 符号の無い柱の仮の名前「C」が鉄骨の符号「C」に引き当たり、柱 72 本と位置の基準が消えた／AI が答える通り芯の位置が実行ごとに揺れ、通り芯の間隔が 8.4m → 9.97m になった／高さの基準が未解決の壁が床を中心に置かれ、立体計算が止まった／小さい図面（66 部材の基礎伏図）でも新しい読み方が選ばれる状態だった／突き合わせの道具が隣の小梁を取り違えていた。詳細は README。
- **検証**: バックエンドの全体試験（隔離・`d53ef53`）は **5,093 件・失敗 0・スキップ 3・終了 0**（1,630 秒）。画面の検証の入口 4 段とも終了 0（試験 **1,069 passed / 5 skipped**・ビルドは反映候補のイメージ `formwork-cad-frontend:real-reading-2-d53ef53`＝`sha256:f3057afc34f9…`）。レビュー 1 回（code-review）: 指摘 10 件をコードで裏取りし、10 件とも直した（`d53ef53`。頁の文字を 2,000 語で切っていた・柱の符号の図が複数枚あると最後の 1 枚しか残らない・図名の階の取り違え・階にまたがる断面リストの行など）。軽い指摘 1 件（鉄骨の警告が、読取の段と符号表の引き当ての段から別の件数で 2 回出ることがある）は残した。
- 費用の目安（入力 10・出力 50 米ドル／百万トークンで計算。請求書は未確認）: 段階 2 の実測で約 36 米ドル（隔離環境 C 5.2・D 5.1・E 16.6・F 8.9）。朝からの合計は約 58 米ドル。
- **分かったこと（段階 3 で扱う）**: この図面の伏図は下の階の柱を描いている（2 階伏図に、柱リストで 1 階にしか無い C3・C5 がある。製品は N 階の柱として入れるので 1 階ぶんずれる）／端部と中央で断面が違う梁（ハンチ付きの PC 大梁 3 種）は表の断面を 1 つしか持てない／鉄骨の柱の柱型・屋上の設備の基礎（EB100）・打放・デッキ・断熱兼用型枠は区分と受け皿が要る／立体計算は 1 部材の形状の失敗で案件全体が止まる。
- **公開環境の利用（記録を読むだけで確認・13:05 JST）**: 段階 1 の反映後、10:22 の一括取込 1 件が 6 分 57 秒で完了した（中止されずに最後まで通った。反映前は 5 分で「詰まっている可能性」と出て中止されていた）。12:52 の一括取込 1 件（別の案件・図面 1 頁）は、7 分 32 秒で利用者が中止した（その時の表示は「AIが図面を読んでいます（7分31秒経過）。1頁に10〜20分かかることがあります」）。要再計算の案件は 15 → 14 件。13:03 の時点で画面が開かれていて（進捗の問い合わせが続いている）、段階 2 の反映の前提の点検は「直近 10 分に利用あり」で止まる。反映は、確認を取ったうえで、利用の無い時間に行う。
- 未確認: 別の設計事務所の図面・文字の層が無い図面（従来の読み方のまま）。符号の無い壁の読取の正しさ（文字で点検できない。確度を下げて警告に出している）。伏図 6 枚を最終の版で通した時の立体計算と数量（最終の版では 2 階・3 階で確認）。公開環境での動作（未反映）。
- 残したこと: 従来の読み方（符号表の無い小さい図面）の待ち時間は 1 頁 7〜10 分のまま（今回は変えていない。12:52 の中止はこの読み方）。積算の時間の上限 30 分は、2 階ぶん 904 部材で 18 分 47 秒かかったので、6 階ぶんでは足りない（取込と同じ形で上げる）。数量は部材を確認済みにしてから出るので、数百部材をまとめて確認する手段が要る。鉄骨の警告が 2 つの段から別の件数で出ることがある。`feat/real-reading-2` は push していない。
- 次の一手: 計画に追記する点（段階 2 の公開環境への反映と push・段階 3 の DB の変更と選べる設定・立体計算が 1 部材の失敗で止まる動き・積算の時間の上限）の確認を取る → 段階 3 → 伏図 6 枚の読み直し → 段階 4（元請の内訳 45 行との答え合わせ）。

## 2026-11-11 10:20 JST: 段階 1（取込の時間の上限・経過の表示・文字の位置）を公開環境へ反映（計画 docs/plans/2026-11-11-real-reading-plan.md）

- branch `codex/cad-preflight-bottom-audit` = `feat/real-reading` = `e87e485`（早送り統合。記録の commit はこの後に続く）。API・処理担当のイメージは不変（`e56384681c74`）。画面は `formwork-cad-frontend:real-reading-3dd46a5`（`sha256:b97acfb72e95…`）。戻し先の画面は `formwork-cad-frontend:quantity-options-20211d8`。
- **反映**（10:14〜10:18 JST・`docs/verification/2026-11-11-real-reading/deploy.py`）: 直前に DB を退避（非公開 `/home/syou/backups/formwork-cad/real-reading-20261111/pre-deploy-20261111T011304Z.sql.gz`・1.8MB・終端行と主要 6 表を確認）→ 待ち 0・直近 10 分の利用 0 → API → 処理担当の順に停止 → 早送り統合 → 起動（**API の停止 35.6 秒**）→ 画面を実画面で確かめたイメージへ。事後確認 16 項目すべて真。DB の移行なし・数量は変わらない（要再計算の印は 15 件のまま）。
- **公開環境で変わったこと**: AI を使う取込の時間の上限が、単頁・一括は 60 分、頁の判定は 15 分 → どれも 24 時間（設定 `IMPORT_TASK_TIME_LIMIT_SECONDS`・実質なし）。AI の応答待ちの間、30 秒ごとに経過が進捗カードに出る（読取の途中で「詰まっている可能性」と出なくなる。本当に止まれば 5 分で出る）。頁の判定は進んでいる限り待つ。図面の上限の表示を実際の 100MB に。回転して保存された PDF の頁で、AI へ渡す文字の位置がずれていたのを修正。1 要求ごとの使用量と所要時間を記録。
- **検証**: バックエンドの全体試験 **4,904 件・失敗 0・スキップ 3**（隔離・`ccb4cab`）。画面の検証の入口 4 段とも終了 0（試験 1,018 passed / 5 skipped）。実画面 1366・1920 で 5 項目とも合格。反映の後に別のコマンドで、公開 URL の `/api/health`・`/login` が 200、処理担当の設定（上限 86,400 秒・実況 30 秒）、db/redis/ngrok が作り直されていないこと、DB の版が不変（案件 15・部材 3,333）を確認。
- 未確認: 公開 URL にログインした画面での実際の取込（顧客の案件を変えないため未実施。同じコードと画面のイメージは隔離環境の実 HTTP → 処理担当で確認済み）。60 分を超える一括取込の実地。
- お知らせの下書き `docs/customer-materials/notice-update-2026-11-11.md` に「■図面の取込の待ち時間について」を足してある（1 枚 10 分ほど・経過が画面に出る）。送信は翔さん。11-10 の下書きの「イエローハットは対象外」は送る前に外す（待てば取り込めていた）。
- 次の一手: 段階 2（構造図を読めるようにする）を `feat/real-reading-2`（worktree `~/worktrees/formwork-cad/real-reading-2`）で継続中。公開環境へは、段階 2 の検証が済んだ時点で計画に追記して確認を取ってから反映する。

## 2026-11-11 09:10 JST: 実際の AI で実務の構造図が読めるかの実測と、時間の上限まわりの修正（計画は承認済み・公開環境へは未反映）

- branch `feat/real-reading`（起点 `a4e1a18`・worktree `~/worktrees/formwork-cad/real-reading`）。本体の作業ツリー・公開環境は未変更。翔さん「今の所は時間の制限は設けません。実行出来る様にして下さい。岐阜薬科大学の一式は、答え合わせにも使えるはずなので意図を理解して下さい。まずは一般的に貰う図面でAIで読めるのかどうか？一般的では無い物も出て来るはずなのでそれは選択肢として選択に追加出来る環境にする。そして選択しないといけない部分はオートで記入する物とする。」。記録の入口 `docs/verification/2026-11-11-real-reading/README.md`。
- **実測の結論**（隔離環境 `live_stack.py`・実際の AI・図面のページ画像は外部の AI へ送信）:
  - 今の製品の読み方では、2 階伏図 1 頁は**読めない**（応答が上限 65,536 で切れて失敗・10 分 28 秒・約 3.8 米ドル・0 件）。
  - 読み方を変えた探り（PDF の文字から符号と位置を先に取り出し、AI には符号ごとに種類・向き・両端だけを答えさせる）では**読める**。伏図 6 枚で符号の 90.8〜98.4%（1,482 個中 1,390 個・93.8%） が文字の位置と一致（基礎 93.5%・1 階 92.0%・2 階 95.0%・3 階 90.8%・4 階 91.1%・屋上 98.4%）。2 階は大梁の端 230 点すべてが通り芯の交点。1 枚 4〜10 分・1.2〜3.0 米ドル。
  - 断面リスト 7 頁は今の製品で読める（3 分 16 秒・217 行）。ただし階ごとの断面が引き当たらない（AI が 2B1・3B1 と階を符号へ付けて返す）・B1 が小梁になる・鉄骨の部材が RC の梁で入る。指示を変えた探り（階を行ごと・種類は表の見出し・鉄骨を分ける）で 3 点とも解消。
  - 11-10 23:48 に檀社長が中止した「イエローハット」の基礎伏図は、直した版で最後まで通った（9 分 31 秒・66 部材・出力は上限の 82%）。**待てば成功していた**。画面は進捗が変わらないと 5 分で「詰まっている可能性」と表示していた。
  - わかったこと: 今の読み方は 80 部材前後が限界。種類は AI の答えでなく符号表（表の見出し）で決める必要（4 階で B1 など 58 本を小梁と答えた）。探りの読み方でも 3 階（符号 271 個）で出力が上限の 86% → 一覧を分けて聞く必要。軽い方のモデルは 74.5% に下がる。柱は柱芯線図の文字（符号 81 個）から取れる。
- **直したもの**（`feat/real-reading`・5 commit）: `0436b4b` 1 要求ごとの使用量と所要時間の記録／`e6d3a7f` 取込（単頁・一括・頁の判定）の時間の上限を設定 `IMPORT_TASK_TIME_LIMIT_SECONDS`（既定 24 時間＝実質なし）へ・AI の応答待ちの間 30 秒ごとに経過を進捗（`ai_note`）へ書く／`3dd46a5` 頁の判定の待ちを「進まなくなった時だけ手動へ」・上限の表示を実際の 100MB に／`9462b1a` 回転して保存された PDF の頁で、AI へ渡す文字の位置がずれていた（幅と高さの取り違え。この構造図では 795 語中 145 語が欠けていた）。
- **検証**: 経過の実況は、実際の AI の応答待ちの間に 30 秒ごとに変わることを実 HTTP → 処理担当の経路で確認。バックエンドの全体試験（隔離・`ccb4cab`）は **4,904 件・失敗 0・スキップ 3・終了 0**（1,685 秒。1 回目は `9462b1a` で 1 件失敗＝帳票の目印の試験が、毎回変わる 16 進の文字列に「999」が入ると落ちる既存の不安定さ。`ccb4cab` で試験を直して取り直した）。画面の検証の入口 4 段とも終了 0（試験は見張りの試験 2 件を足した後で **1,018 passed / 5 skipped**）。実画面（1366×900・1920×900・反映候補のイメージ）は 5 項目とも合格（経過が出る・5 分を過ぎても警告が出ない・実況が止まれば警告が出る・上限の表示が 100MB・頁の判定の待ち）、page error 0・意図しない書込 0。
- 費用の目安（1 百万トークンあたり入力 10・出力 50 米ドルで計算。請求書は未確認）: この実測で計 約 22 米ドル（今の読み方の失敗 1 回 3.8・「イエローハット」の再現 3.3・断面リスト 2.4・伏図の探り 12.6）。
- 非公開の置き場: `~/backups/formwork-cad/intake-20261111/`（図面 `src/`・`src-yh/`、正解の一覧 `key/`、結果 `trial/`・`trial-b/`）。隔離環境は 2 つ立ったまま（`fwrr-stack-c04938c1-*` は起点のコード＋使用量の記録、`fwrr-stack-982c335e-*` は直した版。片付けは `live_stack.py down`。状態は `stack-state/`・`stack-state-b/`）。
- 未確認: 探りの読み方を製品の取込へつなぐ実装（これから）。別の設計事務所の図面・文字の層が無い図面。柱・符号の無い床板・壁の読取。60 分を超える一括取込の実地（同じ処理が二重に届いても 1 回しか実行しない守りはある）。操作説明書の PDF（HTML だけ 100MB に直した。PDF は作り直していない）。
- 範囲外で見つけた既存の問題（未対応）: 途中で切れた時の頁ごとの記録のコードが `E_INTERNAL` になる（文は正しい）。通常の取込には金額の歯止めが無い（使用量の記録は今回足した）。
- 次の一手: 計画 `docs/plans/2026-11-11-real-reading-plan.md` は 2026-11-11 09:06 に翔さんが承認。段階 1（時間まわりの修正を公開環境へ反映。`docs/verification/2026-11-11-real-reading/deploy.py`）→ 段階 2（読み方を製品へつなぐ）→ 段階 3（選べる区分と自動の記入）→ 段階 4（元請の内訳との答え合わせ）。

## 2026-11-11 08:15 JST: 檀社長から届いた実務の資料一式を、今のソフトが理解できるかの確認（調査のみ・製品と公開環境は未変更）

- branch `codex/cad-preflight-bottom-audit` / HEAD `a4e1a18`。翔さん「これをソフトで理解出来る様になっているのか？確認して下さい」。変更はこの項目と `docs/customer-materials/notice-update-2026-11-11.md` の主担当メモ 1 行だけ（**未コミット**）。
- **結論: まだ理解できない**（一式を渡して数量が出る状態ではない）。PDF の保管と閲覧までは動く。その先の読取の作りと数量の区分が、この規模・内容に届いていない。
- 資料（11-09 09:11 受領。原本は Windows のドキュメント `C:\Users\syou\OneDrive\画像\ドキュメント\`、zip の中身 9 件を非公開の `~/backups/formwork-cad/intake-20261111/src/` に取り出した。repo には入れていない）: 意匠図 128 頁（うち A1 が 16 頁・53MB）、構造図 71 頁（基礎〜R 階の伏図 6・軸組図 5・断面リスト 7・ほかは仕様書と詳細）、デッキの範囲図 4 頁、断熱兼用型枠（ピットワーク）の範囲図と詳細図 各 1 頁、書架架台基礎の別紙 1 頁（スキャン）、工区わけの説明 7 頁（スキャン）、元請の内訳（Excel・45 行）、拾いルール（Excel・13 項目）。4 階建て・約 100.8m × 52.4m、在来型枠 30,874.4㎡、デッキと断熱兼用型枠を含めて 44,008.4㎡。
- **実測**（`isolated_stack.py up a4e1a18 --port 8833`。外へ出られない隔離環境・AI のキーは空・片付け済みで残り 0）: PDF 7 本 213 頁は受付 200（53MB で 1.1 秒）。Excel 2 本と zip は 400「対応していないファイル形式です」。図面全体の確認は 213 頁すべて「未確認」から始まる。伏図 1 頁は 200dpi で 3,309×2,339 画素（分割するなら 2 枚だが、PDF の分割読取は呼び出し元が無く未接続）。画面用の原図は 1,800×1,272 画素。A1 の頁も画像化できる（2.5 秒）。伏図 6 枚の符号の文字は 1 枚あたり 165〜386 個（PDF の文字の層から数えた。柱と無記名の床は含まない）。
- **コードで確かめたこと**: 読むのは伏図と符号表の頁だけ（`api/import_routes.py:440-445`）。軸組図・詳細図・意匠図・範囲図は「対象外」。PDF は 1 頁を 1 枚の画像で 1 回読む（`import_pipeline_service.py:815`「既定は既存単一画像方式」）。出力が上限 65,536（思考を含む）で切れたら `E_AI_TRUNCATED` でその頁は失敗（`anthropic_service.py:226`）。符号表の AI の応答に階の欄が無く、同じ頁の同じ符号は後の行で上書き（`ai_vision_service.py:618-638`、`member_schedule_service.py:172-174`）＝今回の大梁リスト・柱リスト（1 枚に 2 階〜R 階が並び、同じ符号で断面が違う）は区別できない。符号の頭文字の対応は FG・CG・G・B・C・W・S だけ（`member_schedule_service.py:30-33`。今回は PG・FB・Fb・FS・b・CS・CB・sb など）。頁の判定は 1 頁 1 要求で全頁を外部の AI へ送り、上限 900 秒（`calculation_tasks.py:915`）。一括取込は全頁を 1 つの処理で順に読み、上限は全体で 3,600 秒（`calculation_tasks.py:1073`）＝1 頁 8〜10 分の実績のままだと、今回の伏図 6 枚と断面リスト 7 枚（13 頁）は 1 回の一括取込に収まらない（計算上 104〜130 分）。通常の取込には金額の歯止めも使用量の記録も無い（`ai_budget_attempts` にあるのは局所試験の 3 件だけ）。
- **元請の内訳 45 行との対応**: 区分があり部材から面積を計算できる 9 行（普通・打放 × 基礎部・地上部、設備基礎。打放かどうかは人が部材に付ける）／項目はあるが人が寸法を入れ、単位が違う 16 行（床段差・打継止め・溝・釜場・人通孔は ㎡ で出る。元請は m・ヶ所。運搬費・止水板は暫定の係数）／計算の仕組みが無い 20 行（化粧打放・曲面・フラットデッキ・フェローデッキ・断熱兼用型枠・箱抜・捨てコン型枠・構造スリット・嵩上げ材・ラップル。「別途計上」の自由行に人が数量を打つことはできる）。面積では 44,008.4㎡ のうち 27,477㎡（62%）が計算できる区分、化粧打放 3,396.4㎡ は区分なし、デッキと断熱兼用型枠 13,134㎡ は概念なし。工区・棟で数量を分ける項目は無い。拾いルールの一律の増打（梁側面 10mm・地中梁側面 30mm）を掛ける機能は無い。
- **公開環境の記録で分かったこと**（読み取りのみ）: 実際の AI を使った取込は 1 頁ずつで、10-15 に 168 秒、10-20 に 328 秒、11-09 に 506 秒・601 秒で完了（601 秒のものが旧「イエローハット」66 部材）。11-06 は 4 回とも即失敗（頁の判定が全頁不能）。**11-10 23:47 に檀社長が旧「イエローハット」を削除して作り直し、図面 1 枚の取込を 2 回試して 2 回とも自分で中止した**（307 秒・34 秒。処理担当の記録は AI への要求 200 の後に応答待ちのまま）。11-10 の朝に入れた今の指示文と出力の形では、実際の AI で最後まで通った取込がまだ 1 回も無い。「白鳥マンション」（11-06 作成）は 32 頁の図面が保管だけで部材 0。削除前の「イエローハット」は 11-10 12:00 の退避に残っている。
- 並行の担当の報告（主担当がコードと実測で裏取り済み）: scratchpad の `intake-check/agent-import-pipeline.md`（会話の一時置き場。要点はこの項目に転記済み）。
- 未確認: 今回の伏図を実際の AI で読ませた結果（出力の上限を超える見込みは推測）。今の指示文での 1 頁の所要時間。公開 URL 経由の 53MB のアップロード。数千部材での計算時間（実績は合成 785 部材で 275 秒・上限 1,800 秒）。
- 範囲外で見つけた既存の問題（未対応）: 取込の画面（`frontend/src/components/AIVisionImportPanel.tsx:637`）と操作説明書（`docs/customer-materials/operation-manual.html`）は「最大300MB」、実際の上限は 100MB（`frontend/src/lib/drawing-file-formats.ts:4`）。取込の待ち時間（1 頁 8〜10 分）が利用者に伝わっているかは未確認。
- 次の一手（翔さんの判断待ち）: ①「イエローハット」の取込が終わらなかった件を先に確かめる（実際の AI で 1 枚を最後まで通し、所要時間と結果を測る。完成の線の条件 2 と同じ確認。図面の外部送信と費用が発生する）。②岐阜薬科大学の一式は第 1 版の線（`~/.company/ceo/decisions/2026-11-11-formwork-cad-completion-line.md`）の外。檀社長へは「今の版では扱えない」ことと、条件 6 の実案件は小さい建物で選ぶことを伝えるかを決める。③足りない所（PDF の分割読取の接続、階ごとの断面、デッキ・断熱兼用型枠・化粧打放・工区の区分）は「第 2 版の一覧」の候補。

## 2026-11-11 06:25 JST: 数量の過大分の修正と選択肢化を公開環境へ反映（計画 docs/plans/2026-11-11-quantity-options-plan.md）

- 翔さん「治し方が分かってるのであれば修正して下さい。イレギュラーが発生する場合は選択肢としてソフトが選択出来る様にすれば良い」→ 計画を承認 → 実装・検証・反映まで完了。branch `feat/quantity-options`（起点 `ddf6a33`）を `codex/cad-preflight-bottom-audit` へ早送りで統合（`49c21f1`）。記録の入口 `docs/verification/2026-11-11-quantity-options/README.md`。
- **直したもの**: 梁の上の床板の薄い帯（2 進の端数）／壁どうし・床板どうしの重なりの二重計上／別の階に登録した部材との重なり・接続の見落とし（高さが同じ階どうしは判定せず、積算準備と確定前の確認に出す）。
- **選べるようにしたもの**（案件ごと・既定は基準どおり・帳票と根拠に印字）: 構造の種類（ラーメン／壁式）・同じ種類の部材が交わる所（東西が先／南北が先）・基礎梁と柱の取り合い（**既定は柱を通す**＝基礎梁は柱の面から面まで）・別の階の部材との重なり（判定する／しない）。CAD 画面「その他」→「積算の設定を変える」。床板の底面型枠は部材ごとに自動／計上する／計上しない。積算準備と読取確認に「底盤の可能性がある床板」（床板のうち最も低く高さ 0m 以下・名前に FS 等・地盤上。自動では変えない）。
- **検証**: 独立期待値（製品コード不使用）678 部材が 6 組の設定すべてで一致（修正前は 120 不一致。実 HTTP → Redis → 処理担当）。実案件の複製（11-10 17:31 の退避）で手計算と部材別に 491 中 486 一致（残る 5 は 11-10 に記録済みの「接続部の面積を相手の元の形で測るか」の読みの違い・製品が計 1.24㎡ 少ない）。全体試験 **4,885 passed / 3 skipped・失敗 0**（`20211d8`）。画面の検証の入口 4 段とも終了 0（試験 1,015 passed）。実画面 1366・1920 とも 19 / 19・page error 0・意図しない書込 0。785 部材の多階の案件の再計算 274.9 秒（上限 1,800 秒。11-10 の計算の約 2 倍）。レビュー 1 回（9 件中 4 件反映・5 件は下の未確認）。
- **反映**（06:20〜06:22 JST・`deploy.py`）: 直前に DB を退避（非公開 `/home/syou/backups/formwork-cad/quantity-options-20261111/pre-deploy-20261110T211852Z.sql.gz`）→ API と処理担当を止めて早送り統合 → 起動（API の停止 46.7 秒）→ 画面を検証済みのイメージ `sha256:61652cab9108…`（タグ `formwork-cad-frontend:quantity-options-20211d8`）へ → 未承認の 15 案件に要再計算の印。事後確認 16 項目すべて真。API・処理担当のイメージは不変（`e56384681c74`）。戻し先の画面のイメージは `formwork-cad-frontend:trial-live-20261110`（`6bc73ce5`）。
- **数量の変化**（再計算した場合・11-10 の計算 → 今回）: エースベーカリー　排水処理棟 1,524.04 → 1,479.42㎡、0818排水処理棟 552.31 → 547.91㎡、則武 基礎伏図 644.70 → 647.21㎡、則武 土間伏図 357.90 → 355.65㎡、JWW積算検証 8,152.89 → 8,029.06㎡、基準の 157 部材は不変。檀社長が積算を実行するまで保存値は変わらない。
- **判断したこと**（条文で読めない所・README に理由）: 同じ幅の柱と基礎梁は「同一幅の柱と梁等」として柱で面積によらず引く（含めない読みなら 11-06 の柱の例は 1.44 でなく 1.92㎡）／同じ種類の順序の既定は東西に長い部材が先／壁式構造の壁は WAL・HRW、床板は SLB・SLA・DOM。
- お知らせの下書き `docs/customer-materials/notice-update-2026-11-11.md`（送信は翔さん。11-08・11-10 のお知らせが未送信なら 1 通に。冒頭に送る前の確認事項）。
- 未確認・残したこと:
  - 要再計算の印のツールチップの時刻が 9 時間ずれる（既存。API が時差の印の無い UTC を返し、画面が日本時間として読む。`frontend/src/features/calculation/RecalcBadge.tsx:40`・`frontend/src/app/projects/page.tsx:137`）。
  - 文言: 要再計算の理由の文（`calculation_staleness.QUANTITY_SETTING_KEYS` の「同じ種類の部材が交わる所の順序」など）と設定の見出しの言い回しが違う／「基礎梁と柱の取り合い」の基準の箇所だけ「基準」が付かない／読取確認の理由の欄が 1366 幅で縦に長く折り返す／読取確認の種別に土間（DOM）・SLA の名前が無い（既存）。
  - レビューで記録した 5 件: 0.5mm 未満の部材の輪郭が吸着で空になると前の立体が残る／自己交差のある輪郭の修復で増えた頂点を小数 4 桁に丸めると計算失敗になり得る（失敗は表に出る）／1 回の積算で設定を段ごとに読み直す／設定の画面が積算準備をまるごと読む／積算準備の床板の高さの丸めが立体と最大 0.25mm 違う。
  - 壁と床板の多い案件の再計算が重くなった（49 部材の案件で 18〜20 秒 → 74 秒。同じ種類どうしの減算と別の階の相手の分）。上限には遠いが、大きい壁式の案件では測り直す。
  - 公開 URL のログイン後の画面（同じイメージを隔離で確認済み）、帳票（Excel/PDF）の実出力の目視、壁式構造での柱・基礎梁・階またぎの独立期待値、1440 幅。
  - 前の項目から継続: `tests/conftest.py` の排他、`export_project_excel` の呼び出し元なし、頁分類と一括取込の終了時の Traceback、ngrok の設定ハッシュの不一致。
- 次の一手: 翔さんがお知らせを送る（送る前に公開 URL で積算準備のチップと「積算の設定を変える」を確かめる）。檀社長が各案件で積算を実行し、底盤の候補を選ぶ。上の未確認のうち時刻のずれと文言は、次の画面の更新でまとめて直す。

## 2026-11-11 01:00 JST: 「全部着手」の 4 件（commit/push・実 AI 試験・数量の照合・再発防止）

- branch `codex/cad-preflight-bottom-audit`。翔さんの「全部着手してください」による。公開中のコードと同じ内容を `1150a0e`〜`6db38c6` で commit・push 済み（本項の変更は次の commit）。
- **実 AI 試験（1 回）**: 基礎伏図の 1 箇所・3 要求とも HTTP 200、状態 `review_ready`（数量への自動採用なし）。費用は承認した 3 要求で 0.670432 USD、事前送信 2 要求と合わせて当日 0.683874 USD（API 小計。請求書は未確認）。2 回の読取は値 96 個が一致したが、書き方（縦書きの注記・まとめ方）の違いで比較は毎回「相違あり」になる＝比較前に書き方をそろえる改良が要る。出力は上限 8,192 の 68%。試験フラグは有効 20:53〜21:02 の約 9 分で、無効へ戻し済み。記録 `docs/verification/2026-11-10-trial-live-run/README.md`。
- **数量の照合**（隔離・実案件の複製・製品コード不使用の手計算）: 基礎梁・独立基礎 299 件中 286 件一致（13 件は接続面積の測り方の読みの違い）、基準の 157 部材の案件は 133 件全件一致＝基準化による減少は条文どおり。壁の多い案件は再計算後もなお数% 多い（壁どうし・床板どうしの重なりを両方で拾う、別の階の部材との重なりを見ない、梁と床板の上端の 2 進の誤差）。底盤とみられる床板（2 案件・計約 304㎡）は入力で決める必要がある。記録 `docs/verification/2026-11-10-quantity-realdata/README.md`。製品は直していない。
- **再発防止**: `backend/constraints.txt`（104 件の全件固定）、Dockerfile と CI で `-c constraints.txt`、`tests/test_dependency_pins.py`（5 件。今朝のイメージなら 3 件失敗して止まる）、見張りに処理担当の確認を追加（`scripts/ngrok_url_check.sh`）、通知文の復旧コマンドを `start` に、cron を `bash <スクリプト>` に。AGENTS.md・手順書を更新。既存の不安定な試験（UUID に 999 が入ると落ちる）を修正。記録 `docs/verification/2026-11-10-dependency-pins/README.md`。
- 検証: 固定入りの Dockerfile からビルドしたイメージ（`formwork-cad-backend:constraints-check-20261110`）で全体試験 **4,753 passed / 3 skipped・終了 0**、`pip freeze` は公開中のイメージと 104 件完全一致。追加試験 5 件は 4 条件で期待どおり。見張りは通常・失敗の模擬・復帰で期待どおり。公開環境のイメージは変えていない（公開中の依存は固定と同一）。
- お知らせの下書き `docs/customer-materials/notice-update-2026-11-10.md`（送信は翔さん。冒頭に送る前の確認事項）。11-08 のお知らせが未送信なら先に送るかまとめる。
- 未確認: お知らせの手順（読取確認で根拠を登録 → 確認済み → 積算で数量が出る）を実案件の複製で通す確認は、担当が利用上限で止まり未実施。請求書の確定額。数量の B（壁どうしの重なり・別の階・2 進の誤差）を直した場合の値。CI 上での追加試験の実行（CI は main / develop だけ）。
- 範囲外の既存の問題（未対応）: `tests/conftest.py` の排他が DB を使わない試験にも掛かり、別コンテナから回すと実行中の全体試験の排他を切り得る。`export_project_excel` タスクは呼び出し元が無く必ず失敗。頁分類と一括取込は成功しても終了時に Traceback を出す。`~/backups/formwork-cad/formwork_dev_20261026_120001.sql.gz` が 0 バイト。ngrok のコンテナは設定のハッシュが不一致のまま（全体の `up -d` で作り直される）。
- 当日の隔離試験で残った未使用ボリューム 10 個（うち 4 個は DB の複製）は、翔さんが 11-11 に削除済み（自動判定で止められたため翔さんが実行）。
- 翔さんの判断待ち: ②実 AI 試験を続けるか（今回の証拠の期限 2026-11-11 05:10 JST を過ぎると、条件の再確認とコード変更が要る。スクリプトは 1 回用）。③数量の B を直すか、底盤とみられる床板の扱い。④`main` への統合。
- 次の一手: お知らせの手順の通し確認（新しいセッションで）→ 翔さんがお知らせを送付。数量の B は独立期待値を先に作ってから直す。基準 CSV（`tests/golden/baseline_uacj_2f_snapshot.csv`）は再計算後の値へ更新してよい根拠がそろった。

## 2026-11-10 18:45 JST: 公開反映の復旧を完了（処理担当・API・画面を検証済みの版へ）

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。未コミット差分を保持、commit/push なし。Codex が 07:32 に週間利用上限で止めた公開反映（`docs/verification/2026-11-10-trial-live/`。`deployment-result.json` は終了 1 のまま未編集）を、翔さんの「前進して復旧」「推奨どおりで実行」に従って完了。記録と証跡の入口は `docs/verification/2026-11-10-trial-live-recovery/README.md`。
- 止まっていた状態: 07:27 に API の入替と DB 移行（`20261110_local_trial_workflow`）まで済み、07:28 から処理担当が kombu 5.7.0 × redis-py 5.0.1 の非互換で起動失敗（約 10 時間・再起動 800 回超）。API も処理依頼を投入できず、画面は旧版のまま、実 AI 試験フラグは有効だった（送信の記録 0）。この間の利用は公開 URL 経由のログイン失敗 3 回（09:22〜09:23・401・外部アドレス・誰かは未確認）と保守用 Demo User のログイン 1 回・閲覧のみ。
- やったこと（17:32〜17:34）: `recover.py --apply --trial-flag disable`。処理担当 → API → 画面の順に `up -d --no-deps --no-build <サービス>` で 1 つずつ入替。API・処理担当は `formwork-cad-backend:trial-live-fixed-20261110`（`e5638468…`。`backend/requirements.txt` の `kombu==5.6.2` 固定）、画面は `formwork-cad-frontend:trial-live-20261110`（`6bc73ce5…`）。実 AI 試験フラグは無効へ戻した（`backend/.env.anthropic` は切替前と同一）。DB・Redis・ngrok は作り直していない。公開影響は API 約 17 秒・画面約 5 秒。実 AI 送信・課金・顧客データの変更なし。
- 検証と結果: 修正版イメージの隔離全体試験 **4,750 成功・2 スキップ・失敗 0・終了 0**（`run_full_backend_fixed.py`）。隔離の実 HTTP→Redis→prefork 処理担当で、再計算・局所試験（合成応答）・取込 3 タスク（模擬）が完走。適用後の確認 **19 項目すべて真**（API から処理担当への無処理タスクの往復 SUCCESS を含む・`recovery-result.json`）。公開 DB 33 表の内容指紋・表定義・`backend/uploads` 238 ファイルは入替と画面確認の前後で不変。実画面は読み取り専用で、ローカルと公開 URL の各 1366×900・1920×900 で 20 項目ずつ合格（page error 0・GET 以外の要求 0）。入替 6・9・15・69 分後に再起動 0・ping 応答（`stability-*.json`）。
- 隔離の実データ複製でわかったこと（`realdata-drift-result.json`。公開環境は未変更）: (1) 既存案件を再計算すると保存値が大きく変わる（12 案件・2,571 部材。実利用者のいる組織の案件は面積合計 −9.2%〜−36.1%）。コミット済みコード（HEAD）でも同じ値になるので今朝の版ではなく 11-07 の式変更（`f4bd009`、`5719cf3`）による。15 案件すべてに「再計算が必要」の印がある。再計算後の値の正否は未照合。(2) 今朝の版だけの変化は 2 案件: `a01dc7aa…`（66 部材）は表示が 290.06 ㎡ → 0（全部材「原図との対応根拠が未解決」で対象外。再計算で保存値も NULL）、`a356218a…`（9 部材）は表示 608.49 ㎡ → 0 と帳票 6 種 409（再計算で戻る）。(3) 基準 157 部材の CSV は 11-07 の式変更に追随しておらず、`FORMWORK_BASELINE_RECALC=1` の試験は失敗する。
- この作業で直した既存の不具合: `scripts/ngrok_url_check.sh` の実行権限が 11-06 22:56 から外れ、公開 URL の見張り（cron 15 分毎）が動いていなかった。`chmod +x` で戻し、手動実行で終了 0 を確認（git は `core.fileMode=false` のため差分に出ない。別の機械へ clone した時は付け直す）。
- この環境でしないこと（詳細は README）: サービス名なしの `docker compose -f docker-compose.dev.yml up -d`・`--build`・`--remove-orphans`（ngrok は設定ハッシュ不一致で作り直され、イメージも変わる。`ngrok_url_check.sh` の通知文はこのコマンドを案内しており未修正）／公開中の db・redis のイメージ ID から隔離コンテナを作ること（compose のラベルが焼き込まれていて公開側と取り違える。`postgis/postgis:17-3.5`・`redis:7-alpine` を使う）／再ビルドでの反映（間接依存が毎回変わる。検証したイメージ ID を `--no-build` で使う）／公開中の `backend/` の編集・切替（bind mount のため再起動時にそのコードと移行ファイルが載る）。
- 未確認: 実 AI の応答の互換性・読取精度・請求額（通常の取込も、今回変わった指示文と出力スキーマでは実際の提供元へ未送信）。公開環境の実データでの取込・再計算・帳票。再計算後の数量の独立期待値との部材別照合。新しい画面からのパスワードログイン・保存系の操作・進捗表示。全面的な戻し（保持している戻し用は 08-31 のイメージ内のソースで、切替前のコードではない＝前進のみ）。処理担当の停止を検知する仕組みは無い。
- 範囲外で見つけた既存の問題（未対応）: `export_project_excel` タスクは呼び出し元が無く実行すると必ず失敗する／頁分類と一括取込は成功しても終了時に「Event loop is closed」の Traceback を処理担当のログへ出す／面積 0・体積 0 のまま計算済みになる部材が 1 件（`b4491018…` の FGB）／間接依存が未固定（今回 39 件が変化。`python-dateutil` 4.0.0 は pandas 2.1.4 のタイムゾーン変換で誤値になるが現在のコードは未使用。`pip check` はこの種の不整合を検出しない。Redis へ実際に接続する試験が CI に無い）／`~/backups/formwork-cad/formwork_dev_20261026_120001.sql.gz` が 0 バイトのまま世代に残っている／前段 README（`2026-11-10-trial-live/README.md`）は「作業中」のまま。
- 次の一手（翔さんの判断待ち）: ①実 AI 試験（1 箇所 3 要求・API 小計の予約上限 22.83968 米ドル）を行うか。今回の証拠のまま行える期限は **2026-11-11 05:10:33 JST**（以後は条件の再確認とコード変更が要る）。行う時はフラグ 2 行を戻して API と処理担当を再作成する。②公開中のコード（未コミット 211 件超）の commit/push。③再計算で数量が下がる件と、表示が 0 になる 2 案件を顧客へ伝えるか。先に代表部材（FGB・GIR・SLB）を独立期待値と照合し、基準 CSV を更新する。④依存の固定（constraints）、処理担当の監視、`ngrok_url_check.sh` の通知文の修正。翌朝の確認は `python3 docs/verification/2026-11-10-trial-live-recovery/stability_check.py next-morning`（終了 0 で安定。取込が走った後は Traceback の件数で 1 になり得る）。

## 2026-11-10 06:06 JST: 原図指定方式の残実装・隔離受入を終了

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。翔さんの「ここで残りを完走」に従い、前項の画像保存・費用上限・承認・取消・永続予算・送信処理の未接続部分を実装。既存差分を保持、commit/push・稼働反映なし。
- 読取確認で小・中・大（最大1・2・4箇所）を手指定→原本の版検査→縮小しない画像の非公開固定保存→画像/モデル/回数/費用/期限の確認と明示承認→実行→独立再読の相違・不確かさ確認を接続。部材・正式数量へ自動採用しない。
- 新規 `local_trial_policy/render/storage/workflow`、API・Celery処理、準備/取消記録とAlembic移行、`LocalTrialWorkflow.tsx` を追加。保存先リンク拒否・容量制限・描画の資源制限を実装。共有保存領域の原本識別情報に統一し、別コンテナでも同じ版として照合する。元案件/階/図面の削除は妨げず、削除後の送信を拒否する。
- 承認を利用者・原本・入力履歴・画像・要求本文・金額へ固定。取消は送信行ロックを待たず記録し、各送信直前に照合する。画面の遅い応答で取消状態を戻さない。送信権利を先に永続記録して重複を防ぎ、結果不明時は予約保持・再送なし。最終検査を通過して送信中の1要求は呼び戻せない。
- モデルは固定2種の実メタデータを読取取得し、公式の料金・画像条件と照合。入力全容量による保守的なAPI小計上限は1箇所22.83968米ドル、最大4箇所91.35872米ドル。実費予想・税/為替/決済費用込みの請求上限ではない。証拠の再確認期限は **2026-11-11 05:10:33 JST**、承認期限は最大30分かつ証拠期限以内。期限後は時刻だけ延長せず根拠を再取得する。
- 最終検証: `run_backend.py final` **343成功・終了0**、`render/run.py` **94成功・終了0**、`run_migration.py` 空DB往復 **6工程終了0**。試験予算ありDBの旧版への移行は意図的に拒否し、稼働DBでは未実施。
- `run_ui.py` は対象142成功・全体 **960成功/5スキップ**、型生成/型検査/依存監査/静的検査/ビルドを含む **7工程終了0**。監査で見つかった既存依存2件を最小更新（Next/eslint-config-next 15.5.29、follow-redirects 1.16.3）して再検証、最終指摘0。`pypdf==7.0.0` をrequirementsへ追加し、試験イメージで検証。公開イメージ未更新。
- 実HTTP→Redis→Celery→合成HTTPは1箇所3要求・4箇所12要求成功、再配信の追加0、正式部材0・数量採用なし。2幅ブラウザは合成状態74確認・実API14確認・最終Nextビルド14確認、終了0。最終ビルドのAPI応答38件すべて200、画面例外/意図しない書込み0。合成空案件と外部フォントCSS置換の範囲は証跡に明記。
- 主担当がコード・最終ログ・画像と9種類のソース指紋を照合、相違0。今回の使い捨てサーバー/4コンテナ/ネットワークを片付け、公開6サービスの稼働と開始時刻不変を確認。証跡: `docs/verification/2026-11-10-trial-workflow/README.md`。
- 未確認: 実AI応答の互換性・読取精度・実請求額・公開環境の最終イメージ。生成要求・図面外部送信・課金は0、顧客DB/数量変更・既存サービス再起動なし。`LOCAL_TRIAL_LIVE_ENABLED=false` が既定。組織別Anthropicキーを使用し、環境キーは明示した組織との一致が必須。
- 次の一手: 明示依頼があれば稼働反映と実試験へ進む。モデル/料金証拠の期限、対象図面と範囲、送信・費用承認を再確認し、APIと処理担当のイメージ/移行を揃えて反映後の検証を行う。旧記録の「実承認・送信処理が未実装」は本項で解消した履歴として読む。

## 2026-11-10: 原図上の対象指定・読取専用の版検査を接続

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。利用者が「原図上で場所を指定する」を選択。既存未コミット差分を保持して継続。
- 通常の読取確認画面で、表示中1頁の矩形をドラッグ/割合入力で指定。小・中・大は最大1・2・4箇所の暫定値で、自動補充せず選択数×3工程。画像失敗・範囲/サイズ/入力/案件/利用者変更で選択と検査結果を解除、同じ条件へ戻っても古い応答を破棄。
- 新規 `POST /api/floors/{floor_id}/local-trial-preview` は閲覧権限・階の組織・図面の案件所属・記録済み版と実原本を照合。DB/原本を書き換えず費用未確定・実承認なし・送信許可0を返す。相関番号は承認世代でない。固定4領域の参照契約/合成送信無効アダプター/永続予算は変更なし。
- 検証: 隔離サーバー254成功（終了0、HTTP認可/SQL SELECTのみ/原本不変）、画面対象104・全体922成功5スキップ、型生成/型検査/静的検査/build終了0。2幅ブラウザ58確認・page error0・外部/書込要求0。主担当がコードとログ/画像を確認し、証跡指紋8項目一致、diff検査終了0。
- 変更: frontend既存3+新2、backend既存API/test各1+新service/test各1、証跡・本記録。package/lock、DBモデル/マイグレーションは今回変更なし。初回試験準備エラー等は証跡保持・修正後成功。
- 未確認: 原本高解像度切出し/不変画像保存、正式な範囲閾値、モデル/費用上限、実承認履歴と取消/永続予算/送信境界接続。ブラウザは合成service/store、HTTPは隔離API試験で、実バックエンドまでの一貫したブラウザ受入は未実施。
- 実AI・図面外部送信・課金・顧客DB/数量変更・稼働反映・既存サービス再起動・インストール・commit/pushなし。
- 次: `docs/verification/2026-11-10-trial-selection-integration/README.md` を入口に、手指定範囲から原本の描画座標への変換と縮小しない切出画像の固定保存を隔離検証。その後、正確なモデル/料金/入力上限/対象・回数を実承認と予算へ結合。旧仮定価格を保証額にしない。

## 2026-11-10: 大中小の非課金プレビュー完成・CLI引き継ぎ

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。ユーザー希望でCLIへ引き継ぎ、ソース作業終了。入口 docs/verification/2026-11-10-trial-size-modes/CLI_RESUME.md（開始指示全文あり）。
- 大中小3択。小1箇所/最大3回、中2箇所/6回、大4箇所/12回の暫定値。全て抽出→独立再読→分類、画質/安全工程共通。大は全域/精度保証でない。
- UIは対象未指定/費用未確定/実送信不可を明示。auth/project/floor/input/source/image変更時選択破棄。backend新trial_size_modesは参照専用、小は明示ROI、中は基礎0/土間0仮候補、大は既存4。元契約全digestへ結合、実費/上限null。
- UI/backend/実承認接続・project認可・ABA承認履歴・正式閾値/範囲・実費上限は未完。既存disabled adapter/永続予算を迂回しない。旧cap6/1M仮定価格を保証扱いしない。
- 最終backend対象回帰1626成功/source一致（新producer22+独立16含む）。UI focused83/全901成功5skip、typegen/tsc/lint/build成功、source/frozen SHA一致。独立review完了。実ブラウザ/E2E/実API/課金/稼働未検証。
- 今回既存変更frontend5件、新backend service1/test2とfrontend独立test1。その他の未コミット変更/原図を保護。package/lock無変更。実AI/外部送信/課金/本番/インストール/commit/pushなし。
- 一時WSL新規接続 Wsl/Service/0x8007274c が出たが設定/サービス再起動なしで接続復帰。再発時自動修理せず報告。
- 次: AGENTS/HANDOFF/CLI_RESUME/証跡を読取→隔離ブラウザUI確認→正式対象/閾値設計→送信無効のまま契約/承認失効統合。過去変更をreset/clean等で消さない。

## 2026-11-10: 実送信無効adapter・局所試験UIの安全連携

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。WSL読取成功、設定/サービス変更なし。
- 新disabled_ai_adapterを固定synthetic bytes/全契約/範囲/settingsと永続許可・予算へ結合。reserve/claim/最終record時再検証、call固定attempt、DB lock内unknown全run停止・予約保持。実送信は常時拒否。実認可/実snapshot/本番HTTP取消barrier未完。
- 通常ReadingReviewに今回の局所試験限定の準備情報をlocal-derivedで追加。実契約/上限/実承認未取得を表示、新API/送信ボタン/fixture状態表示なし。従来AI取込停止とは区別。org/actor/project切替の旧応答破棄、useProjectLoading cleanup/readinessを追加。
- backend全1588成功/source一致、新60含む。UI focused63/全881成功5skip、typegen/tsc/lint/build成功。独立review完了。実browser/E2E未実施、稼働未反映。
- 既存変更frontend4件、新backend3/frontend5件。既存backend/models/migration変更なし、原図/実DB/AI/送信/課金/keys/インストール/commit/pushなし。現費用cap6や1M仮定案は未証明のまま。
- 証跡 docs/verification/2026-11-10-disabled-adapter-integration/README.md、ui.md、independent-review.json。次は実snapshot/承認/費用上限/HTTP境界の設計と統合。通常UIの表示を実実行準備完了と扱わない。

## 2026-11-10: 局所試験の上限根拠・参照契約の非課金準備

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。新規local_trial_contract service1/test2、既存source差分なし。
- 大型原図2件/4局所PNGのSHA・size一致。reference-only契約に対象ROI/endpoint/model/system/prompt/schema/12試行/出力cap/retry0/追加課金機能禁止を固定。実orgactor/期限null、実送信は常時fail-closed。不変file snapshot未保存。
- fixed fixtureで取消/期限/原本画像差替/改変/並行/unknown予約保持を検証。同一dispatcher instanceのみの保証、既存DB claim後の実HTTP窓・複数worker耐久連携は未完成。
- 公式・独立調査で入力16384上限未証明、context1Mの厳密整数も未確認。C=1000000仮定で1抽出10.4096/1ROI3回22.83968/4ROI12回91.35872USDは保守予約シナリオで実費予想・保証済みcapではない。従来cap6を実行に用いない。実metadata/適用料金/税等/実認可・送信adapterは未確認。
- 最終隔離1528成功、source一致、producer22/独立18含む。AST/diff成功。初回1528成功だがUNC修正中source不一致のため再freeze実行済み。独立でUNC/mixed UNC/期限None拒否を修正。
- 実AI/count/Models API/キー読取/図面外部送信/課金/インストール/稼働/commit/pushなし。
- 証跡 docs/verification/2026-11-10-local-trial-contract/README.md。次は正規metadataでexact bound/modelを確認、実snapshot/認可/永続予算/送信境界を接続後に具体費用・送信承認。

## 2026-11-10: イエローハット大型版の非課金準備

- 原図2頁SHA/geometry確認、200dpi1792²の4ROIを局所描画、8文字転記を独立再確認。正式版/意味/数量の正解承認ではない。各頁約3.805%のみ。顧客画像はrepo外Temp。
- 全162tileの座標/core/計画coverageを算術・独立確認。actual全頁render/モデル内部無縮小は未確認。
- 新規prepared_fake_request/test2のみ、既存ソース変更なし。固定synthetic bytes→prepared digest→4arm→fixture approval/予算→fake recorder結合。実ROI/実料金/実承認を受理する経路ではない。
- 最終隔離1488成功、source一致、独立17含む。初回テスト記述bytes.encode誤りはtest1行修正、最終凍結再実行成功。費用12test、全座標5test、独立画像/算術/座標、AST/diff成功。
- 局所12試行は条件付きUSD4.800512/候補cap6、全域486試行USD194.420736/候補200。現行出力65536/retry4なら局所USD121.110528。入力16384token上限証明/税等/実承認未確定で全案実行不可。4方式実総額null。
- 実AI/外部送信/課金/インストール/稼働/DB変更/commit/pushなし。実HTTP/承認identity/入力費用上限proof/原図正解、claim後取消等の窓は未完。
- 証跡 docs/verification/2026-11-10-large-drawing-preparation/README.md。

## 2026-11-10 00:56 JST: HTTP直前合成gate・4arm偽HTTP接続

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。既存models.py許可table追加/persistent_ai_budget lock順変更、新service2/test3/migration1。実HTTP/AI/図面外部送信/課金/稼働/commit/pushなし。
- synthetic許可recordを固定し、reserve/claim直前に取消/DB時刻期限/org/actor/model/rate/上限/全source manifest/原本byte/親generation/pause/人修正を再照合。base/gate lock順統一。fixture許可≠実承認。
- 4arm契約→gate→commit後固定recorder、success/429/529/timeout/commit不明を演習。unknown予約保持・自動retryなし、real methods not_run/採用False。
- 最終隔離統合1446成功・source一致、migration往復6step成功、独立14含む。取消先勝ち/並行/期限/原本差替/DB before_commit例外recorder0など検証。AST/diff成功。
- 残: real承認API/identity/費用上限証明/送信byte snapshot/実HTTP、claim後取消・差替の窓、拒否時audit rollback（再拒否は継続）。原図版/正解/実料金上限/未確定条件を推測せずblock。実4方式/本番課金制御完成ではない。
- 証跡 docs/verification/2026-11-10-preflight-dispatch/README.md。

## 2026-11-10 00:45 JST: 永続予算・後半合成adapter・exact metadata clip検証

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。既存models.py末尾2table追加のみ、新規service2/migration1/tests5。実AI/送信/課金/本番DB/稼働/commit/pushなし。
- budget行lockの永続reserve/claim/unknown/settle、固定org/session/source/model/rate/auth/上限。commit後claim返却、再claim拒否、未知保持。実HTTP/approval revoke/原本byte/generationは未接続。
- 4arm同条件契約→ledger→固定mock、stage→明示catalog→supplied geometry→数量proposal→別観測verify。不足/不一致は保留、正式faces/CSG/harness採用なし、実4arm not_run。
- clipは同DPI/PNG/端1px/回転/CropBox検証。既存Windows pypdf発見・追加installなし、合成metadata→Linux描画接続。actual未検証ならfull coverage False、UserUnit非1拒否。巨大実図面/モデル縮小未確認。
- 最終隔離backend1401成功・source一致、migration往復6step成功、renderer独立込み22成功。独立review指摘修正、AST/diff成功。source hashes照合済み。
- 残: HTTP/実承認/原本失効・永続ledger上限証明/組織全体予算、実4arm handlers/正式後段、巨大actual coverageとplanner統合。稼働反映・migration適用なし。
- 証跡 docs/verification/2026-11-10-persistent-comparison/README.md。

## 2026-11-10 00:29 JST: 非課金比較準備・明示catalog合成接続

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。既存backend source変更0、新規offline_comparison/ai_usage_budgetと3test。実AI/原図外部送信/課金/稼働/commit/pushなし。
- 原図3枚をbounded local目視、原本hash不変。A4/巨大基礎は約90度向き差・表題枠差。同版/正解未確定、過去truthのSHA/頁bbox結合不足。巨大200dpi12571×13427、3072/320で25tile>12、画質低下/欠落による回避なし。
- 4arm同条件manifest、未実行null維持。fixed mock段階→明示catalog→correspondence→独立観測比較を合成接続、不足/不一致拒否、未承認。呼出前予算予約/合成usage、未知保持/超過停止、揮発単一processのみ。
- 最終隔離統合1305成功・source一致、network-none runner114（重複）、tile13成功、独立25成功。AST/diff成功。未知料金0化/unknown event/Decimal/巨大列挙を修正。
- 未了: 独立正解/改訂、実clip・model resize、複数実doc一般化、実AI再読/4arm adapters、顔/数量stage後半/DB/Celery/API、永続budget/HTTP once。4方式実比較not_runで第7未完。
- 証跡 docs/verification/2026-11-10-offline-comparison/README.md。次は原図/モデル条件/独立正解と実予算制御の接続を確定、外部送信・費用判断後に限定liveを検討。

## 2026-11-10 00:11 JST: 依存security候補の隔離検証完了（未採用）

- 公式advisory/実使用経路を確認。現稼働Alpine/muslは画像RCEのglibc条件に該当せず、Server Action manifest0件。followの公式説明ではAxios1.20.0非再現。監査検出を実侵害/悪用成立と断定しない。
- 隔離候補Next/eslint-config15.5.29、follow-redirects1.16.3。専用cache/node_modules、clean npm ci（scripts有効も別検証）、全体typegen/tsc/lint/build成功、845成功5skip、production audit検出0。lock byte一致。
- repo package/lock/ソースへの採用なし、元frontend254file変更0、6サービスStartedAt不変。稼働Next15.5.27のまま。候補patch/manifest/lockと公式根拠を保存。
- 未検証: Docker Alpine再build、実HTTP/browser E2E、画像optimizer機能、稼働反映。全体安全保証ではなくpoint-in-time audit。採用/配備の判断は別途。
- 証跡 docs/verification/2026-11-09-review-regression/dependency-security-candidate/README.md。

## 2026-11-10 00:07 JST: 既存読取画面のstale/cache修正・第7比較準備

- branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。既存4source修正+新規test3、他dirty保護。ReadingReview/ReadingDrawingのrequest/scope世代、空/失敗/ABA/画像reset、未取得数量0化抑止。PDF text cacheを原本検証後SHAキー、画像SHA URL+不一致409/no-storeへ。
- 隔離backend1252成功・source一致。frontend独立27成功、mock実React2幅6画面成功。宣言済みuser-event欠落を隔離で補い全体typegen/tsc/lint/build成功、845成功5skip。元node_modules未修復、package/lock変更なし。初回overlayの共有.vite結果cache更新を記録し一時側cache分離済み。
- 第7採点準備: schema/件数/IDを厳密検証する採点器16成功。製品合成12件（独立数量5/保留7/危険0）。実読取精度/確認時間/費用null、4方式not_run。独立レビュー2指摘修正。実図面比較/限定切替は未完。
- 元lock npm audit失敗（Next critical/follow-redirects high）。公式条件と露出確認・依存修正を別隔離で検証中。repo依存/稼働への反映なし。auditと全体CI未完を混同しない。
- 残る制約: GET metadata監査更新、他画面の旧unversioned browser cache、実原本即時監視なし、実案件/API-Celery/E2E/実AI/全backend suite未検証。commit/push/配備なし。
- 証跡 docs/verification/2026-11-09-review-regression/README.md と ../2026-11-09-comparison-benchmark/README.md。

## 2026-11-09 23:56 JST: 第6段階の独立観測照合・未承認確認画面

- 新規backend1service+3test、frontend10fileのみ。既存source hash変更0、既存dirty保護。branch codex/cad-preflight-bottom-audit / HEAD 3ef8316。
- 別途提供された観測と候補の比較、出典保持、前後の原本/人修正/親状態検査、変更時preview抑止を実装。原図の独立再読そのものは未接続で、常に未承認・採用不可。
- 開発+明示flag限定の合成preview。未知を0にせず、旧結果を状態変更時に隠す。出典範囲は模式図で原図ではない。既存Member/API/store/採用へ未接続。
- 最終backend1228成功、UI90成功、対象型/Lint成功、Vite16検証14画像。独立レビュー実施。Next実HTTP gate3件成功。隔離全体typegen/lint/build成功、全体tscのみ既存user-event不足2件で失敗。
- 未了: 原図独立取得/OCR/モデル精度、API/Celery/既存画面/正式採用、実原図ビューア/即時監視、既存ReadingReviewのstale/cache問題、全体CI/E2E。実案件/公開サービス/外部AI/commit/push変更なし。
- 証跡 docs/verification/2026-11-09-independent-review-ui/README.md。安全preview完成と製品全体への接続完了を区別する。

## 2026-11-09 23:35 JST: 第5段階の限定数量preview

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。既存source変更なし、新規bridge/previewと3test。
- 独立に確認された孤立・軸平行矩形7種の既存積算式Aのみ再利用。階/高さ/XYZ/断面mapping/施工/底面/全隣接inventory必須、接触/開口/傾斜/不明は数量null。2D重なりを接触確定せず、別floorだけでも非接触としない。
- 式・使用値・出典・rule/doc/code hash・部材丸めを未承認proposalへ保持。専用sidecar inspectを計算前後に実行し、原本/人修正/親状態変更でpreviewを返さない。数量保存/正式採用/後段進行なし。
- 最終隔離1076成功（既存887+今回189）、独立113を含みsource前後一致、AST/diff成功。初回1049成功は後続修正でSHA変化のため最終扱いしない。
- 規則監査: 接触閾値の先行丸め/複数面合算/階段体積等の既存差異は未修正で対象外。float丸め境界9403.7625→9403.762の再現は厳密Decimal検算不一致として新bridgeで保留し、正解値へ黙って置換しない。
- 未了: 接触CSG/幾何B/開口/特殊部材、独立geometry自動生成/認証、quantity/calculation_reasons永続化/採用/API/Celery/UI、原本即時監視/全体CI/E2E/実図面性能/実AI。既存本計算のfloat問題は未修正。
- 実案件/稼働/外部AI/commit/push変更なし。証跡 docs/verification/2026-11-09-geometry-quantity/README.md、規則監査/独立期待値も同dir。

## 2026-11-09 23:12 JST: 第4段階の永続化・原本失効・旧観測

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。既存source変更はimport_harness_service.pyの専用guardのみ。新規3service+4test。
- 同ImportSessionにcorrespondence checkpointを保存。全linked Drawingと実file SHA/identityを専用操作毎に再検査し、変更時はINVALIDATED保存・payload非表示・親pause。人の候補/正式Memberは編集しない。
- sidecarありsessionはgeneric経路をlock前後/start再送で拒否。専用persist/inspect/revalidate/controlで冪等再送・停止再開・人修正/親工程変更保護。
- 旧観測bridgeは全原観測/候補/tile出典保持。明示digest結合mappingのみ、unknown/conflict→observed/NA、型/寸法/軸の意味変更を保留。真の物理同一性未証明のtileは統合しない。
- 最終隔離887成功（既存622+今回265）、独立77を含みSHA前後一致、AST/diff成功。初回軸不一致4件を修正しNA回帰も追加。
- 未了: event即時失効/immutable原本保管、意味的revision registry、legacy bridge自動投入、phase3からの自動変換、専用後段/採用/API/Celery/UI、実図面性能/実AI/全体CI/E2E。失効は各操作時の遅延検知で、最後のFS確認後の外部書込みを絶対に防ぐものではない。
- 実案件/稼働/外部AI/commit/push変更なし。証跡 docs/verification/2026-11-09-correspondence-persistence/README.md。次は残る接続条件を維持して幾何/計上面を検討する。

## 2026-11-09 22:50 JST: 第4段階の図面間対応候補

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。既存source変更なし、新規resolver/adapter/testsだけ。
- 型と個体/観測を分け、階・共通改訂セット・適用範囲を厳密照合。F2/F2Aを区別し、曖昧/不明/重複/未対応と出典を全保持。向きで寸法をswapせず幾何unavailable。
- 読取専用adapterは初回/明示replayで同org/project/actor/floorと全関連DrawingのDB SHA/page_countを共有lockで確認。結果は未承認候補のみ、保存/採用なし。
- 最終隔離622成功（既存421+第4段階201）、source前後一致、独立84+UUID11再確認、AST/diff成功。初回UUID派生型拒否24件を修正、DB境界まで再検証済み。
- 未了: 旧観測から自動変換、永続harness/API/Celery/UI接続、更新時自動失効、実ファイル再hash、scope/revisionの意味検証、タイル自動統合/階範囲展開、幾何/計算、実AI/全体CI/E2E。
- 実案件/本番/restart/外部AI/commit/push変更なし。証跡 docs/verification/2026-11-09-drawing-correspondence/README.md。次は第5段階の幾何・計上面を根拠と未確定状態を保持して検討する。

## 2026-11-09 22:37 JST: 第3段階の工程別プロンプトと根拠照合

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。同じcheckoutで既存未コミット変更を保護。
- prepare/schedule/plan/matchの役割と出力を分離。出典・field観測・依存との照合、null/conflict保持、既知instanceの欠落/重複検査。matchは仮参照候補で正式数量ではない。
- 保存時context検証を追加。complete直呼び、再開時の検証mode解除、自己整合digest改変を防ぎ、人修正後の旧結果再利用を拒否。旧payload-only構成は互換維持。
- 最終隔離421成功、source前後一致。独立85件を含み、AST/diff検査成功。初回389成功は並行修正でSHA変化のため最終証跡としない。
- 未了: 第1段階から独立field catalogへの変換、実AI精度、階/改訂/通り芯/向き/適用範囲、別図面照合、幾何/計算/独立原図検査、API/Celery/UI、全体CI/build/E2E。faces以降は未実装として停止。
- 実DB/承認済み数量/公開/restart/外部AI/commit/push変更なし。証跡 docs/verification/2026-11-09-stage-prompts/README.md。次は第4段階の適用範囲と参照対応を原観測保持で進める。

## 2026-11-09 22:18 JST: 第2段階の内部工程ハーネス

- 既存ImportSession/ImportCandidateに工程checkpointを保存。原図/版/入力指紋、依存順、token/lease/generation、再送冪等、停止再開、容量/試行上限を実装。正式Memberは書かず最終もREVIEW_READY。
- 候補保存は完了と同transaction。人修正後の旧値で下流を進めず停止。保存済み入力からプロセス再起動後も再試行できる。原図変更後も認可済み履歴/停止は可能。
- 最終独立156成功（純粋118＋DB service33＋schema5）、source前後一致。初回fixture順序不備を修正、後続回帰成功。独立指摘の競合/整合性穴は修正済み。
- 未接続: 実務handler/validator、工程別prompt、API/Celery/UI、正式採用。容量超過は安全停止で自動分割完遂ではない。token/料金制御、実AI精度、通し検証/全CIは未了。
- 実案件/公開/再起動/DB schema/commit/push変更なし。証跡 docs/verification/2026-11-09-stage-harness/README.md。次は第3段階の実務prompt/validatorを合成fixtureから接続する。

## 2026-11-09 21:57 JST: 値別根拠v2とPDF分割の限定接続

- 第1段階の続き。値ごとに原文/文字位置/単位/軸/参照注記を保存し、単位換算は候補に限定。不明・複数・矛盾・主値不一致を保持。別図面IDをモデルから採用せず未解決として確認ゲートへ。
- タイルの文字位置をpageへ変換し全観測の出典を保持。PDF分割を内部明示Trueだけで接続（defaultFalse、API/Celery/UI未公開、縮小フォールバックなし）。
- 最終純粋/描画258成功、隔離PostGIS関連79成功、最終新保存4件再実行成功（前後source SHA一致）、独立120成功。重複件数は加算しない。
- 未完: 実AI精度/出力量/費用、別図面ID照合と改訂失効、HTTP→Celery/全体CI/型/build、公開切替。旧根拠欠落は推測せず残す。実案件・稼働変更・commit/pushなし。
- 証跡: docs/verification/2026-11-09-reading-contract/README.md。次: 工程ごとの容量/検証条件を持つ第2段階ハーネス。局所成功だけで全面公開しない。

## 2026-11-09 21:44 JST: 共通読取契約の初期実装（第0〜1段階）

- 既存branch/HEAD 3ef8316と先行差分を維持。単一/タイル項目共通化、length/on_ground、未知相対位置、元証拠version契約を保存。符号表・幾何採用前の値と導出座標を分離。
- タイルと通常重複処理の候補消失を修正し、異なる梁長・端点・土間判定を未解決として保持。独立レビューP1/P2を修正・再現確認。
- read-only/network-none純粋174成功、隔離PostGIS統合78成功（新実保存3件を含む）。初回bbox契約失敗を修正後成功。AST8・diff検査成功、予定既存4ファイル以外は開始時hash一致。
- 未完: 値別文字位置・軸・別図面参照、PDF分割切替、第2〜7段階、実AI精度、全CI/HTTP→Celery/全体build。第1段階全体完了とは扱わない。実案件訂正・公開反映・再起動・commit/pushなし。
- 証跡: docs/verification/2026-11-09-reading-contract/README.md。次: 値別根拠と未解決契約を完成させて工程ハーネスへ。

## 2026-11-09 20:01 JST: 寸法と原図対応の2段階根拠ゲート

- branch `codex/cad-preflight-bottom-audit` / HEAD `3ef8316`。既存変更維持、未commit/未push/未配備。実案件訂正・AI呼出し・再起動なし。
- 保存済み入力→項目別原図根拠登録→確認を実装。元AI根拠を保持し、変更・UNDO・通り芯移動・復元・階複製で旧確認を復活させない。未解決部材と同じ階の控除影響未確定数量は小計から保守的に除外し、一覧・積算・承認・帳票・底受けへ伝播。監査PDFの除外0表示も修正。
- 最終pure332＋7subtests、関連DB/API456成功/3除外、整形AST同値後の新53再実行成功。Frontend Vitest142成功、対象型検査550ソース/Lint0、2幅12表示ケース通過。独立レビュー既知P1/P2は修正確認。
- 未検証: 全backend CI/全体build/稼働HTTP→Celery/稼働CAD画面。全体tsc既知11件残存。旧AI/原図由来v1確認は再確認が必要。別図面IDのない断面表参照の全追跡は未保証。
- 専用DB `formwork_test_input_evidence_20261109_103006_8d12fb` と一時合成保存先を保持。削除/接続終了なし。
- 証跡: `docs/verification/2026-11-09-input-evidence-gate/README.md`。次は全体/ライブ隔離受入れと別原図参照方式。F2実案件値の一括修正は行わない。

# formwork-cad ハンドオフ

## 2026-11-09 17:36 JST 頁別図面照合の安全ゲート・隔離受入

- 既存 `drawing-coverage` を頁別の未確認/確認済み/理由付き対象外/確認不能へ拡張。途中保存と全体照合を分離し、AI分類・旧一括確認・欠落した頁数/内容指紋を推測で完了にしない。出典頁不正、最後の図面削除、旧AI出典欠落も未完了として保持。承認記録・保存数量は読取時に書き換えない。
- 通常数量/積算応答/案件一覧/CSV・Excel・PDF・DXFへ頁照合状態を伝播。底受け専用APIも総量null/既知小計とし、画面へ件数・理由を表示。頁確認保存後は数量を失効して再取得し、遅い旧complete応答や失敗時の旧合計復活を拒否。
- 最終backend純粋255 passed、専用PostGIS統合253 passed/3 deselected（216.16秒、新規15を含む）。初回失敗16はエラー包絡キー2・新completion期待5・非書込uploadsへの既存試験9。期待を具体化し、ファイルも新設一時領域へ隔離して再実行成功。初回証拠を保持し、製品保存先の権限変更・再試行なし。
- WSL既存Node22/Vitest4で対象6ファイル54 passed（8.56秒）。対象型検査555ソース/lint成功、合成DOM23＋保存同期9、1366/1920隔離画面10ケース/14画像成功。全体tscは既存11件（古い生成auth型9・未配置user-event2）で未合格。全体CI/build・稼働アプリ/Celery受入は未了。
- 実案件や原図66部材の訂正・自動再計算・確定・配備・commit/pushなし。ログイン2ファイル、package/lock、tsconfig、既存生成型の保護SHA一致。専用DB `formwork_test_page_gate_20261109_081142_debf72` は削除せず保持、約36.5MiB、合成snapshot2行、他接続0。
- 証跡: `docs/verification/2026-11-09-page-coverage-gate/README.md`。次は全体検査環境を整えて公開前受入、続いて参照図面/断面表の矛盾と一般未解決項目の契約を別段階で扱う。今回の局所成功だけでは公開反映しない。

## 2026-11-09 16:52 JST WSL新規接続の復旧・公開ログイン失敗を照合

- branch `codex/cad-preflight-bottom-audit` / `3ef8316` と既存差分を保持。WSLのVMBus通信用512KiB確保失敗・空き領域の断片化を確認し、利用者の改善依頼に基づき清浄ファイルキャッシュの単発解放とメモリ再配置を実行。10秒タイムアウトだった新規WSL接続が0.132秒/終了0、別の新規接続のunameも0.080秒/終了0。永続設定変更・WSL/Docker再起動はしていない。
- 6サービスのコンテナID・image・起動時刻・再起動回数を主担当が前後照合し一致。公開/ローカルhealthは200/healthy/connected。通常ブラウザ初回にはngrokの確認画面6024があるため、確認ヘッダ付き200と区別した。恒久的な再発防止と旧Relay待機の解消は未確認。
- 申告は「おおよそ14時」。実ログは12:02〜12:04に10件、13:03:14に1件のログイン401。既存要求とDBをREAD ONLYでメモリ内照合し、主担当も再実行。11件とも登録メール一致・有効な対象1件・パスワード照合false。アカウントと組織は有効、最終成功08:56:09 JST。秘密値・本文の出力保存やパスワード変更なし。14時台の別の公開障害は特定できず、内部healthの200を当時の公開到達証明にしない。
- 検証: ログイン既存試験6 passed/終了0、公開画面1366/1920×2経路の4ケース成功/終了0、画面エラー0・意図しない書込0（認証・案件APIは合成）。製品コード無変更の復旧のため全体CI/buildは未実施。実案件変更・外部送信・配備・commit/pushなし。
- 最終確認: `git diff --check`終了0、JSON12件とPython2件の構文検査成功、限定した認証情報パターン0件。最終6サービスも同一性と正常応答を照合。証跡 `docs/verification/2026-11-09-access-recovery/README.md`。次: 利用者側の保存済みパスワードを確認して再入力。再設定は対象と受け渡し方法を決めて別途実施。14時頃の画面文言が分かれば追加照合する。数量安全ゲートの未了検証は下記から継続。

## 2026-11-09 16:50 JST 型検査の原因分離と次段階の設計

- 全体tsc11件は、11/6コミットで削除済みauth routeを10/8の.next型が参照する9件と、package/lock宣言済みuser-eventがnode_modulesに無い2件。利用者の未コミットログイン変更とは無関係。
- 既存Nextの生成器で現11ページをメモリ内だけ再生成して全ソース/テストを検査。2ファイル更新相当は8件、空の型出力相当は依存2件だけ残る。package/lock・設定・next-env・ログイン2ファイル・既存生成物の前後SHA一致。製品変更・依存インストール・再起動なし。全体未合格は維持。
- 次の最小案は既存drawing-coverageのページ別確認と、通常数量/一覧/帳票へのpartial伝播。PDF出典無し断面表・後勝ち矛盾消失・一般unresolved_fieldsの非blockerは、別の参照/矛盾契約として続ける。新しい取込器や寸法自動補正は先行させない。
- 詳細: `docs/verification/2026-11-09-quantity-safety-gate/frontend-typecheck-diagnosis.md` と `next-stage-proposal.md`。設計のみで原図照合・実装は未着手。公開反映は引き続き保留。

## 2026-11-09 16:36 JST 安全ゲートの隔離統合・画面追加検証

- 再起動なしでWindowsから同一WSLリポジトリを検証。localhostのDB転送は無応答だが、現在のWSL内部IPへの直接接続は成功。一意の専用PostGIS DBを新設し、接続先を検証、他接続終了を禁止して実行。実案件DB・稼働サービス・既存変更・commit/pushは変更なし。
- 新規13件のHTTP/SQL試験は13 passed（68.50秒）。関連既存回帰は166 passed /3 deselected（166.46秒、新規13を含む）。除外3件はWindowsにpdftotextがない既存PDF試験。以前の合成224件も成功・独立レビュー済み。
- 新規画面テストの凡例混同をカード内検索へ修正。実TSX DOM2件、変更範囲型検査、ESLint、隔離Chrome4画面（1366/1920）が成功。全体tscは完走したが今回差分外の11エラー（古い生成authルート9、未配置user-event2）。標準Vitest/Next build、実アプリ操作、HTTP→Celery、全体CIは未完了。
- 専用DB `formwork_test_safety_gate_20261109_072725_36c545` は削除せず保持（約50 MiB、残るmember_snapshotsは合成1行、他接続0）。実データなし。WSLコマンド無応答の根因は未特定。WSL停止は他案件やDB/Celery/ngrokにも影響するため無断実施しない。
- 証跡: `docs/verification/2026-11-09-quantity-safety-gate/diagnostics.md`。公開反映・フェーズ1全体の通過は引き続き保留。原図全ページ照合・既存66部材訂正には未着手。

## 2026-11-09 16:08 JST 数量安全ゲート実装・統合受入は保留

- branch `codex/cad-preflight-bottom-audit` / `3ef8316`。未保存体積のゼロ化、未解決梁長、案件一覧/ロック・凍結再計算の迂回、非有限値の帳票例外を修正。未確定小計と理由を保持し、既存差分を保護。実案件DB・承認・稼働サービス・commit/pushは変更なし。
- 合成/DB不要の回帰224 passed（13.05秒）。実Excel/PDFは合成入力で空欄・未計算と0.001m³小計を確認。確定scopeの既存blockerも追加試験で確認。
- 未確認: WSLシェルは `Wsl/Service/0x8007274c`、Frontend tsc/DOMはメモリ割当失敗。実DB/HTTP/Celeryの新規13ケース、全体CI、実画面は未実行。フェーズ1全体の通過・公開反映を許可する結果ではない。
- 証跡・再開手順: `docs/verification/2026-11-09-quantity-safety-gate/README.md`。次は独立再レビュー、隔離DBで統合受入、Frontend検証。原図全ページ照合・既存66部材の訂正は着手していない。

## 2026-11-09 10:36 実作業の監視終了・寸法誤読と不具合を確認

- branch `codex/cad-preflight-bottom-audit` / `3ef8316`、既存差分を保持。9:34〜10:35の約1時間、読取専用で監視。10:36の最終healthはローカル・公開とも200/healthy、DB読取成功、監視用2プロセスは終了。製品・実案件の入力や数量・承認・稼働サービスは変更していない。commit・pushなし。
- 成果物は `docs/verification/2026-11-09-live-monitor/findings.md`、詳細入口は同README、終了証跡は `final-monitor-summary.json`。原図・生データはrepo外。監視の中断区間と制約もREADMEに記載し、常時監視とは扱わない。
- 現行66部材は9:58再計算後から入力指紋不変。保存寸法に基づく独立体積検算41/41件一致・不一致0・終了0、自己試験11件成功。25件は寸法不足で未検算、全66件未確認。原図との比較では基礎13基不一致/5基未読、柱7本断面不一致/20本高さ不足、土間の範囲・厚さ相違、斜め梁の断面600mmを長さ扱いする問題。算術一致を実数量の正解に読み替えない。
- 未修正の処理不具合は、取り込み後の採用体積欠損とNULL→計算済み0、方向未解決梁の長さ不足保護の迂回、種別・一部表示の体積2桁丸め、分類/一括取込後の非同期接続終了エラー10件。観測7タスクは終了、HTTPサーバー応答エラー0件だが、長時間稼働への接続エラーの影響は未確認。
- 検証コマンドの結果はREADME。最終確認コマンド終了0、`git diff --check`終了0、JSON21件構文検査成功、限定した認証情報パターンは一致0件（rg終了1）。製品無変更の監視なのでBackend/Frontend全体試験・修正の受入検証は未実施。
- 次: 未保存/長さ未確定を計算済み数量へしない処理を隔離環境で修正・検証。原図寸法の訂正・確認後に再計算。実案件の確定数量は未採用。今回の継続監視は終了している。

## 2026-11-09 9:34〜 実作業の監視と数量精査（作業中の記録・10:35に終了）

- 利用者の依頼で、作業中の取り込みと計算を読取専用で監視。branch `codex/cad-preflight-bottom-audit` / `3ef8316` + 既存ログイン修正差分を保持。製品コード・入力・数量・承認・稼働サービスに変更なし。
- 追加指摘: 斜め基礎梁FG12Bのせい成分600mmが長さに残り、幅400×長さ600mmの軸平行矩形として計算対象になっている。原図・現行関数・オフライン再現を主担当が照合。通り芯両端あり＋方向未解決で長さ不足の保護を通らない経路。真の端点・長さは未確定、参考斜辺を自動採用しない。詳細は監視の `findings.md`。
- 作業処理側ログで接続終了エラー10件も確認。分類・一括取り込みの処理とdisposeが別のasyncioループ（1031/1061/1153/1182行）。観測タスクは終了したが長時間稼働への影響は未確認。数量誤りとの因果関係は未立証。`service-log-summary.json`。
- まず約1時間を想定し、有限の監視は10:33 JSTまで。`docs/verification/2026-11-09-live-monitor/README.md` が入口。DB READ ONLYの `monitor.py`（約30秒）、APIメタデータだけの `http_watch.py`。前者が9:47:28に終了143で停止し9:51:54に再開、原因不明。HTTP監視は別に継続。原図・生snapshot・詳細数量は `/tmp/formwork-live-monitor-20261109/` にだけ保存。
- 前案件 `8d523579-4222-4e79-a2dc-6f1b46d3987f` は71部材、9:30に取込完了、9:36〜9:37に削除済み。9:35snapshotでB面積と根拠49/49一致、原形・根拠内控除算術49/49一致。しかし原図との照合で基礎17/17・柱17/19の平面寸法不一致。主担当も17基の拡大cropを全件再確認した。例F2は800×1600×450mmに対し1600×1600×450、原形体積0.576→1.152m³。
- 現案件 `a01dc7aa-9023-4851-8e38-3f90dfb133ed` は同一図面を再取込、9:49:34完了・66部材（柱20/基礎18/梁26/床2）。9:51:55のprivate snapshotは安定・WKTあり・B面積41件・保存体積66件ともNULL。9:53:23〜9:58:03に通常再計算完了、9:58:53は体積41件が正で保存済み。未入力25件は別扱い、全66件が未確認のまま。
- 処理不具合: 取込はBだけで終わり、採用体積を書くAを呼ばない。読取サービスのSQLがNULL体積を0へ変換。主担当が現在データを READ ONLY / REPEATABLE READ / save_history=False で読み、41部材が計算済み・体積0、合計0.0になることを再現（終了0）。また種別体積2桁丸めを現行関数で再現。製品修正・公開反映はしていない。
- 独立検算スクリプト `quantity_audit.py`（主担当の自己試験11成功/終了0）と `quantity_repro.py`（主担当が読んで再実行、終了0）。主担当が新案件を再実行し、矩形差分41/41の根拠一致、通常再計算後の保存体積41/41一致、不一致0、未入力25件は未検算。保存面積と根拠41/41も主担当が照合。
- 原図担当の新案件レビューは主担当も画像と新旧対応コマンドを再確認。基礎13不一致/5未読、柱13一致/7不一致、旧読取で基礎と柱の各1件拾い漏れ。北側土間は原図寸法鎖26mに対し入力29m、原図180/200mmの区分に対し一律150mm。南側斜辺の範囲、偏心・高さ基準は未確定。正しい入力への修正前に数量を採用しない。
- HTTP観測コマンドも終了143を検出し、最終観測9:59:22を保存して直前のログへ遡り残時間で再開。現在は両方有限の子プロセス、予定終了10:33。9:56の401→refresh200→元要求200の復帰も実ログで確認。次: 監視プロセスの生存と最新時刻を確認 → 追加操作を追跡 → 10:33までの結果をまとめる。現時点で「問題なし」「全量精度保証」とは判定しない。

## 2026-11-09 9:17 JST ログイン画面修正を公開反映

- 利用者の「承認します」で画面のみ反映。稼働側 branch `codex/cad-preflight-bottom-audit` / `3ef8316` に `fix/editing-stability` の page とテストの差分をコピー、未コミット。既存差分・未追跡ファイルを保持。commit / push なし。
- トップ画面 → 案件一覧 → ログイン成功でも未認証時の転送が再利用される問題を、Cookie 付きで画面を読み直すことで修正。候補 image `formwork-cad-frontend:login-fix-20261109` / `sha256:88125808b8e45be177f50bd6ccdd9c22ca3774823b17d56bf317bfe9eb703822` を再ビルドせず反映。現在の build ID `Rk8KY4QgJHBVuoqKbwNoh`。
- 事前に worker active / reserved / scheduled、処理中・待機中タスク、Redis 待機が各 0。frontend だけ再作成、終了 0。backend / worker / DB / Redis / ngrok はコンテナ ID・image・起動日時が不変。DB 版も前後 `20260831_staged_import_sessions`。直前の API キー更新を保持。
- 検証: 元の関連 60 passed、型検査・lint・build 成功は同一ソース SHA と同一候補 image を照合して再利用。反映後の実画面はローカル 4/4 + 公開 4/4、終了 0（トップ経由 / 直接 × 1366 / 1920）、画面エラー 0、意図しない API 書込 0。ローカル / 公開の login・terms・privacy・health は 8 要求とも 200、health は healthy / connected。認証・案件 API は合成応答で遮断。
- 戻し先 image `formwork-cad-frontend:before-login-fix-20261109-091721`（`7465d545...`）。`docker image tag <戻し先> formwork-cad-frontend:latest` → 稼働側で `docker compose -p formwork-cad -f docker-compose.dev.yml up -d --no-deps --no-build --force-recreate frontend`。
- 証跡 `docs/verification/2026-11-09-login-navigation/README.md` / `deployment-final.json`。同じソースと証跡を `~/worktrees/formwork-cad/fix-editing` に保持。未確認は利用者の Windows 実機・実アカウントによる修正後操作。次は開いているログイン画面を一度更新して利用者が再確認する。

## 2026-11-09 Anthropic API キーを稼働へ反映

- 利用者が提示したキーを組み込むよう明示依頼。稼働側 `~/Projects/formwork-cad`、branch `codex/cad-preflight-bottom-audit` / `3ef8316`。製品コードの変更・commit・push なし。既存の未追跡ファイルは保持。
- 提示キーの認証はモデル一覧 API が 200、既定 2 モデルとも利用可。`backend/.env.anthropic` を更新（権限 600、Git・Docker ビルド対象外）。キーの値をソース・証跡・コマンド引数へ含めていない。有効期限は未提示のため空にし、旧キーの期限を引き継がなかった。
- worker の active / reserved / scheduled が各 0、DB の処理待ち・処理中 0、Redis の待機 0、schema head 一致を確認して `ops/apply-ai-key.sh` を実行、終了 0。backend と worker を再作成し、両方が提示キーを読み込んだことを照合。
- 検証: 合成図面の分類・寸法表 1 件（C1 / 600×600 mm）・部材 4 件の実呼び出し成功（`passed: true` / 終了 0）。ローカルと公開の health がともに 200、healthy / connected。署名鍵・Python 依存は両サービスとも前後一致、DB 版は前後 `20260831_staged_import_sessions`、公開画面の image と起動日時も不変。
- 証跡 `docs/verification/2026-11-09-ai-key/README.md` / `result.json`。顧客図面の外部送信、実案件の再計算や承認はしていない。新キーの実際の有効期限は不明。実案件の読取精度は未確認。
- 次: 必要ならキーの有効期限を追記。先のログイン画面修正（作業先 `~/worktrees/formwork-cad/fix-editing`、候補 image `formwork-cad-frontend:login-fix-20261109`）の公開反映は引き続き承認待ち。今回のキー反映に含めていない。

## 2026-11-07 読取確認の画面と、図面から数量までの検証

- branch `fix/editing-stability`。稼働には未反映（稼働は `2cb5a6f` のまま。第 4 項も未反映）。記録 `docs/verification/2026-11-07-api-standin/README.md`。
- やったこと: Claude Code が AI モデルの代わりを務めて基礎伏図と土間伏図を本物の経路へ流した。部材の順序を基準どおりにし（基礎と基礎梁の重なり 56.7m³ を解消）、読取（長さ、偏心、候補ごとの天端、地盤の上の床、勾配の梁）と検査（`reading_checks.py`）と読取確認の画面（`/projects/<id>/review`）を作った。
- 検証: Backend 2517 passed / 18 skipped。Frontend tsc・lint・build 0、vitest 683 passed / 5 skipped。独立照合 145 部材＋確認 13、42 部材、保存経路 8 部材すべて一致。ブラウザの 3 場面（全部正しい 13 操作、誤り 6 種類 24 操作、読み落とし 3 本 31 操作）がいずれも 49 部材すべて手計算と一致（型枠 534.11㎡、コンクリート 291.492m³）。修正前は約 540 操作。code-review 1 回（指摘 10 件のうち 9 件を対応。床の開口が梁に接する件は開口の位置情報が無いので残した）。
- 未確認: 本物のモデルの読取精度（AI キーが切れている）、Windows の日本語入力での読取確認の画面。
- 残り: 開口の読取、範囲を指定した読み直し、斜めの端、階段の側板と体積、積算の完了の知らせが体積の書き込みより先に届く件（案件の画面の側は未確認）、床の開口が梁に接する時の帯（開口の位置情報が無い）。
- 次の一手: AI キーの差し替え後に本物のモデルで同じ 2 枚を通す。稼働へは第 4 項とまとめて反映する（反映前に稼働の複製で差を部材別に出す。別途承認）。

## 2026-11-05〜06 編集の安定化（進行中・稼働には未反映）

- branch `fix/editing-stability`（`7400933` から）。worktree `~/worktrees/formwork-cad/fix-editing`。main と稼働環境には入れていない。計画 `~/.claude/plans/fuzzy-forging-stardust.md`（翔さん承認）。記録と証跡は `docs/verification/2026-11-05-editing-fix/README.md`。
- 実測は隔離環境 `fwfix`（画面 127.0.0.1:3821、API 127.0.0.1:8821、合成データのみ）。数量の基準は `docs/verification/2026-11-05-editing-fix/quantity_oracle.py`（製品コードを使わない手計算 42 部材）。
- 完了: B-1 裏の再計算と接続（`a9223ed`）。B-2 小修正の束（`25d11e4`）。B-3 表のセル入力（`3f2cf42`）。B-4 保存方式と取り消し（PATCH と一括 PATCH、部材ごとの順番送信、競合の確認画面、取り消しのサーバー反映、確定時保存）。4 段とも数量は 42/42、修正前と部材別の差 0 件。
- B-4 時点の検証: Backend 2436 passed / 18 skipped、Frontend tsc・lint・build 0、vitest 636 passed / 5 skipped、e2e 68 passed と 5 passed、実画面 1366 と 1920、並列 348 件で 409 は 0 件、貼り付け 10 回×2 形状で滞留 0、裏の更新の成功・失敗・未実行で数量 8/8・差 0。
- 稼働の手当て: 不要アカウントの無効化と檀社長の所有者化は済み。**署名鍵は既定値のまま**（2026-11-06 に主担当が実行を試みたが自動の安全確認に本番反映として止められた。翔さんが `! bash docs/verification/2026-11-05-editing-fix/ops/rotate-signing-key.sh` を実行する。実行前の確認は README 参照）。**AI は翔さんのキー差し替え待ちで停止中**（`backend/.env.anthropic` の 2 行を書き換えて `ops/apply-ai-key.sh` を実行）。
- 第 3 項も完了（DXF の高さの関門、AI の状態表示、空の階への貼り付け、公開経路の 100MB・15 分、認証の中継の撤去、回数制限の鍵）。Backend 2458 passed / 18 skipped、vitest 665 passed / 5 skipped、実画面 82/82、数量 42/42 で修正前との差 0 件。
- 第 4 項（数量を基準どおりにする。`docs/verification/2026-11-06-standard-quantities/README.md`）も完了、**稼働には未反映**。手計算 131/131、Backend 2489 passed / 18 skipped、vitest 669 passed / 5 skipped、実画面 82/82。稼働の複製で旧新の差を出した（基礎梁の多い案件で -27.5〜-34.8%、架構の案件で -0.56%）。
- 稼働の状態（2026-11-06 22:58 JST 反映）: 第 2 項と第 3 項は稼働済み（`2cb5a6f`）。戻し先は `7400933` と image `formwork-cad-frontend:before-editing-fix-20261106-2256`。**署名鍵は既定値のまま**（自動の安全確認で主担当は実行できない。翔さんが `ops/rotate-signing-key.sh` を実行）。**AI はキー切れで停止中**（`backend/.env.anthropic` を書き換えて `ops/apply-ai-key.sh`。11/06 16:14 と 21:37 JST に AI 取込が失敗している）。
- 翔さんの判断（2026-11-07）: 第 4 項の稼働反映を承認。基礎梁の底面を既定で拾わないこと、1 か所＝面×相手、空いた端を拾う、階段を接続の相手にしないことも推奨どおり。主担当の実行は自動の安全確認で止められたので、翔さんが `ops/reflect-item4.sh` を実行する。
- 次の一手: 第 4 項の稼働反映（`ops/reflect-item4.sh`。未承認の案件へ要再計算の印を立てる）→ 檀社長へのお知らせ（`docs/customer-materials/notice-editing-update-2026-11.md`。送信は翔さん）→ 第 4 項の残り（人手上書き、未確認判定の集約、吸着、スナップショット検査、DXF の標高）→ 依存の更新、自動チェックと監視。Windows 実機の日本語入力の確認は翔さんへ依頼済み（`windows-ime-check.md`）。隔離環境 `fwfix` は確認が終わるまで残す。公開 URL 経由のログイン成功は主担当に試験用の資格情報がなく未確認（誤ったログインの 401 は確認済み）。
- 稼働へ反映する時に確認すること: 招待 0 件と架空部材 0 件は 2026-11-06 に読取で確認済み（README）。修正前に表から打った寸法の原図との再照合を翔さんへ報告する（保存値では見分けられず、自動補正しない）。
- 未確認: 上記 README の「範囲外として残したもの」。`CURRENT_PLAN` が参照する `~/.claude/plans/formwork-cad-*.md` は本機に無い幽霊参照（再作成していない）。

## 2026-11-05 製品監査（完成度・UX・脆弱性）

- branch `codex/cad-preflight-bottom-audit` / HEAD `380370b`。製品コードは無変更、commit・push なし。入口は `docs/verification/2026-11-05-product-audit/README.md`（全件は `findings-table.md`）。
- **稼働への変更は 1 件（翔さん承認済み）**: 14:07:55 JST に `test_e2e@example.com` を無効化。よくある語のパスワードのまま檀社長と同じ組織の管理者だった。戻すと元の危険な状態に戻る。
- 主担当が再現: セルをクリックして打つと先頭が消える（`3.5`→`0.5`）／未選択行の入力が消える／DXF が高さ 3.0m で承認まで通る／寸法変更後のロックで古い数量のまま承認／段数未入力の階段が問題 0 件／1 人の貼り付け 4〜5 回で接続上限に達し全 API 停止・自然回復なし（29 部材）／12.6MB が公開経路で 500／＋追加の部材に寸法が入らない／既定鍵の自作トークンで所有者として通過／戻り先の検査漏れ／未ログイン 1 要求で約 2 秒の全体停止／ログイン枠の全員共有／管理者が所有者を作れる。
- 稼働を読取で確認: AI は 10/30 15:43 の期限で全組織停止（組織別 Anthropic キー 0 件）。署名鍵は既定値。未 push 5 commit で現 branch は遠隔に無い。作業ツリー・DB・バックアップは同じディスク。
- 検証: Backend 2,212 passed / 18 skipped（隔離・skip のうち 16 件は追加実行で通過）。Frontend 型検査 0・lint 0 errors（警告 61）・219 passed / 5 skipped・build 0。`npm audit` 終了 1、pip-audit 終了 1（88 件・13 部品）。隔離環境 `fwaudit` は監査後に破棄。
- 逸脱: 検証担当が隔離環境で偽キーのまま AI 取込を試し、Anthropic へ 5 回送信（全て 401・合成 PDF のみ）。
- 未確認: 実務者の手拾いとの照合、実 AI の精度と費用、正常な JWW、稼働での再現、条文原本、Windows 実機の日本語入力。検証担当だけが確かめた指摘は README で「報告によると」と区別。`CURRENT_PLAN` が参照するプランが本機に無い件は継続。
- 翔さんの判断（2026-11-05）: 顧客図面は外部 AI へ送ってよい／修正は推奨どおり順に進め、稼働反映は別途承認／commit と push を実施／試用環境は PC のまま続ける（常時稼働サーバーへの移行はまだ）／小口と接続の仕様は実務者への質問案を作る。
- 次の一手: 署名鍵の交換と AI キーの更新のあと、第 2 項の修正（`EditableCell.tsx` の作り直し、差分保存、裏の再計算の修正）から着手。

## 2026-10-11 実再計算・梁床控除・進捗/帳票の残件監査

- 既存branch `codex/cad-preflight-bottom-audit` / HEAD `85f26eea84256d2856d7278e123629933d6cdb57` の未コミット作業を保持して継続。元157部材をnative EWKB/入力/818根拠ごと隔離複製し、通常API→Celeryで再計算した。元案件9表は反映後も開始時SHA一致。commit/push・実案件再計算/承認・本番配備なし。
- 初回3,325.18㎡の算術一致で終了せず、柱控除後の梁が床接続を控除しない不具合を発見。独立例3.00→正解2.60㎡を再現。元箱の残存長側面と床の正味面の共有を両側全面一致で認証し、先側控除/後側抑止を対称に適用。部分共有/開口等は判定不能→要検算。v10で実157件は**型枠3,207.98㎡・体積527.421m³**、2回計628比較一致。2回目は幾何cache＋通常積算。旧保存3,460.96㎡・旧基準CSVはそのまま保持。
- 通常計算のDB/API進捗とRedisのloop跨ぎを修正。人工分割/体積のみ検算の注記をscope、計算API、Excel・PDFに保持。実7帳票を検証し、2 PDFをレンダリング目視確認した。
- 関連89件、帳票200件、梁床45件、幾何等244件が成功、**重複を除く562件 /0失敗 /0skip**。全Backend一括再実行とは異なる。591 Pythonファイルの最終検証前後SHA一致。実再計算39.947秒→cache1.228秒。元の失敗/途中結果を保存し、期待値は独立式から作成。
- ユーザー回答は「追加資料なし、添付2枚のみ」。則武TC単体15.262m³/19.32㎡、FS1梁先取り床残余0.861m³を構造/施工別の4 APIケース・10比較でv10全一致。FS1型枠は未採用。勾配方向・腰壁上端・FS1レベルの旧不足認定を訂正、S2注記間の人工境界は不要とした。既存小計とは合算しない。
- **全図確定・実務者受入は未了。** 現2枚に無い柱/一般壁上下端、閉じない輪郭、勾配端点/変高区間、増打配分、保留桝等の寸法と工事対象採否を指定する必要がある。推定値で埋めず、追加資料が存在する前提で再探索しない。必要入力はWindows `output/completion-20261011/source-review.md` / `noritake-source-review.json` に項目化。
- idle/全queue0、schema一致、source照合後にbackend/workerのみローカル反映成功。frontend/schema不変。入口は `docs/verification/2026-10-11-completion/README.md` / `final-verification.json`（runtimeと片付け証跡への参照あり）。顧客向け既存HTML `output/noritake-20261009/quantity-audit.html` / `slab/audit-table.html` は更新済み。自動ブラウザpreviewはfile URL制限で不可、内容・ローカル参照は検証済み。

## 2026-10-11 スキップされた実案件ベースラインを追加照合

- 空の隔離DBでスキップされた保存値比較を、実案件の157部材を読取専用で取得して補完。通信なし・ソース読取専用の一時コンテナで元テスト本体を実行し、**追加1 passed / 0 skipped / 1 warning**。部材追加/削除/比較対象の変更0、採用面積3,460.96㎡で差0.00㎡。
- 元DBはREAD ONLY/REPEATABLE READ・前後の部材全行ハッシュ一致。元テスト/取得・比較ツール/基準CSVの4ファイルSHA一致。比較・期待値は変更せず、実案件再計算・承認・製品修正・反映はしていない。
- 保存値の変化検出であり、現行再計算・原図の正解・現行APIの確定数量の保証ではない（対象の人確認済み0件）。前回全体2,202 passed /1 skippedは履歴として維持。則武2図面の全量確定・実務者受入は未了。
- 証跡: `docs/verification/2026-10-11-real-baseline/README.md`。取得データ/比較CSV: Windows作業フォルダ `output/baseline-20261011/`。

## 2026-10-09 則武2図面の分離照合と立体数量の修正

- ユーザーは構造寸法と施工寸法を分けて照合する方針を選択。通常API・確認操作・Celery・保存/帳票読取を隔離環境で検証。原本2PDF・既存利用者案件・Company原典は保持。
- 分断した閉殻/正当な空形状の喪失、元数量の残置、明示輪郭の矩形化と中心位置不整合、輪郭/重複未反映の体積採用、四捨五入境界の0.001m³誤差を修正。既存生成格子の資格と保存形状の完全一致で十進体積を採用し、真の微小控除は消さない。一般閉殻と直交差分の証明/接触面積単位も検証。
- 基礎8基は構造/施工それぞれ139.104m³・接続前型枠209.28㎡。構造候補42区画217.921m³、施工候補36区画213.436m³で通常API194比較が全一致。下2件は配置条件付きの部分体積、対象梁数が異なり、4小計は合算不可。人工分割面の型枠量は未採用。
- 土間12注記×2区分は外周/勾配等未確定のまま保持し、全件未確認・除外、確認/承認422を最新版でも確認。小計0を実数量0とは扱わない。密閉内空洞、非矩形/重複と控除対象開口、輪郭内孔と別登録開口は明示的に止める。同順位重複も要検算として表示する。
- 最終Backend **2,202 passed / 1 skipped / 1 warning**、507ファイル前後・引渡し時SHA一致、native異常0。固定364は独立体積/Bの全行一致・内訳728比較も差0。体積5,830.639m³、B11,532.40㎡。旧probe9/11（旧数量期待2判定不一致）は期待値を変更せず保全。2回pipelineを含め419.774秒。これは明示した固定契約の検証であり全図の施工量保証ではない。
- ジョブ/全queue0、schema一致を確認してbackend/workerのみローカル反映、両方v9/health/DB/worker正常。frontend・schema不変。専用container17個/volume3個/network1個を片付け、入力・結果・失敗証跡を保持し、反映後sourceとhealthを再確認。実案件入力訂正/再計算/承認、外部AI、commit/push、本番配備は行っていない。
- 入口: `docs/verification/2026-10-09-noritake-quantity/README.md` と `final-verification.json`。顧客向け照合表はWindows作業フォルダ `output/noritake-20261009/quantity-audit.html`。全図確定には1階躯体図、壁/変断面梁詳細、柱高さ、土間/低土間/釜場等の範囲が必要。限定検索で追加資料は見つからず、保存先の回答待ち。実務者受入・全量確定は未完了。

## 2026-10-08 AI候補→人の訂正・確認→数式積算の明示化

- ユーザーが製品の役割分担を明確化し、先の実図面監査で確認した修正を明示承認（/goal）。既存100ten品質精査・ui-simplificationの続きとして実装。共有plan原本・Company設定・元の監査2案件は変更しない。
- 原読取に寸法候補/原文/高さ基準を保持し、PDFの埋込文字を補助に使用。AI部材は確信度によらず人確認待ち。未読高さを3mへ補完せず、明示的な階基準の天端/下端だけ中心へ換算。
- 既存「図面と照合」を編集・確認の入口へ。保存と確認を分離し、採用基準/根拠/標高/偏心/図面頁を保存。1mm訂正、確認後変更による失効、再取込からの人編集保護、一括確認の実成功件数を修正。
- 必要寸法の不足は式・幾何・確認・承認で統一して扱い、古いB数量の採用を防止。小計/未計算/未確認を表示。図面全体の拾い漏れ/重複/対象外領域の確認を承認条件に追加。
- 詳細と証跡: `docs/verification/2026-10-08-human-input-review/README.md`。HTTP+通常workerの隔離試験でF1単体24.00㎡/14.904m³と独立期待式が一致。全図面の正解値ではない。一般立体差分の分断形状は別途検算条件として残す。
- 最終Backend **2,114 passed / 1 skipped / 1 warning**（747.28秒）、466ファイル前後SHA一致、native異常0。skipは空DBに実案件baselineなし。固定364件も11判定成功し最終製品ソース一致。途中の旧確認仕様/寸法省略fixtureによる失敗は証跡保全し、期待数量を変えずに試験を更新。
- Frontend **219 passed / 5 skipped**、型検査/lint/build/Docker成功。非矩形の輪郭保持・平行移動・外寸不一致拒否、帳票の未確定/小計/除外理由/旧保存値明示も検証。19:53 JSTにidle workerとRedis待機0を確認してローカル反映、Backend/Celery v8、frontend build `vkn_TbXA8t-MqW8HqyT8y`。旧imageを退避し、schema head前後不変/health正常。実案件の訂正・再計算・承認・本番配備・commit/pushはしていない。
- 反映後画面の26判定と最終固定ソースの実HTTP/Celery 5判定も成功。検証専用container 8個/network 2個/DB volumeを片付け、本体health/DB接続/worker応答を再確認。最終466ファイル変更なし。完了証跡は `docs/verification/2026-10-08-human-input-review/final-verification.json`。則武全図面の全量確定と実務者受入は未了、旧計算履歴JSONの14型外の理由欠落等はREADMEに明示。

## 2026-10-08 則武2図面の実API取込・再計算と監査

- ユーザーが画面操作限定を解除し、既存API・専用アカウント・監査データ作成を明示許可。専用組織とmemberを新規作成し、通常HTTPログインから原本2PDFを別案件へ保管、`use_mock=false` で実AI取込と通常 `calculation/recalc` を実行。既存利用者案件の変更・承認・commit/pushはしていない。パスワード/セッションは出力ファイルへ保存せず、監査終了時にログアウト。
- 初回2件とも単頁workerのclaimと本処理が異なるasyncio loopで同じ接続poolを利用し、AI前に失敗。`calculation_tasks.py` の単頁taskを1個の `asyncio.Runner` に統一。実asyncpgで修正前を再現し、関連14 passed /1 deselected /1既存警告。`docs/verification/2026-10-08-import-worker-loop/README.md` に証跡。active/reserved/scheduled各0を確認してCeleryのみ再起動、原本2件の実取込完了を確認。
- 基礎は43部材、再計算後のソフト出力は型枠1,008.85㎡/コンクリート379.187m³。土間は41部材、544.32㎡/48.992m³。**いずれも未採用・正解数量ではない。共通柱梁の再掲があるため合算不可。** 基礎scope入力確認34件、土間blocker62件/review24件、両方can_approve=false。土間はstale_cleared=false。
- 基礎8基の数・外寸は対応するが、h=-350を中心Zに保存し1,200mm上方へずれ、通り芯からの偏心も消失。北側柱4本が1000×1000→600×1100、主要FG高さの誤読/変断面単一化/内部B2取り違えあり。誤読を含む信頼度0.7の主FG9件は個別INPUT_REVIEW対象から漏れる。
- 土間は床8部材の平面寸法が全て0、面積0でスキップ。北側土間領域が未検出、25件の平面寸法欠損、33件のdefault_3m。原図・採用基準・位置・寸法の不一致は未修正のまま保存し、実行停止の修正と混同しない。quantity_basisは表示宣言であり、構造/施工寸法を選択する機能ではない。
- 顧客PDF/監査データはrepo外 `C:/Users/syou/OneDrive/画像/ドキュメント/ChatGPT/claude環境で作業/output/noritake-20261008/`。入口は `則武_ソフト実行監査.html` / `audit-summary.json`。原本hash、初回失敗、初回読取、再計算前後、部材別原図照合を別保存。定量の独立正解総量は未確定。今回の実入力では製品合格・無誤差・100点とは判定しない。

## 2026-10-06 寸法・位置・微小開口・確定条件の精度修正

- ユーザーの「精密で誤差の出ないソフトへ。基準外は認識して選択」に対応。基準案件未定・対応範囲と合格条件を先に固定する方針を維持。入口は `docs/verification/2026-10-06-precision-contract/README.md`。
- PDF抽出後の重複判定が別高さ・方向・微小位置差・断面・本数を消す経路を修正。非anchorの位置NULLを原点として確定せず、NULL/原読取/要確認/確信度0.5以下を保持する。明示anchorと既知の原点は維持。
- 伏図の原読取と断面表のID・頁・寸法・確信度を別保存し画面へ表示。符号一致で0.4→0.9等へ確信度を上げない。m/mmは規定単位で1回変換し、型違いの断面表を適用しない。不正数値は取込・手入力・案件設定で保存前に拒否。
- 通り芯座標の解決を新規ID＋階へ限定し、ロック/確認済/別階を保護。通常再計算では保存位置を再解決しない。本数だけの複数梁は位置未展開として確認対象。
- 前回残した微小円NETの面片欠落を、開口付き軸平行箱形WALだけ同一平面領域で計測して是正。φ0.06/0.03/0.01/0.001の独立式、面分割、保存後別接続、旧3D一致、空洞法線・階の高さ・重複接触を確認。円128辺近似・既存方向選別は残り、全開口内周の実施工面積とはしない。
- 開発中の新helperでPostgreSQL native crashを再現し、二項ST_Collectによる深い入れ子を4箇所で平坦化して解消。凹面法線/裸TRIANGLEも是正。最終全体実行期間のnative異常終了は0件。途中の失敗ログを保持。
- GET calculation-scopeを追加。入力未確認・計算失敗・stale/版不一致は確定不可。未記録B（形状なしも含む）・近似円・精度外の細寸法/位置・汎用式等は根拠付き選択。画面確認後の入力/数量変化は指紋照合409。根拠・対象・確認者・時刻を設定/提出版/監査へ保存。一般設定更新による承認記録の偽装を拒否。
- 最終局所: 入力41件、既存ゲート12件、承認等199件、幾何24件＋関連49件、数値設定/手入力30件成功。最終全体は **1,945 passed /1 skipped /1 warning、1,178.33秒、終了0**。254ソースファイルの前後SHA一致。skipは専用空DBに実案件baselineがないため。固定364件も11判定成功（A11,607.07㎡/B11,462.59㎡/体積5,967.848m³、部材別A/体積不一致0）。
- frontend **197 passed /5 skipped**、通常lint・型検査を含むDocker build成功。候補/反映後のブラウザ各24判定成功。原読取・断面表・採用数量の表示を是正し、近似も「厳密値」とする残存文言を撤去。
- 15:30 JST、active/reserved/scheduled各0を確認してbackend/Celeryを再起動。両方 `geometry-v7-stable-faces-reviewed-input`、API healthy/DB connected/worker応答を確認。frontend Build ID `sqViT1p-ktJv91Tzdy8Zc`、image `73fbc33a78ef...`、復旧タグ `verified-precision-20261006`。過去の検証済みタグを保持。専用DB・候補UI・networkのみ15:31 JSTに片付け済み。
- 片付け後の追確認で関連サービスの再起動を検出。15:34 JSTの復帰後も同じimage/計算版、API healthy/DB connected、worker応答を確認した。原因は未特定、常時稼働の運用受入は未了。`runtime-after-host-restart.json`に結果（activeはnull）。ファイル名によらずホストOS再起動と断定しない。共有設定の変更はしない。
- 実案件再計算・承認解除・原図外部送信・DB migration・commit/push・本番配備は行っていない。現行AI実図面/実務者独立正解/初見3人×2ケース/実提出様式/実配置復元は未受入。全PDF無誤差・100点とはしない。旧±3%目標では計算不一致を容認せず、部材別・同条件・同丸めで照合する旨をREADMEへ明記。

## 2026-10-06 計算契約・開口入力・性能・復元の残件対応

- 「残件をやりきって」の続き。基準案件未定・先に範囲と合否を固定する方針を維持。記録の入口は `docs/verification/2026-10-06-product-completion/README.md`。アカウントは作成済みという前提。
- FGBの明示底面除外、梁と柱/床板のXYZ部分接触・二重控除、A/Bの1㎡比較丸めを是正。施工条件や内法寸法を推測して既存入力を一括補正しない。
- 円形開口壁では三角分割ごとの閾値が控除を落とす不具合と、二柱の重複控除を再現。箱形WAL元外周の同じ平面・相手を1接続として資格判定し、資格済み領域の和集合を控除。独立値の一柱B23.95㎡、二柱B22.57㎡に一致。
- 開口の不正寸法を拒否し、壁の重複/範囲外を一覧・readinessへ表示。配置未解決またはstaleのまま承認する経路を拒否。編集時は旧派生形状を無効化し、実A/B再計算後に承認可能。回転矩形壁の局所長辺も確認。新API契約23件成功。
- 開口一覧から形状・寸法・位置を編集でき、案件下限と保存控除判定を表示。取得失敗は0件とせず再読込。frontend187 passed /5 skipped、通常lint成功（既存60警告）、最終Docker build成功。
- 円形開口の高速化は、壁/開口の全境界・向きが正規押出と一致する場合だけ。体積証跡はpg_tempに生成EWKBと断面積×厚みを保存し完全一致で利用。証跡なしの別接続でも実高速出力の体積2.6m³を確認。独立境界10ケース、性能境界14件、SQL監査34件成功。
- 微小円φ0.06・厚0.2mのNETは既存微小面除外で約0.03㎡欠落する。高速化対象外に戻し旧数量との一致を維持したが、精度問題を解消したとはしない。STANDARDは同例で一致。詳細はperformance.md。
- 最終製品ソースで固定364件を再構成し11判定成功。A11,607.07㎡、B11,462.59㎡、体積5,967.848m³、A/体積の部材別不一致0。手動ロック1件の下面は未確定・全体合計nullを保持。実案件/現行AIの正解ではない。
- 合成DB・原本を別DBへ復元し、9業務/版管理表全行と原本2件/再生成3頁のhash一致。承認係数1.1、snapshot、人手ロック、根拠を維持。保持済みfrontend imageの別container起動も確認。実運用配置の復元とは別。
- backend最終全体は1,821 passed /1 skipped /1 warning、1,021.76秒、終了0。ソース248ファイルの開始終了SHA一致。skipは空DBに実案件baselineがないため。初回全体は旧梁fixtureのZ不足を検出して中断し、2 fixtureと根拠文言1アサートを訂正後44件成功。数量の独立式・期待値・製品コードは変えず、全体を最初から再実行した。
- 08:42 JST、worker active/reserved/scheduled各0を確認してbackend/Celeryを再起動しgeometry-v6を確認。frontendをBuild ID `3M5kaaF_uA8MhyIr_MiSK`へ反映し、API healthy/DB connected/worker応答と反映後ブラウザ16判定成功。旧`verified-refinement-20261006`・新`verified-completion-20261006`を保持。専用検証DB/networkだけ片付け済み。実案件再計算・承認解除・migration・commit/push・本番配備なし。
- 外部受入: 実務者確認済み部材別正解、現行AI実図面、初見3人×2ケース、実提出様式、実配置復元が未了。実施票user-acceptance.mdは6回ともNOT_RUN。100点/無検算の精度保証とは判定しない。旧証跡・WS-G保留worktree/stash・共有正典を保持。

## 2026-10-06 開口・帳票・表操作の継続精査

- 「基準案件未定、まず対応範囲と合格条件」の続き。`docs/verification/2026-10-06-product-refinement/rule-coverage.md` に基本7部材の条文・設定・独立例・試験・未確定仕様を結び付けた。100点/無条件精度保証とは判定しない。
- 壁・床板の開口体積不控除を再現して修正。過大開口はhas_error/needs_review、正当な全面開口の0と浮動小数誤差を区別。レビュー欄255文字制約も修正。
- 壁の開口見込をSTANDARDで除外。円形の面被覆は同一平面確認＋2D投影交差で判定し、根拠へ除外面積を保存。途中の面抽出が複数開口の第2控除を失わせることを独立SQLで確認し、開口専用反復だけsolidを保持した。部材同士の旧反復・保留WS-Gは変更しない。開口差分失敗は成功扱いせず停止する。規則版はgeometry-v5。
- MLIT帳票の階/種別集計を明細と同じ部材単位丸めへ統一。実計算・保存・API・実生成Excel/PDF・承認係数・手動ロック・読取無変更を6ケースで照合。関連166件も成功。
- 認証refreshへ15秒timeoutを追加。操作欄の文字単位折返し、右パネル切れ、表の見出し/値の列ずれと横スクロールを修正。
- frontend全体171 passed /5 skipped、通常lint成功（既存60警告）、本番/ Docker build成功。候補と反映後でそれぞれ3幅×7状態＋スクロール3状態を確認。ローカルfrontendへ反映済み、Build ID `o74fX0MXYGp9DpFStnS2G`。実API/実ログインの完走ではなく合成応答による画面回帰。
- 開口規則27件、B開口境界9件、面被覆数学9件、失敗停止2件が局所成功。円形1例は25.76秒であり実案件性能受入は未了。固定364件も再構成で11判定成功、部材別A/体積不一致0・数量/手動ロック保持。
- backend全体は1,732 passed /2 failed /1 skipped /1 warning（938.58秒）。失敗は変更SQLの監査台帳2項目の更新漏れ。対象案件限定を再確認し台帳のみ訂正後、組織境界34件が成功。製品ソース不変を466ファイル照合で確認。全体の再実行はなく、一括全件成功とは記載しない。
- backend/Celeryはキュー0を確認して04:09 JST再起動し、API healthy / DB connected / worker応答を確認。frontendは反映済み。今回直前のfrontend復旧タグは未確保だが、過去2タグを維持し、修正後の検証済みイメージをverified-refinement-20261006で保全。実案件数量の再計算・承認解除なし。専用検証DB/networkのみ終了後に片付けた。
- 残り: 基礎梁底面/内法、一般接続1㎡の比較丸め、開口箇所数/配置の入力契約、実務者正解・現行AI実図面・初見操作・提出様式・実配置の復元受入。詳細 `docs/verification/2026-10-06-product-refinement/README.md`。旧証跡・worktree/stash・共有正典を保持。

## 2026-10-04 製品精度・操作性の再監査と限定是正

- ユーザーはアカウント作成済み。目的は製品の精度・使いやすさ・競合との差の検証。追加回答は「基準案件は未定、まず対応範囲と合格条件を固める」。未作成アカウントを課題に数えない。
- 国交省R5の先側接続控除に照らした独立3モデルで過大計上を再現。梁床板のA閾値、B候補不足、同幅柱梁を是正し、修正後3例はA/Bとも一致。Bの新規則はSTANDARD・両側未切除の6矩形面の箱に限定。NET/DIFF・体積切除priority・保留WS-Gを維持。
- 古い下面根拠があると最新欠損を見逃すキャッシュ判定、底受け表示の偶数丸め、取込監視の通信断/遅延競合/同一画面での二重取込、根拠のない保証表記を修正。
- 隔離PostGISに固定364部材を再構成。部材別A/体積とA 11,607.07㎡・B 11,462.59㎡・体積5,967.848㎥が一致。旧内訳修復でも数量を維持し、手動ロック1件は未確定・合計nullのまま保護（11判定成功）。実dev DBのコピーや再計算、現行AIの認識検査ではない。
- frontend全体169 passed / 5 skipped、型検査を含むbuild成功、通常lint終了0（既存60警告）。API合成ブラウザ13判定成功。進捗GETだけ15秒timeoutとし、無応答後の再試行・復帰も確認。
- backend全体は1,679 passed / 3 failed（1005.17秒）。1件は隔離DBのテーブル破棄と実案件baseline読取の配置問題、2件は全体開始時に読み込まれた面数検査の誤り。最終ソースの接触31件をrootが再実行して成功、空schemaのbaselineは6 passed / 1 skipped。全件一括成功とは言わず、実案件比較は未実施として残す。
- 対応範囲・合否・公式4製品比較・制限・証跡は `docs/verification/2026-10-04-product-readiness/README.md`。今回の結果で100点/無条件精度保証とはしない。実務正解、全部材/条文、実利用者、提出様式の受入が残る。
- 実devの保存数量・手動/承認ロック・旧WS-G worktree/stash・共有正典は未変更。今回分はローカル候補ソースであり、配備検証済みのリリースではない。

## 2026-10-04 試用前検査の提供元対応・底受け原因確認

- ユーザー指示の順に、preflightを現行AI設定へ対応させ、その後に底受けをREAD ONLYで調査。
- preflightはbackend/workerの提供元整合、提供元別組織設定、環境fallback、Anthropic期限を判定。組織設定は復号せずWARN、外部AI呼出しなし。結果schema v2、既定出力は`preflight-latest.json`（8/31証跡を保全）。
- network none・read-onlyコンテナで対象テスト**105 passed / 0 failed（4.62秒）**。期限実パース・秘密値非転記・元証跡非上書き・CLI終了契約を含む。
- 両コンテナの新規settings読込はAnthropic・環境キー存在・期限有効。対象試用アカウントは未指定のため組織AI設定・単価は未確認。preflight再確認はPASS 5 / WARN 1 / BLOCKER 4 / NOT_RUN 7（対象未指定とガイドの配布情報空欄でBLOCKED）。
- 底受けは10/4 18:54 JSTのDBで**内訳欠損363件＋基礎の手動ロック1件**。A/Bの保存根拠は8/27 01:03 JSTの旧形式で、全900行に下面内訳がない。8/31 19:56 JSTの階高変更後に再計算されていない。未承認・承認ロック0。通常再計算でも手動ロック1件は要確認として残る。
- 次は保存状態を保全した隔離コピーで再計算前後を比較し、手動ロック1件の扱いを確認する。今回、数量更新・ロック解除・DB migration・外部AI呼出しは行っていない。
- Git現況を訂正：PR #1は10/2 23:42 JSTにmerge済み、main `85f26ee`のCI `37021754758`はsuccess。今回ブランチは`codex/cad-preflight-bottom-audit`。保留WS-G worktree・古いstashは保持。
- 再現手順・証跡：`docs/verification/2026-10-04-preflight-bottom-audit/README.md`。既存CURRENT_PLANの関係は変更しない。

## 2026-10-02 GitHub反映とCIのDB分離

- ユーザーの「反映とCI確認」指示で`feat/jww-tiled-import`をoriginへpush。main向けドラフトPR #1を作成：https://github.com/syou0313-tech/formwork-cad/pull/1 。mainへのmergeは行わない。
- 初回CI（36963229407）はfrontendの型検査・本番依存監査・lint・テスト・ビルドが成功。backendは6件合格後、fixture teardownでmigration-onlyのsubscriptions/usage_logsからorganizationsへの外部キーに衝突した。
- CIのmigration DBをformwork_ci、conftest用DBをformwork_test_ciへ分離。PostGISイメージも開発環境と同じ17-3.5へ揃える。migration検査は維持し、テストを除外して回避しない。
- ローカルの使い捨てDBでmigrationと関連テストを実行し8 passed / 1 skipped（1.31秒）。skipは実案件データを持たない環境でのbaseline照合仕様。開発DBへmigration・数量再計算を行わない。
- DB分離後のCI（36963656067）は374件合格まで進み、Poppler未導入でPDF検査が失敗。Dockerと同じpoppler-utils / fonts-noto-cjkをCIへ追加。ネットワークなしのDockerでPDF分割・ページ変換・範囲外検査3件が合格。
- frontendのジョブ成功表示だけではlint成功を証明できなかった（旧continue-on-error）。全体lintのmodule変数名エラー1件をloadedModuleへ修正し、失敗許容を撤去。ローカル全体lintは終了0、エラー0・既存警告61件。今後はlintエラーでもCIが失敗する。
- 修正後のGitHub CI結果はPR #1のChecksを正典として確認する。今回のDB分離はCI設定のみで、backendの製品コードは変更しない。

## 2026-10-02 frontendメジャー移行（承認済・開発環境反映）

- ユーザーがNext 15・React 19・Fabric 7移行案を承認。lock解決版はNext 15.5.27 / React 19.3.0 / Fabric 7.4.0。
- 非同期params、Fabric左上原点、マウス設定、frontend限定tracing root、Next子PostCSS 8.5.28 overrideを適用。
- 最終ローカルビルド成功、全体145 passed / 5 skipped、新規checkout相当のnext typegen→tsc終了0、対象lint合格。
- 本番依存通知0件。開発依存にmoderate 2件（ExcelJS→uuid）が残る。
- 移行前の合成ブラウザ10チェック合格。最終Dockerビルド成功。候補イメージ・反映後のCAD 11チェック、底受け6チェックが合格。初期の形状座標はFabric 6時点と0.0001px許容差で一致。
- frontendだけ開発環境へ反映。Node v22.23.3 / Next 15.5.27 / React 19.3.0 / PostCSS 8.5.28、backend health healthy/db connectedを確認。復旧タグ`before-major-20261002`を保持。
- 詳細：`docs/verification/2026-10-02-frontend-migration/README.md`。今回の作業で実案件の数量再計算・DB migrationを行わない。

## 2026-10-02 堅牢化・保存数量照合

- AIの不正なstreamイベント／delta／textを境界で拒否。完了前の切断を成功扱いしない。外部ネットワークなしのAnthropic単体検証は**26 passed**。
- frontendの`ignoreBuildErrors`を撤去し、CIへ全体テスト・本番ビルドを追加。ビルド内の型検査・独立`tsc`終了0、更新後の全体**142 passed / 5 skipped**、ローカル本番ビルド成功。
- npm 10の依存解決内部エラーを切り分け、npm 11で既存指定範囲のロックを再生成。axios 1.20.0 / PostCSS 8.5.28 / Vitest 4.1.11へ互換更新、`npm ci`成功。
- Node 20のサポート終了を公式で確認し、DockerとCIをNode 22 LTSへ統一。Alpineでのcanvasソースビルド用依存をbuilderに追加。standalone runtimeにはcanvasが含まれないことを確認し、不要なnativeライブラリは含めない。
- 本番依存監査は**12→6件（critical 2 / high 4）**。開発依存込み11件。Next.js 14 / React 18 / Fabric.js 6は維持。メジャー更新の具体案と互換検証項目を検証READMEへ記録。
- 実JWW由来の専用検証案件をPostgreSQL READ ONLYで照合。364部材集合、手計算Aの部材別数量、二つの採用値読取が一致（A 11,607.07㎡ / B採用 11,462.59㎡ / 体積5,967.848㎥）。
- **実案件の底受け確定は未達**：階高変更のstale、根拠欠損363件と手動ロック1件を確認。総合照合は`passed=false`、下面合計null。再計算・ロック解除・保存数量更新はしていない。
- backend全体の分離検証初回は1606 passed / 10 failed（1051.28秒）。9件はreadonly upload先、1件は実データbaselineにtest DBを指定した環境問題。`/app/uploads`をtmpfsにし、baseline読取はdev・fixtureはtest DBへ分離して訂正後の全件再実行は**1622 passed / 0 failed / 0 skipped**、1118.91秒。既存google.generativeaiの非推奨警告1件。
- 最終Dockerビルド成功・frontendを開発環境へ反映。稼働Node v22.23.3、合成案件の底受け表示・絞込・選択・ページ例外なし・API更新なしを確認。backend/Celeryはactive 0件で再起動し、health healthy/db connectedとpong。
- Anthropic切替と底受けはそれぞれ`7159cff`・`c9cc956`へローカルcommit。堅牢化・検証記録も同ブランチへcommitし、pushは行わない。
- 詳細・再現script・匿名化JSON：`docs/verification/2026-10-02-bottom-formwork/`。原本外部送信・共有正典変更・本番配備・pushは行わない。

## 2026-10-02 通信中断後の再開検証・型検査の修復

- 未コミットのAnthropic切替・底受け表示を引き継ぎ、実装・稼働環境・全体検査を照合。
- frontendの全体型検査を修復：E2Eが参照する`@playwright/test`・`exceljs`・`csv-parse`をdevDependenciesへ追加し、Undo/Redoを既存のMember/Project型へ統一、Map/Set列挙と内訳パネルのテスト引数を是正。`npx tsc --noEmit --pretty false`が終了0。
- frontend全体は**142 passed / 5 skipped**。ローカル・Dockerビルド成功。Dockerは依存のNode要求に合わせCI同様のNode 20と`npm ci`へ変更。frontendだけ開発環境へ反映し、Node **v20.20.2**を確認。
- backend全体の初回実行は**1595 passed / 5 failed / 16 skipped**（1185.33秒）。失敗5件はいずれもGemini前提のAI設定テストが稼働devのAnthropic設定を継承したもの。
- AI設定テスト内で提供元・ダミーキーを明示し、偽キーの接続失敗を外部API呼出しに依存しない形へ変更。修正後のAI設定・Anthropic・底受けは**84 passed / 16 skipped**。さらにリポジトリを`/repo:ro`で見せた別コンテナで同じ3ファイルを実行し、構成検証16件を含め**100 passed / 0 skipped**。全体スイートを修正後に再度一括実行した結果ではなく、初回全体検査と修正対象の再検証を組み合わせた結果。
- 反映後の合成案件ブラウザー検証はタブ・部分小計・階絞込・部材選択・ページ例外なし・API更新なしが合格。稼働APIのhealthはhealthy/db connected、底受けルート登録を確認。実案件のログイン・数量更新・原本の外部送信は今回行っていない。
- 稼働devのAI提供元は引き続きAnthropic。キー・DB migration・本番環境の変更なし。コミット・pushは未実施。
- 残る別課題：`npm audit --omit=dev`が既存の本番依存に**12件（critical 2 / high 9 / moderate 1）**を報告。直接の本番依存13件はHEADと同じ版。Next/Fabricを含む大幅更新は今回実施していない。詳細は`docs/verification/2026-10-02-bottom-formwork/README.md`末尾。

## 2026-10-02 底受け型枠面積の表示を実装（ユーザー指示）

- CAD下部に「底受け」タブを追加。型枠下面だけの面積（㎡）を部材別・階別・案件全体で表示し、階・種別絞込と符号からの部材選択に対応。
- 幾何Bは面別接触集計から下面を分離し、積算Aは梁・スラブ・地中梁・階段・庇・ピット・溝・釜場の下面成分を保存。既存の総量・金額・Excelへ加算しない。
- `calculation_reasons.input_values.bottom_formwork` に保存。追加依存・DB migrationなし。
  API=`GET /api/projects/{project_id}/quantities/bottom-formwork` は案件・組織権限を確認し、GETで再計算・DB更新をしない。
- 未計算・根拠欠損・階段踊り場寸法不足・接触判定不能・分離不能な特殊部材はnull/要確認。既知分小計と未確定件数を区別。底面除外・完全消滅の根拠ある0を保存。
- 手動ロックは下面を総量から逆算しない。承認済みは係数適用前の保存根拠を読み、A/B根拠を計算時に置き換えない。旧承認で根拠がなければ要確認。
- 旧計算の未承認・未ロック部材は、明示再計算時に下面内訳欠損を検出して幾何キャッシュを迂回。スナップショット復元による根拠欠損を保存総量から補完しない。
- backend関連回帰 **350 passed**、frontend関連 **27 passed**。ローカル/Docker frontendビルド成功。
  全体型検査は未変更のE2E依存不足、既存BreakdownPanelテスト、UndoRedo/storeの診断で未通過。今回変更ファイルの型診断は出ていない。
- 合成案件の実ブラウザーでタブ・部分小計・階絞込・部材選択、ページ例外なし・API更新なしを確認。実案件のログイン・数量更新は行っていない。
- backend・Celeryへ反映し、稼働APIに新ルート登録とhealthを確認。frontendは最終Dockerビルドを反映。
- 操作・制約：`docs/bottom-formwork-area.md`。計画：`docs/plans/2026-10-01-bottom-formwork-area-plan.md`。

## 2026-09-30 AI提供元をAnthropicへ切替（ユーザー指示）

- 稼働devスタックの`AI_PROVIDER=anthropic`。部材・寸法・通り芯抽出は
  `claude-fable-5-1`（high effort）、頁分類は`claude-sonnet-5-5`（medium effort）。
  `claude-opus-5`の初回疎通はHTTP 200。モデル一覧と合成図面による実API呼出しで上記モデルを確認。
- 指定キーはGit対象外・権限600の`backend/.env.anthropic`。値を文書・ソースへ記録しない。
  期限=`2026-10-30 15:43 JST`。管理画面に期限表示し、期限以降はキー更新を促して解析を停止する。
- 管理画面・組織別暗号化キー・単頁/タイル/一括取込・頁分類・寸法表読取が同じ提供元を解決する。
  Geminiの旧組織設定をAnthropicへ流用しない。DB migrationと新規依存追加は不要。
- 合成図面による実API検証: 分類=FLOOR_PLAN、寸法表=C1 600×600mm、部材=4柱、すべて成功。
  実案件の機密原本を使った精度・全364部材のlive検証は今回行っていない。
- 関連回帰189 passed / 16 skipped。追加の設定/境界検証57 passed / 16 skipped。
  skippedはコンテナからリポジトリ根が見えない既存構成検証。frontendローカル/Docker build成功。
  全体`tsc`は今回未変更のE2E依存不足・UndoRedo等の型エラーで未通過。
- 運用・更新手順: `docs/anthropic-ai-configuration.md`。

**パス**: `/home/syou/Projects/formwork-cad`
**種別**: 自社開発製品（株式会社 Three-Piece の製品）
**顧客**: 檀社長（型枠工事専業会社・下請け・試用合意済み・実図面入手可能）
<!-- CURRENT_PLAN_START -->
- canonical_source: /home/syou/Projects/formwork-cad/HANDOFF.md
- **active_implementation_plan（2026-11-11 翔さん承認）: docs/plans/2026-11-11-real-reading-plan.md**（実務の図面一式を読めるようにする。段階 1＝時間の上限と経過の表示の反映／段階 2＝構造図の読み方／段階 3＝選べる区分と自動の記入／段階 4＝元請の内訳との答え合わせ。branch は段階 1＝`feat/real-reading`（反映済み）・段階 2＝`feat/real-reading-2`・追記 2 の確認 2・3＝`feat/real-reading-3`。**追記 2（2026-11-11 昼に翔さん承認）: 段階 2 の公開環境への反映と push・計算を最後まで通す変更・区分を足せる仕組み（DB の変更 1 件）・答え合わせを 2 回に分ける。確認 2・3 の公開環境への反映は、検証の後に改めて確認を取る**。記録 docs/verification/2026-11-11-real-reading/README.md。原本 /home/syou/.claude/plans/idempotent-wibbling-russell.md は次の計画で上書きされ得る）
- **completed_implementation_plan（2026-11-11 翔さん承認・同日 06:22 JST に公開環境へ反映）: docs/plans/2026-11-11-quantity-options-plan.md**（記録 docs/verification/2026-11-11-quantity-options/README.md。原本 /home/syou/.claude/plans/idempotent-wibbling-russell.md。数量の過大分の修正〔端数・同じ種類の壁と床板・階をまたぐ判定〕と、判断が分かれる扱いの選択肢化〔構造の種類・交わる所の向き・基礎梁と柱・階をまたぐ判定・底盤〕。実装は worktree `~/worktrees/formwork-cad/quantity-options`〔branch feat/quantity-options〕で行う＝公開中の backend は本体の作業ツリーを読むため本体では編集しない）
- completed_recovery_record: **docs/verification/2026-11-10-trial-live-recovery/README.md**（公開反映の復旧。2026-11-10 翔さん「前進して復旧」「推奨どおりで実行」で実施・完了。手順は適用前に書面化して反証レビューを通した。plan mode の画面承認は挟んでいない）
- active_fix_plan: **/home/syou/.claude/plans/fuzzy-forging-stardust.md**（編集の安定化。2026-11-05 翔さん承認。branch `fix/editing-stability` で B-1〜B-4 を実施中。稼働反映は別途承認）
- completed_implementation_plan: **docs/plans/2026-10-01-bottom-formwork-area-plan.md**（2026-10-01実装指示→2026-10-02下面内訳・API・画面・関連検証を完了）
- active_implementation_plan: **/home/syou/.claude/plans/formwork-cad-ui-simplification.md**（操作簡素化。2026-08-10承認・U1〜U3実装完了・U4準備完了。試用→観測→是正ループとして継続。設計正典=docs/proposals/2026-08-07-ui-simplification.md）
- **併走の宣言（2026-10-06更新）**: 底受け面積計画は実装完了、ui-simplificationは試用観測を継続。ユーザーの製品精査指示により100tenの品質判定を再開。受入条件・競合比較はdocs/verification/2026-10-04-product-readiness/README.md、継続検証はdocs/verification/2026-10-06-product-refinement/README.mdへ記録し、競合する新規計画は作らない。import-trustのWS-Gは引き続き判断待ち。共有plan原本は変更しない。
- 提案→実装済み（2026-08-12）: docs/proposals/2026-08-12-productivity-labor-cost.md（**歩掛による労務費**。制度が基本とする「労務単価×歩掛×作業量」へ。器は完成・実値は檀社長ヒアリング待ち）
- 提案→一部実装済み（2026-08-10）: docs/proposals/2026-08-10-dual-quantity-basis.md（**設計図拾い／施工図拾いの2系統**。**P0=基準ラベル＋現場紐付け＋帳票明示は翔さん承認「着手して下さい」で同日実装完了**。P1=案件複製APIは檀社長ヒアリング追問4件の回答待ち・P2=差分レポートは P1 後）
- 完了済み前プラン: /home/syou/.claude/plans/plan-joyful-reddy.md（実案件教訓対応 S1〜S11・2026-08-07全完了）／ docs/2026-07-31-product-audit.md（製品監査6段階・2026-08-04全完了）
- parent_plan: /home/syou/.claude/plans/formwork-cad-100ten.md（100点ロードマップ。旧「AI側残ゼロ」は現在の品質証明ではない。2026-10-04ユーザー指示により受入条件・実証を再精査）
- active_child_plan: /home/syou/.claude/plans/formwork-cad-import-trust.md（WS-G フル版のみ翔さん判断待ち＝停止中）
- **既存計画との関係（2026-10-04更新）**: 100tenの品質再精査とui-simplificationの試用観測は併走。import-trustのWS-G判断待ちは維持し、supersedeしない。
- archived: 上記以外のすべての plans/*.md は archived 扱い（plan-plan-silly-whisper.md は import-trust の旧一時名＝superseded・2026-07-30。旧参照 a1-3-ux-pro-vivid-simon.md は実在しない幽霊参照だったため 100ten で正式置換・2026-07-28）
<!-- CURRENT_PLAN_END -->

**最終更新**: 2026-10-02（堅牢化・Node 22 LTS・互換依存更新・読取数量照合・開発環境反映）

前回: 2026-08-27（固定SHA実JWW 364部材の決定論的積算検証）

---

## 現在の状態

### 🟢/🟡 2026-08-31 大判JWWの自動タイル取込をproduction接続（統合後364件は合格、live Gemini全件認識は未検証）

2026-08-27時点の主要未達だった「全図を一度のGemini応答で列挙して504になる」構造を、
大判JWWだけの重複タイル抽出へ置き換えた。PDF・画像・20万展開要素未満のJWW・mock・
サムネイル・頁分類・符号表読取は従来の単一画像経路のままである。

**production経路**:

- JWWを一度だけ展開し、正確な`entity_count >= 200_000`の場合だけ長辺8192pxで描画する。
  閾値は`jww_preprocess_service.py`のコード定数で、env/DB設定やmigrationは追加していない
- 8192px画像を既定3072px・overlap 320px・最大12タイルへrow-major分割する。
  overviewで全頁のX/Y通り芯・寸法を一度確定し、全タイルが同じ正典anchorを使う
- tile-local bboxをpage-globalへ戻し、点部材は種別・符号・X/Y通り芯、線形部材は種別・符号・
  方向・順不同端点・直交通り芯をstrong identityとして統合する。重複領域の数量はowner-coreの
  1観測を丸ごと採用し、locatorだけを独立投影するため、異なる観測値を混ぜた寸法chimeraを作らない
- 数量矛盾は`W_TILE_CONFLICT`と`gate_verdict=NEEDS_REVIEW`で人へ渡す。全タイル完了、全頁で
  一貫した通り芯、全部材の位置確定が成立しなければ、一部だけを確定せず構造化理由で停止する
- タイル/context/計画失敗は既存`ExtractionValidationService`とsnapshot・anchor DELETE・member
  DELETE/INSERT・operation logの前で終了する。実DB境界テストでも既存部材保持、snapshot 0、
  operation log 0を確認した
- 進捗はoverviewから`tile n/N`まで15〜44%、検証45%へ単調に進む。pro→flash fallback後は
  同じ取込の残りタイルでpro待機を繰り返さない。単頁Celery上限はsoft 3600秒 / hard 3660秒
- `tiled_import`（tile/raw/duplicate/conflict/page/entity）と既知findingはSUCCESS・REJECTED・
  PARTIAL・BackgroundTask completion・batch頁結果まで保持する。秘密風値、非有限値、巨大整数は
  診断境界で除外し、結果JSONB保存を壊さない

**固定364部材を使う重複統合受入**:

- 正典は`docs/verification/2026-08-26-jww-manual-validation/ground-truth.json`
  （SHA-256 `f4c0f604be69087d451fa757508847279172cb3056e5f60d326af9ce3d6d3540`）
- 原本JWW・DB・Gemini APIを使わず、364部材の`source_bbox`を8192×5786pxへ投影。
  6タイルの観測数`[90,119,63,56,75,39]`、raw 442件から重複78件を除き、
  **FND 96 / COL 96 / FGB 172 = 364件**へ一致した
- identity Counter、数量tuple、bbox（最大誤差`1.11e-16`）、X12-Y1のCOLだけをanchor、
  pickup 1〜364、tile/観測逆順の同一性、conflict/finding 0を明示比較する
- verifierはbare `assert`に依存せず、Python `-O`でもSHA/件数等の不一致を`passed=false`・
  終了1へする。正常結果を2回生成してbyte一致（結果SHA-256
  `184c7f55fe07dcf0875a7be22b859fcfa4926a9f36b0c1dd89c502d7617c7052`）
- これは**座標変換・strong identity・重複統合・数量保持の受入**であり、Geminiが機密原本から
  364件を認識した試験、過去の単一要求504のlive再試験、プロンプト精度試験ではない

**檀社長試用の準備と現在のブロッカー**:

- `trial-guide.html/pdf`をJWW・PDF・画像・DXFの現行導線へ更新し、大判JWWの自動分割、
  安全停止、AIは下書き、元図照合、初回は見比べやすい代表図面を明記。PDFはA4・1頁
- 操作マニュアルは手動でJWWを頁分割する旧案内を削除し、第4版A4・6頁へ再生成
- `docs/trial-observation.md`はoperation logを全clickと扱わず、AI IMPORTの`user_id=NULL`、
  `seq`順、組織/案件/利用者/JST範囲、background taskの実行者不明、Excel GETはログ無し、
  実端末保存は本人確認が必要、という観測限界へ是正した
- `docs/verification/2026-08-31-dan-trial/preflight.py`はログイン・Gemini呼出し・DB更新をせず、
  secret/メール/UUID/URLを結果へ保存しない。現結果は**PASS 9 / WARN 1 / BLOCKER 2 /
  NOT_RUN 5**。BLOCKED時はレポートを保存して終了1になる
- BLOCKERは、(1) 正の単価0件のため金額を約束する配布不可（数量試用ならWARN）、
  (2) 試用ガイドの担当・連絡先・配布URLが未記入、の2件。檀社長への送付・連絡は未実施
- NOT_RUNは公開URL明示確認、live Gemini、認証browser smoke、実端末Excel保存、大判実JWWの
  live AI精度。認証smokeは`last_login_at`等を変えるため勝手に実行していない

**検証・反映**:

- 正規backend全回帰: `docker exec formwork-backend-dev pytest -q tests` →
  **1525 passed / 16 skipped / 0 failed**（14分16秒）
- CLI fail-closed契約5件、タイル本番接続219件、診断安全境界80件、Task 1コア103件が合格。
  仕様レビューPASS、production品質レビューAPPROVED、資料/preflight品質レビューAPPROVED
- bare `pytest -q`は今回外の`dev_tools/test_coordinate_resolver.py`（`os` import欠落）と
  `scripts/test_calc_service.py`（削除済み旧service参照）を収集して停止するため、正規suiteは
  `pytest -q tests`。今回変更による失敗ではない
- backend / celery-workerは確定コードで再build・再作成済み。backend healthy、Celery pong、
  Alembic `20260827_active_calculation_task (head)`を確認した

**次の実行順**: 翔さんが担当・連絡先・配布URLを確定し、数量だけの試用にするか金額用単価も
整えるかを決める。その後preflightを再実行しBLOCKER 0を確認してから檀社長へ渡す。live大判JWWを
Geminiへ送る検証は機密データの外部送信になるため、この作業では実施していない。

### 🟢/🟡 2026-08-27 実JWW 364部材の決定論的積算検証は合格（製品の全図自動AI抽出は継続未達）

固定した実原本 `251024_基礎伏図_全体図-200.jww`（SHA-256
`0ce692259a9acc189b06c5129fea32afc6f9fbf96f917ce25d5103b0d6c5de20`）をread-onlyで
`ezjww` 展開し、CAD内の文字・レイヤー・座標・線形状を直接照合した。これはAIが返した値を
正解扱いしたものではない。再生成可能な抽出器・正解JSON・隔離投入器・結果は
`docs/verification/2026-08-26-jww-manual-validation/` に保存した。

**確定した検証範囲**:

- 通り芯20本、独立基礎FND 96基、基礎柱COL 96本、全格子辺の地中梁FGB 172本、計364部材
- FGBは23符号、中心線総延長1,874,600mm。符号、方向、始終点、長さ、施工外形幅・高さ、
  上下端と根拠文字を部材ごとに保存
- 基礎レベルは `h=基礎下端`、`d=基礎高さ`、天端=`h+d` と確定。
  FND中心Z=`(h+(h+d))/2`、COL下端=`h+d`。旧検証の `h=天端` は破棄
- 基礎構造外形は閉じた四辺・連結性・一意性まで96箇所で検査し、施工外形は各側+10mmを照合
- FGB断面は手転記定数だけを自己検算せず、各符号に直属する回転文字を原本から機械照合

**数量結果**（部材ごとにJIS丸め後合算）:

| 部位 | A式・控除前型枠 (m²) | コンクリート (m³) |
|---|---:|---:|
| FND 96 | 2,337.00 | 2,792.292 |
| COL 96 | 554.28 | 191.020 |
| FGB 172 | 8,715.79 | 2,984.536 |
| 合計364 | **11,607.07** | **5,967.848** |

- 製品の幾何B採用値は **11,462.59m² / 5,967.848m³**。全364件がB経路で、
  A→Bの変化は42件・型枠差は-144.48m²
- 非丸め入力体積と3Dソリッド体積は全364件で一致し、双方 **5,967.845144m³**。
  帳票値との差+0.002856m³は部材ごと0.001m³へ丸めてから合算する契約だけで説明できる
- 初回に10.525mのY方向梁12本が10.526mへ膨らむ1mm snap誤差を検出。
  形状境界を0.5mmグリッドへ統一し、batch生成・単体再生成の回帰テストで固定した
- `ground-truth.json` は原本から再生成してbyte一致（JSON SHA-256
  `f4c0f604be69087d451fa757508847279172cb3056e5f60d326af9ce3d6d3540`）。
  injectorも再実行で `reused_exact_364`、追加0・更新0、同一数量となった

**隔離・基盤・非同期処理**:

- `JWW積算検証 2026-08-26` 専用案件・専用1Fだけへ投入。`quantity_basis="shop"`、
  A/B比較条件として `edge_face_policy="exclude"`。既存の「日東」「日東三和倉庫」を含む
  顧客案件に検証metadata・部材変更は無く、global member triggerも追加していない
- X/Yは単一anchor＋`relative_x/relative_y`を製品の`CoordinateResolverService`で解決。
  Zは現製品に`offset_z` resolverがないため、既存import/API契約と同じ直接設定
- migration `20260826_drawing_validation` を適用済み（Alembic head）。drawingsへnullableの
  `content_sha256` / `content_validation_version`を追加し、旧行は初回利用時までNULLのまま。
  完全decodeと実体SHAが揃った図面だけを検証済みとして再利用する
- AI取込・頁分類・一括取込はBackgroundTaskのPENDING行を原子的に1配送だけRUNNINGへclaim。
  broker publish例外時の同期fallbackを廃止し、二重取込を避ける。入力はタスク固有名へ
  atomic writeし、例外をFAILEDへ終端、異常経路でも一時ファイルとDB engineを回収する
- focused backend統合テストは **262 passed / 0 failed**。最終コンテナは再build・再作成済み、
  backend healthy、Celery ready、migration headを確認

**未確定・過大主張しない境界**:

- FG2・FG13・FG13Aの上面/高さ2条件の適用区間と、FG3Aの端部/中央Z差は一次平面だけで
  一様箱へ確定できない。4部材へ範囲と明示assumptionを残し、過小計上を避ける選択を投入
- 幾何Bは製品の接触控除経路を通した暫定値。FGBの実施工clear length、底面型枠の要否、
  FND/COL接続部の施工net条件を図面単独で確定した値ではない
- **2026-08-27時点では**製品UIのJWW経路は単一Gemini要求で、8192px全図/4096px cropは
  504、タイル分割・重複統合は未実装だった。**この構造未達は2026-08-31の上記production接続で
  解消済み**。ただし機密原本を使うlive Gemini全件認識は現在も未検証
- DB commitとCelery publishを一体化するtransactional outboxは未実装。プロセスがその間で
  hard crashするとPENDINGが残り得る。画面の5分stall表示は監視表示であり、サーバ側で
  PENDING/RUNNINGを再queue・FAILED化するwatchdogではない。worker強制終了時の孤児タスク・
  一時ファイル回収も今後の耐障害課題

### 🟡 2026-08-26 図面ファイルの初期取込を統一・JWW原本受付（当時の状態。大判自動分割は2026-08-31実装済み）

**きっかけ**: 「DXFやfileの取り込みが初期の取り込みの際にしにくい。出来ない場合がある。
PDFだけではなく他の拡張子も読めるように」との指示。既存実装では、初回ガイドが開く
`ImportWizard` は PDF/PNG/JPEG のみで、DXFは部材表上の別ボタンに分離されていた。

**対応形式（実体検証が正典）**:

- AI読取・保管: JWW / PDF / PNG / JPEG（JPG/JFIF）/ WebP / BMP / TIFF（TIF）
- CAD直接取込: DXF（現在選択中の階へ追加）
- JWW: 原本を `.jww` のまま保管し、`ezjww` で実体監査後、内部だけでPNGへ描画して既存AIへ投入
- DWG: 未対応。CADからDXFまたはPDFへの書き出しを案内
- WebP/BMP/TIFFはPillowで検証後にRGB PNGへ正規化。複数ページTIFFはページ数・
  サムネイル・AI分類・符号表読取・一括取込の全経路で指定ページを扱う

**初期導線・失敗時の是正**:

- Sidebar主導線を「図面ファイル取込（JWW・PDF・画像・DXF）」へ変更し、同じpickerからDXFを分岐
- 選択/ドラッグ＆ドロップ、同じファイルの再選択、空/300MB超/未知拡張子の事前案内を追加
- AIVisionの「新しいローカルファイルを見せながら古いdrawing_idを送る」状態競合を解消
- 画像はマジックバイトだけで通さず実デコード。破損画像を保管後/ワーカー内まで持ち越さない
- DXFは`ezdxf.recover.read`へ移し、`$INSUNITS`（mm/m/inch等）をmへ換算。
  単位未設定は従来互換のmm仮定を画面警告。INSERT内の閉ポリラインとlayer 0継承も対応
- DXF 0件を成功顔にせず、開ポリライン/レイヤー0/不正面を区別し、CAD側の直し方を返す
- DXF保存後の画面再取得失敗を「取込成功」と表示して閉じない。保存済みであることと
  再読み込みが必要なことを分けて案内し、3つのDXF入口で同じ扱いにした
- LINE/HATCHから輪郭を推測して誤部材を作ることはしていない。閉じた
  LWPOLYLINE/POLYLINEが直接取込の契約
- 顧客向け操作マニュアルを現行の4ステップウィザードへ合わせ、HTMLとPDFを同時更新。
  1頁ずつの従来方式は「詳細な操作」の別経路として分離した

**検証**:

- backend取込関連 `101 passed`（追加画像・破損実体・複数ページTIFF・DXF単位/INSERT/診断・
  符号表・一括取込）
- frontend集中テスト `33 passed`、`npm run build` 成功。操作マニュアルPDFはA4・6頁で再生成し、
  抽出本文も現行文言を確認。リポジトリ全体の`npm run lint`は今回外の旧画面に残る
  未使用変数等で未達（今回のproduction build・集中テストとは分けて扱う）
- 2026-08-27の最終統合でbackend / celery-worker / frontendを再build・再作成。
  backend healthy、Celery Redis接続/ready、health API 200
- frontendのproduction buildとコンテナ反映は完了。既存デモアカウントを変更しない方針のため、
  認証を伴う実ブラウザsmokeは未実施
- 実ブラウザのログイン確認は、既存デモアカウントが401または無効状態で入れず未実施。
  検証用アカウントの新規作成や既存アカウント変更は行っていない
- migration `20260826_drawing_validation` を追加・適用済み。既存行を一括で検証済みにせず、
  nullableのSHA/検証versionを初回完全検証時に埋める。Compose `version`警告は本変更外

**JWW実データ確認**: `251024_基礎伏図_全体図-200.jww`（5,165,162 bytes）を
`ezjww 0.2.12` で監査し、230,820展開要素・未対応/文字化け/未解決ブロック0件、
4096×2893 PNGへの内部描画成功を確認。原本SHA-256は処理前後で不変。
図中の柱脚符号は BP1=28 / BP2=8 / BP3=46 / BP4=2 / BP5=7 / BP6=5、
機械集計96件が図中リスト「合計96台」と一致した。

**2026-08-26時点の継続未達（方式は8/31に解消、live精度は未検証）**: 同じ全体図を当時の単一AIプロンプトで全件抽出すると、8192px全図と
4096px主図cropはいずれもGemini 504でJSON未返却。JWW解析ではなく、一回答で全部材を
列挙する方式の出力量/処理時間がボトルネックだった。8/31にタイル分割・重複統合はproductionへ
接続し、固定正解を入力した統合後364件は合格した。実Geminiが原本から同じ364件を認識するlive
検証は別であり、現在も「全図AI認識が実証済み」とは扱わない。

※ ユーザー依頼による割込み改修。CURRENT_PLANのactive/停止関係は変更していない。

### 🟢 2026-08-16 檀社長への公開URLを「翔さんが操作しなくても生きている」状態にした

**きっかけ**: 翔さんの指示「ngrok で共有できるように・私が操作しなくても URL で発行できるように」。

**着手前の実測（都合の悪い事実から）**:
公開URL `https://regular-varsity-reverend.ngrok-free.dev` は **502 を返していた**。
ngrok コンテナだけ `restart: unless-stopped` が付いていて生き残り、アプリ5コンテナは
**2026-08-14 に Exited(255) のまま2日間放置**。
既存の見張り `scripts/ngrok_url_check.sh` は「URLの変更」しか見ておらず、
トンネル停止時は `exit 0` で素通りするため通知は**0件**だった。

**⚠ 訂正（翔さんの指摘で是正・2026-08-16）**: 本項の初版に「7/29 に配布した案内PDFのURLが
死んでいた」と書いたが**誤り**。案内資料は7/29に**作成しただけで、まだ檀社長へ渡していない**
（HANDOFF「次アクション（翔さん）: trial-guide.pdf の footer 記入→檀社長へ渡す」が未消化。
案内PDFの footer も「担当: ＿＿＿（連絡先: ＿＿＿）」の空欄のまま）。
資料の存在だけを見て「配布済み」と推測し、確認せずに断定していた。

**檀社長の利用実績＝ゼロ（全テーブル横断で実測）**:
`operation_logs` 0 件 / `org_audit_logs` 0 件 / `member_snapshots` 0 件 /
`projects.created_by` 0 件、`refresh_tokens` は本日の検証ログイン2件のみ。
よって**上記2日間の502による顧客影響は無い**（誰も見ていない）。
逆に言えば、試用はまだ1度も始まっていない＝観測ループ（U4）の起点はこれから。

**AI側が汚した記録（翔さんの手当てが要る）**: 上記の確認作業で `dan@katawaku.jp` に
検証ログインしたため、`users.last_login_at` が NULL → 2026-08-16 09:13 に書き換わり、
`refresh_tokens` に2行残っている。檀社長の「初回ログイン日時」を意味のある値に戻すには
次の1行（分類器にブロックされ AI 側で実行できなかった）:

```bash
docker exec formwork-db-dev psql -U postgres -d formwork_dev -c \
  "DELETE FROM refresh_tokens WHERE user_id='63be1ce1-6a17-4248-b1bc-85d50793bb73'; \
   UPDATE users SET last_login_at=NULL WHERE id='63be1ce1-6a17-4248-b1bc-85d50793bb73';"
```

**やったこと（4点）**

1. **URLを固定した** — `ngrok.yml` に `domain: regular-varsity-reverend.ngrok-free.dev` を明示。
   ngrok を再起動して同一URLで上がることを実測（＝無料枠の予約済みドメイン）。
   指定が通らない場合、ngrok は別URLで勝手に上がらず起動時に落ちる＝黙って変わらない。
   ※ `ngrok.yml` は `.gitignore` 済み（環境依存のため）。端末を移す時の再現用に全文を末尾に控える。
2. **アプリ側も自動復帰にした** — `docker-compose.dev.yml` の db / redis / backend /
   celery-worker / frontend に `restart: unless-stopped` を追加（6コンテナ全てで実測確認）。
   Docker や WSL が再起動しても勝手に戻る。`docker compose stop` で意図的に止めた時は戻らない。
3. **Windows ログオン時に WSL を起動する** —
   `C:\Users\syou\AppData\Roaming\Microsoft\Windows\Start Menu\Programs\Startup\FormworkCAD-WSL-Autostart.vbs`
   を設置（コンソール非表示で `wsl.exe -d Ubuntu -e /bin/true`）。
   WSL が上がる → systemd が docker.service を起動 → 上記2でコンテナが復帰、という連鎖。
   **未検証**: 実行テストが自動モードの分類器にブロックされたため、Windows 再起動での実挙動は
   次回ログオン時に確認が必要（ファイル設置は確認済み）。
4. **見張りを「外から見えているか」に作り替えた** — `scripts/ngrok_url_check.sh`。
   公開URLを実際に叩いて 200 以外が2回続いたら Windows のダウンロードフォルダへ通知を置く。
   復旧したら通知を自動で消す。URL変更検知は保険として残置。crontab（15分毎）は変更なし。
   自動復旧はさせない（`restart: unless-stopped` が「勝手に落ちた」を既に戻すため、
   ここで `up -d` を打つと翔さんが意図して止めた時に勝手に起こしてしまう）。

**ついでに見つけて直した認証の欠陥2件（公開URL経由で実測 → 修正 → 再実測）**

`frontend/src/app/api/auth/{login,logout}/route.ts` は手書きのプロキシで、ヘッダーを
両方向とも落としていた。`next.config.mjs` の rewrites 経由（`/api/auth/refresh` 等）は
Next が自動で `X-Forwarded-*` を付けるため無事で、**手書きの2本だけが壊れていた**。

| 症状 | 原因 | 修正後の実測 |
|---|---|---|
| ngrok(https) 経由のログインで Cookie に `Secure` が付かない | `X-Forwarded-Proto` を backend へ渡していない。backend の `_cookie_secure()` は正しく書かれていたが判定材料が届いていなかった | `Secure` 付与を確認。localhost(http) は従来どおり付かない（回帰なし） |
| ログアウトしてもログイン状態のまま（直後の `/api/auth/me` が 200） | backend が返す Cookie 削除の `Set-Cookie` を捨て、存在しない `session` だけ空にしていた。最大1時間ログインが残る | ログアウト後 `/api/auth/me` が **401** |

frontend の型検査は該当2ファイル 0 件。frontend イメージは再ビルド済み。

**残っている弱点（隠さない）**

- **翔さんのPCが電源OFF・スリープなら当然つながらない**。この構成の上限で、
  常時稼働にするならVPS等へ移す判断が別途要る（現方針は「ngrok・翔さんPC経由」で確定済み）。
- **無料枠の英語確認画面（Visit Site）は消えない**。案内PDFに手順記載済み。
- 案内PDF（`docs/customer-materials/handover/onboarding-sheet.pdf`）のURL・ログイン情報は
  **今回の作業で変わっていない**ので、資料の作り直しは不要。ただし**未配布**なので、
  渡す前に footer の「担当・連絡先」の空欄を埋める必要がある（翔さんの情報が要る）。

**ngrok.yml 全文（gitignore のため控え）**

```yaml
version: "3"
tunnels:
  frontend:
    proto: http
    addr: frontend:3000
    description: "型枠積算CAD - Frontend"
    domain: regular-varsity-reverend.ngrok-free.dev
```

---

### 🟢 2026-08-12（続き3） 歩掛による労務費（制度が基本とする算出式へ）

評価レポートの **訂正3**（制度要件へ格上げ）。国土交通省「労務費・必要経費等を内訳明示した
見積りの普及に向けて」は労務費額を **技能者の労務の単価 × 歩掛 × 作業量** で算出することを
基本とし、歩掛の併記も求めている。本製品の「金額 × 労務比率」は制度の形ではなかった。

**設計の正典**: `docs/proposals/2026-08-12-productivity-labor-cost.md`

#### 何を持たせたか

- 歩掛 … `unit_prices.productivity`（行ごと・人日/単位・**NULL 始まり**・フォールバックしない）
- 労務単価 … 単価マスタの **1 行** `LABOR:標準` の price（円/人日）。
  行ごとの列にしなかったのは、約400行のカタログ全部に入れないと歩掛が使えなくなるため。
  職種別の軸は檀社長ヒアリングで職種が確定してから足す（今こちらで区分を決めない）

#### 式の使い分け（黙って切り替えない）

| 行の状態 | 労務費 | 申告 |
|---|---|---|
| 歩掛＋労務単価あり | 労務単価 × 歩掛 × 数量 | `labor_basis="productivity"` |
| 歩掛あり・労務単価なし | **出さない** | 「労務単価未設定」＋直す場所を名指し |
| 歩掛なし・労務比率あり | 金額 × 労務比率（従来） | `labor_basis="ratio"` |
| 両方あり | 歩掛（制度の式） | 行の備考に「労務比率は未使用」＋件数 |

**歩掛を入れるまで既存案件の金額は 1 円も動かない**（回帰テストで固定）。

#### 紙（内訳書 Excel）

- 列を **末尾に追加**（A〜J は動かさない）: K=歩掛（人日/単位）／L=延べ人工（人日）
- 延べ人工は階小計・各セクション小計・総合計にも出る
  （安全衛生経費の「建設技能者にかかる分＝延べ人工数×単価÷耐用年数」の土台にもなる）
- 末尾に **労務単価の行**（品目でなく式のパラメータなので合計より下）。歩掛の行の J 列は
  そのセルを絶対参照する＝Excel 上で単価を変えれば全行が再計算される（率を F 列へ入れる作法と同じ）
- 歩掛の行が1つも無い案件では労務単価の行を出さない
- 冒頭サマリに「労務費の算出: 歩掛 N 行 / 労務比率 M 行」を申告（警告ではないので赤地にしない）
- **延べ人工は単価未設定の行でも出す**（人工は数量と歩掛だけで決まり、単価に左右されない）

#### 検証

- backend `tests/` **1254 passed / 16 skipped / 0 failed**（14分50秒）。
  基準 1233＋新規 21（読込経路4・Excel 8・単価マスタ 9）
- **読込経路の識別テスト** `test_productivity_read_path.py` 4 件。
  rows() の歩掛・労務単価の読み取りを外すと **3 件が実際に赤くなる**ことを実測
  （2026-08-12 の別途計上で踏んだ「読むコードはあるが返していない」の再発防止）
- 実データ検証（785部材の案件・歩掛0.25／労務単価24,000円で一時投入→**検証後に削除して復元**）:
  延べ人工 **4,326.2 人日** ／ 労務費 **103,828,800 円**、
  先頭行 532㎡ × 0.25 × 24,000 = 3,192,000 円（画面の値と手計算が一致）。
  Excel は K=0.25 / L=`=IF(K7="","",D7*K7)` / J=`=IF(L7="","",IF($F$51="","",$F$51*L7))`
- frontend `BreakdownPanel.test.tsx` に 2 件追加（延べ人工の併記・労務単価未設定の帯）

#### 残っている弱点（隠さない）

`unit_prices` の設計註は「労務単価を絶対額で持つと 材工共 < 労務 で材料費が負になり、
その矛盾が誰にも見えないまま金額へ流れる」ため比率を採ったと書いている。歩掛式では
労務単価が式の一部なので、この矛盾は範囲検査では防げない。
**「労務費が金額を超えた」行の申告は未実装**（次の一手・提案書 §5）。

**実値（歩掛・労務単価）は檀社長ヒアリング待ち**。器は完成し、値を入れれば金額が出る状態。

---

### 🟢 2026-08-12（続き2） 傾斜上面の型枠（勾配3/10超・ハンチ）を実装

評価レポートの I-2（重要ギャップ）。grep 実測で「勾配」「ハンチ」が**コード全体に0件**で、
基礎法面・梁ハンチ・勾配屋根のある現場では型枠面積が**実態より不足**していた。
競合（J-BIM施工図CAD）は部材ごとに実装済みで、この軸では負けていた。

#### 規定（一次情報で確認）

建築数量積算基準:「傾斜（ハンチ）の勾配が **n/10 を超える**場合、上面型枠を計測する。**n＝3**」

出典: 福井コンピュータ「J-BIM施工図CAD 躯体積算 計算条件」公式マニュアル全77頁
https://www.fukuicompu.co.jp/mnl/JBIM/2018/guide/manual/Kutaisekisan.pdf
（PDFを取得し pdftotext で本文抽出・2026-08-12。独立基礎1〜2頁／連続基礎8頁に
「※ハンチの勾配が、ｎ/10を超える場合は上面型枠を計測します。
 ｎ：専用初期設定の値を参照 ［建築数量積算基準 ｎ＝3］」と明記）

#### 実装

**判定規則は `backend/src/services/slope_formwork.py` が唯一の情報源**
- `H / L > n / 10`。**等号では計測しない**（基準の文言どおり）
- 閾値 n は案件設定 `slope_top_n` で上書き可（小開口 0.5㎡ と同じ作法・既定3）
- 入力は properties の `slope_rise` / `slope_run` / `slope_faces`（単位 mm・階段と揃える）
- 対象部材型 `SLOPE_AWARE_TYPES = GIR/BEM/FGB/SLB/SLA`
  **独立基礎(FND)は四角錐台の上部寸法（取り付く柱の幅・せい）が要るため対象外**
  ＝黙って0にせず、対象表に入れないことで明示

**なぜ人が入力するのか**: 本製品の部材は直方体で持っており、ハンチや勾配は
その直方体に入っていない＝図面の幾何からは原理的に復元できない。推測で勾配を作らない。

**A系統・B系統の両方に足した**（`OPENING_AWARE_TYPES` と同じ理由）:
- A: `estimation_service` の**分岐の合流点で1回だけ**加算（部材ごとの `_calc_*` に散らさない）
- B: `spatial_calculation_service_v2.compute_formwork_breakdown` で
  控除・クランプの**後に**加算（傾斜面は削られる面ではなく足す面）
- GIR/BEM/SLB は `HYBRID_B_TYPES` ＝採用値は幾何B。**A だけに足すと社内Excelの
  積算A欄しか動かず、元請へ出す数量が変わらない**という最悪の食い違いになる
- 二重計上でないことを確認済み: 幾何Bは上向き面を除外している
  （`spatial_queries` の `ST_Z(outward_normal) < 0.9`）＝上面はもともと計上されていない

**沈黙を作らない**: 0 のときも必ず理由を返す。
「勾配を入れていないから0」と「勾配が基準以下だから0」は意味が違い、前者は入力漏れ。
幾何Bの根拠（breakdown）にも `slope_top_addition` を 0 でも出す＝検算で見える。

**UI**: `SlopeSection.tsx`。対象部材型でだけ出る（柱・壁には出さない）。
入力した勾配が計上されるかを**積算を回す前に**表示する。

#### 検証

- `test_slope_formwork.py` 19 passed（判定・閾値・面積・沈黙）
- `test_slope_read_path.py` 6 passed（**A系統4件＋幾何B 2件**の識別テスト）
  A側の加算を外すと2件、B側を外すと2件が**実際に赤くなること**を確認済み
- frontend `SlopeSection.test.tsx` 10 passed・tsc 新規0
- 既存案件は無傷: 勾配未入力なら数量は1㎡も動かない（実案件の梁は properties=None）

---

### 🟢 2026-08-12（続き） 第三者目線の競合評価 → 別途計上・安全衛生経費を実装

**評価レポート**: `docs/2026-08-12-competitive-assessment.md`（外部一次情報の調査＋独立判定2件＋自分の実測）

**結論**: 型枠専門の3D数量計算エンジンとしては筋が良く、**見積書の製品としては未完成**。

**実測で確定した決定的事実**（すべて自分で DB/コードを実行）:
- 実案件49部材は **全て手入力**（`ai_extracted IS NULL`）＝ AI読取は実案件の数量を1件も作っていない
- 単価マスタ **2行・価格入力0・労務比率0** ＝ **金額が1円も出せない**
- 承認0件／±3%実績照合0件（8案件中）
- 型枠種別は NORMAL/EXPOSED の2種のみ。勾配・ハンチ・曲面・デッキプレートは grep 0件

**痛い事実**: 強みと考えていた「積算基準の補正層」は差別化にならない。
J-BIM施工図CADの公式マニュアル全77頁を実取得して検証した結果、ハンチ勾配 n=3・
接合部 1.0㎡・開口 0.5㎡ が部材ごとに実装済みでユーザー変更可能だった。
自社は勾配・ハンチが未実装なので、**この軸では現状むしろ負けている**。

**直接競合**: ひらいだしくん（創和企業）。枠種10種・躯体実数量と積算基準数量の2種出力・
セパ割付・型枠加工図の自動作図・材料集計まで持つ。自社は数量で止まっている。

#### 実装したもの（この続きセッション）

**G-2 別途計上（自由行）** — 協会の標準見積内訳書は㎡建ての本体が9行に対し
別途計上が約58行あり、単位も m/ヶ所/本 が混在する。製品側は補助項目5種＋特殊型枠7種＋
金物手間しか無く、アンカーボルト・スリーブ・複雑形状の割増を書く場所が無かった
（＝内訳書を別Excelへ転記して作り直す＝拾い漏れゼロと根拠追跡がそこで切れる）。
- `settings.additional_items` に人が行を足せる器。名称・仕様・数量・単位・単価・労務比率・備考
- 単価と労務比率は **行の直接入力が単価マスタ（`ADD:{名称}`）に優先**
  （自由行は利用者が名前を付けるので固定カタログに存在しない）
- 実装は `price_map`/`labor_ratio_map` へ重ねる方式＝単価未設定の赤地・件数・
  法定福利費を止める条件が既存経路とそのまま共有される（別経路を書くと画面とExcelがずれる）
- 入力UIは **内訳書パネルの末尾**（足りない行に気づく場所と足す場所を同じにする）
- 行が無ければセクションごと出ない＝既存案件の出力は1行も動かない（回帰テストあり）

**G-3 安全衛生経費** — 制度上の内訳明示の対象。工事金額 × 率で、率は未入力なら空欄
（法定福利費と同じ「0円で黙って合計に入れない」作法）。労務費が出せない状態でも
この行は出す（工事金額は労務比率と無関係なので、率さえ入れれば正しく出る）。

#### ⚠ このセッションで自分が踏んだ事故（同種の再発防止）

`build_summary` で `settings` から別途計上を **読み取るコードは書いたが、戻り値の辞書へ
入れ忘れた**。内訳書の単体テスト9件は summary を直接組み立てて渡す作りなので、
**全部緑のまま素通りした**。実データ（部材数最大の案件）で試して初めて発覚。

→ `backend/tests/test_additional_items_read_path.py` を新設。
   DB に保存した `settings` が内訳書の行になるところまで通す。
   戻り値から `additional_items` を外すと3件が赤になることを実際に確認済み
   （`test_stair_properties_read_path.py` と同じ「読込経路を守る識別テスト」の型）。

**教訓**: 「サービスの入口を差し替える単体テスト」は、入口より手前（集計の組み立て）の
欠落を検出できない。新しい値を summary に足すときは、必ず読込経路のテストを併せて書く。

#### 🔧 併せて直した既存バグ: テストが無言で30分止まる

**症状**: 全スイートが「17%で止まる」「1件目で止まる」を繰り返す。出力は一切増えず、
`ps` にも pytest が残らないので、原因が全く見えない。

**原因**（`backend/tests/conftest.py` の直列化ロック）:
pytest を中断（Ctrl-C / kill / タイムアウト）すると、アドバイザリロックを握っていた
psycopg2 接続が **PostgreSQL 側で idle のまま10分以上残る**（TCP の切断を DB が即座に
検知しない）。次に起動した pytest は `_TEST_DB_LOCK_WAIT_SECONDS = 1800`（30分）
黙って待ち続ける。待機メッセージは1回だけ・`-q` では見えないため完全に無反応に見える。
旧コメントは「接続が切れると自動解放されるので異常終了してもロックは残らない」と
書いていたが、**実測では残る**（idle 接続を8件確認）。

**直し方**（3点）:
1. ロック接続の `application_name` に自分の OS プロセスIDを名札として付ける
2. 待つ側は保持者（名札・DB接続pid・idle秒）を **15秒ごとに名指しで報告**する
3. 保持者のプロセスが既に死んでいれば、待たずに解放して続行する
   （`os.kill(pid, 0)` で生存確認。別ホストから回している場合は判定せず従来どおり待つ
   ＝生きているプロセスを誤って殺さない）

**検証**: 存在しないPIDを名札にしたゾンビロックを人工的に作り、
`テストDBのロックを、既に終了した pytest（pytest-lock-999999 / DB接続 pid=539288 /
idle 18 秒）が握ったままでした。解放して続行します。` と出て 4 passed になることを実測。

#### ⚠ backend コンテナには `ps` も `pkill` も入っていない（重要）

`docker exec ... pkill -f pytest` は **無言で失敗する**（`command -v pkill` で不在を確認）。
そのため「止めたつもりの pytest が生き続け」、複数プロセスが同じ formwork_test_dev を
同時に触って互いのテーブルを drop し合う。症状は
`relation "users" does not exist`（UndefinedTableError）が大量発生。

実測: この状態で全スイートを回すと **44 failed / 1057 passed / 307 errors**。
プロセスを1本だけにすると同じコードで全緑（下の記録参照）。
**テスト実行を止めたいときは `docker compose restart backend`**（コンテナごと再起動）。
`pkill` に頼らない。この落とし穴で「テストDBが壊れた」と誤診し、
formwork_test_dev を作り直して `fuzzystrmatch` 等の拡張を落とす二次被害まで出した
（開発DBと突き合わせて復旧済み）。

#### ⚠ 一次情報で判明した訂正3点（調査ワーカー報告の裏取り結果）

出典: 国土交通省「労務費・必要経費等を内訳明示した見積りの普及に向けて」
https://www.mlit.go.jp/policy/shingikai/content/001855074.pdf （PDFを抽出して確認）

1. **義務ではなく努力義務**。改正後の建設業法第20条の原文は「作成するよう
   **努めなければならない**」。当初「求められる」と書いたのを訂正
2. **建退共掛金は、この一次資料では内訳明示の対象として確認できなかった**
   （「建退共」「退職金共済」ともに本文0件）。よって制度要件としては実装せず、
   別途計上の自由行で書ける形にした。**消費税も同じ理由で実装しない**
3. **歩掛は「あると良い機能」ではなく制度が求める算出方法そのもの**。同資料は
   「労務費額は **技能者の労務の単価×歩掛×作業量** で算出することを基本とする」
   「単に労務費の総額を記載するだけでなく **歩掛を合わせて示す**」と明記。
   現行の「金額 × 労務比率」は制度の形ではない → **次の優先実装**（歩掛の実値は檀社長ヒアリング待ち）

#### 検証結果

- **backend 全スイート 1208 passed / 16 skipped / 0 failed / 0 errors**（15分10秒）
  基準 1190（REPORT.md 記録）＋新規18（内訳書14・読込経路4）。
  この後に足した「安全衛生経費の案内を画面へ返す」テスト1件を含め計19件が緑
- frontend: 別途計上UI 10 passed・内訳書パネル 17 passed・tsc 新規エラー0・
  next build 成功・frontend 再ビルド反映済み
- 実データ検証: 部材785件の案件で Excel まで通し、
  法定福利費の数量が `=J51`（労務費合計）、安全衛生経費が `=G51`（工事金額）と
  課税標準が正しく分かれることを確認（検証後に設定は元に戻した）

#### 実装レビューで自分が見つけた不具合（修正済み）

**書きかけの行が消える**: 保存すると `settings` が更新され、それを依存にした
`useEffect` が発火して「名称がまだ空の行＝保存対象外なので settings に無い行」が
画面から消えていた。2行目を書き足している最中に1行目を直すと書きかけが丸ごと飛ぶ。
依存を案件IDだけに絞って修正。回帰テストを追加し、依存を戻すと赤くなることを実測。

#### 次にやること（順序は評価レポート §5）
1. 単価と労務比率を入れて金額が出ることを一度実証（**檀社長ヒアリング待ち**）
2. 歩掛（㎡→人日）＝上記訂正3（**ヒアリング待ち**）
3. Gemini有料枠と機密図面の送信ルール → AI読取を実図面で1件通す（**翔さん判断待ち**）
4. 勾配・ハンチ、打放の自動判定（**ヒアリング待ち**）

---

### 🟢 2026-08-12 UI/UX 検査と是正＋現場一覧の整理（檀社長試用の直前整備）

実画面11枚＋検証ワーカー2体＋自分の実測で検査。**全詳細=REPORT.md「2026-08-12」**。

- **是正4件**: 起動演出が遷移のたびに3.7秒ブロック（→初回のみ1.2秒・日本語化・ロゴ重複除去）／
  モーダル11個中10個が Esc で閉じない（→共通フックで全対応）／
  警告に直し方が無い（→単価画面への直行リンク＋/admin?tab=prices）／
  「内訳書」の二重ラベル（→「見る」「Excelを保存」で用途を言い切る）
- **不採用**: ワーカーの最重要指摘「ヘッダー文字が潰れて読めない」は実寸測定で**文字切れ0個**＝
  起動演出の重なりによる誤読。3D凡例の英語のみも日本語併記済みで当たらない
- **一覧の整理**（翔さん指示）: バックアップ後、**削除12件／隔離6件**に分けた。
  隔離＝組織 `_開発検証用（画面に出しません）` へ移動。基準UACJとベンチは
  **ベースライン回帰・性能計測の土台**で、消すと数量の不変を機械で確かめられなくなるため。
  移動後も test_baseline_snapshot は 7 passed（テストは project_id 直指定のため無傷）
- 結果: 檀社長が最初に見る画面は**実案件1枚のみ**・開発者向け表記ゼロ（実機確認）

**✅ UI/UX の残り2件も実装完了（翔さん選択A・commit 4cdcbf3）**:
1. **表を画面の主役にできる**（⛶ 表を広げる）。実測 見える行 **3→16（全件）**・
   図面は隠すだけで戻れば元の表示位置のまま
2. **ヘッダーを日常の3操作に絞る**（積算実行・出力・自動保存）。残りは「⋯ その他」へ。
   機能は1つも削っていない。視覚検証の指摘3件（開いた時のコントラスト 1.19→8.25:1 ほか）も同日是正


### 🟢 2026-08-11 バグハント: 5件を発見・修正（うち1件は数量に直結）

翔さん「他にバグは無いんですか？？」を受けた全方位調査。**全詳細=REPORT.md「2026-08-11 バグハント」**。

- **数量に直結**: 部材のソフト削除が保存されず、**削除したはずの部材が積算に残り続けていた**
  （画面は「ゴミ箱に移動しました」と表示・リロードで復活）。応答に is_deleted が無い点も同時是正
- **円形開口の3D減算が矩形**だった（面積計算は π/4·d² なのに net_geometry だけ矩形＝約27%過大控除）
  → ST_Extrude で円柱化。**実データの円形開口は0件＝影響ゼロ**だが、マンホール投入時に実図面で検算
- **管理画面3受け口が「保存しました」と嘘**（保存先も参照元も無い）→ 501 で正直に断る＋UI読み取り専用化
- **階高が応答に無く常に「未設定」表示**（DBには入っている）→ 是正
- bottom_face_policy を監査・undo 対象へ（undo が「戻しました」と言いながら戻していなかった）
- **問題なしを実測で確認**: 実データ矛盾6項目=0件／数量4経路一致(1690.16)／Celery実運用=完走／
  丸め非対称の危険帯=接触10,064件中0件
- **検証**: backend **1190 passed / 16 skipped / 0 failed**（申し送り2件の実装込み）

**✅ 申し送り2件は同日実装完了（翔さん「着手して下さい」）**:
1. **作業系15ルートに権限チェックを追加**（require_member_role 新設）。
   ⚠ 先の「30ルート」は過大でした＝ヘルパー経由の保護を見落とした走査の誤り。
   実際の欠落は15本。再発防止に**全書込ルートの走査テスト**＋**viewer実測テスト**を追加
2. **スナップショットに6列を追加**（底面型枠・階段詳細・図面出所4列）。
   旧形式は後方互換を保ちつつ「古い形式です」と申告する（黙って未設定に戻さない）


### 🟢 2026-08-10（続き2） 操作簡素化プラン U1〜U4 実装完了（導線の信頼）

翔さん承認で proposal を active 化し同日完遂。**機能追加ゼロ・数量影響ゼロ**（ベースラインゼロ差分）。
**全詳細=REPORT.md「2026-08-10（続き2）」**。

- **U1 次の一手ガイド**: readiness に next_action（仕事の順: 図面保管→断面リスト→伏図→積算→警告→完了）。
  Sidebar 上部に1つだけ表示・折りたたみ記憶・警告はその場展開
- **U2 用語の平易化**: terms.ts（採用値→提出する数量（採用値）等の併記形）＋マニュアル同時改訂
- **U3 2層化**: 詳細な操作（1頁ずつ・官公庁・照合2種）を <details> へ・通り芯は既定折りたたみ＋
  パネル内スクロール＝**押し出し根治（積算ボタン常時可視）**
- **U4 試用ループ準備**: 檀社長へ渡す3ステップ手順書＋観測手順。2026-08-31に大判JWW、
  ログで実際に観測できる範囲、Excel保存の本人確認を反映し、read-only preflightも追加
- 視覚検証ワーカー3回・指摘16件全是正・console 0・tsc新規0・frontend再ビルド反映済み
- **次アクション（翔さん）**: trial-guide.pdf の担当・連絡先・配布URLを確定し、数量試用か
  金額試用かを決める。preflightのBLOCKER 0確認→檀社長へ渡す→試用後に観測手順で
  詰まりTop3を特定（以後このループが本丸）


### 🟢 2026-08-10（続き） P0 実装完了: 拾いの基準ラベル＋現場紐付け＋帳票への基準明示

翔さん「着手して下さい」で検討書の P0 を同日実装。**全詳細=REPORT.md「2026-08-10（続き）」**。

- **migration `20260810_quantity_basis`**（dev適用済み）: `projects.quantity_basis`
  （'design'=設計図（構造寸法）＝組向け／'shop'=施工図＝職人向け・CHECK制約・既定design）＋
  `related_project_id`（現場の対・同一組織限定・自己参照拒否）。**既存15案件は全件 design へ確定**
- **帳票に「数量の基準」を明示**: 国交省様式3帳票ヘッダ・根拠書PDF表紙・
  内訳書は**タイトルへ併記**（「型枠工事 内訳書【設計図（構造寸法）ベース】」）
- ⚠ **内訳書は行を増やさない**が教訓: 基準の独立行を挿すと冒頭サマリ固定行（SUMMARY_ROW）を
  上書きし本文行位置の回帰テスト15件が赤＝**この帳票は行構成が檀社長フォーマットの契約**。
  情報追加は既存セルへの併記で行う（SUMMARY_ROW の註に明文化）
- **UI**: 作成フォームで基準を選択（既定=設計図）・一覧カードとエディタヘッダに
  「設計図拾い／施工図拾い」バッジ（施工図は琥珀色）
- 基準の訂正は監査ログ（SETTINGS_UPDATE）に残る・要再計算は立てない（計算入力ではない）
- **検証**: 新規テスト12件・影響4ファイル209 passed・実機スモーク（UI作成→バッジ→console 0）・
  tsc新規0・next build成功・frontend再ビルド反映済み・全スイートは最終値をREPORTに記録
- **残（P1・檀社長ヒアリング待ち）**: 案件複製API（施工図案件を設計図案件の複製から作る）→
  紐付け設定UI もこのとき（対を作る手段が無い現状は器のみ）。P2=設計vs施工の差分レポート

### 🟢 2026-08-10 設計図拾い／施工図拾いの2系統: 検討書＋既存バグ2件是正

檀社長から業務構造が判明:「**組（元請）に出すのは設計図（構造寸法）ベース＝数量多い／
職人に渡すのは施工図ベース＝数量少ない**。両方必要」。翔さん指示でどの工程に組み込むかを検討。
**検討書=docs/proposals/2026-08-10-dual-quantity-basis.md（翔さん承認待ち）**。詳細=REPORT.md「2026-08-10」。

- **4観点の並列コード調査**で確定した事実: 「1案件=1つの数量」は7層で前提化
  （採用CASE・承認・409凍結・帳票・stale・スナップショット・実績照合）／同一案件内2系統は
  構造衝突4点（アンカー・符号表・通り芯・承認単位）／案件複製APIなし・人手資産8項目にコピー経路なし／
  数量2版の先例（8/7）は一時操作で承認後は使えない／mode=net（施工管理用）は同一図面前提の既存資産
- **推奨（段階案）**: 別案件方式を骨格に、P0=拾いの基準ラベル（作成時選択・既存案件は「設計図」で
  確定・帳票へ基準明示）＋現場紐付け → P1=案件複製API（ヒアリング後）→ P2=設計vs施工の差分レポート。
  **機構は後で良いが基準ラベルだけは今**（既存案件がどちら基準かは今なら断言できる・1年後には不能）
- **檀社長ヒアリング追問4件**: ①施工図拾いは寸法だけが違うのか規則も違うのか ②職人へ渡す成果物の正体
  ③施工図はいつ手に入るか（受注後なら「複製で後から作る」が自然） ④設計/施工の数量差の社内管理方法
- **同時是正（調査で発見した既存バグ2件・実測裏取り済み）**:
  ① `small_opening_threshold_m2` が `QUANTITY_SETTING_KEYS` 未登録＝S9の控除下限を変えても
  要再計算バッジが立たず監査にも残らない → 登録＋回帰テスト
  ② 国交省様式（mlit_export_service）が採用値CASEを通らず `formwork_area_sfcgal` 直読＝
  ロック部材の人間確定値が出ない・B値なし部材（特殊型枠等）が0で出る → 採用値CASEへ統一＋回帰テスト。
  **実案件2件（エースベーカリー1,690.16・基準3,460.96）は差ゼロを実測**（ロック0件・A専用型0件のため）＝
  現データの数字は動かず将来の食い違いだけを塞いだ

### 🟢 2026-08-07（続き） P2 完了＝教訓対応プラン全11ステージ完了・操作簡素化を提案

全詳細=REPORT.md「2026-08-07（続き）」。

- **S10**: `GET /projects/{id}/tasks/active`（既知4タスク名の完全一致IN・LIKE禁止）＋
  importTaskWatcher のサーバフォールバック（**別タブ・別ブラウザでも進捗カード復帰**を実測）＋
  積算実行UIに「✕ 積算を中止」ボタン
- **S11**: `PUT /api/admin/ai-config/models` 新設で死んでいた gemini_model_pro/flash を蘇生。
  管理画面🤖AIタブ「AIモデル設定（上級者向け）」＝上限日に pro→flash 固定へ切り替える
  デプロイ無しの運用レバー（保存→永続→空欄で既定復帰を実測）
- **plan-joyful-reddy（S1〜S11）全完了** → status: completed・マーカー更新済み
- **操作簡素化プラン（翔さん承認待ち）**: docs/proposals/2026-08-07-ui-simplification.md
  （U1 次の一手ガイド／U2 用語平易化／U3 危険操作の格納／U4 檀社長試用の実測ループ）

### 🟢 2026-08-07 S9 開口の実在化 実装完了（P1 全完了・残=P2）

全詳細=REPORT.md「2026-08-07 S9」。

- **円形開口**: migration `20260807_opening_shape`（shape/diameter・additive・dev適用済み）。
  入力=直径のみ・area=π/4·d² が控除面積SSoT。A式/B式/opening_service 全てを
  `COALESCE(area, width*height)` へ（**既存行は area=NULL＝数値不変を実測**）
- **一括投入**: `POST …/openings/bulk`（count展開・付番・全件成功or全件拒否）＋
  OpeningEditor に形状/直径/個数（個数>1で自動bulk）。「φ600×12」が1操作
- **閾値の器**: `Project.settings.small_opening_threshold_m2`（未設定=0.5・
  A/B式が同一 resolve を共有・檀社長未決のため中身は固定しない）
- **配線修理**: MemberResponse に openings 同梱 → 2D/3Dの既存開口描画が初めて動いた
  （円形=2D円/3D円筒・実機で描画確認・視覚検証「提示可」）。スナップショット往復・
  階複製・監査フィールドにも shape/diameter を追加
- **readiness**: `openings_missing`（壁/スラブ有・開口0→控除漏れ可能性warning）＋
  `small_opening_threshold`（開口ある案件に実効閾値を明示）
- **検証**: backend **1142 passed / 16 skipped / 0 failed**（基準1127＋新規15・
  ゴールデン/ベースラインゼロ差分込み）・実機ウォークスルー console 0
- **最終検証（プラン検証戦略4）完了**: 実案件で数量2版の根拠書PDFを出力
  （現状 1,690.16／耐圧盤除外 1,485.73・除外版には「捨てコン直打ちのため計上しない」
  の根拠文つき）。原状復帰は部材単位ゼロ差分を実測＝実案件無傷。
  証跡=docs/verification/2026-08-07-final-two-versions/
- **残**: エースベーカリーへのマンホール実投入は個数が檀社長照合待ち（手段は整備済み）。
  P2（S10 走行中タスク・S11 Geminiモデル設定キー）

### 🟢 2026-08-07 未明 S7 寸法オラクル照合・S8 Excel貼り付け一括入力 実装完了（P1 前半）

全詳細=REPORT.md「2026-08-06（続き6）（続き7）」。

- **S7**: JWW（MFC文字列走査・cp932）／DXF（TEXT/MTEXT/DIMENSION）の寸法文字と
  入力済みスパン（隣接＋全長＋anchors）を突合する `POST …/dimension-oracle/check`
  （ステートレス・書き込みゼロを実測）＋「📏 寸法照合」モーダル。
  **受入基準全件合格**: 実JWWで誤読7件全件が検出・全件に正値サジェスト・
  訂正後グリッドは誤検出0（証跡=docs/verification/2026-08-06-s7-dimension-oracle/）
- **S7の実案件発見2件**: ①anchors に誤読残骸 7.575/9.75 が実在（S4は閾値50mm以下で
  沈黙・S7が初検出）→ JWW一次証拠で 7.6/9.8 へ訂正済み。⚠anchors は案件1組のため
  2構造物案件では槽側X軸が構造的に grid_total_mismatch 警告になる（S4の既知の限界）
  ②**Sidebar 内の全モーダル（実績照合・承認等）が aside の transform で約220px幅に
  潰れる既存バグ**→ createPortal(document.body) で一括根治・視覚検証「提示可」
- **S8**: 通り芯 `grids/bulk`（全件成功or全件拒否・行番号名指し・ログ/stale点灯）＋
  GridEditor「📋 一括貼付」（mm/m選択・連続貼り対応）／SpreadsheetPanel 超過行→
  確認パネル→members/bulk 配線（種別は人が選ぶ・寸法欠け行は0で作らない）＋
  種別ドロップダウンに STR/PIT/RWL/PAR/DOM/EVE/HRW／符号表 手動追加API新設
  （単発+bulk・is_manual・409）＋貼り付けUI。**実機: 30本TSV一発貼り・重複全件拒否・
  符号16件投入**（証跡=docs/verification/2026-08-06-s8-bulk-input/）
- 新規テスト: backend 40件（oracle 32＋bulk 8）・vitest 9件・防御台帳2冊登録済み
- **残**: S9（開口の実在化）→ 檀社長照合用の数量2版根拠書PDF（最終検証手順）・P2（S10/S11）

### 🟢 2026-08-06（続き5） S6 案件削除に耐える監査証跡 実装完了（P0 全6ステージ完了）

「誰がいつどの案件を消したか」を operation_logs の CASCADE の外に残す1枚。
operation_logs の追記専用設計は不変・監査の2テーブル分裂は意図的コスト。
全詳細=REPORT.md「2026-08-06（続き5）」。

- migration `20260806_org_audit_logs`: **project_id のみ FK なし**（削除後も残ることが
  存在理由）・org FK CASCADE・user FK SET NULL・seq Identity。dev 適用済み
- 削除APIが削除前に件数サマリ＋作成者/作成日＋部材一覧（5,000件超は counts のみ）を集め、
  **挿入と削除を同一トランザクション**で確定（`log_org_event()`＝挿入失敗なら削除ごと巻き戻る。
  実DBエラーで 500→案件残存をテストで実測）
- 閲覧: GET /api/audit/organizations/audit-events（admin 以上・org-scoped・UIなし）
- 段階5の防御台帳3件（読み取り行列/ルート分類/生SQL理由）が新設物を正しく検出→登録済み
  （ルート分類は EXEMPT でなく get_current_org_id 依存注入の正道側で解消）
- **実機実測**（証跡=docs/verification/2026-08-06-s6-org-audit/）: 使い捨て案件を作成→削除→
  PROJECT_DELETE を閲覧APIと psql の両方で確認・**実案件15件は無傷**（エースベーカリー健在）
- **backend 1087 passed / 16 skipped / 0 failed**（基準1082＋新規5・クリーンラン）・
  backend/celery-worker 最終コードで再起動済み
- **残**: P1（S7 寸法オラクル・S8 一括入力・S9 開口）・P2（S10/S11）。
  S9 と合わせて檀社長照合用の数量2版（現状 1,690.16／耐圧盤除外 1,485.73）根拠書PDF出力
  ＝プランの最終検証手順

### 🟢 2026-08-06（続き4） S3 耐圧盤・土間の底面型枠ポリシー 実装完了（単独セッション）

「この板は底面型枠不要（捨てコン直打ち）」を人が部材ごとに選べる印。**既定NULL=現状維持**・
基準の中身は檀社長未決のため固定しない。全詳細=REPORT.md「2026-08-06（続き4）」。

- migration `20260806_bottom_face_policy`＋A式(_calc_slab net=0・理由文)／B式(面SQL
  `is_excluded_bottom`→小口と同型の除外)を**同時に**実装（A/B対称）。concrete_volume 不変
- 一括更新APIに追加（is_confirmed 自動付与＝再取込保護・**NULL=自動へ戻すも受理**）。
  一括編集モーダルに「底面型枠（耐圧盤・土間）」セレクト（不要／指定を解除）
- **実測（実案件・証跡=docs/verification/2026-08-06-s3-bottom-face/）**: FS4部材へ exclude →
  採用値 1,690.16 → **1,485.73（−204.43㎡・各部材の減少幅=底面w×dと完全一致）** →
  指定解除で **1,690.16 へ完全復帰（部材単位ゼロ差分）**。実案件は原状復帰済み
- プランの「約165㎡」は概算＝実際は4部材204.43㎡（FS40A-east 38.22 が漏れていた）
- **プラン外で塞いだ穴2つ**: ①全面除外部材の area_map 脱落→旧値無言残置＋「計算不可」誤爆
  （B=0 明示書込で根治）②A式ロードSQL（列挙式）が新列を選ばず getattr 既定 None が不発を隠す
  （実測で検出・SELECT追加＋読み取り経路の回帰テストで固定）
- ⚠ **運用注意**: 名称フィルタ「FS」は部分一致で S20A-1Fs も拾う（実機で実証）。
  一括適用前に選択行の目視確認が要る
- UI実機ウォークスルー（Playwright・console 0）・視覚検証 OK・frontend 再ビルド済み・
  backend/celery-worker 最終コードで再起動済み
- **backend 1082 passed / 16 skipped / 0 failed**（基準1063＋新規19・ゴールデン含め全緑）
- **残**: ~~S6（削除監査）~~ ✅同日（続き5）で完了・P1/P2（S7〜S11）

### 🟢 2026-08-06（続き3） 教訓対応プラン P0前半（S1/S2/S4/S5）実装完了

翔さん承認の改良プラン（plan-joyful-reddy・S1〜S11）のうち数量を動かさない4ステージを実装。
**backend 1063 passed / 16 skipped / 0 failed**・worker再起動済み。全詳細=REPORT.md「2026-08-06（続き3）」。

- **S1 人間フラグ生存**: `members.review_source`（migration `20260806_review_source`）＋
  `HUMAN_REVIEW_PREDICATE` を A式/B式/計算不可の全経路へ。人が立てた要レビューは積算が消さない
- **S2 name-LIKE根絶**: 実データで破壊を実証（本日の私の手動起動2回が実案件の取込記録・
  中止マーカーを上書きしていた）→ record 無し起動は background_tasks を一切書かない
- **S4 通り芯自己整合**: readiness `grid_total_mismatch`（両端通り芯間 vs anchors 全長・50mm超で名指し）＋
  同一ラベル異座標の黙殺上書きを取込警告化（`W_GRID_LABEL_CONFLICT`）
- **S5 AI沈黙可視化**: 429待機・flash切替を進捗カードに実況表示（`result.ai_note`・
  TaskProgressReporter.note・stall誤検知も解消）。**実弾確認は次回の実取込で自然に行われる**
- **残**: ~~S3（耐圧盤底面ポリシー・約165㎡が動くためベースライン差分込みで次セッション単独実施）~~
  ✅同日（続き4）で完了（実測−204.43㎡・原状復帰済み）・S6（削除監査）・P1/P2（S7〜S11）

### 🟢 2026-08-06（続き） エースベーカリー春日井（実案件1号）を手動読取で投入・2D/3D実機確認済み

翔さんの8頁PDF一括取込が Gemini 無料枠上限（pro 429→flash fallback で1頁約2分）で実用にならず、
翔さん指示で **AI取込を中止→私（Claude）が8頁を目視読取して投入**。全詳細=REPORT.md「2026-08-06（続き）」。

- **案件**: `462a2e57`「エースベーカリー　排水処理棟」＝図面は**棟＋槽の2構造物**（S-201〜S-305）
- **投入**: 4階構成（排水処理槽/棟ピット/棟1F/棟R階）・通り芯30本・符号16・部材49件。
  再現スクリプト=`docs/verification/2026-08-06-acebakery/inject_acebakery.py`
- **数量**: A式 1,562.66 ㎡／B式採用値 **1,690.16 ㎡**（区間演算経路で49部材3〜4秒・体積検証一致）
- **JWW原図照合で通り芯寸法7箇所のPDF誤読を検出・訂正済み**（9,750→9,800 等・数量+7.80㎡。
  JWWは図形解析ライブラリ不在のため文字要素抽出で照合。図形取込はJw_cadでDXF保存→DXF取込が正道。
  詳細=REPORT.md「2026-08-06（続き2）」）
- **作図**: 2D各階＋3D全階層を実機スクショで確認（同フォルダに5枚保存・console作図エラー0）
- ⚠ **檀社長照合が要る読取割り切り10項目**（開口・釜場・屋根勾配・庇範囲・槽間仕切り・小水槽高さ・
  耐圧盤底面の型枠区分など）→ REPORT.md の一覧が正典
- 積算準備警告2件（柱0本=壁式で正常・小口未確定=ヒアリング未決）は仕様どおり
- 旧案件（7/30作成・取込3回全失敗）は本日16:36にUI側で削除済みだったことをログで確認
  （削除操作は demo アカウント＝翔さんか檀社長かはログから区別不能）

### 🟢 2026-08-06 性能の設計変更: 接触計算を SFCGAL 3Dブーリアン→区間演算（数量不変・101〜158倍）

判断待ち4件から翔さんが選択。採用値Bの支配的コスト（面×相手ごとの `ST_3DIntersection`・約25ms/回）を、
「軸平行の矩形面 × 軸平行の直方体」に限り**区間の重なりで厳密に解く**方式へ置き換えた。
条件を外れたペアは従来の SFCGAL へ自動フォールバック（`contact_method` 列で記録・ログ＋部材根拠に残る）。
**全詳細は REPORT.md「2026-08-06 性能の設計変更」**。

- **前提は実測で確認してから設計**: 基準案件の型枠面721面が100%軸平行矩形・相手ソリッド157/157が
  軸平行直方体（ソリッド生成が ST_MakeEnvelope→ST_Extrude なので構造的にそうなる）
- **数量は動かない（実測）**: 全ペア突合（1階2,244・5階11,220）で最大差1.76e-5 m²・
  控除閾値1.0㎡の判定が変わる行0件。ベースライン回帰は再計算モードでも 7 passed（採用値CSV完全一致）
- **速度**: 面接触クエリ 1階 71.06→0.70秒／5階 365.65→2.32秒。積算全体（5階785部材）302.8→104.1秒。
  高速経路の適用率100%（SFCGAL落ち0件）
- **敵対レビュー（4観点→反証者2名/指摘）で5件をその場で是正**: 四角錐を箱と誤判定する穴（判定強化）・
  穴あき面のすり抜け（5点リング限定）・片側条件テスト欠落・閾値アサート恒真・method未永続化
- **ベンチの偽警告を根治**: 「採用値が実行ごとに違う」は保存値でなく SUM(float8) の加算順序だった
  （157部材の保存値はビット単位一致を実測）→ `_adopted_total` を `::numeric` 合計へ
- **検証**: backend **1040 passed / 16 skipped / 0 failed**（14分53秒・基準1032＋新規8）
- **新規の判断待ち**: 控除判定の丸め非対称（A側=`jis_round(値,2)>1.0`・B側=生float`>1.0`）。
  揃えると (1.00,1.005] 帯の控除が変わる＝数量が動くため翔さん／檀社長判断（現データでは影響0件を実測）

### 🟢 2026-08-04 製品監査プラン 段階0〜5 を全完了（8/1〜8/4 の6コミット・HANDOFF 空白分）

7/31 の製品監査（critical 9件・major 14件）に対する6段階プランを、8/1〜8/4 で全段階実装した。
**全詳細は REPORT.md「2026-08-01〜08-04 製品監査プラン 段階0〜5 全完了」**。
※この6コミットは HANDOFF/REPORT を更新しないまま積まれていた（両ファイルの最終更新は 7/31 23:43 だった）。
本セッションで正典を実態へ追いつかせた。

| 段階 | コミット | 到達点 | テスト |
|---|---|---|---|
| 0 | `d6e95f3` | 数量を測れる（差分ツール・ベースライン固定・多階フィクスチャ・他組織書換の封鎖） | 551 passed |
| 1 | `05c162f` | 提出数字を採用値1系統へ（根拠書PDF・階段・型枠区分・開口・単価） | 663 passed |
| 2 | `2492143` | 多階が正しく完走（Z基準統一・階スコープ・階別断面・梁の非対称） | 716 passed |
| 3 | `0ecb77e` | 提出粒度（部位別×階別×型枠区分・支保工の階高区分・補助項目上書き・控除内訳） | 856 passed |
| 4 | `81525c0` | 確定したものが動かない（承認後の凍結・帳票の読取専用化・監査ログ・要再計算の検知） | 954 passed |
| 5 | `ba759c1` | 2社目でも壊れず本番で動く（組織スコープ掃討・招待・バックアップ・本番等価） | 1032 passed / 16 skipped |

**監査 critical 9件の対応先**:

| # | 監査で挙げた critical | 潰した段階 |
|---|---|---|
| 1 | 根拠書PDFが明細＝積算式A／合計＝採用値B で 61.92 m² の食い違い | 段階1（採用値の単一系統へ） |
| 2 | Z基準未定義 → 階またぎ誤控除＋計算量が階数の2乗 | 段階2（規約統一・階スコープ。5階785部材=302.8秒・**線形**を実測） |
| 3 | 内訳書が「普通型枠 地上部」1行しか出ない | 段階3（2F 柱532.00/梁941.60/壁895.32/床1092.04 の4行・総量は不変） |
| 4 | 承認後も数量が動く／閲覧専用ユーザーのPDF出力でDBが書き換わる | 段階4（全書込15経路が409・帳票は SHA256 指紋で不変を実測） |
| 5 | 人手修正の監査証跡がテーブルごと存在しない | 段階4（`operation_logs` を正式マイグレーションで作成・追記専用） |
| 6 | 操作履歴APIに組織検証が無く他社データを閲覧・巻き戻せる | 段階0（当該API）＋段階5（**書込59・読取34経路の総当たり行列テスト**） |
| 7 | 再計算キャッシュの穴で古い数量が「計算済み」表示のまま出る | 段階4（stale 検知＋`X-Calculation-Stale` ヘッダ） |
| 8 | 柱リストの階別断面を保持できない | 段階2（符号表の一意キーに floor_scope） |
| 9 | 2社目を入れる導線が塞がっている（同一メール招待で双方ログイン不能） | 段階5（email 一意制約＋所属を移す招待＋転籍受諾のレート制限） |

**数量SSoT（基準プロジェクト 45e3180f・157部材）**: 段階0のベースライン 3,455.56 →
段階1で **3,460.96 m²**（+5.40＝削除済み部材の幽霊控除を除去。動いたのは2F の壁2件のみ）→
**段階2〜5 は不変**（段階3で内訳書を4行に割っても総量は動かない）。

- **検証（2026-08-04 本セッションで再実測）**: backend **1032 passed / 16 skipped / 0 failed**（13分58秒）。
  stage5 コミット本文の記載と一致＝コミット時の主張を私自身のコマンド実行で裏取り済み
- ⚠ **テスト実行は `pytest tests/` を使う**。引数なしの `pytest` は `dev_tools/test_coordinate_resolver.py`
  （`NameError: os`）と `scripts/test_calc_service.py`（存在しないモジュールの import）で収集エラーになり
  全体が中断する。この2本はテスト資産ではなく旧い開発用スクリプト
- **本番構成**: prod に redis と celery-worker が無く積算が永久に終わらない状態を解消（5サービス構成）。
  手順書 `docs/production-deploy.md` ／ バックアップと復旧 `docs/backup-restore.md`
  （旧DB復旧手順は既存DBに対して何も戻さず exit 0 を返していた＝全面改訂済み）

**次アクション（AI 側で着手できるもの）**:
1. **檀社長ヒアリング票の更新版**（下記7件が止まっており、複数の実装がこれ待ち）
2. 実図面の通し再検証（8頁PDF → 一括取込 → 積算 → 内訳書）。※AI取込部分は Gemini 有料枠が前提
3. 残 minor（壁の内外面別の型枠種別／作業面の高さ固定・列幅指定）＝数量には効かない

**判断待ち（AI 側では進められない）**:
- **檀社長ヒアリング7件**: 梁の拾い基準（通り芯フルスパン／柱内法）・打放型枠の判定基準・
  支保工の階高区分の刻みと割増率／転用回数／単価実値・労務費比率と法定福利費の率（G-4 未回答）・
  補助項目の係数・スラブ小口の扱い
- **翔さん判断**: Gemini 有料枠と機密図面の送信運用ルール（AI精度検証の全前提）／
  ~~3次元交差を2次元投影へ置き換える性能の設計変更を行うか~~ ✅2026-08-06 実装完了（数量不変を実測）／
  2社目を実際に入れるか／
  WS-G フル版（`docs/proposals/2026-07-31-ws-g-full-subtraction.patch`・適用すると SLB 28.85→31.3）／
  **控除判定の丸め非対称を揃えるか**（A側=`jis_round(値,2)>1.0`・B側=生float`>1.0`。
  揃えると (1.00,1.005] 帯の控除が変わる＝数量が動く。現データでは影響0件を実測・2026-08-06 レビュー発見）

### ✅ 2026-07-31（同日続き10） 製品監査＝ゼネコン卸しには未達。段階0から着手すべき

> **→ 2026-08-04 に段階0〜5 で全件対応済み（上記参照）。以下は監査を実施した時点の記録**

7視点の専門家評価＋一次情報での裏取り（81エージェント・68件通過）。
**全文=`docs/2026-07-31-product-audit.md`（メリット・デメリット・6段階の実装プラン）**

**⚠ 私の過去の報告に誤りがあった（訂正）**: 「階をまたぐ問題は3D表示だけ・数量に影響なし」は誤り。
採用値を作る `CALC_FACE_CONTACTS` の相手探索は **階でなく案件スコープ**
（`WHERE f2.project_id = :project_id`・spatial_queries.py:813）。
全階が同じZ範囲（2F/3F とも 0〜3.5m）に格納されるため、
**3階の柱が2階の壁と接触判定され控除される＝多階案件で数量が下振れする**。

**critical（金額直結・9件）**:
1. 根拠書PDFが明細=積算式A／合計=採用値B で同一PDF内に 61.92 m² の食い違い
2. Z基準未定義 → 階またぎ誤控除＋計算量が階数の2乗（10階1,570部材で約114分＝完走しない）
3. 内訳書が「普通型枠 地上部」1行しか出ない（部位別・階別・支保工区分なし＝元請へ出せない）
4. 承認後も数量が動く／**閲覧専用ユーザーのPDF出力でDBが書き換わる**
5. 人手修正の監査証跡がテーブルごと存在せず、直した値が再取込で無言で消える
6. 操作履歴APIに組織検証が無く**他社のデータを閲覧・巻き戻せる**
7. 再計算キャッシュの穴で古い数量が「計算済み」表示のまま出る
8. 柱リストの階別断面を保持できず、符号表の保存自体が落ちてスラブ厚が既定値になる
9. 2社目を入れる導線が塞がっている（同一メール招待で双方ログイン不能）

**着手順（プランの段階0から）**: ①数量を測れる状態を作る（変更前後の差分ツール＋現行値の固定）
→ ②提出数字を採用値の1系統へ＋階段/型枠区分/開口の欠落 → ③多階のZ基準統一と階スコープ
→ ④提出物の粒度 → ⑤確定の不変性と監査ログ → ⑥複数社・本番構成


### 🟢 2026-07-31（同日続き9） 通り芯ラベルの重複を拒否・可視化

**事実の訂正**: 重複があっても計算は「できない」のではなく**静かに間違う**。
`_build_grid_maps` は辞書なので同じラベルは後勝ちで潰れ、
「X1=0.00m」と「X1=0.20m」が併存するとどちらかが黙って採用され数量が確定する。

- **新規は拒否**（同一階・同一軸。表記ゆれ Ｘ１/X-1/X 1 も同一とみなす。X軸とY軸の同名は許可）
- **更新も拒否**（ラベル変更で重複を作れない。自分自身は除外＝座標だけの修正は可能）
- **既存は自動統合しない**。どちらが図面の値かは人が図面で確かめる必要があるため、
  積算準備チェックで名指しして人に直してもらう（積算は止めない）
- 画面にサーバの拒否理由をそのまま表示（従来は「追加に失敗しました」だけで直しようがなかった）
- テスト6件

### 🟢 2026-07-31（同日続き8） 小口の選択が数量に効くようになった

- **小口の定義**: スラブ=外周の側面すべて／梁・地中梁・壁=長手方向の両端面／柱=なし。
  SQL に `is_edge_face` を追加し、`compute_formwork_breakdown` が案件設定を読んで
  `exclude` の案件だけ集計から外す。**未設定は現状維持＝計上する**（減る方向にしか働かない）
- **実測（実図面2階伏図・159部材）**: 拾う **3,579.84 m²** ／ 拾わない **3,503.16 m²**
  ＝ **−76.68 m²（−2.1%）**。小口と判定した面 292面・205.86 m²
- ⚠ **積算タスクの時間制限が既定のままだった**（前回600秒に上げたのは取込タスク）。
  159部材で SoftTimeLimitExceeded → **このタスク専用に soft 1800/hard 2100秒**へ
- 🔴 **性能の懸念（設計判断が要る）**: 実測で **面の抽出0.3秒／接触計算61秒**。
  コストは 2433回の SFCGAL 3D交差（1回25ms）。`ST_3DDWithin` の事前フィルタは
  **候補が既に絞り切れているため効果ゼロ**（実測・結果は一致）。
  呼び出し回数を減らす余地が無く、**高速化には交差計算自体を軽い実装に置き換える設計変更が必要**。
  159部材で60秒＝1000部材なら約6分。上限には収まるが待てる時間ではない

### 🟢 2026-07-31（同日続き7） 翔さん判断4件への対応

1. **Gemini有料枠 → 保留**（実装なし・引き続き無料枠では実図面が読めない）
2. **小口の扱い → 解析後に人間へ問う導線を実装**。「現場による」ため会社共通の固定ルールにしない。
   readiness に `edge_face_policy` を追加（**部材0件＝解析前は問わない**／未確定は warning で
   積算は止めない）＋積算準備チップ内に「この現場では拾う／拾わない」ボタン。
   `Project.settings.edge_face_policy` に保存。テスト4件。
   ※**数量への反映（WS-Gパッチ適用）は未実施**＝「人間が決める場所」を作った段階
3. **通り芯ラベルの重複拒否 → 説明のみ・実装は判断待ち**（既存重複データの扱いが未決）
4. **3D階表示 → 既定は全階層のまま、階を選択式にして同時表示可能に**。
   3Dパネルに「表示する階」新設（押した階だけ表示／複数選択で同時表示／「全階層」で復帰）

### 🟢 2026-07-31（同日続き6） 3D表示の根治（階が重なる／前後が壊れる）

翔さん指示「視覚で図面がきちんと表示されるかが肝。前回は建物に見えない2Dと3D（物理的に柱や材料の
位置がおかしい）」。**2階伏図の全体を実寸で構築（157部材）**して目視検証した。

- **2D は建物の伏図として正しい**（通り芯14本・柱が全交点・梁が柱を結ぶ・中央に2,000mmの廊下帯・
  外周壁・各ベイのスラブ）。型枠総面積 3,533.32 m² を表示
- **計算も妥当**: スラブ 9.0×6.9 の表示 55.74 m² = 総面62.10 − 梁接触控除6.36。
  部材クリック→プロパティで寸法編集→更新、の**人が誤差を直す導線も機能**
- 🔴 **3D根治①: 階の高さが反映されていなかった**。コメントは「pos_z は絶対座標」だが実データは
  階内相対（AI取込も FL+1000 を階内相対で入れ、elevation を加算しない）。
  **全階層ビューで全階が同じ高さに重なる**＝2階建て以上で必ず起きる。
  `boxMembers` が保持済みの `elevation` を表示時に加算するよう修正（Box/Complex 両経路）。
  **数量への影響なし**（接触判定は階内スコープ `c.floor_id = w.floor_id` を実測確認）
- 🔴 **3D根治②: `depthWrite:false` + 半透明 + DoubleSide** で深度が書かれず、描画順だけで前後が
  決まっていた（スラブの下の柱が上に描かれる）→ 非選択は不透明＋深度書込み＋FrontSide へ
- ⚠ **3Dの「全階層ビュー」は既定ON**。階を選んでも全階が描かれる（今回の混乱の一因）

### 🟢 2026-07-31（同日続き5） 実図面の取込と 2D/3D 実機検証（詳細=REPORT.md「同日続き5」）

翔さん指示で、顧客図面をソフトへ取り込む所から2D/3D表示までを実行・検証した。

- **2D/3D とも正しく描画されることを実機で確認**（表示層の検証は AI のレート制限に左右されないよう
  AI層から切離し、私が原図から読み取った実寸法で1ベイ投入）。
  柱の型枠面積 13.30 m² が手計算と完全一致。3Dの上下関係・通り芯ラベル表示も正常。console エラー0
- 🔴 **最重要**: **celery-worker の再起動漏れで、当日の取込系修正が実運用経路で効いていなかった**。
  `./backend:/app` はマウントされていてもワーカーは起動時に import 済み。
  **pytest は backend コンテナで直接 import するため全部緑なのに実運用だけ旧挙動**という形。
  → 手順を `restart backend celery-worker` に是正（HANDOFF 2箇所・CLAUDE.md）
- **頁分類の沈黙を根治**: 判定できなかった頁が「その他」と同じ顔で対象外へ流れていた
  （伏図が1頁落ちるとその階の数量がゼロのまま）。status=warning ＋ 頁番号の名指し ＋
  理由（「AIの利用上限に達しました」）を記録し、UI は赤枠「⚠ 判定できず・要選択」＋実行確認で警告。
  **worker 再起動後に同じ図面で実測して効くことを確認**
- ⚠ **AI取込は無料枠では成立しない（実測）**: 実図面5頁は**全頁が判定失敗**（15→30→60秒の
  リトライを尽くして脱落）。合成8頁でも3頁脱落。`gemini-3.1-pro` は日次上限到達済み。
  **モデルの能力でなく枠の問題＝有料枠切替は精度以前に「頁が落ちない」ための前提条件**
- **新規発見2件**: ①梁の採用値は幾何(B式)で**端部小口を含む**（b4×9.1が18.84 / A式18.20・差0.64＝
  0.4×0.8×2）→ WS-G の判断対象に梁端部も含める必要 ②**通り芯ラベルの重複登録が拒否されない**
  （階名は拒否されるのに非対称。二度押しで座標解決の正典が壊れる）

### 🟢 2026-07-31（同日続き4） 実図面のゴールデンデータ新設（MVQ-2 の前提が整った）

翔さん指示「（Geminiの）代わりに貴方が読み取って、テストを作成して下さい」。
MVQ-2 は「UACJ内訳書がカテゴリ合計しか持たず個別部材の正解値が無い」ため検証不能だったが、
**原図から人手で読み取った正解データ**を新設して前提を作った。

- 読み取り（AIではなく目視・`UACJ-kozo.pdf`）: p24 2階伏図＝通り芯 X1〜X10（9,100/9,000×7/6,100＝**78,200**）・
  Y1〜Y4（6,900/2,000/6,900＝**15,800**）／ p36 柱リスト＝2F の C1〜C5 **900×1000**・C51/C52 750×700 ／
  p39 小梁・壁・スラブリスト＝b8 450×900 ほか全符号、壁厚 EW15〜EW28・W15〜W25、スラブ厚 S1=180 ほか。
  **p25（3階・4〜5階伏図）で通り芯を交差確認**（1ページの読み違いでないことを確認）
- 成果物: `backend/tests/golden/uacj_2f.py`（出所ページ・読取日・未読取項目つき）＋
  `backend/tests/test_golden_uacj_2f.py`（11件）。正解データ自体の自己検証（間隔合計＝図面総寸法）も含む
- 実断面での数量固定: b4×9.0m=**18.0㎡** / b8×9.0m=**20.25㎡**（幅とせいの取り違え 24.3㎡ も同時に排除）/
  EW28 の Y1-Y2=**41.4㎡** / C1 階高3.0=**11.4㎡** / S1 9.0×6.9=**62.1㎡**
- 副次修正: 通り芯座標の累積和による浮動小数点誤差（実測 78.2−72.1=6.1000000000000085）を
  μm 精度へ丸め、照合画面に出る値が図面どおりになるようにした
- **検証**: backend **489 passed / 0 failed**
- ⚠ **翔さん確認事項（数量に効く）**: 伏図に「柱面/柱心」の指示がある（X1・X4・X10 が柱面）。
  「9,100」が通り芯間か柱面〜柱心かで**端部スパンが最大450mmずれる**。正解データは図面の印字を
  そのまま記録し推測補正していない
- ⚠ **AI精度の実測はまだできていない**: UACJ図面は顧客の機密図面で、無料枠Geminiは入力が
  品質改善に使われ得るため、**有料枠切替と送信運用ルールの確定が前提**（2026-07-28 からの残課題）。
  ゴールデンデータ側は整ったので、ルール確定後すぐ精度を数値化できる

### 🟢 2026-07-31（同日続き3） 壁の長さを通り芯から決める（詳細=REPORT.md「同日続き3」）

役割分担（拾うのがAI／計算するのが幾何／チェックするのが人間）で見たとき、**壁だけがAIに算術をさせていた**。
通り芯からのスパン解決は梁系のみで、壁の長さはAIが寸法線を足し引きした値をそのまま使っていた
（WS-D で梁について潰した「X5=5番目」と同類の穴）。

- `GRID_REF_TYPES` を import_pipeline_service 側の正典にして `WAL` を追加。受け入れゲートは
  関数内 import で同じ定義を参照＝取込がスキップする部材とゲートが数える部材が構造的にズレない
- 壁は断面が「厚み」1値なので、進行方向の軸へスパン／直交軸へ厚み。厚みは申告2値の薄い方を採用
  （プロンプト本文と例示データで入れ先が割れていたため、どちらの流儀でも壊れない）
- **プロンプト STEP6 を一本化**（壁厚は width・長さは書かない・from_grid/to_grid/direction 必須）。
  従来の「壁厚は depth」と例示データの矛盾を解消
- 厚み未読は要レビュー／通り芯が読めない壁は従来どおりAI申告値（後方互換）
- **検証**: backend **478 passed / 0 failed**（新規7件）。
  **実Gemini（合成伏図）で壁が from_grid=Y1 / to_grid=Y2 / direction=Y を申告 → 幾何側で長さ6.0を確定 →
  壁型枠 36.0 m²** を実測。AIが指示外に返した長さ(depth=6.0)も「薄い方を厚み」の実装で正しく分離
- ⚠ **実Geminiの検証は flash で実施**。`gemini-3.1-pro` は無料枠の日次入力トークン上限で 429。
  **Gemini API 有料設定（翔さん側アクション）が未完のため pro での再現は未確認**

### 🟢 2026-07-31（同日続き2） 図面読み取り契約の根治（詳細=REPORT.md「同日続き2」）

**方針（翔さん明示）**: 社内ルールはソフトに固定しない。ソフトに入れるのは基準。
社内ルールは読み取れるようになってから設計する。**今は図面がきちんと読み取れる状態を優先**。

檀社長のヒアリング回答を実装する前に「AIが読んだ値が最終数量まで壊れずに届くか」を監査し、
社内ルール（芯々/内法など）より桁の大きい欠陥を3件検出・根治。すべて実測で確認。

1. **X方向の梁だけ梁幅が消え、底面幅が「せい」に化けていた** — 同一の梁が向きだけで
   **12.6 m² / 10.8 m²（16.7%差）**。3Dソリッド（B式＝採用値の元）も同様に太っていた。
   スパンを入れる軸の断面寸法をもう一方の軸へ退避して解消（FGB も同経路）
2. **符号表引当で壁の長さが厚みに潰されていた** — 長さ6.0×高さ3.0 の壁が
   **36.0 m² → 1.08 m²（97%消失）**。伏図と符号表で「厚みの入れ先」の指示が違うのが原因。
   部材型ごとに入れ先を分けて解消。**あわせて梁のせいが符号表で更新されない穴も発見・修正**
   （側面積だけ伏図読みの古い値だった＝2段階読み取りの効果が半分）
3. **柱・壁の高さが根拠なく 3.0m 固定** — 伏図に高さは無く、プロンプトにも柱の height 指示が無い
   のに黙って 3.0m を確定していた（階高4.0mなら柱25%過小）。
   「申告値 → 階高（Floor.elevation 差）→ 既定3.0m＋要レビュー」に変更し、
   `ai_extracted.height_source` に出所を記録

4. **「人がチェックする」材料も汚れていた** — `ai_extracted`（照合モーダルの「AI読取値」）が
   幾何処理**後**の値を記録しており、実データで柱の height=3.0（既定値）や梁の width=6.0（スパン）が
   「AIの読み取り結果」として保存されていた。読取値と確定値を分けて記録し、照合UIを3列
   （AIの読取 → 幾何の確定 → 現在値）へ。**「人が直したか」の判定も確定値との差に修正**
   （旧実装のままだと通り芯でスパンを導いた梁が全部「人が修正」と誤表示される）

- **役割分担での位置づけ**: 今回直したのは「AIの読み取り精度」ではなく、①AI→幾何の受け渡し
  ②役割の空白（図面に無い高さ）③幾何→人間へ渡す証拠。**AI側（プロンプト・モデル）は未着手**
- **検証**: backend **471 passed / 0 failed**（基準451＋新規20件）
- **次に効く読み取り課題（未着手）**: ①壁の長さが通り芯表で解決されていない（梁で潰した
  「X5=5番目」と同じ穴が壁に残存・プロンプト変更＝実Gemini再検証が要る）②伏図プロンプトの
  壁の記述が例示データと食い違う ③最上階・単一階は階高を導けない

### 🟢 2026-07-31（同日続き） 401 迂回の一掃 完了（詳細=REPORT.md「2026-07-31（同日続き）」）

7/30 にスコープ外として残した「素の `fetch` 直呼び」を一掃。素の fetch は interceptor を通らず、
アクセストークン切れで**作業中に強制ログアウト**になる（7/28・7/30 と同じ類型の3度目の予備軍だった）。

- **統一**: 管理画面・組織設定・ユーザー管理・計算詳細・AI窓口・国交省様式・`useCalculation`・
  `checkAuth` の計30箇所を共有 `api` 経由へ。`services/api.ts` に `adminApi`/`organizationsApi`/
  `invitationsApi`/`operationLogsApi`/`aiAgentApi`/`calculationDetailApi`/`mlitExportApi` を追加
- **意図的に据え置き**: `login`/`logout`（認証エンドポイント自身・トースト二重化を避ける）／
  Next route handler `app/api/auth/*`（サーバー側）／招待受諾ページ（**backend 実測で公開API＝未ログイン前提**）／
  統合テスト。それぞれコードにコメントで理由を明記
- **同時に直した既存バグ3件**: ①設定2画面が URL 直打ちで永久スピナー（API 呼び出し0件を実測。
  未認証なら先に `checkAuth`）②`organizations/users.is_active` の NULL で 500
  （2026-06-11 の bool migration が members だけの取りこぼし → migration `20260731_bool_defaults_auth`。
  **users の NULL は無効化の実体なので false で埋め、無効化アカウントを復活させない**）
  ③管理画面の設定保存が失敗しても「保存しました」と表示
- **検証**: backend **451 passed / 0 failed**（開始時基準と同数）・frontend テストは変更前と同結果
  （stash で基準実測）・tsc 新規0・next build 成功・**実機E2E 13項目 PASS**。
  本命＝access_token だけ削除 → 401 → refresh 200 → 再送 200 → 強制ログアウトなしを実測
- **翔さん判断待ち**: ① `demo@example.com` / `password` が実測でログイン不可（HANDOFF/CLAUDE.md の
  記載と食い違い。アカウントは有効なのでパスワード変更と推測・勝手にリセットしていない）
  ② middleware は access_token クッキー消失時にリフレッシュを試さず即ログイン画面（リロード・直リンクは
  今回の修正では救えない・スコープ外）

### 🟢 2026-07-31 図面取込「沈黙ゼロ」改修 完了（import-trust 子プラン・詳細=REPORT.md「2026-07-31」）

7/30 実運用（8頁PDF）で露見した問題群を一括根治。**数量SSoT: seed 採用合計 130.12 不変・部材単位も正典一致を実測**。

- **AIの沈黙根絶**: 受け入れ検証ゲート新設（空応答・通り芯矛盾・柱0本を却下/要確認/警告の3段階判定。
  **却下時はDBに一切書かない**＝replace のDELETEより前で遮断）。矛盾したまま「AI解析完了」と表示しない
  （警告N件を別の顔で表示）。英語内部エラーは error_codes 辞書で日本語化
- **進捗の見える化**: background_tasks への中間進捗（8段階・日本語）＋進捗カード（横並びステップバー・
  経過時間・頁チップ・右下浮遊・パネルを閉じても/リロードしても追跡継続）。10分タイムアウト廃止→
  stall検知＋中止ボタン（celery revoke）
- **複数ページ一括取込**: 頁役割のAI判定（実Gemini実測で伏図/符号表/表紙を0.95で正判定）→
  人間確認（AI判定は初期値）→符号表先読み→伏図順次取込（階別 replace/append 自動）→立体計算は最後に1回。
  ウィザードUI（Sidebar「📚 図面一括取込」・従来1頁方式も併存）
- **通り芯ラベル対応表**: 「X5=5番目」の暗黙変換廃止（ラベル×座標の完全一致・X3始まり/欠番対応・
  頁種別の自己申告）。7/30 の X5〜X7 範囲外参照は今後ゲート却下になる
- **不足を人間に促す**: readiness API＋ヘッダーチップ（符号表0件・柱0本・図面未保管・直近取込警告）＋
  積算実行前ゲート（error のみ実行不可・warning は確認の上実行可）
- **Gemini 修理**: use_pro 実効化・pro不可時は flash 自動フォールバック＋警告通知・
  max_output_tokens/finish_reason 検査（「JSONパースエラー」の正体＝応答切れの根治）・モデル名DB設定可
- **立体計算（安全サブセット）**: テナント境界バグ修正（他案件の部材まで減算候補評価）・
  SFCGAL NOTICEダンプ抑制（CPU97%の一因）・face_idx衝突予防・完全消滅部材の0確定

**⚠ 翔さん判断待ち（WS-G フル版・数値が変わるため未反映）**: 分断耐性＋バッチ一本化の完全実装は
`docs/proposals/2026-07-31-ws-g-full-subtraction.patch` に証跡保存。適用すると SLB 28.85→31.3
（スラブ小口・ノッチ面の計上＝**檀社長ヒアリング未決項目そのもの**）。
一次発見:「旧バッチ再計算経路は実質無減算だった」（二重欠陥・実測証明つき、詳細=REPORT）。

**次アクション**: ①檀社長の8頁PDFを「図面保管」→一括取込ウィザードで再実行（実PDF精度の再実測）
②スラブ小口の扱いをヒアリングで確定→WS-G フル版の適用判断 ③seed_and_calculate.py の期待値更新

### 🟢 2026-07-30 フェーズ3-3 視覚トレーサビリティ 完了（見送り解除・翔さん指示）

内訳書の数量を図面上で目視検算できる2経路を実装。commit `4e41654`。

- **内訳書の行 → 部材**: 下部パネルに「📑 内訳書」タブ。行クリックで 2D/3D キャンバスがハイライト、
  「表で確認」で部材一覧をその行の部材へ絞込。行データは出力Excelと同じ集計
  （`/export/internal-breakdown/rows`）＝画面とExcelが恒久的に乖離しない
- **AI読取値 ⇔ 現在値 ⇔ 図面**: members に `source_drawing_id`/`source_page`/`source_bbox`/`ai_extracted`
  を追加（migration `20260730_member_source`）。右パネル「図面の出所」＋照合モーダルで
  図面画像・赤枠・読取値/現在値を左右に並置
- **設計判断**: 補助項目・金物手間は部材の積み上げでないため `traceable=false` で明示（辿れないものを辿れるように見せない）。
  壊れた bbox は保存せず None（誤位置の赤枠は検算する人間を逆に欺く）
- **同時修正**: 実績照合が素の axios 直呼びで 401 自動リフレッシュを迂回していた（作業中に強制ログアウトの原因）→ 共有クライアントへ統一
- **検証**: backend **395 passed / 0 failed**（新規20件）・frontend tsc 新規エラー0・実機E2E全緑（内訳書行→ハイライト→絞込／照合モーダルの枠位置／console 0）
- ~~**残る既知事項**: 素の `fetch` 直呼びが admin/settings/invite など約30箇所に残存~~ ✅ 2026-07-31（同日続き）で一掃済み

### 🟢 2026-07-29 残作業一括完遂 ※残=翔さん側6件＋明示見送り（REPORT.md「2026-07-29」参照）

2-4 表Excel級・2-5 作図・2-6 マニュアル改訂・3-1 実績照合±3%・3-4 提出版凍結・4-3 法定福利費・4-4 性能実測(1000部材=積算4秒)。backend 375 passed。

### 🟢 2026-07-28 (7) フェーズ2-3 完了（計測モード実装・Undo DB同期）

詳細=REPORT.md「同日続き7」。推奨QA: 寸法変更→Ctrl+Z→内訳書で戻り確認／計測で柱600角の実測。

### 🟢 2026-07-28 (6) フェーズ2 前半（公開前セキュリティ完・選択UX完）

/uploads 全閉鎖・招待URL Origin化・Cookie実スキーム判定・選択の置換化＋再構築/ズーム暴発の根治。詳細=REPORT.md「同日続き6」。

### 🟢 2026-07-28 (5) フェーズ1 完遂（全6項目）

1-3 大容量PDF（図面保管・drawing_id参照・頁サムネイル）＋1-5 単価マスタ（管理画面💴タブ→内訳書自動記入）完了。
空フットプリント押し出しの潜伏バグも根治。backend 371 passed。詳細=REPORT.md「同日続き5」。

### 🟢 2026-07-28 (4) フェーズ1-2 完遂: AI 2段階読み取り（本丸）

断面リスト→符号表→伏図引当が実Geminiで一気通貫実証済み（詳細=REPORT.md「同日続き4」）。backend 365 passed。

### 🟢 2026-07-28 (3) フェーズ1前半完了（1-1 階の追加複製・1-6 通り芯X1/Y1・1-4 再取込安全化）

詳細=REPORT.md「2026-07-28（同日続き3）」。backend 355 passed。ヒアリング票追補6問（PDF済）。

### 🟢 2026-07-28 (2) フェーズ0「数字の信頼」完遂

100点ロードマップ（`~/.claude/plans/formwork-cad-100ten.md`）のフェーズ0全9項目＋敵対レビュー検出5件を実装・実測検証。
**公開方針の翔さん決定: ngrok（翔さんPC経由）で確定・VPSデプロイなし**（プランのフェーズ2-1差し替え済み）。

- **0-1 承認の数量ジャンプ根治**: 承認前に採用値(B)を formwork_area へ確定コピー。実測=承認前後・内訳書とも130.12不変・コア10部材同期・revoke→recalcで原状復帰
- **0-2 積算実行一本化**: Sidebar 独自経路（書込A欠落・SSE localhost:8000直結）を /calculation/recalc + ポーリングへ統一
- **0-3 明細=合計の構造保証**: 明細行に adopted_area/area_source 新設。実測=明細合計130.12=総合計130.12
- **0-4 AI取込の即死3点**: float(None)ガード(_num)・確信度省略=0.5(要レビュー側)・429指数リトライ(15/30/60s・to_thread化)
- **0-5 解析の完了/失敗通知**: BackgroundTask を task_db_id で特定・extracted_count/warning 格納・パネルはポーリングで実数表示
- **0-6 ND GIST**: migration `20260728_nd_gist`。EXPLAIN 実測で &&& が Index Scan
- **0-7 日次バックアップ**: scripts/db_backup.sh＋cron（@reboot＋12:00・14世代）稼働開始
- **0-8 復元の蘇生**: FK依存順削除（親子解除→members→grids→floors）＋親子リンク往復。実機復元 1階15部材成功
- **0-9 補助項目単位是正**: 目地棒・止水板= m・延長母数（長手=max(w,d)）。実測=目地棒6.4m
- **敵対レビュー(11エージェント)確定5件も同時修正**: 延長のY方向部材対応／取込失敗時のPENDING永久残留→FAILED終端＋tmp一意化＋finally回収／パネル✕の野良ポーリング防止／素fetchの401リフレッシュ迂回→axios統一／soft_time_limit 300→600
- **検証**: backend **342 passed / 0 failed**（+13件新設）・実機スモーク全緑
- **残る翔さん側アクション**: Gemini API 有料設定（手順案内済み）→ 完了連絡後に私が有償扱いを実測確認

### 🟢 2026-07-28 (1) Gemini 実キー組み込み完了（AI Vision 実戦化）

- **実キー登録済み**: 翔さん提供の新形式キー（AQ. 始まり）を管理画面AI設定API経由で
  組織 `0d78d371…`（demo の組織）に Fernet 暗号化・DB保存。疎通テスト success 実測
- **潜伏バグ3件を連鎖発見・根治**（詳細 REPORT.md）:
  ① 形式検証が AIza のみで新形式を400で弾く → 両形式受理
  ② `google-generativeai` 0.3.2 が `response_schema` 未対応で実モード抽出が構造的死亡 → 0.8.6
  ③ `gemini-2.0-flash` は新規キーで quota 0・2.5系は新規提供終了 → `gemini-flash-latest` エイリアス化
- **一気通貫実証**: 合成図面から COL/WAL を寸法・confidence 付きで正抽出（実 Gemini 呼び出し）
- **検証**: backend 329 passed / 0 failed（回帰テスト1件新設・再ビルド後イメージで再実測）・
  顧客向け資料3点を新形式表記に更新（HTML+PDF再生成）
- **ログイン注意**: `admin@example.com` は 2026-06-11 無効化済み。**demo@example.com / password を使う**
  （CLAUDE.md/HANDOFF の旧記載は本セッションで是正済み）
- **次アクション（翔さん判断待ち）**: UACJ 実図面での検証は、無料枠の「入力データが AI 品質改善に
  使われ得る」規約があるため、檀社長の機密図面を送る運用ルール（有料枠切替含む）を決めてから実施

### 🟢 2026-07-17 檀社長向け操作マニュアル＆APIキー管理の確定

- **操作マニュアル完成**: `docs/customer-materials/operation-manual.html` / `.pdf`
  （ログイン→APIキー登録→現場作成→図面取込→AI検査官→積算→内訳書。全ボタン文言を実裏取り）。
  footer の担当者名・連絡先・システムURLは空欄＝試用開始時に記入
- **発見**: 2026-06-12 セッションの組織別 Gemini APIキー管理（admin ai-config／
  settings_service／crypto／migration `20260612_org_settings`／admin UI 🤖AIタブ）が
  **未コミットで残置**されていた → 本セッションで検証しコミット確定
- **導線新設**: 現場一覧ヘッダーに owner/admin 限定「⚙️ 管理画面」リンク
  （従来 /admin はURL直打ちのみ＝マニュアル手順が成立しなかった）
- **検証**: backend 328 passed / 0 failed・AI設定API往復実測（保存→マスク→疎通→削除）・
  Playwright 実機ウォークスルー全緑・内訳書DL 200/xlsx・視覚検証2巡 major 0
- **次アクション**: 翔さんが実キーを管理画面🤖AIタブから登録（約2分・別紙ガイド）→
  UACJ実図面で AI 読み取り検証（下記残課題2）

### 🟢 2026-06-12 未明 残課題3本一括（A式精度・セキュリティ第2弾・パイプライン整理）※次回はここから

翔さん指示「（残課題2・3・4を）全部進めて下さい」を受け、3ワークストリームを実装→
敵対レビュー（3観点並列→指摘の敵対検証）で確定した major 4件もその場で修正。
コミット: `66040a1`(A式精度) `140a186`(セキュリティ第2弾) `c15a541`(パイプライン正典化)。
**全詳細は REPORT.md「2026-06-12 残課題3本一括」**。

**達成（すべて実測検証済み）:**
- **A式精度改善**: 柱-梁の旧OR判定（遠隔梁も控除）→両軸AABB判定・通し梁2面・
  1接続部1.0㎡閾値／梁-スラブの旧「最初のスラブを無条件両側控除」→実接触判定・
  端部梁は片側のみ／スラブ開口控除を A/B 両系統に新設（0.5㎡閾値・底面1面）。
  seed実機: GIR-X 9.80・GIR-Y 6.20（手計算一致）・**採用値合計130.12不変**＝SSoT非影響
- **セキュリティ第2弾**: レートリミッタ復活（SlowAPIMiddleware未登録が根因・
  login 10/min・XFF対応キー）／リフレッシュトークン修理（旧実装はCookie未読取で
  構造的に死亡→Cookie読取＋ローテーション＋logout失効＋フロント401自動リフレッシュ）／
  admin users/stats 組織スコープ化／ai-agent preview/execute/restore に組織スコープ＋
  役割チェック（viewer遮断）＋ロック部材409＋snapshot falsy 0.0バグ修正
- **解析パイプライン正典化**: 3本併存→2本（DXF＋AI取込）。正典AI取込のPDF対応を修理
  （旧実装はPDF生バイトをimage/pngとしてGemini送信＝構造的に壊れていた）。
  DrawingPreprocessService新設＝実体MIME判定＋指定ページのみPNG化（202頁級対応）・
  `/import/ai/inspect`＋ページ選択UI。プロトタイプ経路（/api/analysis・agents/全体・
  孤児サービス7本・AnalysisModal=開くトリガーなしの到達不能UI）を55+ファイル削除

**検証**: backend **316 passed / 0 failed**（基準276−削除5＋新規45）/ tsc src 0 /
next build 成功 / 実機スモーク全緑（refresh ローテーション・採用値130.12・
inspect 3頁PDF・ブルートフォース429遮断）

**残課題（更新後・優先順）:**
1. **檀社長ヒアリング事項**（変わらず最優先・翔さん側）: 補助項目5種の実算出規則／階段パラメータ／スラブ小口
2. ~~AI Vision実戦化~~ ✅キー登録・SDK/モデル修理・合成図面実証まで完了（2026-07-28）。
   残=UACJ実図面での検証（機密図面の送信運用ルールを檀社長と決めてから・翔さん判断）
3. A式の更なる精度（柱-梁・梁-スラブ・スラブ開口は完了。残=壁-柱/壁-梁接触のA式控除等）
4. ~~セキュリティ第2弾~~ ✅完了（残: レートリミッタは単一uvicornプロセス前提・
   refresh同時多タブ競合は単一タブ運用前提の割り切り＝多人数SaaS化時に再設計）
5. UX: 計測モード未実装・Undo のDB同期・積算実行2系統の統一（変わらず）
6. 死蔵判断（翔さん）: subscriptions/quota・Rebar一式・operation_log undo 半実装
7. docs: SYSTEM_OVERVIEW/README陳腐化（~~檀社長向け操作マニュアル~~ ✅2026-07-17完成）
8. dev運用: uvicorn --reload なし。コード変更ごとに **`docker compose -f docker-compose.dev.yml restart backend celery-worker`**
   （⚠ **celery-worker の再起動を忘れると、取込・頁分類・積算は旧コードで動き続ける**。
   `./backend:/app` はマウントされていてもワーカープロセスは起動時に import 済み。
   pytest は backend コンテナで直接 import するため**テストは通るのに実運用だけ旧挙動**という
   最も気づきにくい形になる。2026-07-31 に実際に嵌った）

### 🟢 2026-06-11 全面改修（監査9観点→第2段完遂・契約数量SSoT統合）

翔さん指示「現状確認→足りない物を追加・要らない物は破壊→完璧に仕上げる」を受け、
9観点の並列監査（約50件のP0-P2検出）→3波の改修を実施。**全詳細は REPORT.md の
「2026-06-11 全面改修セッション」**。コミット: `62f64e4`(計算コア) `31f6a28`(HITL/UI) `24f4422`(SSE/SSoT/セキュリティ) ほか。

**達成（すべて実測検証済み）:**
- **第2段=積算基準補正層 v5.0 完成**: 面単位の実接触面積(SFCGAL)×閾値判定（接続部1.0㎡以下
  控除なし・壁小開口0.5㎡以下控除なし・部材単位JIS丸め）。旧v4.0の接触判定は一度も発火しない
  構造（点vs中空シェル）だったことを特定し全面再設計。seed手計算と完全一致
  （COL6.84/GIR11.27/WAL29.70/SLB28.85=梁間内法の幾何導出）
- **pos_z=中心規約に全アプリ統一**（B側ソリッド生成が底面扱いで全部材h/2浮いていた根本バグ）
- **契約数量のSSoT統合**: 画面・部材行・社内Excel内訳書・監査PDF・サマリが同一の採用値
  （ロック=人間確定値/コア=幾何補正済/特殊・形状特異=積算式）。seed実測で全経路 **130.12㎡ 一致**。
  内訳書の特殊型枠二重計上（既存バグ）も解消
- **積算実行の統合パイプライン化**: 1ボタンでB幾何→A積算式が併走（特殊型枠も常に最新化）。
  SSE complete不達（identity map停滞）根治・実測で complete 受信・watchdogフォールバック付き
- **人間修正ループの修理**: 片道ロック解除・phantom値・EVE/HRW/特殊7種のAPI開通・
  確認済みボタン配線・AI検査官の完了到達・スナップショット完全往復（軸バグ・業務データ消失解消）・
  内訳書出力ボタン新設（旧:UI到達不能）・部材追加ボタン新設
- **2D CAD**: 頂点編集の座標破壊(+10m/-10m)根治・ドラッグ移動の永続化実装・autoFit復活
  （通り芯±50000pxの汚染除去・実機Zoom 10%→91%）・偽の変形/回転ハンドル無効化
- **セキュリティ**: 無認証エンドポイント閉鎖（audit/spatial_calc×5/analysis confirm撤去/
  neuro撤去）・audit のprefix二重404是正・デバッグFileHandler撤去・BackgroundTask相互汚染是正・
  取込の確定部材保護・DXF型名正典化＋pos中心化・migration `20260611_bool_defaults`(NULL根治)
- **破壊（翔さん許可・git履歴に証跡）**: v1計算サービス/非SAFEクエリ/Reviveパネル(発動不能+破壊的)/
  Ghost Creationデッドボタン/AddMemberTool/neuro/旧保存ボタン/Antigravity名

**検証**: backend **276 passed** / tsc アプリコード0 / 本番ビルド成功 / スモーク全緑
（login→一覧→エディタ→積算→SSE complete→内訳書DL→監査API）/ 実機スクショで2D描画・全UI反映確認

**残課題（次回・優先順）:**
1. **檀社長ヒアリング事項**: 補助項目5種の実算出規則（目地棒・止水板は延長mが実務・現状㎡で
   暫定係数1.0のまま）／階段(STR)の蹴上げ・側板パラメータ／スラブ小口（幾何では実在・慣行確認）
2. **AI Vision実戦化**: GEMINI_API_KEY未設定で実図面検証ゼロ・PDF分割未実装（202頁級不可）・
   解析パイプライン3本併存の整理（監査 import-pipeline 観点参照）
3. A式の精度改善（柱-梁接触のOR条件・梁-スラブ隣接判定なし。ハイブリッドでコア値には非影響だが
   A参考値・フォールバック値の正確性）／スラブ開口控除（A/B双方未実装）
4. セキュリティ第2弾: レートリミッタ死に・リフレッシュトークン・admin組織横断・ai_agent restore
5. UX: 計測モード未実装（ボタンのみ）・Undo のDB同期・2Dキャンバス作図・スナップ強化・
   積算実行2系統（header/Sidebar）の統一
6. 死蔵判断（翔さん）: subscriptions/quota・Rebar一式・operation_log undo 半実装
7. docs: SYSTEM_OVERVIEW/README陳腐化・旧PoC文書8本のアーカイブ・檀社長向け操作マニュアル
8. dev運用: uvicorn --reload なし。コード変更ごとに **`docker compose -f docker-compose.dev.yml restart backend celery-worker`**
   （⚠ **celery-worker の再起動を忘れると、取込・頁分類・積算は旧コードで動き続ける**。
   `./backend:/app` はマウントされていてもワーカープロセスは起動時に import 済み。
   pytest は backend コンテナで直接 import するため**テストは通るのに実運用だけ旧挙動**という
   最も気づきにくい形になる。2026-07-31 に実際に嵌った）

### ✅ 2026-06-11 SSoT 第1段（ハイブリッド合算）完了（経緯）

5/17 確定ロードマップの第1段を完了。詳細は `REPORT.md` の「2026-06-11 ⭐LATEST⭐」セクション。

- ✅ **seed DB 修復済**: 壁W1 net=28.8（破綻値 -37.35 から復旧）・書込A total=120.09・過剰控除なし
- ✅ **読込CASE合算実装済**（`calculation_service.py`）: ロック=`formwork_area`(人間確定値) ／ 特殊7型=`formwork_area`(書込A・`SPECIAL_TYPES`正典定数) ／ コア=`COALESCE(formwork_area_sfcgal, formwork_area, 0.0)`(書込B優先・未計算時フォールバック)
- ✅ **回帰**: test_calculation.py 3件復活 pass・フルスイート **271 passed / 0 failed**・HTTP実機で seed total=132.57（コア書込B 124.14＋特殊書込A 8.43）一致
- ✅ Blast Radius 検証済: 社内Excel内訳書(MVQ-3)は EstimationService(書込A)直結で非影響＝檀社長フォーマット不変
- ⚠ **既知の中間状態（意図的）**: 画面合計(132.57)と社内内訳書合計(120.09)は第2段適用まで乖離する（ロードマップどおり）
- ⚠ **翔さん判断待ち**: `backend/_verify_seed_recalc.py` / `_verify_wall_overlap.py`（git管理外・一時検証用）の削除。recalc 側は「API=書込A一致」前提が第1段で陳腐化＝残すと罠 → 削除推奨
- **次アクション**: 第2段＝積算基準補正層（控除閾値1.0/0.5㎡・丸め）を書込B出力に適用する設計 → 第3段=MVQ-2（春日井実内訳書±3%照合）
- 環境メモ: ログインは `demo@example.com` / `password`（admin@example.com は無効化済み）

### ✅ 2026-05-17 SSoT 根本調査・ディープリサーチ完了（第1段は 6/11 完了済・以下は経緯）

> **本筋は別。最優先＝5/18 PetAir CRM MTG（別案件）。** これは formwork-cad の「計算精度の根幹」調査。着手時は圧縮会話を信用せず以下の一次情報から復元すること（Architect OS §1）:
> 1. `REPORT.md` の「2026-05-17 ⭐LATEST⭐」セクション（根本原因・実測値・出典・教訓の詳細）
> 2. `git diff`（未コミット 3ファイル: calculation_service.py / estimation_service.py / spatial_queries.py）
> 3. `engineering/debug-log/2026-05-14-formwork-cad-seed-calc-divergence.md`（前回の起点）
> 4. 国検証PDF: https://www.mlit.go.jp/jutakukentiku/build/content/001586847.pdf ／ 積算基準: https://www.mlit.go.jp/common/001178206.pdf

**確定した根本原因**: 型枠面積が二重実装（書込A=`formwork_area`/積算式/特殊型枠含む ／ 書込B=`formwork_area_sfcgal`/SFCGAL幾何重なり除去/特殊NULL/非同期Celery）。読込API standard（`calculation_service.py:53`）が書込Bを集計し内訳書(書込A)と不一致。seed実測 書込A=120.09 / 書込B=124.14。`_calc_wall` は柱・梁接触を控除せず積算基準違反。

**ディープリサーチ結論（出典付き・REPORT詳細）**: 幾何単独(案B)も積算式単独(書込A)も不適。国の実証＝「**①3D幾何で形状・重なり取得 → ②積算基準補正層（控除閾値1.0/0.5㎡・丸め・特殊型枠）適用 → 契約数量**」の単一統合パイプラインが正解。現状の書込A/B二重実装は本来これに統合すべき。

**段階ロードマップ**: 第1段=ハイブリッド合算（コア=書込B / 特殊=書込A）+P1ロック不可侵+seed修復 ／ 第2段=積算基準補正層 ／ 第3段=MVQ-2（春日井実内訳書照合）。

**未コミット実装**: P1（is_lockedガード=人間確定値を再計算/SFCGALが上書きしない・両経路）+ P3（暫定単純切替・第1段でCASE合算へ再設計要）+ D1（ロック部材サマリ旧値）。`_calc_wall` 寸法近似控除は seed破綻(壁net=-37.35)で **revert済**。

**⚠ seed DB 修復が必要**: `_verify_seed_recalc.py` 実行で seed(`00000000-0000-4000-a000-000000000001`) の `formwork_area` が破綻値（壁W1 net=-37.35）で更新済。修復手順＝`_calc_wall` revert 済の現コードのまま `docker compose -f docker-compose.dev.yml exec -T backend python _verify_seed_recalc.py` を再実行する（同スクリプトは内部で `EstimationService.calculate_project(seed)` を呼び DB を再書込みするため、revert 済ロジックで積算式値＝壁≒28.80・total≒120.09相当に戻る。seed にロック部材は無いため P1/D1 の影響なし）。検証用一時スクリプト `backend/_verify_wall_overlap.py` `backend/_verify_seed_recalc.py` は git管理外・修復後に削除判断。

**次アクション（本筋PetAir優先のため後回し可・着手時）**: ①seed修復 ②第1段=読込CASE合算の設計詳細化（特殊7型=formwork_area / コア=formwork_area_sfcgal）③P1/D1 の回帰テスト（test_calculation.py 3件は書込B検証＝第1段で復活pass見込み）④Docker は db/backend/redis/ngrok 稼働中・celery-worker は未起動（書込B非同期実行に要起動）。

### 🟢 Sprint 1B 実装完了（2026-05-14・S1-6 MVQ E2E 検証待ち）

| タスク | 状態 | 備考 |
|---|---|---|
| **S1-1: AI Vision 確信度レビュー UI** | ✅ 完了 | `7c7e1ec` |
| **S1-3: 計算エラー理由表示 + 修正ガイダンス** | ✅ 完了 | 寸法バリデーション + WarningList + try-except |
| **S1-C: 特殊型枠7種の計算追加** | ✅ 完了 | MIZ/KMB/JTK/YDS/LAS/UCH/SUC |
| **S1-D: 補助項目5種の自動算出** | ✅ 完了 | 運搬費/補修費/打継目地棒/誘発目地棒/止水板 |
| **S1-E: 打込み金物手間の数量集計** | ✅ 完了 | Project.settings JSONB + UI入力 |
| **S1-2: 一括修正・フィルタ機能** | ✅ 完了 | BulkEditModal + 型枠区分フィルタ |
| **S1-5: 開口部 2D/3D 描画** | ✅ 完了 | FabricCanvas(赤破線) + ThreeCanvas(赤半透明Box) |
| **S1-4: DXF 実証テスト + 進捗 UI** | ✅ 完了 | 15テスト PASS + ezdxf.recover → ezdxf.read バグ修正 |
| S1-6: MVQ E2E 検証 | ⏳ 次タスク | UACJ意匠図で実行・コード変更なし |
| S1-7: HANDOFF + デモ準備 | ⏳ 残り | git tag + デモシナリオ |

**テスト結果**: 180 passed, 0 failed（ERROR 34件は既存の asyncpg DB接続問題で無関係）

#### Sprint 1B で実装したもの（2026-05-14 一括実装）

**バックエンド新規ファイル:**
- `backend/src/services/formwork_result.py` — FormworkResult dataclass（循環import回避）
- `backend/src/services/special_formwork_service.py` — 特殊型枠7種計算エンジン
- `backend/src/services/auxiliary_items_service.py` — 補助項目5種自動算出
- `backend/tests/test_estimation_errors.py` — S1-3 バリデーションテスト (8件)
- `backend/tests/test_special_formwork.py` — S1-C 特殊型枠テスト (9件)
- `backend/tests/test_auxiliary_items.py` — S1-D 補助項目テスト (7件)
- `backend/tests/test_embedded_hardware.py` — S1-E 金物手間テスト (4件)
- `backend/tests/test_dxf_import.py` — S1-4 DXFインポートテスト (15件)
- `backend/tests/fixtures/test_simple.dxf` — テスト用DXFフィクスチャ

**フロントエンド新規ファイル:**
- `frontend/src/components/spreadsheet/BulkEditModal.tsx` — 一括編集モーダル
- `frontend/src/components/properties/EmbeddedHardwareSection.tsx` — 金物手間入力UI

**バックエンド変更ファイル:**
- `estimation_service.py` — 寸法バリデーション + 特殊型枠分岐 + summary に special_formwork/auxiliary_items/embedded_hardware 追加
- `internal_breakdown_export_service.py` — Excel に特殊型枠/補助項目/金物手間の3セクション追加
- `import_service.py` — ezdxf.recover.read → ezdxf.read 修正（既存バグ修正）
- `api/projects.py` — PUT endpoint追加 + ProjectResponse に settings/review_reason

**フロントエンド変更ファイル:**
- `SpreadsheetPanel.tsx` — BulkEditModal統合 + formwork_type/location_type フィルタ
- `WarningList.tsx` — 計算エラーカテゴリ追加
- `PropertyPanel.tsx` — EmbeddedHardwareSection統合
- `FabricCanvas.tsx` — 開口部描画（赤破線）
- `ThreeCanvas.tsx` — 開口部描画（赤半透明Box）
- `services/api.ts` — projectsApi.update 追加

**Excel出力セクション順序（承認済み）:**
コア型枠 → 特殊型枠 → 補助項目 → 金物手間 → 合計

#### 副次成果: DXF インポートバグ修正

`import_service.py` が `ezdxf.recover.read()` を呼んでいたが、ezdxf 1.1.4 には `recover` モジュールが存在せず、DXFインポートが常に失敗していた。`ezdxf.read()` に修正し、テストフィクスチャで E2E パスを検証済み。

---

### ✅ Sprint 1A 4/4 完了（2026-05-12 → 2026-05-13 連続セッション）

**frontend / backend 一気通貫で「檀社長社内フォーマット出力」MVP が動作**。

| タスク | 状態 | コミット |
|---|---|---|
| S1-A: 型枠区分のデータモデル追加（FormworkType + LocationType + Member カラム + migration）| ✅ 完了 | `0ff9896` |
| S1-B: estimation_service の by_classification 追加（多次元集計）| ✅ 完了 | `6265ddc` |
| S1-F: 社内 Excel 内訳書フォーマット出力（InternalBreakdownExportService）| ✅ 完了 | `a3c438c` |
| **S1-G: 部材ごとに型枠区分を設定する UI（PropertyPanel + SpreadsheetPanel）** | ✅ 完了 | （2026-05-13） |
| **S1-F バグ修正（route 順序 + 日本語ファイル名 URL エンコード）** | ✅ 完了 | （2026-05-13） |

#### S1-G で実装したもの（2026-05-13）

- `frontend/src/store/useProjectStore.ts`: `FormworkType` / `LocationType` 型 export + `Member` interface に追加
- `frontend/src/components/properties/ClassificationSection.tsx`: 新規セクション（select 2 つ・既存 SafetySection / DimensionSection と同パターン）
- `frontend/src/components/PropertyPanel.tsx`: SafetySection と StairSection の間に ClassificationSection を差し込み
- `frontend/src/components/SpreadsheetPanel.tsx`: 「仕上げ」「部位」列を新規追加（cell 内 select・既存 type 列と同パターン・グループ化モードで一括編集対応）

#### S1-F バグ修正の経緯（2026-05-13）

S1-G の API レベル動作確認（curl で `/export/internal-breakdown` を叩く）の過程で 2 件のバグを発見・修正：

1. **ルーター順序バグ**: `/projects/{id}/export/{format}` (catch-all) が `internal-breakdown` / `calculation-report` より先に登録されていて、後続ルートが `{format}` 引数として吸収されていた（`400 Bad Request: "無効なフォーマット"` が返る状態）
   - 修正: catch-all ルートを `backend/src/api/export.py` の末尾に移動し、コメントで「具体ルート → catch-all の順」を明示
   - 副次効果: `/export/calculation-report` (S0 以前から存在) と `/export/mlit/{report_type}` のうち単一セグメントの mlit パターンも同様に救済

2. **日本語ファイル名 URL エンコード漏れ**: RFC 5987 の `Content-Disposition: filename*=UTF-8''<urlencoded>` で URL エンコード必須なのに、生 UTF-8 文字列をヘッダに乗せて `latin-1 codec can't encode` 500 を返していた
   - 修正: `urllib.parse.quote(filename)` を `internal-breakdown` と `mlit/{report_type}` の両方に適用

#### 達成できたこと（累積）

1. `formwork_type` (NORMAL/EXPOSED) と `location_type` (FOUNDATION/ABOVE_GROUND/EQUIPMENT_FOUNDATION) を Member モデル + frontend Member 型に追加
2. `EstimationService.calculate_project()` の summary に `by_classification` を追加（6 区分の多次元集計）
3. **PropertyPanel + SpreadsheetPanel の両方から型枠区分を編集可能**（グループ化モードで一括編集も動作）
4. `GET /api/projects/{id}/export/internal-breakdown` で内訳書 Excel ダウンロード可能（ルーター順序 + URL エンコードを修正済み）
5. 既存計算機能を一切壊していない（test_estimation_service.py の 7 テスト全 PASS）
6. Python 単体テスト合計 59 PASSED（S1-A 15 / S1-B 20 / S1-F 10 / 既存 14）
7. **実機検証完了**: PUT で柱を打放×基礎・梁を打放×設備基礎に変更 → 内訳書 Excel に 3 区分（打放×設備基礎 8.75 / 打放×基礎 6.84 / 普通×地上 96.07・合計 111.66 m² = 手計算と一致）が反映

#### 次のエントリーポイント（次セッション）

**Sprint 1B 着手**（Sprint 1A 完成済み・MVQ クリティカルパス継続）。

1. 翔さんへ「Sprint 1B 着手しますか」確認
2. 優先タスクの判断: S1-C（特殊型枠の計算追加）/ S1-D（補助項目）/ S1-E（打込み金物手間）/ S1-1〜S1-7（UI 改善・E2E・デモ準備）
3. **推奨開始順序（私案）**: S1-1（G1 確信度レビュー UI）→ S1-3（G4 計算エラー理由表示）→ S1-6（MVQ E2E 検証）。理由: 檀社長デモ前に「ユーザーがエラーに気づける UI」を優先したい

#### Sprint 1B（Sprint 1A 完了後）

特殊型枠（溝・釜場・人通孔・床段差・ラス型枠 等）+ 補助項目（運搬費・補修費・打継目地棒 等）+ 打込み金物手間 + UI 改善（G1〜G5）+ 開口描画 + DXF 進捗 UI + MVQ E2E 検証。

---

### ✅ Sprint 0 完了（2026-05-12）

土台整理が完了。`git status` クリーン・Docker 起動 OK・README/AGENTS/docs 実態反映済み。

#### Sprint 0 で実施した内容（15 コミット）

| # | コミット | 内容 |
|---|---|---|
| 1 | `8a258ad` | chore(db): subscriptions/quota マイグレーション + quota_service 追加 |
| 2 | `2f0dc84` | feat(backend): JIS 丸め utility + 計算定数 constants 分離 |
| 3 | `5e59653` | refactor(backend): operation_log を独立サービス化 |
| 4 | `080e871` | fix(error-handling): エラーハンドリング統一基盤 + ErrorModal |
| 5 | `2620d70` | refactor(backend): models/session/main + API ハンドラ整理 |
| 6 | `c967587` | refactor(backend): spatial_calculation / ai_agent サービス整理 |
| 7 | `7c91e77` | test(backend): estimation_service / integration テスト追加 |
| 8 | `f0dc8f5` | chore(scripts): seed_and_calculate.py 微調整 |
| 9 | `b7102ad` | refactor(frontend): FabricCanvas を hooks/constants で分割 |
| 10 | `ea4b4be` | refactor(frontend): SpreadsheetPanel をコンポーネント分割 |
| 11 | `cf74319` | refactor(frontend): ProjectPage を hooks 抽出 + 関連 UI 整理 |
| 12 | `6332bec` | feat(frontend-pages): privacy / terms ページ追加 |
| 13 | `a730cca` | chore(ci/deps): GitHub Actions CI + Docker 環境変数 + httpx 0.28.1 統一 |
| 14 | `646f56d` | docs: CLAUDE.md / REPORT.md / Gemini API ガイド追加 |
| 15 | `d8dfd55` | chore(layout): ルート PoC src/ + 補助スクリプト 43 件を _archive 退避 |
| 16 | `389e71c` | docs(layout): README / AGENTS 実態反映 + docs/0X archive + SYSTEM_OVERVIEW 新規作成 |

#### 副次的な退避（git 管理外・物理移動のみ）
- `ai-quantity-takeoff/`（root 所有 32K 残骸）→ `~/Projects/_archive/formwork-cad-legacy-2026-05/ai-quantity-takeoff-root-residual-2026-05-12/`
- `src/`（ルート PoC 496K）→ `~/Projects/_archive/.../src-root-poc-2026-05-12/`
- ルート散在 *.py 43 件 → `~/Projects/_archive/.../root-scripts/`

---

## ✅ 過去フェーズ完了済み（変わらず）

### Phase 1（手計算照合）★合格★

最小構成（1 スパン × 1 スパン × 1 階）で手計算と完全一致確認済み。

#### 検証済み積算ルール
- 柱: 周長 × 高さ。梁取付部 1.0 m² 以下は控除しない
- 梁: (底面 + 側面 × 2) × スパン。スラブ接続部は控除
- 壁: 両面 × 面積。開口 0.5 m² 以下は控除しない
- スラブ: 底面のみ

### Phase 2（3D Box 統一）★合格★（コミット bed1a51）

- WKT ExtrudeGeometry を廃止し、BoxGeometry + worldToThree に統一
- InstancedMesh（BoxMembers）+ Individual Mesh（ComplexMembers）のハイブリッド構成
- 部材同士が貫通しない 3D 表示を実機検証済み

### 中期対応 13 件の進捗

| 状態 | 件数 | 項目番号 |
|---|---|---|
| ✅ 完了 | 4 | 1, 2, 3, 10 |
| 🟢 実質完了 | 1 | 13 |
| 🟡 部分実装 | 8 | 4, 5, 6, 7, 8, 9, 11, 12 |

→ 部分実装 8 件は Sprint 1 / 2 でクローズ予定。

---

## 🔵 Sprint 1（v2 改訂・MVQ クリティカルパス）

### v2 改訂理由（2026-05-12）

檀社長提供の実図面 6 ファイル（UACJ 意匠図 202 ページ + 構造図 + 内訳書 + 春日井製菓 X6 案 + バインダー1 + 内訳書）の **中身を読み取った結果**、現状の `estimation_service.py` では檀社長社内フォーマットを満たせないことが判明。Plan を v2 に改訂。

### 実図面読み取り結果のサマリ

| 現場 | 内訳書 | 意味 |
|---|---|---|
| **UACJ 名古屋製造所 社有寮**（9 階建 RC・意匠図 202 ページ）| 基礎躯体は拾い済み・**地上躯体は未拾い** | **檀社長の作業ターゲット** |
| **春日井製菓 扶桑工場**（鉄骨 3 階建）| **全項目詳細に拾い済み**（合計 8,435.6 m²）| **完成サンプル**（こういう粒度で出力したい）|

### 目的（v2）

**「檀社長の UACJ 案件で、地上躯体の型枠数量を AI で拾い、社内 Excel 内訳書フォーマットで春日井製菓レベルの粒度で出力できる」状態を 2026-07 上旬までに届ける**。

### MVQ v2 完了条件

- **MVQ-1**: UACJ 意匠図（202 ページ）から AI で部材検出・確信度レビューで 60 分以内に修正完了
- **MVQ-2**: 「型枠区分（普通/打放）× 部位（基礎/地上/設備）× 部材型」の多次元集計が出る・精度 ±3% 以内
- **MVQ-3**: **社内 Excel 内訳書フォーマット**（春日井製菓の粒度）で出力（MLIT 様式は副次）
- **MVQ-4**: Audit 根拠を PDF 添付
- **MVQ-5**: 既存 Excel フローと並行運用しても、二重入力にならない

### Sprint 1A タスクリスト（型枠区分・社内フォーマット基盤）

| # | 内容 | 関連実装 |
|---|---|---|
| **S1-A** | **型枠区分の概念をデータモデルに追加**（普通/打放 + 基礎/地上/設備基礎）| `backend/src/db/models.py` + alembic migration |
| **S1-B** | **estimation_service 拡張: 型枠区分別の集計**（既存 8 部材型 × 仕上げ × 部位）| `backend/src/services/estimation_service.py` |
| **S1-F** | **檀社長社内フォーマットの Excel 出力**（UACJ・春日井サンプル参考）| 新規 `internal_breakdown_export_service.py` |
| **S1-G** | **入力 UI: 部材ごとに「型枠区分」を設定できる** | `PropertyPanel.tsx` / `SpreadsheetPanel.tsx` |

### Sprint 1B タスクリスト（特殊型枠・補助項目・UI 改善）

| # | 内容 | 関連実装 |
|---|---|---|
| **S1-C** | **特殊型枠の計算追加**（溝型枠 / 釜場型枠 / 人通孔型枠 / 床段差型枠 / ラス型枠 / 打継止め / スラブ打継）| 新規 `special_formwork_service.py` |
| **S1-D** | **補助項目の自動算出**（運搬費 / 躯体補修費 / 打継目地棒 / 誘発目地棒 / 止水板）| `estimation_service.py` |
| **S1-E** | **打込み金物手間の数量集計**（タラップ / マンホール / 点検口）| 新規モデル or member 拡張 |
| **S1-1** | **G1 — AI Vision 確信度レビュー UI** | `AIVisionImportPanel.tsx` / `WarningList.tsx` |
| **S1-2** | **G3 — 一括修正・フィルタ機能** | `SpreadsheetPanel.tsx` |
| **S1-3** | **G4 — 計算エラー時の理由表示 + 修正ガイダンス** | `calculation.py` / `WarningList.tsx` |
| **S1-4** | **DXF パス実証テスト + 進捗 UI** | `import_pipeline_service.py` |
| **S1-5** | **開口部 2D/3D 描画** | `FabricCanvas.tsx` / `ThreeCanvas.tsx` / `OpeningEditor.tsx` |
| **S1-6** | **MVQ E2E 検証**（UACJ 意匠図で地上躯体を拾って社内フォーマット出力）| 全機能 |
| **S1-7** | **HANDOFF / REPORT 更新 + 檀社長向けデモ準備**（git tag `v0-mvq-2026-07`）| — |

### 檀社長社内フォーマットの型枠工事 積算項目（実図面から確定）

#### コア（部材別 × 部位別 × 仕上げ別）
- 普通型枠 × （基礎部 / 地上部 / 設備基礎）
- 打放型枠 × （基礎部 / 地上部 / 設備基礎）

#### 特殊型枠（細部位）
- 溝型枠（200×100 / 150×150 / W100×H50 / W250×H80 等）
- 釜場型枠（400×400×H400 / 600×600 / 900×900×H900）
- 人通孔型枠（φ600 L600 / L800）
- 床段差型枠 / デッキ床段差型枠（H150）
- ラス型枠

#### 打込み金物手間
- タラップ / マンホール / 床下点検口 / 人通口上部手掛け

#### 補助項目（コア型枠面積から自動算出）
- 運搬費 / 躯体補修費 / 柱・腰壁縁切り / 打継目地棒 / 誘発目地棒 / 止水板 / 打継止め型枠 / スラブ打継型枠 / ピット天井断熱材打込

### 実図面の保管場所

| ファイル | 場所 | サイズ |
|---|---|---|
| UACJ 意匠図 | backend container `/tmp/uacj-ishou.pdf`（要 cp で保存）| 129 MB / 202 ページ |
| UACJ 構造図 | ホスト `/mnt/c/Users/syou/OneDrive/画像/ドキュメント/260401構造図(積算用) 1.pdf` | 15 MB |
| UACJ 内訳書 | backend container `/tmp/uacj-katawaku.xls` | 80 KB |
| 春日井 X6 案図面 | ホスト `/mnt/c/Users/syou/OneDrive/画像/ドキュメント/01_X6案_概算用図面一式(建具修正).pdf` | 5 MB |
| 春日井 構造計算書 | ホスト `/mnt/c/Users/syou/OneDrive/画像/ドキュメント/バインダー1.pdf` | 11 MB |
| 春日井 内訳書 | backend container `/tmp/kasugai-katawaku.xlsx` | 31 KB |

**注**: backend container 内のファイルはコンテナ再起動で消えるため、`data/test-projects/` 配下にも保管予定（次セッション）。

### Dev-Step 進行ルール

- 各 S1-X 着手前に翔さんへ「これから着手します」報告
- 完了後に diff + 動作確認結果を提示 → 翔さん承認 → 次へ
- ブロッカー発生時は判断パッケージとして秘書室経由で翔さんへ

### Dev-Step 進行ルール

- 各 S1-X 着手前に翔さんへ「これから着手します」報告
- 完了後に diff + 動作確認結果を提示 → 翔さん承認 → 次へ
- ブロッカー発生時は判断パッケージとして秘書室経由で翔さんへ

---

## ✅ Sprint 2 完了（2026-05-14）

### 目的

14 部材型全対応 + 残ギャップ（G2/G5）+ 既存中期対応の残部を完了。**任意の案件を通せる状態**にする。

### タスクリスト

| # | 内容 | 状態 |
|---|---|---|
| S2-1〜S2-5 | RWL/PIT/DOM/EVE/HRW 5部材型の estimation 実装 | ✅ `ee86e92` |
| S2-6 | G2 — 座標系検証 UI (CoordinateDebugSection) | ✅ `ee86e92` |
| S2-7 | G5 — 再計算前マスタスナップショット自動保存 | ✅ `ee86e92` |
| S2-8 | effective_area / formwork_area 同期 | ✅ `ee86e92` |
| S2-9 | エラーハンドリング統一 | ⏸ 保留（既存基盤で動作問題なし） |
| S2-10 | git tag `v1.0-2026-07` | ✅ |

**テスト**: 189 passed, 0 failed
**全14部材型**: COL/GIR/BEM/WAL/SLB/FND/FGB/PAR/STR/RWL/PIT/DOM/EVE/HRW + 特殊7種(MIZ/KMB/JTK/YDS/LAS/UCH/SUC)

---

## 開発環境

- **URL**: http://localhost:3800/projects/00000000-0000-4000-a000-000000000001
- **Login**: `demo@example.com`（⚠ 2026-07-31 実測で `password` では 401＝パスワードが記載と食い違う。
  アカウント自体は有効・owner。正しいパスワードは翔さんのみ把握。`admin@example.com` / `test@example.com` は無効化済み）
- **Docker**: WSL ネイティブ docker-ce 29.4.3 + Compose v5.1.3
- **コンテナ**: db (5434) / backend (8800) / frontend (3800) / redis (6379) / celery-worker / ngrok (4041)
- **起動**: `docker compose -f docker-compose.dev.yml up -d`
- **計算エンジン**: `backend/src/services/estimation_service.py`
- **seed**: `backend/scripts/seed_and_calculate.py`

---

## 解決済みの技術課題（再発させないこと）

- ST_SnapToGrid PolyhedralSurface 非対応 → 削除済み
- ST_AsGeoJSON PolyhedralSurface 非対応 → ST_Dump+ST_Collect 変換
- 2D WKT パーサー POLYGON 形式不一致 → 正規表現で対応
- 3D elevation 二重加算 → 削除済み（pos_z が絶対座標）
- SplashScreen hydration → return `<div />` に変更
- BACKEND_URL 未設定 → docker-compose.dev.yml に追加
- tailwind/postcss config 欠落 → 新規作成済み
- WKT ExtrudeGeometry のバグ → BoxGeometry + worldToThree 統一で解消（Phase 2）
- estimation_service が calculation_reasons に INSERT していなかった → `OpeningProcessingService.log_calculation_reason` 統合で解消（項目 3）
- backend/celery-worker が NGROK_AUTHTOKEN 拒否で起動不能 → Settings に extra='ignore' 追加で解消
- `httpx==0.26.0` と `httpx==0.28.1` の二重指定で Docker build 失敗 → `httpx==0.28.1` に統一で解消（2026-05-12）
- `/export/{format}` catch-all が具体ルートを吸収して `/export/internal-breakdown` 等が 400 を返していた → 末尾移動 + コメントで「具体 → catch-all の順」明示で解消（2026-05-13）
- Excel ダウンロードの `Content-Disposition` ヘッダで日本語ファイル名を生 UTF-8 で乗せて 500 (`latin-1 codec can't encode`) → `urllib.parse.quote` で RFC 5987 URL エンコードして解消（2026-05-13）
- backend サーバープロセスが S1-A 等のコード変更後に再起動されていないと、`python -c` 直接実行は新コードでも HTTP 経路は古いコードで応答する → 開発中はコード変更ごとに `docker compose restart backend` を実行する（2026-05-13 発覚）

---

## ファイル配置の方針

| 場所 | 役割 |
|---|---|
| `backend/src/` | バックエンド本体（API / services / db / utils） |
| `backend/scripts/` | seed / 運用スクリプト（残すべきもの） |
| `backend/tests/` | テスト |
| `backend/alembic/` | DB マイグレーション |
| `frontend/src/` | フロントエンド本体 |
| `docs/` | ドキュメント（実態反映版）|
| `docs/SYSTEM_OVERVIEW.md` | システム全体像（新規・2026-05-12）|
| `docs/archive/legacy-poc/` | 旧 PoC 期の設計書（01-03）|
| `docs/archive/legacy-docs/` | 過去フェーズ・PoC のドキュメント記録 |
| `docs/archive/legacy-fixtures/` | 過去のテスト用 fixture（test_*.json / .sql / .ps1）|
| `docs/archive/alembic_broken_chain/` | 旧 alembic broken chain の保管 |
| `data/` | （git 追跡外）ローカル DB ファイル等 |
| ルート | README.md / CLAUDE.md / AGENTS.md / DOCKER_GUIDE.md / HANDOFF.md / REPORT.md / requirements.txt / docker-compose*.yml / .env* / Dockerfile / ngrok.yml のみ |

---

## 関連ドキュメント

- `README.md` — プロジェクト概要（実態反映済み・2026-05-12 更新）
- `CLAUDE.md` — Claude Code 起動時のプロジェクト固有ルール
- `AGENTS.md` — AI エージェント向けプロジェクトコンテキスト（実態反映済み・2026-05-12 更新）
- `REPORT.md` — 各セッションの作業記録（秘書室向け）
- `DOCKER_GUIDE.md` — Docker 環境の使い方
- `docs/SYSTEM_OVERVIEW.md` — システム全体像（実態反映版・2026-05-12 新規作成）
- `docs/formwork_calculation_explanation.md` — 計算ルール解説
- `docs/anchor-system-design.md` — Anchor 設計
- `docs/archive/legacy-docs/SYSTEM_SPECIFICATION.md` — Phase 6 時点の仕様書（参考）
- `docs/archive/legacy-poc/01-03_*.md` — 旧 PoC 期の設計書（参考・2025-12 作成）
- Plan ファイル: `~/.claude/plans/a1-3-ux-pro-vivid-simon.md`

---

## 次のエントリーポイント

### 2026-08-31 現在の実行順

1. `docs/customer-materials/trial-guide.pdf`の担当・連絡先・配布URLを実値で埋め、PDFを再生成
2. 数量だけの試用に限定するか、金額まで扱うため正の単価を整備するかを翔さんが決定
3. `docs/verification/2026-08-31-dan-trial/preflight.py`を再実行し、BLOCKER 0を確認
4. 檀社長へ試用ガイドを渡し、本人の操作後に`docs/trial-observation.md`で到達段階を再構成
5. 機密原本をGeminiへ送るlive 364精度検証を行う場合は、外部送信の明示判断後に別実施

> 以下のSprint/MVQ項目は旧ロードマップの履歴。現在の直近入口は上記5項目。

### Sprint 1B + Sprint 2 完了。次のフェーズへ。

**達成済み:**
- Sprint 0: 土台整理 ✅
- Sprint 1A: 型枠区分・社内フォーマット基盤 ✅
- Sprint 1B: 特殊型枠・補助項目・UI改善 ✅ (tag: `v0-mvq-2026-07`)
- Sprint 2: 14部材型網羅・精度向上 ✅ (tag: `v1.0-2026-07`)

**次の選択肢:**
1. UACJ 意匠図 202 ページの実データ E2E テスト（AI インポート → 修正 → Excel 出力）
2. 檀社長デモ実施（`docs/DEMO_SCENARIO.md` 準備済み）
3. Sprint 3 以降の計画策定（監査証跡PDF・マルチプロジェクト・SaaS化等）

### 1. S1-6: MVQ E2E 検証（2026-05-14 部分検証完了）

UACJ 意匠図で全機能統合テスト。コード変更なし・バグ修正は都度。

**チェックリスト:**
- [ ] MVQ-1: 60分以内にインポート + 修正完了
  - **検証不能（GEMINI_API_KEY 未設定で AI Vision が MOCK モード）**。本検証には `.env` に Gemini API キー設定が必要
- [ ] MVQ-2: 多次元集計精度 ±3%
  - **検証不能（UACJ-katawaku.xls がカテゴリ合計のみで個別部材の正解値を持たない）**。本検証には人手で UACJ 意匠図から部材を拾った正解データが必要
- [x] **MVQ-3: 内訳書が春日井製菓レベル**（コア型枠 + 特殊型枠 + 補助項目 + 金物手間） — **2026-05-14 ✅ PASS**
  - 雑型枠 5/5 完全網羅（ラス・床段差・人通孔・釜場・溝）
  - 補助項目 1/1（運搬費）、金物手間 1/1
  - コア6区分（普通/打放 × 基礎/地上/設備基礎）は seed データの formwork_type/location_type 分布に依存。データが揃えば 6 区分すべて出力される設計
- [x] **MVQ-4: 計算根拠 PDF 参照可能** — **2026-05-14 ✅ PASS**
  - `/api/projects/{id}/export/audit-report` で PDF 出力（日本語ファイル名 RFC 5987 対応・5,887 bytes）
  - `/api/projects/{id}/export/calculation-report` は JSON 出力（39件の計算根拠データ）
- [x] **MVQ-5: 既存Excel並行運用可能** — **2026-05-14 ✅ PASS**
  - 内訳書フォーマット「記号|名称|品質・寸法|数量|単位|単価|金額|備考」が UACJ-katawaku.xls と同一構造

**検証スクリプト**: `scripts/s1_6_mvq345_verification.py`（backend container 内で実行・seed プロジェクトを使用・summary は `/tmp/s1_6_verification/summary.json`）

### 2. S1-7: HANDOFF + デモ準備

- HANDOFF.md 最終更新（本セクション更新済み）
- REPORT.md 記録
- `git tag v0-mvq-2026-07`
- デモシナリオ文書作成

### 3. 環境メモ

- 開発 URL: `http://localhost:3800/projects/00000000-0000-4000-a000-000000000001`
- 認証: `demo@example.com` / `password`
- テスト: `docker compose -f docker-compose.dev.yml exec backend pytest tests/ -q` → **271 passed**（2026-05-14 16:56 計測。`1220d5d` コミット直後）
- seed 済み部材: 柱4・梁(X)2・梁(Y)2・スラブ1・壁1 **+ 特殊型枠5（JTK/KMB/LAS/MIZ/YDS 各1）**（合計 **15 部材**）
  - DB 列 `formwork_area` の単純合計: **120.09 m²**（コア10部材 111.66 + 特殊5部材 8.43）
  - API `/api/projects/.../calculation` レスポンス合計: **124.14 m²**（GIR +8.28 / SLB +3.30 / WAL +0.90 が DB列より上振れ、特殊型枠5件は API では formwork=0.0）
  - **乖離原因は調査未了**（特殊型枠の面積が元部材に按分・加算される計算経路の有無を要確認・S1-6 検証中の前提値として注意）

### 4. 品質基盤強化完了（2026-05-14）

- テスト: **246 passed, 0 failed, 3 xfailed**
- テスト用DB `formwork_test_dev` 作成 → 統合テスト34件復旧
- `internal_breakdown_export_service.py` カバレッジ: 54% → **100%**
- PUT /projects greenlet バグ修正
- 計算根拠PDF出力（`audit_report_service.py`）→ MVQ-4 完全達成
- SFCGAL xfail 3件は PostGIS の ST_3DArea 既知問題（代替方式は Sprint 3 課題）

### 5. 次回作業の前提条件

- **MVQ-1 AI インポート検証**: GEMINI_API_KEY の設定が必要（現在 NOT SET）
- **SFCGAL 代替方式**: Python 側幾何計算への切替（スコープ大・Sprint 3 候補）
- **S2-9 エラーハンドリング統一**: HTTPException → AppError リファクタ（機能影響なし・優先度低）
