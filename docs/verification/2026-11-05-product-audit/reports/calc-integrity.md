# 監査報告: 計算の正しさ・データ整合・帳票（calc-integrity）

対象: /home/syou/Projects/formwork-cad 作業ツリー（branch codex/cad-preflight-bottom-audit・未コミット差分込み）
動的確認: 隔離環境 http://127.0.0.1:3811 / 8811・組織 h・X-Forwarded-For 198.51.100.15
（この報告は確認のたびに追記している。途中で中断された場合、下に書かれた項目までが確認済み）

## 概要

（仕上げ時に記入）

## 良い点

## 指摘（重大度順）

## 独立期待値との照合表

## 未確認範囲

## 作業記録（確認順の追記欄）


### 記録1（2026-11-05 再開後に再実行して確認）基本照合
- 組織 h の案件「監査H-P1-基本照合-edge-unset」「-exclude」を GET /calculation で再取得し p1_compare.py で独立期待値と部材別照合。
- 小口「拾わない(exclude)」: 20 部材中 19 部材が独立期待値に面積一致、体積は 20 部材全て一致。不一致は R3（0.65×0.7=0.455→期待 0.46、製品 0.45）。
- 小口「未設定」: 製品は端面を全部足した値に一致し合計 233.36㎡（基準どおりの期待 220.92㎡に対し +12.44㎡・+5.6%）。completion は complete。
- 根拠: S1 の根拠文 "GIR接触 0.81㎡→控除なし(先側で控除)"、GX1 の根拠文 "COL接触 0.28㎡→控除なし(≤1.0㎡)" が B 採用値に含まれる。

### 記録2 帳票の状態保持と数式注入（再出力して確認）
- 案件 P2 の全帳票 200。未計算 3 件は「未計算／計算対象外」表示で 0 にならない。小計は「計算済み小計」と表記。
- generic.xlsx B2 / mlit_detail.xlsx A5 / D11・C14 / mlit_floor.xlsx A4 が openpyxl の data_type=f（式）。CSV は =1+1 をそのまま出力。先頭 BOM なし。

### 記録3 承認後の凍結（案件 P4・API 直叩き）
- 承認（安全率 1.1）で 35.20→38.72㎡、体積 3.88 不変。承認後に 部材の追加/更新/削除/一括、開口の追加/更新/削除/一括/処理、階の更新/追加/複製/削除、通り芯、案件設定（小口・安全率・status 書換）、補助項目、再計算、A式計算、幾何計算、nudge、validate、undo、仕様リスト、スナップショット復元、提出版スナップショット削除、精度チェック、図面範囲の全 25 経路超が 409、状態ハッシュ不変。スナップショット新規作成だけ 200（数量に影響なし）。

### 記録4 手動ロックと後勝ち（案件 P5・実行）
- 梁 G1（A=10.80, B=11.36, 採用 11.36）を is_locked=true にすると再計算なしで採用が 10.80（出所 locked）へ変わり、案件合計 18.56→18.00。ロック＝「今の値を固定」にならず系統 A の値へ切り替わる。
- PUT に formwork_area=99.9 / formwork_area_sfcgal=99.9 を送っても 200 で無視。部材の数量を人が入力して確定する経路が無い。
- 同じ元データから A が高さ 3.3→3.6 を保存（200）、続けて B が古い高さ 3.3 のまま幅 0.8 を保存（200）。結果は height=3.3・width=0.8 で A の変更が警告なく消えた。版番号なし。タイミングが重なった時だけ 409（api/members.py:70）。

### 記録5 小口未設定の開示（案件 P1-unset・再出力）
- calculation-scope: blockers 0 / can_approve true。issues は S1 の GENERAL_BOOLEAN_OVERLAP のみで小口未設定は含まれない。readiness では warning「小口の扱いが未確定です」。
- 帳票 233.36㎡ / 28.795m³ は generic / MLIT 総括 / 階別 / 内部内訳 / 計算根拠で一致。
- 帳票の PDF・全 xlsx に文字列「小口」なし（grep 実行）。どちらの方針で計算したか提出物から読めない。
- 汎用 PDF「出力日: 2026-11-05 04:56」、実行時刻は 13:56 JST（UTC のまま 9 時間ずれ）。

### 記録6 接続 1.0㎡ 境界（案件 P6・exclude・実行）
- 柱 2.0×2.0×3.0＋梁 1.0×1.0（接続 1.00㎡）: 採用 24.00＝期待 24.00。
- 柱 2.0×2.0×3.0＋梁 0.85×1.2（接続 1.02㎡）: 独立期待 22.98、A 式 22.98（根拠「> 1.0m² → 控除対象」）、**採用 B 24.00**（根拠「4面・対象部材との接触なし」）。completion=complete。
- 基礎 F1 4.80、基礎梁 FG1 11.50 は期待一致。mm 誤入力 600 は 400 で拒否、負値も拒否。幅 0.000001 は 200 で通る。

### 記録7 大きな接続と小口方針（案件 P7・exclude / include 両方を実行）
- exclude: 柱 C-G（2.0×2.0×3.0、両側に 0.85×1.2 の梁）採用 24.00、A 式 21.96、独立期待 21.96（差 +2.04）。柱 C-W（1.0×1.0×3.0、厚さ 0.4×高さ 3.0 の壁）採用 12.00、A 式 12.00、独立期待 10.80（差 +1.20）。合計 86.00 に対し期待 82.76。scope の reviews 0・completion complete。
- include: G-L 14.02（自由端 1.02 を計上・柱接触端 1.02 は控除）。合計 89.24。
- コード: backend/src/db/queries/spatial_queries.py:2273 接触相手は priority が上の部材か、mlit 例外だけ。柱の面に普通の梁・壁の接触が入らない。

### 記録8 裏計算・連続保存・一覧・承認取消（案件 P8・実行）
- 柱の高さを 1.25→2.0 に保存（再計算なし）。5 秒後の保存値は B=2.0（新）、A=1.25（旧）、体積 0.078（旧・新入力なら 0.125）、formwork_b 根拠の出力値 1.25（旧）。画面値は面積 2.0・体積 0.078、completion=partial、一覧=outdated。
- 同一部材 PUT を間隔なしで 20 回: 200 が 11 回・409 が 9 回。0.3 秒間隔では 20 回全て 200。
- 小口未設定のまま承認 200（scope reviews 0）。
- 安全率 1.1 で保存値 1.375×2。画面 2.76（1.38×2）、案件一覧 2.75（正典 2.6 の例と同じ条件で不一致）。承認後も formwork_b 根拠の出力値は 1.25。
- 承認取消で 1.25 に復元し stale なし。取消後に「提出版」スナップショットを DELETE すると 200。

### 記録9 承認帳票の開示・失敗混在の一覧・スナップショット復元（案件 P4 / P9・実行）
- 承認済み P4: 計算根拠 PDF は「算出値 7.2 × 安全率 1.1 ＝ 確定値 7.92」と明記。汎用 xlsx・PDF・MLIT 総括/詳細は安全率の語なし（grep）。MLIT 詳細は 0.6×0.6×3.0 の柱に 7.92 とだけ出る。
- 失敗混在 P9: W-BAD（開口が壁より大きい）を含み、計算は completion=partial / excluded_count=1 だが、GET /api/projects の一覧は total=46.0・calculation_status=calculated。
- スナップショット復元: 寸法・開口・ロック・properties は全て一致、stale「スナップショットからの復元」が立つ。ただし根拠行が全消去され、W-BAD は復元直後に calculated_count に入り excluded_count=0（0㎡が計算済み扱い）。再計算で戻る。

### 記録10 再計算への反映と競合（案件 P10・実行）
- 小口の切替、開口下限 1.5㎡/0.5㎡、開口寸法の変更、梁の底面不要の各変更は再計算で期待値どおり反映（G1 11.36/10.80/8.40、W1 29.20/30.00/28.00、S1 14.10/12.00）。
- 同じ案件へ再計算を 2 本同時要求: 両方 202 で同じ task_id。
- 計算中に部材を編集: 200 で stale「部材の更新」が残り completion=partial（計算済みに化けない）。

### 記録11 モデルとマイグレーション（隔離環境で python -m alembic check を読取実行）
- current=20260831_staged_import_sessions(head)。check は FAILED: DB にあってモデルに無い usage_logs / subscriptions / member_snapshots の 3 表、ix_members_locked_by_approval / ix_members_net_geometry_nd / ix_members_solid_geometry_nd / ix_members_source_drawing / ix_projects_calculation_stale_at / ix_invitations_transferred_from の索引、operation_logs・org_audit_logs の注釈差。逆方向（モデルにあって DB に無い）は検出なし。
- calculation_histories は 0 行（GET /calculation は書込まない）。
- 改名のみの編集後の再計算でも stale は解除される（袋小路なし）。

### 記録12 確定の入口とロックの抜け道（案件 P11 / P12・実行）
- 失敗（床より大きい開口）: completion=partial、scope blocker CALCULATION_ERROR、承認 422。寸法不足: blocker、承認 422。入力未確認: blocker INPUT_REVIEW_REQUIRED、承認 422。ここまでは正しく止まる。
- 床 S-BAD の失敗を is_locked=true にして再計算すると、area_source=locked・0.0㎡・calculation_status=calculated・errors=[]・completion=complete・scope blockers 0。承認 200。MLIT 詳細は「S-BAD SLB 2×2×0.15 型枠 0 Con 0」「未計算 0件」、総括は「スラブ 1 0 0」、計算根拠 PDF は「確定値 0.0㎡: 人が確定しロックした数量」。
- 壁（開口が壁より大きい）は同じロックで complete になるが、承認は開口配置の別検査で 422。
- 失敗理由の表示: S-BAD の calculation_errors 先頭は「傾斜上面型枠: 勾配の入力…が無いため計上していません」で真の原因（開口が床より大きい）と異なる。

### 記録13 頻出の納まり（案件 P13・exclude・実行）
- 床が梁芯まで重なる架構: 柱・梁・床の全部材が独立期待値に一致（床 25.72㎡／3.858m³。A 式 30.0 は不採用）。scope は床に GENERAL_BOOLEAN_OVERLAP の検算要求を出す。
- 小梁と大梁（接続 0.15㎡）: 12.60 / 5.20 で一致。
- 壁が梁の下に入る（壁厚 0.2×長さ 5.4＝1.08㎡）: 梁は採用 9.72、A 式も 9.72、正典 2.3 を素直に読んだ期待 8.64（差 +1.08）。
- 再計算前の新規部材: 面積 6.0（裏計算の B）・体積 0.0・calculation_status=calculated・errors なし。completion=partial。
- by_floor の体積は 22.822000000000003 と丸めなしで API に出る。

### 記録14 編集後ロック・補助項目・削除（案件 P14・実行）
- 高さ 3→4 を保存後、再計算せずロック→再計算: 寸法 h=4.0 のまま採用 7.20㎡／1.08m³（新寸法なら 9.60／1.44）。source=locked、completion=complete、stale なし、scope 問題なし（承認可）。
- 補助項目: 理由なし上書きは 422、理由つきは 200 で by / at を保存。自動値も保持（auto_quantity）。人の上書き原則を満たす唯一の数量項目。
- DELETE /api/members/{id} は物理削除（DB 残存 0・根拠 0）。操作取消は HTTP 200 で success:false「削除の取り消しは未実装です」。
- 承認済み案件の DELETE は 409。

### 記録15 承認をまたぐ復元（案件 P4・実行）
- 承認中に作った手動スナップショットを取消後に復元: 保存値は ×1.1（38.72）に戻るが status=draft・safety_factor=1.0・stale・completion=partial。再計算で 35.20 に戻り、再承認 38.72（二重掛けなし）。

### 記録16 芯々長・重複・ゴミ箱（案件 P17・実行）
- 梁・壁が柱にめり込む芯々入力: 採用 B が独立期待値と一致（梁 9.72／1.512、壁 32.40／3.24）。A 式は 10.8・36.0 で不採用。scope は GENERAL_BOOLEAN_OVERLAP の検算要求を出す。
- 同位置の重複柱: 両方 7.20 で計上（二重拾い）。scope が SAME_PRIORITY_OVERLAP を両部材に出し、承認時は根拠記録を要求。
- ゴミ箱へ入れた同幅梁: 再計算後は柱の控除も消え 4.80、一覧からも消える。
- 提出版スナップショット削除（api/snapshots.py:332）は log_operations を呼ばない。

### 記録17 計算中に worker が止まった状態（案件 P10・前提状態のみ psql で作成）
- background_tasks に 3 時間前開始の RUNNING 行を psql で 1 行作成（API で作れない前提状態。組織 h の合成案件のみ・報告に明記）。
- 再計算要求は 202 で同じ task_id を返し続ける（「受付済みの再計算タスクを監視します」）。RUNNING に期限切れ処理なし（PENDING のみ 15 分で失効）。中止 API は 200 で FAILED にでき、その後の再計算は受付された。
- 下面（底受け）: P1 の 20 部材全て独立期待値に一致、合計 48.815㎡。
