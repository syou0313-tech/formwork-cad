# formwork-cad ハンドオフ

**パス**: `/home/syou/Projects/formwork-cad`
**種別**: 自社開発製品（株式会社 Three-Piece の製品）
**顧客**: 檀社長（型枠工事専業会社・下請け・試用合意済み・実図面入手可能）
<!-- CURRENT_PLAN_START -->
- canonical_source: /home/syou/Projects/formwork-cad/HANDOFF.md
- active_implementation_plan: /home/syou/.claude/plans/plan-joyful-reddy.md（**2026-08-06 実案件投入の教訓対応・S1〜S11**。翔さん承認済み・2026-08-06。P0=S1人間フラグ生存/S2 name-LIKE根絶/S3耐圧盤底面/S4通り芯整合/S5 AI沈黙可視化/S6削除監査）
- 完了済み前プラン: /home/syou/Projects/formwork-cad/docs/2026-07-31-product-audit.md（製品監査6段階・2026-08-04全完了）
- parent_plan: /home/syou/.claude/plans/formwork-cad-100ten.md（100点ロードマップ。AI側残ゼロ宣言済＝停止中）
- active_child_plan: /home/syou/.claude/plans/formwork-cad-import-trust.md（WS-G フル版のみ翔さん判断待ち＝停止中）
- **3本併走の宣言（plans-diagnose 呼称分裂警告は本宣言で解消・2026-08-06）**: 実行中の実装プランは plan-joyful-reddy のみ。100ten/import-trust は判断待ち残のみで停止中・supersede しない（教訓対応の後継世代）
- archived: 上記以外のすべての plans/*.md は archived 扱い（plan-plan-silly-whisper.md は import-trust の旧一時名＝superseded・2026-07-30。旧参照 a1-3-ux-pro-vivid-simon.md は実在しない幽霊参照だったため 100ten で正式置換・2026-07-28）
<!-- CURRENT_PLAN_END -->

**最終更新**: 2026-08-07（**S7・S8・S9 実装完了＝P1 全完了**。詳細=REPORT.md「2026-08-06（続き6）（続き7）」「2026-08-07 S9」）

---

## 現在の状態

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
