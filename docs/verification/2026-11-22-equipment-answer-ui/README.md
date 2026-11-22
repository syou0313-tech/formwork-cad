# 設備基礎の答えの欄の実画面の確かめ（C5・条件 1・2026-11-22 第 74 回）

見張り「設備基礎がありません」に、画面から階・幅・奥行・高さ（mm）・個数を答えて設備基礎の部材を作る欄
（`frontend/src/features/watch/WatchDialog.tsx` の `EquipmentAnswerForm`・送り先は第 73 回の `POST /watch/fixes` の `equipment`）を、
隔離環境で岐阜の読み直しの写しに当てて確かめた。

## 流し方

```
cd docs/verification/2026-11-22-equipment-answer-ui
FW_FRONT_MODULES=<frontend の node_modules がある所> flock -w 1800 -E 75 ~/.claude/autorun/heavy.lock python3 -I run_check.py <commit>
```

- 質問の一覧の確かめ（`../2026-11-22-question-list-ui/run_check.py`）と同じ作り（壁の質問の確かめの道具を読み込み、名前だけ `fweq-`）。
  答えの棚の `structural-set-reread-no-answers` の計算後の写し・網は内部・AI のキーは空。読み直し・再計算はしない。
- 画面の操作は `check_equipment.cjs`。作る・取り消すの 2 つの書込だけを許す（隔離の DB の中・片付けで入れ物ごと消える）。
- 写しの図面の記録は注記の寸法を読む前の物（`specs` が空）なので、画面に渡る `GET /watch` の応答の `specs` だけを合成の値
  （600×600×H600・注記 24／H200・注記 6）で埋めた（指紋は変えない＝作る POST は本物の指紋で通る）。`result.json` の `specs_injected: true`。
- 画面写真と結果の全部はリポジトリの外（`~/backups/formwork-cad/equipment-answer-ui/`）。`result.json` は件数・合否だけ。

## 結果（`3eb8be1`・**16/16 合格**）

GET /watch 2.7 秒・疑い 65・設備基礎の疑いは未回答・推奨「別途」（寸法が読めていない写しのため）。画面: 答えの欄がある／
1920×1080 と 2560×1440 ではみ出さない（欄の幅 701px）／最初の行が注記の一番多い寸法／階と個数を入れるまで作れない／寸法の札で行が増える／
合計 3 個と出て作れる／POST 200・中身が m（0.6,0.6,0.6,2 と 1.2,0.8,0.2,1）／「3 個を作りました」／疑いが消え、直した記録に
「取り消す（作った 3 個を消す）」／GET の確かめた項目が「設備基礎の部材あり」／取り消すと疑いが戻る（画面と GET）。page error 0・意図しない書込 0。
片付け: `fweq-` の入れ物と網は 0、公開中の 6 つの入れ物とイメージは前後で同じ（`public_unchanged: true`）。

## 見えた事（直していない）

- 写しの案件では、推奨が「別途」のまま答えの欄が出る（寸法の注記を読む前の記録）。「図面の文字を読む」で読み直すと推奨が「足す」に変わる（第 72 回）。
- 位置は仮の位置（第 73 回）。図面の位置に置くのは第 2 版の一覧。
