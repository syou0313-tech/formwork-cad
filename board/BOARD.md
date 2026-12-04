# 作業の板（自動・dispatch.py が 5 分おきに書く）

最終確認: 2026-12-04 13:45:03　幹: 動いている（PAUSED/STOP）・formwork-ahead1: paused・formwork-audit: empty・formwork-guard: empty・formwork-sol: paused・formwork-test-speed: empty・formwork-v2prep: paused

## 完成の条件ごとの作業

| 条件 | 済 | 実行中 | 未 |
|---|---|---|---|
| 1 数量が正しい | T-W5・T-E0・T-G0・T-S0・T-X0・T-B1・S10・S11・S12・T-G1・T-M0・G18・G19・T-P1・T-K0・T-G2・G20・G21・G22・S16・S17・T-V0・G23・T-D0・S18・T-V1・T-V2・G24・T-D1・T-D2・T-M1・T-V2-S0・T-V2-S1・T-V2-S2・T-V2-S3・T-V2-S4・T-V2-S5・T-V2-S6・T-V2-S7・T-V2-S8・T-V2-S9・T-V2-S10・T-V2-S11・T-V2-S1-A・T-V2-S2-A・T-V2-S3-A・T-V2-S4-A・T-V2-S5-A・T-V2-S6-A・T-V2-S7-A・T-V2-S8-A・T-V2-S9-A・T-V2-S10-A・T-V2-S11-A・T-V2-S0c・T-V2-S0c-A・T-V2-P3・T-V2-THIN・T-CLEAN1・T-THIN-REAL・T-V2-P7・T-V2-P8・T-V2-P9・T-V2-P10・T-V2-P11・T-V2-E2E1・T-V2-E2E1B・T-V2-PRE2・T-V2-PRE5・T-V2-PRE4・T-V2-E2E2・T-V2-WIRE・T-V2-AIPORT1・T-V2-REALFIX1・T-V2-FLOW1・T-V2-FLOW2・T-V2-FLOW1B・T-V2-FLOW3・T-V2-FLOW2B・T-V2-AIPORT2・T-V2-Q8SHOW・T-V2-Q7SHOW・T-V2-REAL1・T-V2-PRE1・T-V2-PRE3・T-V2-PRE6A・T-V2-PRE6B・T-V2-AIPORT1-A・T-V2-PRE9・T-V2-PRE10・T-V2-FLOW4・T-V2-FLOW5・T-V2-AIFIX1・T-V2-AIFIX1-A・T-V2-PRE11・T-V2-C7・T-V2-PRE13・T-V2-C8・T-V2-C9・T-V2-C10・T-V2-C11・T-V2-FLOW6・T-V2-C7-A・T-V2-C7F・T-V2-C8-A・T-V2-C8F・T-V2-C9-A・T-V2-C9F・T-V2-C10-A・T-V2-C10F・T-V2-C11-A・T-V2-C11F・T-V2-PRE15・T-V2-PERF1・T-V2-PRE16・T-V2-FLOW4B・T-V2-FLOW4-A・T-V2-PRE17・T-V2-DBTEST・T-V2-TAGPART・T-V2-SYMPART | T-V2-VIEW1・T-V2-TAGSUP | T-R1・T-V2-END・T-V2-END-A・T-V2-FIX1・T-V2-FIX1-A・T-V2-FIX2・T-V2-FIX2-A・T-V2-BEAM1 |
| 2 質問に答えるだけで帳票まで通る | T-W5・T-S0・T-X0・T-B1・S12・S13・T-G1・T-M0・T-K0・G22・S16・T-D0・S19・S20・T-M1・T-V2-VIEW2・T-V2-TAGPART・T-V2-VIEW3・T-V2-VIEW4・T-V2-VIEW5・T-V2-VIEW6・T-V2-SYMPART | T-V2-VIEW1・T-V2-ANSLOOP・T-V2-NOISEPART | T-C6・T-C9・T-V2-BEAM1 |
| 3 既存の案件が新しい式 | ― | ― | T-C8 |
| 4 止まらない・失わない | G11・G11b・G12・G13・G14・G16・G17・G25・G26 | ― | T-W3・T-C10 |
| 5 枝が 1 本 | T-P0-clean・S14・S15・S19・G26 | ― | T-I0 |
| 6 顧客が自力で使えた | T-V2-VIEW2 | ― | T-C11 |

## 一覧

| ID | 優先 | 担当 | 状態 | 作業 | 依存 | 承認 | 済の証拠 |
|---|---|---|---|---|---|---|---|
| T-THIN-REAL | P0 | formwork-v2prep | done | AI を呼ぶ口と答えの受け取りを全部の型（Q2〜Q16）で作り、柱 1 本の道をその口で通す | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-THIN-REAL.md／枝 codex/v2-prep の先端 |
| T-V2-P8 | P0 | formwork-ahead1 | done | 先回り（Codex）: S8 の、独りで試験できる部品を別の枝で先に作る | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-P8.md／枝 codex/ahead1 の先端 a8b4 |
| T-V2-E2E1 | P0 | formwork-v2prep | done | 通し役: AI を呼ぶ口を各段の受け口へつなぐ部品と、受付から今ある段までを 1 つの命令で流す道具を作る（代役の AI・2 棟） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-E2E1.md／枝 codex/v2-prep の先端 7 |
| T-V2-E2E1B | P0 | formwork-v2prep | done | 通し役: 図の土台を止めている人への問いに開発用の答えを用意し、実図面 2 棟で符号・支えの段まで実寸で流す（Q7・Q8・Q15 の呼ぶ条件を実図面で確かめる） | T-V2-E2E1 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-E2E1B.md／枝 codex/v2-prep の先端  |
| T-V2-PRE2 | P0 | formwork-v2prep | done | 下調べ（読むのと新しい試験だけ）: リストの断面が決まらない原因と、符号の段で線の対と人への問いが増える原因、直しの案 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PRE2.md／枝 codex/v2-prep の先端 0 |
| T-V2-P9 | P0 | formwork-ahead1 | done | 先回り（Codex）: S9 の、独りで試験できる部品を別の枝で先に作る | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-P9.md／枝 codex/ahead1 の先端 e2d0 |
| T-V2-P11 | P0 | formwork-v2prep | done | 先回り（Codex）: S11 の、独りで試験できる部品を別の枝で先に作る | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-P11.md／枝 codex/v2-prep の先端 af |
| T-V2-PRE5 | P0 | formwork-v2prep | done | 下調べ（読むのと新しい試験だけ）: リストの台帳に断面が少ししか入らない原因（909 符号に台帳の行が無い）と、直しの案 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PRE5.md／枝 codex/v2-prep の先端 e |
| T-V2-PRE6B | P0 | formwork-v2prep | done | 下調べ（読むのと新しい試験だけ）: S6 の監査の指摘 28 件のうち 15〜28 番を再現する試験と、直しの案（作り役が S7 の最初に直す分の先回り） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PRE6B.md／枝 codex/v2-prep の先端  |
| T-V2-PRE9 | P0 | formwork-v2prep | done | 下調べ（読むのと新しい試験だけ）: 符号の段で符号が決まらない原因（52／1,502）と、梁の候補が符号の 12.5 倍のまま次の段へ渡る原因、直しの案 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PRE9.md／枝 codex/v2-prep の先端 f |
| T-V2-PRE11 | P0 | formwork-v2prep | done | 下調べ（読むのと新しい試験だけ）: AI を呼ぶ口の監査（T-V2-AIPORT1-A）の指摘 3〜15 番を再現する試験と、直しの案 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PRE11.md／枝 codex/v2-prep の先端  |
| T-V2-PRE13 | P0 | formwork-v2prep | done | 下調べ（読むのと新しい試験だけ）: 土台の段の凡例・注記で、AI を呼ぶ回数（Q13 1,499 回・Q15 1,213 回）と人への問い（2,599 件）が多い原因と、設計書の呼ぶ条件・束ね方に照らした直しの案 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PRE13.md／枝 codex/v2-prep の先端  |
| T-V2-PRE15 | P0 | formwork-v2prep | done | 通し役: 開発用の人の答えを、リストの表の役目・境界（棟 B で 668 符号が待っている）に足し、答えで断面が決まる流れを実図面で確かめる | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PRE15.md／枝 codex/v2-prep の先端  |
| T-V2-PERF1 | P0 | formwork-v2prep | done | 通し役: 実図面の流し直しが遅い原因を測り（棟 B は 1 段 3〜5 分・メモリ 7 GB）、出力を変えずに速くする直しを差分ファイルで用意する | T-V2-FLOW4 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PERF1.md／枝 codex/v2-prep の先端  |
| T-V2-PRE17 | P0 | formwork-v2prep | done | 通し役: AI を呼ぶ口の直しの下書き — 監査の指摘 11・14・15・12・13（作りの変更が大きい 5 件）を、試験が通る差分ファイルにして用意する | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-PRE17.md／枝 codex/v2-prep の先端  |
| T-V2-P10 | P0 | formwork-ahead1 | done | 先回り（Codex）: S10 の、独りで試験できる部品を別の枝で先に作る | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-P10.md／枝 codex/ahead1 の先端 693 |
| T-V2-E2E2 | P0 | formwork-v2prep | done | 通し役: つなぐ部品と通しの道具を S8 まで広げて 2 棟を流す（代役の AI） | T-V2-E2E1, T-V2-S8 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-E2E2.md／枝 codex/v2-prep の先端 3 |
| T-V2-E2E3 | P0 | formwork-v2prep | deferred | 通し役: つなぐ部品と通しの道具を S11（帳票まで） まで広げて 2 棟を流す（代役の AI） | T-V2-E2E2, T-V2-P11, T-V2-S11 | ― |  |
| T-V2-REAL1 | P0 | formwork-ahead1 | done | 柱 1 本を実際の AI で、図面の受付から帳票の 1 行まで流す（翔さんの承認済み・合計 5 米ドルまで・イエローハットの基礎伏図 1 頁） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-REAL1.md／枝 codex/ahead1 の先端 6 |
| T-V2-VIEW1 | P0 | formwork-v2prep | running | 通し役: 通しの出力（S0〜S11 の記録）から「表示用のまとめ」（1 棟で 1 つ・2 MB 以下・行と問いと数）を作る道具を、新しいファイルで作る | ― | ― |  |
| T-V2-VIEW3 | P0 | formwork-v2prep | done | 通し役: 表示用のまとめで、問いを「今答えられる問い」「上流の答え待ちの問い」「人に聞く物ではない候補」に分けて数え、今答えられる問いだけを一覧に出す（87,556 件を黙って捨てずに、人が答えられる数にする） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-VIEW3.md／枝 codex/v2-prep の先端  |
| T-V2-VIEW4 | P0 | formwork-ahead1 | done | 先回り: 読取の結果の画面を、実物のまとめ（行 78・問い 77）で見つかった所だけ直す（図の場所が無い問い・生の JSON の表示・高さ）。あわせて作業の枝を取り込み直す | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-VIEW4.md／枝 codex/ahead1 の先端 b |
| T-V2-VIEW5 | P0 | formwork-v2prep | done | 通し役: 表示用のまとめで、同じ文の問いを束ねて数え（一覧には 20 件まで）、行に通り芯の場所を入れ、読んだ値の重なりをまとめる | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-VIEW5.md／枝 codex/v2-prep の先端  |
| T-V2-VIEW6 | P0 | formwork-ahead1 | done | 先回り: 読取の結果の画面で、質問の一覧を「問いの種類ごとに件数」で束ねて見せ、帯に「今答えられる・上流の答え待ち・人に聞く物ではない候補」の数を出す | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-VIEW6.md／枝 codex/ahead1 の先端 5 |
| T-V2-PRE1 | P0 | formwork-ahead1 | done | 下調べ（読むのと新しい試験だけ）: 伏図の頁が全部「割りすぎ」になり、根拠がそろっている縮尺まで保留になる原因と、直しの案 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-PRE1.md／枝 codex/ahead1 の先端 53 |
| T-V2-SYMPART | P0 | formwork-ahead1 | done | 先回り: 梁の記号（符号を囲む枠の中の文字）を、符号ごとの組として読む部品を作る（幅・せい・天端の下がりを図面の文字から・読んだ場所つき） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-SYMPART.md／枝 codex/ahead1 の先端 |
| T-V2-PRE3 | P0 | formwork-ahead1 | done | 下調べ（読むのと新しい試験だけ）: 支えと部材の形の段で、決まらない原因と人への問いが増える原因、直しの案 | T-V2-PRE1 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-PRE3.md／枝 codex/ahead1 の先端 01 |
| T-V2-ANSLOOP | P0 | formwork-v2prep | assigned | 通し役: 画面で保存した答えを、通しの道具が受ける答えの形に直して書き出し、どの段から流し直すかを返す道具を作る（答える → 流し直す、の輪をつなぐ） | ― | ― |  |
| T-V2-PRE4 | P0 | formwork-ahead1 | done | 下調べ（読むのと新しい試験だけ）: 実寸の検算で寸法線が合わない原因（数字と線の組み違い・端の取り方）と、決定 C-024 の入れ方、37 頁と棟 A の土台が渡らない原因 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-PRE4.md／枝 codex/ahead1 の先端 71 |
| T-V2-PRE6A | P0 | formwork-ahead1 | done | 下調べ（読むのと新しい試験だけ）: S6 の監査の指摘 28 件のうち 1〜14 番を再現する試験と、直しの案（作り役が S7 の最初に直す分の先回り） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-PRE6A.md／枝 codex/ahead1 の先端 7 |
| T-V2-NOISEPART | P0 | formwork-ahead1 | assigned | 先回り: 符号も部材の種類も付かない形から 1 件ずつ出ている問い（約 4,400 件）の出どころを記録で突き止め、「符号の無い形 n 件」の 1 件の確認にまとめる部品を作る | ― | ― |  |
| T-V2-P7 | P0 | formwork-ahead1 | done | 先回り（Codex）: S7（高さ）の、独りで試験できる部品を別の枝で先に作る | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-P7.md／枝 codex/ahead1 の先端 21c1 |
| T-V2-PRE10 | P0 | formwork-ahead1 | done | 下調べ（読むのと新しい試験だけ）: 支えの段で、線と符号が確定した梁でも両端の支えが 1 本も確かめられない原因（輪郭が無い・閉じない・種類が決まらない）と、直しの案 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-PRE10.md／枝 codex/ahead1 の先端 d |
| T-V2-C7 | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S7（高さ）の段の入口を新しいファイルで作り、保存済みの実図面の記録で流す | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C7.md／枝 codex/ahead1 の先端 b55b |
| T-V2-REAL2A | P0 | formwork-ahead1 | deferred | 柱 1 本の道: 審査に結果の表と検算を渡し、審査の問いが開いていても仮で進むように直す（実際の AI の 2 回目の準備・AI は呼ばない） | T-V2-REAL1, T-V2-REALFIX1 | ― |  |
| T-V2-C8 | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S8（突き合わせ）の段の入口を新しいファイルで作り、保存済みの実図面の記録で流す | T-V2-C7 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C8.md／枝 codex/ahead1 の先端 3302 |
| T-V2-C7F | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S7（高さ）の段の入口の、監査の指摘を自分の枝で直す | T-V2-C7-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C7F.md／枝 codex/ahead1 の先端 e0f |
| T-V2-C9 | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S9（検算）の段の入口を新しいファイルで作り、保存済みの実図面の記録で流す | T-V2-C8 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C9.md／枝 codex/ahead1 の先端 89d2 |
| T-V2-C8F | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S8（突き合わせ）の段の入口の、監査の指摘を自分の枝で直す | T-V2-C8-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C8F.md／枝 codex/ahead1 の先端 d69 |
| T-V2-PRE16 | P0 | formwork-ahead1 | done | 下調べ（読むのと新しい試験だけ）: 符号の段（S4）の 2 回目 — 引出線の取り過ぎと、幅が合う対が候補に無い符号の原因を原図で確かめ、再現の試験と直しの案を用意する | T-V2-FLOW4, T-V2-FLOW4-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-PRE16.md／枝 codex/ahead1 の先端 e |
| T-V2-C10 | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S10（人への質問）の段の入口を新しいファイルで作り、保存済みの実図面の記録で流す | T-V2-C9 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C10.md／枝 codex/ahead1 の先端 adc |
| T-V2-C9F | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S9（検算）の段の入口の、監査の指摘を自分の枝で直す | T-V2-C9-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C9F.md／枝 codex/ahead1 の先端 928 |
| T-V2-C11 | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S11（計算と帳票）の段の入口を新しいファイルで作り、保存済みの実図面の記録で流す | T-V2-C10 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C11.md／枝 codex/ahead1 の先端 eaf |
| T-V2-C10F | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S10（人への質問）の段の入口の、監査の指摘を自分の枝で直す | T-V2-C10-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C10F.md／枝 codex/ahead1 の先端 da |
| T-V2-C11F | P0 | formwork-ahead1 | done | 先回り 2 周目（Codex）: S11（計算と帳票）の段の入口の、監査の指摘を自分の枝で直す | T-V2-C11-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-C11F.md／枝 codex/ahead1 の先端 69 |
| T-V2-C7-A | P0 | formwork-audit | done | 監査役（Codex）: 先回りが作った S7（高さ）の部品と段の入口を、取り込みの前に設計書と照らして読む | T-V2-C7 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-C7-A.md／枝 codex/audit の先端 ad65 |
| T-V2-VIEW2 | P0 | formwork-ahead1 | done | 先回り: 「表示用のまとめ」を見せる API と画面の部品（結果の行→図面・読んだ値・拾い方・数式／質問の一覧と回答）を、新しいファイルで作る（開発用に指定した案件だけ） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-VIEW2.md／枝 codex/ahead1 の先端 8 |
| T-V2-FLOW4-A | P0 | formwork-audit | done | 監査役（Codex）: 符号の段（S4）を、上流からの直し（T-V2-FLOW3・FLOW2B・FLOW4）の後の状態で設計書と照らして読む | T-V2-FLOW4 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-FLOW4-A.md／枝 codex/audit の先端 a |
| T-V2-C8-A | P0 | formwork-audit | done | 監査役（Codex）: 先回りが作った S8（突き合わせ）の部品と段の入口を、取り込みの前に設計書と照らして読む | T-V2-C8 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-C8-A.md／枝 codex/audit の先端 ad65 |
| T-V2-TAGPART | P0 | formwork-ahead1 | done | 先回り: 支えを符号の文字と断面の寸法から起こす部品（符号から候補を起こす・寸法の分かっている四角を閉じていなくても線から探す・輪郭の候補との重なりを見分ける）を、新しいファイルで作る | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-TAGPART.md／枝 codex/ahead1 の先端 |
| T-V2-C9-A | P0 | formwork-audit | done | 監査役（Codex）: 先回りが作った S9（検算）の部品と段の入口を、取り込みの前に設計書と照らして読む | T-V2-C9 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-C9-A.md／枝 codex/audit の先端 ad65 |
| T-V2-C10-A | P0 | formwork-audit | done | 監査役（Codex）: 先回りが作った S10（人への質問）の部品と段の入口を、取り込みの前に設計書と照らして読む | T-V2-C10 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-C10-A.md／枝 codex/audit の先端 ad6 |
| T-V2-C11-A | P0 | formwork-audit | done | 監査役（Codex）: 先回りが作った S11（計算と帳票）の部品と段の入口を、取り込みの前に設計書と照らして読む | T-V2-C11 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-C11-A.md／枝 codex/audit の先端 ad6 |
| T-P0-clean | P0 | trunk | done | 順 0 の片付け：旧版 206 件の削除 | ― | ― | check 合格: bash ~/.claude/autorun/board/checks.sh deleted206 → 削除候補 206 件のうち main に残る物 11 件 |
| S10 | P0 | formwork-test-speed | done | 順 0 の後の積算の精度の測り直し（2 案件・4 つの数字） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S10.md／枝 codex/test-speed の先端  |
| S11 | P0 | formwork-test-speed | done | 部材別の差と原因（照合用 3 案件・岐阜の不足 4,518.7㎡） | S10 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S11.md／枝 codex/test-speed の先端  |
| T-V2-S0 | P0 | trunk | done | 読取のハーネス v2: S0 受付と実寸化（AI なし） | ― | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-V2-S0 → 幹の記録 /home/syou/.claude/ |
| T-V2-S1 | P0 | trunk | done | 読取のハーネス v2: S1 頁の役目（図名の同義語データベース・図の分け方・階・版） | T-V2-S0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-V2-S1 → 幹の記録 /home/syou/.claude/ |
| T-V2-S0b | P0 | trunk | deferred | 読取のハーネス v2: S0 のやり直し（図を分けてから縮尺・まとめて聞く・出口の門） | T-V2-S0 | ― |  |
| T-V2-S1-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S1 で作ったコードを設計書と照らして読む | T-V2-S1 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S1-A.md／枝 codex/audit の先端 ad65 |
| T-V2-S0b-A | P0 | formwork-audit | deferred | 監査役（Codex）: T-V2-S0b で作ったコードを設計書と照らして読む | T-V2-S0b | ― |  |
| T-V2-S0c | P0 | trunk | done | 読取のハーネス v2: S0 のやり直し 2（縮尺の要らない図を外す・後回し・仮置きの棚・D66・D67） | T-V2-S1, T-V2-S1-A | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkv2 T-V2-S0c → T-V2-S0c は済: commit・測定 |
| T-V2-S0c-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S0c で作ったコードを設計書と照らして読む | T-V2-S0c | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S0c-A.md／枝 codex/audit の先端 ad6 |
| T-V2-S2 | P0 | formwork-sol | done | 読取のハーネス v2: S2 土台（通り芯 → 工区 → 階と高さの基準・注記・凡例） | T-V2-S1, T-V2-S0c, T-V2-S0c-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S2.md／枝 feat/wall-bands の先端 859d |
| T-V2-S2-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S2 で作ったコードを設計書と照らして読む | T-V2-S2 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S2-A.md／枝 codex/audit の先端 ad65 |
| T-V2-S3 | P0 | formwork-sol | done | 読取のハーネス v2: S3 リスト（と注記の既定の部材） | T-V2-S2, T-V2-P3 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S3.md／枝 feat/wall-bands の先端 d7c4 |
| T-V2-AIPORT1 | P0 | formwork-sol | done | 読取のハーネス v2: AI を呼ぶ口を通常の入口につなぐ（今ある段まで）。2 棟で、原図から呼び出しが起き、答えが記録に入る事を確かめる | T-V2-E2E1 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-AIPORT1.md／枝 feat/wall-bands の先端 |
| T-V2-S3-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S3 で作ったコードを設計書と照らして読む | T-V2-S3 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S3-A.md／枝 codex/audit の先端 ad65 |
| T-V2-S4 | P0 | formwork-sol | done | 読取のハーネス v2: S4 符号（階ごと・並列） | T-V2-S3 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S4.md／枝 feat/wall-bands の先端 66b3 |
| T-V2-REALFIX1 | P0 | formwork-sol | done | 実際の AI の 1 回目で見つかった直し: 一覧で答える型（審査 Q12・Q6）の「不明」の欄を、実際の AI が毎回埋めてしまい、審査が全部「読めない」扱いになる | T-V2-AIPORT1 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-REALFIX1.md／枝 feat/wall-bands の先 |
| T-V2-S4-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S4 で作ったコードを設計書と照らして読む | T-V2-S4 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S4-A.md／枝 codex/audit の先端 ad65 |
| T-V2-FLOW1 | P0 | formwork-sol | done | 上流から順に 1: 土台（S0〜S2）— 実図面の伏図の主な図が、開発用の人の答えで、全部 次の段へ渡るようにする | T-V2-E2E1B, T-V2-REALFIX1 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW1.md／枝 feat/wall-bands の先端 a |
| T-V2-FLOW2 | P0 | formwork-sol | done | 上流から順に 2: リストと符号（S3・S4）— 断面が決まり、符号が線の対に絞り込まれ、人への問いが束ねられるようにする | T-V2-FLOW1 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW2.md／枝 feat/wall-bands の先端 f |
| T-V2-FLOW1B | P0 | formwork-sol | done | 上流から順に 1 の 2 回目: 土台 — 決定 C-024 を入れ、実図面の伏図の主な図を全部 次の段へ渡す | T-V2-FLOW2 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW1B.md／枝 feat/wall-bands の先端  |
| T-V2-S5 | P0 | formwork-sol | done | 読取のハーネス v2: S5 支え（基礎 → 柱） | T-V2-S4 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S5.md／枝 feat/wall-bands の先端 279e |
| T-V2-FLOW3 | P0 | formwork-sol | done | 上流から順に 3: 支えと部材の形（S5・S6）— 実寸の梁の両端に支えが付き、部材の形が決まり、人への問いが束ねられるようにする | T-V2-FLOW2, T-V2-FLOW1B | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW3.md／枝 feat/wall-bands の先端 8 |
| T-V2-FLOW2B | P0 | formwork-sol | done | 上流から順に 2 の 2 回目: リスト — 読まれていない表を読み、階ごとの断面を分け、通り芯の名前を部材の符号から外す | T-V2-FLOW3 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW2B.md／枝 feat/wall-bands の先端  |
| T-V2-AIPORT1-A | P0 | formwork-audit | done | 監査役（Codex）: AI を呼ぶ口と答えの受け取り（T-V2-AIPORT1・T-V2-REALFIX1 で作ったコード）を設計書と照らして読む | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-AIPORT1-A.md／枝 codex/audit の先端 |
| T-V2-S5-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S5 で作ったコードを設計書と照らして読む | T-V2-S5 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S5-A.md／枝 codex/audit の先端 ad65 |
| T-V2-FLOW4 | P0 | formwork-sol | done | 上流から順に 4: 符号（S4）— 破線の線片を 1 本につないでから、符号を梁の線の対に結び、決まらない物は設計書の形で束ねて次の段へ渡す | T-V2-FLOW2B | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW4.md／枝 feat/wall-bands の先端 9 |
| T-V2-FLOW5 | P0 | formwork-sol | done | 上流から順に 5: 支え（S5）— 線と符号が決まった梁の両端に支えが付くようにする | T-V2-FLOW4 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW5.md／枝 feat/wall-bands の先端 7 |
| T-V2-FLOW6 | P0 | formwork-sol | done | 上流から順に 6: 土台の凡例と注記（S2）— AI を呼ぶ条件と人への問いを設計書どおりにする。リストの段（S3）の人の答えの受け口も直す | T-V2-FLOW5 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW6.md／枝 feat/wall-bands の先端 e |
| T-V2-FLOW4B | P0 | formwork-sol | done | 上流から順に 4 の 2 回目: 符号（S4）— 引出線の取り過ぎを直し、幅が合う対がある符号はその対に結ばれるようにする | T-V2-FLOW6, T-V2-PRE16, T-V2-FLOW4-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-FLOW4B.md／枝 feat/wall-bands の先端  |
| T-V2-S6 | P0 | formwork-sol | done | 読取のハーネス v2: S6 部材の形（梁 → 床 → 壁） | T-V2-S5, T-V2-S5-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S6.md／枝 feat/wall-bands の先端 8e4e |
| T-CLEAN1 | P0 | formwork-sol | done | 毎回読まれる AGENTS.md と HANDOFF.md の現在地を v2 に合わせる（古い情報で動かないように） | T-V2-S2 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-CLEAN1.md／枝 feat/wall-bands の先端 1a9 |
| T-V2-AIFIX1 | P0 | formwork-sol | done | 読取のハーネス v2: AI を呼ぶ口の直し（監査 T-V2-AIPORT1-A の 直す 15 件） | T-V2-AIPORT1-A, T-V2-FLOW6 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-AIFIX1.md／枝 feat/wall-bands の先端  |
| T-V2-AIFIX1-A | P0 | formwork-audit | done | 監査役（Codex）: AI を呼ぶ口の直し（T-V2-AIFIX1）で、監査 T-V2-AIPORT1-A の指摘が本当に直ったかを確かめる | T-V2-AIFIX1 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-AIFIX1-A.md／枝 codex/audit の先端  |
| T-V2-S6-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S6 で作ったコードを設計書と照らして読む | T-V2-S6 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S6-A.md／枝 codex/audit の先端 ad65 |
| T-V2-S7 | P0 | formwork-sol | done | 読取のハーネス v2: S7 高さ | T-V2-S6, T-V2-S6-A, T-V2-FLOW3, T-V2-FLOW2B, T-V2-FLOW4, T-V2-FLOW5, T-V2-AIFIX1, T-V2-FLOW6, T-V2-FLOW4B | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S7.md／枝 feat/wall-bands の先端 07a5 |
| T-V2-S7-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S7 で作ったコードを設計書と照らして読む | T-V2-S7 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S7-A.md／枝 codex/audit の先端 ad65 |
| T-V2-S8 | P0 | formwork-sol | done | 読取のハーネス v2: S8 突き合わせ | T-V2-S7, T-V2-S7-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S8.md／枝 feat/wall-bands の先端 d164 |
| T-V2-S8-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S8 で作ったコードを設計書と照らして読む | T-V2-S8 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S8-A.md／枝 codex/audit の先端 ad65 |
| T-V2-DBTEST | P0 | formwork-sol | done | 読取のハーネス v2: データベースが要る試験 1 本を、データベースなしで流す試験の組（test_harness_v2_*.py）から外に出す（先回り・通し役の確かめを通すため） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-DBTEST.md／枝 feat/wall-bands の先端  |
| T-V2-S9 | P0 | formwork-sol | done | 読取のハーネス v2: S9 検算 | T-V2-S8, T-V2-S8-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S9.md／枝 feat/wall-bands の先端 2be8 |
| T-V2-TAGSUP | P0 | formwork-sol | assigned | 読取のハーネス v2: 支え（独立基礎・柱の台など）を、符号の文字と断面の寸法から起こす（閉じた輪郭だけに頼らない・寸法の分かっている四角を探す・台の種類を決める・通り芯の名前を符号にしない） | T-V2-Q7SHOW | ― |  |
| T-V2-S9-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S9 で作ったコードを設計書と照らして読む | T-V2-S9 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S9-A.md／枝 codex/audit の先端 ad65 |
| T-V2-BEAM1 | P0 | formwork-sol | ready | 読取のハーネス v2: 鉄骨造の基礎伏図 1 頁で、線・断面・両端の支え・高さがそろった梁を、数量の行（式と根拠つき）まで通す（止まる所を前から順に直す） | T-V2-TAGSUP | ― |  |
| T-V2-S10 | P0 | formwork-sol | done | 読取のハーネス v2: S10 人への質問 | T-V2-S9, T-V2-S9-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S10.md／枝 feat/wall-bands の先端 bc3 |
| T-V2-S10-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S10 で作ったコードを設計書と照らして読む | T-V2-S10 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S10-A.md／枝 codex/audit の先端 ad6 |
| T-V2-S11 | P0 | formwork-sol | done | 読取のハーネス v2: S11 計算と帳票 | T-V2-S10, T-V2-S10-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-S11.md／枝 feat/wall-bands の先端 4c8 |
| T-V2-S11-A | P0 | formwork-audit | done | 監査役（Codex）: T-V2-S11 で作ったコードを設計書と照らして読む | T-V2-S11 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/audit/T-V2-S11-A.md／枝 codex/audit の先端 ad6 |
| T-V2-END | P0 | formwork-sol | ready | 読取のハーネス v2: 最後の段の監査の直し（S11 の指摘を直す） | T-V2-S11, T-V2-S11-A, T-V2-AIPORT2, T-V2-Q8SHOW, T-V2-Q7SHOW, T-V2-TAGSUP, T-V2-BEAM1 | ― |  |
| T-V2-AIPORT2 | P0 | formwork-sol | done | 読取のハーネス v2: AI を呼ぶ口を通常の入口につなぐ（S11 まで・帳票まで）。2 棟で、原図から呼び出しが起き、答えが記録に入る事を確かめる | T-V2-AIFIX1-A | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-AIPORT2.md／枝 feat/wall-bands の先端 |
| T-V2-Q8SHOW | P0 | formwork-sol | done | 読取のハーネス v2: 支えの種類の問い（Q8）の見せ方と受け取りを直す（切り出しの範囲と解像度・対象の赤い枠・選択肢「支えではない」・指示文の差し替え） | T-V2-AIPORT2 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-Q8SHOW.md／枝 feat/wall-bands の先端  |
| T-V2-Q7SHOW | P0 | formwork-sol | done | 読取のハーネス v2: 符号と梁の問い（Q7）の候補の作り方・見せ方・受け取りを直す（破線の切れ端をつなぐ・リストの幅 0.5〜1.5 倍で絞る・近さで 2 組に絞らず 6 組まで色と記号で見せる・線を共有する候補は人へ・指示文の差し替え） | T-V2-Q8SHOW | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/sol/T-V2-Q7SHOW.md／枝 feat/wall-bands の先端  |
| T-V2-END-A | P0 | formwork-audit | ready | 監査役（Codex）: 全部の段を通して、決まりと手がコードと試験に入っているかを読む | T-V2-END, T-V2-AIPORT2 | ― |  |
| T-V2-FIX1 | P0 | formwork-sol | ready | 読取のハーネス v2: 直しの回 1（監査 T-V2-END-A の 直す を直す） | T-V2-END-A | ― |  |
| T-V2-FIX1-A | P0 | formwork-audit | ready | 監査役（Codex）: 直しの回 1 で、監査 T-V2-END-A の指摘が本当に直ったかを確かめる | T-V2-FIX1 | ― |  |
| T-V2-FIX2 | P0 | formwork-sol | ready | 読取のハーネス v2: 直しの回 2（監査 T-V2-FIX1-A の 直す を直す） | T-V2-FIX1-A | ― |  |
| T-V2-FIX2-A | P0 | formwork-audit | ready | 監査役（Codex）: 直しの回 2 で、監査 T-V2-FIX1-A の指摘が本当に直ったかを確かめる | T-V2-FIX2 | ― |  |
| T-V2-WIRE | P1 | formwork-ahead1 | done | 下調べ（読むだけ）: 読取のハーネス v2 を製品の道（取込の API・画面）につなぐのに要る事を 1 枚にまとめる | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/ahead1/T-V2-WIRE.md／枝 codex/ahead1 の先端 69 |
| T-W5 | P1 | trunk | done | W5 読取の仕組みの段 2（仕分け・図の検出・図ごとの読み） | ― | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunk T-W5 → 幹の記録 /home/syou/.claude/auto |
| T-E0 | P1 | trunk | done | 積算士の判断表：公共建築数量積算基準（令和5年改定）・元請の躯体拾いルール・描き方の知識から、型枠の拾い方の判断を出典つきの表にする | ― | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunke0 T-E0 → 幹の記録 /home/syou/.claude/au |
| T-G0 | P1 | trunk | done | 黄金の図の組：構造図と意匠図の図 30〜50 枚に規則で正解を付け、製品の読取を実際の AI で流して 3 つの数を出す | ― | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-G0 → 幹の記録 /home/syou/.claude/aut |
| T-G1 | P1 | trunk | done | 見直し（2026-11-29）: 黄金の図の組で、数量を作っている取込の道も採点する | T-G0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-G1 → 幹の記録 /home/syou/.claude/aut |
| T-V2-P3 | P1 | formwork-v2prep | done | 先回り（Codex）: S3 のリストの読みの部品を別の枝で先に作る（3-1〜3-5） | T-V2-S1 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-P3.md／枝 codex/v2-prep の先端 ccb |
| T-V2-THIN | P1 | formwork-v2prep | done | 先回り（Codex）: 細い道を一本通す（イエローハットの柱 1 本を受付から帳票の 1 行まで・つなぎ目の穴を探す） | T-V2-P3 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/v2prep/T-V2-THIN.md／枝 codex/v2-prep の先端 0 |
| T-M1 | P1 | trunk | done | 図面を読む AI を Claude Fable 5.1 → 5.2 に替える（翔さんの決定・約 2 割安い） | ― | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-M1 → 幹の記録 /home/syou/.claude/aut |
| T-C6 | P1 | trunk | ready | C6 質問から帳票まで（隔離環境・2 枚） | S13, T-V2-END | ― |  |
| T-C9 | P1 | trunk | ready | C9 公開環境で実際の AI の通し（条件 2） | T-C6, T-V2-END | ― |  |
| T-I0 | P1 | trunk | ready | Codex の 2 担当の済んだ成果のうち、効く物を作業の枝へ取り込む（2026-11-29 見直し） | T-V2-END | ― |  |
| T-D2 | P1 | trunk | done | 岐阜の基礎梁の残り 15 本: 製品の読みを直す（XA3a の台・小さな伏図の特記・小梁の端・EV ピット脇の Fb210A） | ― | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-D2 → 幹の記録 /home/syou/.claude/aut |
| T-S0 | P1 | trunk | done | 積算士の判断（2026-11-29 09:3x）: 縮尺を図面から必ず決める。岐阜の読んだ図 29 のうち 28 で縮尺が決まらず、寸法が 1 つも出ていない | T-G0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-S0 → 幹の記録 /home/syou/.claude/aut |
| T-V0 | P1 | trunk | done | 物差しを足す: 独立の拾い（部材別の期待値）との関門。最初は岐阜の基礎梁 129 本 | T-K0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-V0 → 幹の記録 /home/syou/.claude/aut |
| G23 | P1 | formwork-guard | done | 岐阜の基礎梁の期待値 129 行を、作った役と別に原図で確かめる（物差しが、作った会話の思い込みでないか） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G23.md／枝 codex/guard の先端 c25c517a5 |
| S18 | P1 | formwork-test-speed | done | T-D0（底盤の既定）と T-B1（両端をコードで決める）の受け入れ試験を先に書く | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S18.md／枝 codex/test-speed の先端  |
| T-M0 | P1 | trunk | done | 決定 23: 取込の道を土台にして、図ごとの読みの寸法・通り芯・縮尺を足し、1 本の読みの道にする | T-S0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-M0 → 幹の記録 /home/syou/.claude/aut |
| T-D0 | P1 | trunk | done | 確定の判断を既定にする。最初は底盤: 記号 FS・耐圧スラブは、人の答えを待たずに底盤として扱う | T-V0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-D0 → 幹の記録 /home/syou/.claude/aut |
| T-V2 | P1 | trunk | done | 物差しを 2 棟目へ: イエローハットの基礎梁・独立基礎・柱の台を、期待値と部材ごとに測る | T-V0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-V2 → 幹の記録 /home/syou/.claude/aut |
| T-D1 | P1 | trunk | done | 岐阜の基礎梁の面積が合わない残り 29 本を、4 つの型ごとに原因を決めて直す（期待値 v3.1 で 100／129） | T-V2 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-D1 → 幹の記録 /home/syou/.claude/aut |
| T-B1 | P1 | trunk | done | 大梁・基礎梁の両端を、符号の文字の位置と向き・通り芯の寸法・支えからコードで決める。AI は決まらない物の判断だけ | T-V0, T-D0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-B1 → 幹の記録 /home/syou/.claude/aut |
| T-X1 | P1 | trunk | deferred | 決定 29: 基礎で確かめた考え方を、柱・大梁・小梁・床・壁にまとめて入れる | ― | ― |  |
| T-V1 | P1 | trunk | done | 区分 2: 基礎柱 75 か所と基礎小梁（区画を通す 13 本）を、部材別の期待値の関門に通す | T-B1 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-V1 → 幹の記録 /home/syou/.claude/aut |
| T-W6 | P1 | trunk | deferred | W6 段 3（消し込み・自己検証・読みの揺れの守り） | T-W5, T-A1 | ― |  |
| T-X0 | P1 | trunk | done | 積算士の判断（2026-11-29 09:3x）: 1 つの部材の読みの食い違いで、その階の全部を見送らない | T-G0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-X0 → 幹の記録 /home/syou/.claude/aut |
| G24 | P1 | formwork-guard | done | イエローハットの期待値を、作った役と別に原図で確かめる（G23 と同じ進め方） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G24.md／枝 codex/guard の先端 2cab5d565 |
| T-K0 | P1 | trunk | done | 決定 24: 工区（施工の範囲）を最初に決めてから読む。AI が工区の境を読み、人が自分の工区を選び、コードが部材を範囲で切る | ― | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-K0 → 幹の記録 /home/syou/.claude/aut |
| T-P1 | P1 | trunk | done | AI への指示を「積算士として、型枠を拾うために読む」にする（2026-11-29 翔さん「プロンプトが弱かったのでは」） | T-E0 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-P1 → 幹の記録 /home/syou/.claude/aut |
| T-G2 | P1 | trunk | done | 物差しを直す: Codex の独立照合（G19）で黄金の図の組の正解 100 値のうち 19 が不一致・3 が保留。正解の規則を直して版を上げ、測り直す | T-G1 | ― | check 合格: bash ~/.claude/autorun/board/checks.sh trunkm T-G2 → 幹の記録 /home/syou/.claude/aut |
| T-Q0 | P1 | trunk | deferred | 確かめの土台（イレギュラーの DB と裏の仕組み）: 読みの確かめ・図面の質疑・人の答え・現場ごとの決めごとを 1 つの表で持つ | T-E0 | ― |  |
| T-R0 | P1 | trunk | deferred | 幾何の計算の結果を読み返す段（2026-11-29 翔さん「仮置きで幾何へ → 結果をもう一度 AI に戻して読みに行く仕組みも要る」） | T-Q0 | ― |  |
| T-F0 | P1 | trunk | deferred | 決定 23: 取込の道が取り込まない構造の図（軸組図 4・詳細図 1・構造図の断面 1）を取り込む。意匠図 14 はその次（T-A1） | T-S0, T-X0 | ― |  |
| G27 | P1 | formwork-guard | deferred | 決定 29 の抜き取り: 岐阜の柱・大梁・小梁・床・壁を区分ごとに 5 本ずつ原図で手計算し、製品と比べる | ― | ― |  |
| S15 | P1 | formwork-test-speed | done | 答えの棚の岐阜の全部の流し（約 44 分）を、結果を変えずに縮める | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S15.md／枝 codex/test-speed の先端  |
| G18 | P1 | formwork-guard | done | 幹の「済」を、作った役と別に確かめる道具（測る役・2026-11-29 決定 19 の作る役と測る役を分ける） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G18.md／枝 codex/guard の先端 22df08eaf |
| S19 | P1 | formwork-test-speed | done | フロントの試験を全部通す・E2E を流せるようにする（条件 2・5 の土台） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S19.md／枝 codex/test-speed の先端  |
| S20 | P1 | formwork-test-speed | done | 条件 2 の空運転を今の製品で流し直す（取込→質問→前提のまとめ→積算→Excel・PDF） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S20.md／枝 codex/test-speed の先端  |
| G25 | P1 | formwork-guard | done | 条件 4 の残り（署名鍵の交換・WSL ごと止まった時の見張り）を、翔さんが手を動かすだけの形にする | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G25.md／枝 codex/guard の先端 7dac28b49 |
| G19 | P1 | formwork-guard | done | 黄金の図の組の正解を、作った役と別に確かめる（物差しが自分で作った物でないか） | G18 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G19.md／枝 codex/guard の先端 e8a349889 |
| G20 | P1 | formwork-guard | done | 幹の T-X0（階全体を見送らない）の済を、作った役と別に確かめる | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G20.md／枝 codex/guard の先端 e8a349889 |
| G21 | P1 | formwork-guard | done | 済の独立照合の道具を、前後の測定行と依存の確認試験まで自動で扱えるようにする | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G21.md／枝 codex/guard の先端 1b0a7a471 |
| S16 | P1 | formwork-test-speed | done | T-S0（縮尺を図面から必ず決める）の受け入れ試験を先に書く | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S16.md／枝 codex/test-speed の先端  |
| G22 | P1 | formwork-guard | done | 幹の T-K0（工区を最初に決めて読む）の済を、作った役と別に確かめる | T-K0, G21 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G22.md／枝 codex/guard の先端 c25c517a5 |
| S17 | P1 | formwork-test-speed | done | T-B1（大梁・基礎梁は支えから支えへ架ける）の受け入れ試験を先に書く | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S17.md／枝 codex/test-speed の先端  |
| T-A1 | P1 | trunk | deferred | 読む土台：構造図（伏図・断面図・軸組図）と意匠図（平面詳細図・矩計図・階段詳細図・仕上表）を読み、通り芯で突き合わせる | T-W5, T-G0, T-F0 | ― |  |
| T-N0 | P1 | trunk | deferred | 種類と式を足す: 増打ち（ふかし）を親の部材の面に付く物として持つ。設備基礎を部材の種類にする | T-V0 | ― |  |
| S12 | P1 | formwork-test-speed | done | W5 の試験を先に書く | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S12.md／枝 codex/test-speed の先端  |
| T-W7 | P1 | trunk | deferred | W7 段 4（質問の作り直し・名前の統一） | T-W6 | ― |  |
| S13 | P1 | formwork-test-speed | done | 2 枚の図面での通しの検証の準備 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S13.md／枝 codex/test-speed の先端  |
| G15 | P2 | formwork-guard | done | GitHub への自動の同期が正しく動いているかの確かめ | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G15.md／枝 codex/guard の先端 06da403bc |
| G11 | P2 | formwork-guard | done | W3 の準備（DEBUG を切る・口を閉じる・応答の設定） | ― | ― | 問いは答えた（2026-11-28 翔さん承認・Plan A）。準備の続きは G11b |
| G11b | P2 | formwork-guard | done | 署名の鍵を Plan A で入れる仕組みの準備（G11 の答え） | G11 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G11b.md／枝 codex/guard の先端 4ac38afe4 |
| T-R1 | P2 | trunk | ready | 判断表の候補 2 件を決めて ESTIMATOR_RULES に入れる（梁の端の小口・柱より広い梁の小口の帯） | T-V2-S2 | ― |  |
| T-W3 | P2 | trunk | ready | W3 守りの設定（保守の窓 1 回・夜間） | G11, G12, T-V2-END | ― |  |
| T-C10 | P2 | trunk | ready | C10 止まらない・失わないの残り（条件 4） | G13, G14, T-W3, T-V2-END | ― |  |
| G26 | P2 | formwork-guard | done | semgrep（動かさずにコードの弱点を探す道具）を formwork-cad に当て、守りの点検に入れるかを決める | G25 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G26.md／枝 codex/guard の先端 13c868e68 |
| G12 | P2 | formwork-guard | done | 退避の写しを WSL の外へ（W3-c） | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G12.md／枝 codex/guard の先端 06da403bc |
| G13 | P2 | formwork-guard | done | 隔離環境でのバックアップからの復旧の実演 | G12 | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G13.md／枝 codex/guard の先端 43801e5b3 |
| S14 | P2 | formwork-test-speed | done | 全体試験の時間を品質を落とさず縮める | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/test-speed/S14.md／枝 codex/test-speed の先端  |
| G14 | P2 | formwork-guard | done | 署名の鍵・暗号の鍵の交換の手順の準備 | G11b | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G14.md／枝 codex/guard の先端 fec0b0ad3 |
| T-C8 | P3 | trunk | ready | C8 公開中の 15 案件の再計算とお知らせ（条件 3） | T-C6, T-V2-END | ― |  |
| T-C11 | P3 | trunk | ready | C11 檀社長の通し（条件 6） | T-C9, T-C8, T-C10, T-V2-END | ― |  |
| G16 | P3 | formwork-guard | done | W10 の依存と脆弱性の調べと更新の計画 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G16.md／枝 codex/guard の先端 fec0b0ad3 |
| G17 | P3 | formwork-guard | done | PC を止めると全部止まる問題の対策の検討 | ― | ― | 報告 /home/syou/reports/autorun/formwork-cad/lanes/guard/G17.md／枝 codex/guard の先端 fec0b0ad3 |
| S21 | P3 | formwork-test-speed | deferred | promptfoo（AI への指示文の試験道具）を、今の黄金の図の組の採点と重ねずに使えるかの試し | ― | ― |  |
| T-W8W9 | P4 | trunk | deferred | W8・W9（学習・どんな資料でも） | ― | ― |  |

## 渡さなかった理由

- formwork-audit: 安全に渡せる作業が無い（未済の依存か承認待ち: T-V2-END-A, T-V2-FIX1-A, T-V2-FIX2-A）
- formwork-guard: 安全に渡せる作業が無い（板に残りが無い）
- formwork-test-speed: 安全に渡せる作業が無い（板に残りが無い）
- trunk: 幹のループが止まっている（PAUSED/STOP/未稼働）
