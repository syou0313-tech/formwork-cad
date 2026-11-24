#!/usr/bin/env bash
# formwork-cad の日次バックアップ（2026-07-28 フェーズ0-7 で新設 / 2026-08-03 段階5-4 で図面原本を追加
#                                / 2026-08-04 段階5-確定で「失敗が緑になる」経路を全部潰した）
#
# 何を守るか:
#   (1) DB（pg_dump）      … 部材・数量・承認スナップショット
#   (2) 図面原本（uploads）… 部材の source_drawing_id / source_page / source_bbox が指す先。
#                            これを失うと台帳のリンクだけが残り、視覚検算が無価値になる。
#   ※ 図面はさらに .gitignore で git 管理からも外れているため、ここが唯一の複製になる。
#
# 【この版で潰した「沈黙」（2026-08-04 の敵対検証で実測された4経路）】
#   1. pg_dump が異常終了すると set -e がスクリプトごと殺し、FAILED も出ないまま
#      20バイトのゴミが残り、同日2回目が「本日分は取得済み」で緑になっていた
#      → 終了コードを握らずに受け、失敗物は必ず隔離する（BACKUP_DIR に残さない）
#   2. pg_dump が rc=0 で空を吐くと `[ -s ]` を通過し「backup ok(DB) (4.0K)」と成功報告
#      → 中身を検査する（gzip として読める / 終端行がある / 主要テーブルの定義がある）
#   3. tar -tzf が壊れたアーカイブで落ちるとメッセージ無しで exit 2、壊れた物が残って
#      翌実行が skip
#      → 一覧化の失敗を捕まえ、壊れた物は隔離する
#   4. `select path from drawings` だけが失敗すると照合ループが0周し
#      「台帳N件すべて収録」と嘘の成功
#      → 読めた行数を件数と突き合わせ、一致しなければ照合していないと言う
#   ＋ 不良世代が14世代枠を食って正常な最古世代を押し出す問題も、
#      不良物を quarantine/ へ隔離することで解消（消さない・数えない）
#
# 対象構成（既定は開発。本番は FORMWORK_ENV=prod）:
#   FORMWORK_ENV=dev   … docker-compose.dev.yml  / formwork_dev  / ~/backups/formwork-cad
#   FORMWORK_ENV=prod  … docker-compose.prod.yml / formwork_prod / ~/backups/formwork-cad-prod
#   本番の down -v の直前に取るのはこちら。dev のまま実行すると
#   「開発DBを退避して成功と報告する」（2026-08-04 の検証で指摘された空振り）
#
# 登録先: syou の crontab（起動時 + 毎日12:00 の2本。WSL は常時起動でないため）
#   @reboot sleep 180 && bash ~/Projects/formwork-cad/scripts/db_backup.sh >> ~/backups/formwork-cad/backup.log 2>&1
#   0 12 * * * bash ~/Projects/formwork-cad/scripts/db_backup.sh >> ~/backups/formwork-cad/backup.log 2>&1
#   （bash で呼ぶのは、実行権限が外れても動くように。2026-11-06〜10 に見張りの方が権限切れで止まっていた）
# 保持: 各14世代（それ以前は自動削除）／不良世代は quarantine/ に隔離して14世代保持
# 復元手順: docs/backup-restore.md（DB・図面の両方。片方だけ戻しても整合しない）
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_NAME="${FORMWORK_ENV:-dev}"

case "${ENV_NAME}" in
    dev)
        COMPOSE_FILE="${PROJECT_DIR}/docker-compose.dev.yml"
        DB_NAME="formwork_dev"
        DEFAULT_BACKUP_DIR="${HOME}/backups/formwork-cad"
        DC_ARGS=(-f "${COMPOSE_FILE}")
        ;;
    prod)
        COMPOSE_FILE="${PROJECT_DIR}/docker-compose.prod.yml"
        DB_NAME="formwork_prod"
        DEFAULT_BACKUP_DIR="${HOME}/backups/formwork-cad-prod"
        ENV_FILE="${FORMWORK_ENV_FILE:-${PROJECT_DIR}/.env.prod}"
        if [ ! -f "${ENV_FILE}" ]; then
            echo "$(date '+%F %T') backup FAILED: ${ENV_FILE} がありません（本番構成は --env-file が要ります）" >&2
            exit 1
        fi
        DC_ARGS=(--env-file "${ENV_FILE}" -f "${COMPOSE_FILE}")
        ;;
    *)
        echo "$(date '+%F %T') backup FAILED: FORMWORK_ENV は dev か prod です（受け取った値: ${ENV_NAME}）" >&2
        exit 1
        ;;
esac

# 退避先。実走検証で運用中の世代を汚さないよう env で差し替えられるようにしてある
BACKUP_DIR="${FORMWORK_BACKUP_DIR:-${DEFAULT_BACKUP_DIR}}"
# 不良世代の隔離先。消さずに退避する（部分アーカイブは復旧に使えることがある）が、
# 正常世代と同じ棚には置かない（14世代枠を食って正常な最古世代を押し出すため）
QUARANTINE_DIR="${BACKUP_DIR}/quarantine"
KEEP=14
mkdir -p "${BACKUP_DIR}"

dc() { docker compose "${DC_ARGS[@]}" "$@"; }
log() { echo "$(date '+%F %T') $*"; }
err() { echo "$(date '+%F %T') $*" >&2; }

# 名前があるだけでは、途中停止で残った退避と成功済みを区別できない。
# 内容の検査に通った直後の指紋を種類ごとに1つ記録する（同日スキップの写し用）。
# 記録の失敗も本体の終了値には混ぜず、写し側が成功確認なしとして知らせる。
mark_mirror_ready() {
    local file="$1" kind="$2" temp
    if ! temp="$(mktemp "${BACKUP_DIR}/.mirror-ready.XXXXXX")"; then
        err "backup mirror FAILED: 成功確認の印を作れません（本体の退避の成功は維持）"
        return 0
    fi
    if (cd "${BACKUP_DIR}" && sha256sum -- "$(basename "${file}")") > "${temp}" \
        && mv -f -- "${temp}" "${BACKUP_DIR}/.${DB_NAME}-${kind}-mirror-ready"; then
        return 0
    fi
    rm -f -- "${temp}"
    err "backup mirror FAILED: 成功確認の印を保存できません（本体の退避の成功は維持）"
}

# 不良物を隔離する。BACKUP_DIR に残すと
#   (a) has_today が「本日分は取得済み」と誤判定して再取得されない
#   (b) 14世代の枠を食って正常な最古世代が消える
# の2つが同時に起きる。かといって削除すると部分復旧の材料まで失う
quarantine() {
    local f="$1" why="$2"
    [ -e "${f}" ] || return 0
    mkdir -p "${QUARANTINE_DIR}"
    if mv -f "${f}" "${QUARANTINE_DIR}/" 2>/dev/null; then
        err "  → 隔離: ${QUARANTINE_DIR}/$(basename "${f}")（${why}。正常世代としては数えません）"
    else
        rm -f "${f}"
        err "  → 隔離できなかったので削除: $(basename "${f}")（${why}）"
    fi
}

TODAY=$(date +%Y%m%d)
STAMP=$(date +%Y%m%d_%H%M%S)
DB_OUT="${BACKUP_DIR}/${DB_NAME}_${STAMP}.sql.gz"
FILES_OUT="${BACKUP_DIR}/formwork_uploads_${STAMP}.tar.gz"
STATUS=0

TMPFILES=()
cleanup() { [ ${#TMPFILES[@]} -eq 0 ] || rm -f "${TMPFILES[@]}"; }
trap cleanup EXIT
mktmp() { local t; t="$(mktemp)"; TMPFILES+=("${t}"); echo "${t}"; }

# 同日実行済みならその部位だけスキップ（@reboot と 12:00 の二重発火対策）。
# DB と図面を別々に判定するのは、片方が失敗した日に再実行で取り直せるようにするため。
# 不良物は quarantine/ へ退けるので、失敗した日の次の実行は必ず取り直しに入る
has_today() { ls "${BACKUP_DIR}"/"$1"_"${TODAY}"_* >/dev/null 2>&1; }

# ---------------------------------------------------------------- DB
if has_today "${DB_NAME}"; then
    log "skip(DB): 本日分は取得済み"
else
    DUMP_ERR="$(mktmp)"
    DUMP_RC=0
    # rc を握りつぶさない。set -e に殺されると FAILED も出ず、図面セクションごと飛ぶ
    dc exec -T db pg_dump -U postgres "${DB_NAME}" 2>"${DUMP_ERR}" | gzip > "${DB_OUT}" || DUMP_RC=$?

    if [ "${DUMP_RC}" -ne 0 ]; then
        err "backup FAILED(DB): pg_dump が異常終了 rc=${DUMP_RC}（${DB_NAME}）: $(tr '\n' ' ' < "${DUMP_ERR}" | tail -c 300)"
        quarantine "${DB_OUT}" "pg_dump 異常終了"
        STATUS=1
    else
        # 中身を検査する。「空でないこと」は検査にならない（中身ゼロでも gzip は約20バイトになる）。
        #   1) gzip として読めるか（書き込みが途中で切れていないか）
        #   2) pg_dump の終端行があるか（出力が最後まで書けたか）
        #   3) 主要テーブルの定義があるか（別DB・空DBを掴んでいないか）
        DUMP_BAD=""
        if ! gunzip -t "${DB_OUT}" 2>/dev/null; then
            DUMP_BAD="gzip として読めない（書き込みが途中で切れた疑い）"
        else
            # 3項目を1パスで数える。
            # `gunzip -c | grep -q` にしてはいけない: grep -q は最初の一致で抜けるため
            # gunzip が SIGPIPE で死に、pipefail が「不正」と誤判定する
            # （この版の作成中に実際に踏んで、正常なダンプが FAILED になった）。
            # awk は最後まで読むので SIGPIPE が起きない
            DUMP_STATS=""
            DUMP_STATS="$(gunzip -c "${DB_OUT}" 2>/dev/null | awk '
                { bytes += length($0) + 1 }
                /PostgreSQL database dump complete/ { term = 1 }
                /CREATE TABLE public\.members/      { members = 1 }
                END { print bytes+0, term+0, members+0 }')" || DUMP_STATS=""
            read -r DUMP_BYTES DUMP_TERM DUMP_MEMBERS <<<"${DUMP_STATS:-0 0 0}"
            if [ "${DUMP_BYTES}" -lt 1024 ]; then
                DUMP_BAD="展開後 ${DUMP_BYTES} バイトしかない（pg_dump が rc=0 で空を吐いた疑い）"
            elif [ "${DUMP_TERM}" -ne 1 ]; then
                DUMP_BAD="終端行 'PostgreSQL database dump complete' が無い（出力が最後まで書けていない）"
            elif [ "${DUMP_MEMBERS}" -ne 1 ]; then
                DUMP_BAD="members テーブルの定義が無い（別のDB／未移行のDBを掴んだ疑い）"
            fi
        fi

        if [ -n "${DUMP_BAD}" ]; then
            err "backup FAILED(DB): ダンプの中身が不正: ${DUMP_BAD}"
            quarantine "${DB_OUT}" "ダンプ不正"
            STATUS=1
        else
            log "backup ok(DB): $(basename "${DB_OUT}") ($(du -h "${DB_OUT}" | cut -f1) / 展開後 ${DUMP_BYTES} バイト)"
            mark_mirror_ready "${DB_OUT}" db
            # 14世代を超えた分を削除（隔離済みの不良物はこの glob に入らない）
            ls -1t "${BACKUP_DIR}"/"${DB_NAME}"_*.sql.gz | tail -n +$((KEEP + 1)) | xargs -r rm -f
        fi
    fi
fi

# ---------------------------------------------------------------- 図面原本
if has_today formwork_uploads; then
    log "skip(図面): 本日分は取得済み"
else
    # 保管場所はコード（drawing_service._upload_root）に聞く。ここでパスを決め打ちすると
    # 保管先が変わった日に「空のバックアップを成功と報告する」事故になる
    UPLOAD_ROOT="$(dc exec -T backend python -c \
        'from src.services.drawing_service import _upload_root; print(_upload_root())' \
        2>/dev/null | tr -d '\r' | tail -n 1 || true)"
    if [ -z "${UPLOAD_ROOT}" ]; then
        err "backup FAILED(図面): 保管場所を特定できません（backendコンテナ停止の可能性）"
        exit 1
    fi

    # 台帳（drawings）の件数。「実体0件でも成功」と言わないための突き合わせ基準
    DB_DRAWINGS="$(dc exec -T db psql -U postgres -d "${DB_NAME}" -t -A \
        -c 'select count(*) from drawings' 2>/dev/null | tr -d '[:space:]' || true)"
    if ! [[ "${DB_DRAWINGS}" =~ ^[0-9]+$ ]]; then
        err "backup FAILED(図面): 台帳(drawings)の件数を取得できません（dbコンテナ停止の可能性）"
        exit 1
    fi

    # コンテナ側で固める（ホストのマウント構成に依存しない＝本番構成でもそのまま使える）。
    # *.thumb.png / *.view.png は原本から再生成されるキャッシュなので対象外。
    # import_*.tmp は取込の一時ファイル（復元で書き戻す意味がない）ので対象外。
    # 原本さえ戻れば視覚トレースは再構築できる（復元検証もこの前提で行っている）
    # tar のエラーは握りつぶさず本文に出す（「なぜ取れなかったか」が消えると復旧できない）
    TAR_ERR="$(mktmp)"
    TAR_RC=0
    dc exec -T backend tar -czf - -C "${UPLOAD_ROOT}" \
        --exclude='*.thumb.png' --exclude='*.view.png' --exclude='import_*.tmp' . \
        > "${FILES_OUT}" 2>"${TAR_ERR}" || TAR_RC=$?
    if [ "${TAR_RC}" -ne 0 ]; then
        err "backup ERROR(図面): tar が異常終了 rc=${TAR_RC}（${UPLOAD_ROOT}）: $(tr '\n' ' ' < "${TAR_ERR}" | tail -c 300)"
        STATUS=1
    fi

    if [ ! -s "${FILES_OUT}" ]; then
        rm -f "${FILES_OUT}"
        err "backup FAILED(図面): 空アーカイブ（${UPLOAD_ROOT} を読めていない）"
        exit 1
    fi

    # 中身を数える。tar は空ディレクトリだけでも数百バイトになるので、
    # ファイルサイズが 0 でないことは「図面が入っている」証明にならない。
    # 一覧化そのものが失敗する（書き込みが途中で切れた等）ケースを set -e に殺させない。
    # 殺されると FAILED も INCOMPLETE も出ないまま壊れた物が残り、翌実行が skip する
    LIST="$(mktmp)"
    LIST_RC=0
    tar -tzf "${FILES_OUT}" > "${LIST}" 2>/dev/null || LIST_RC=$?
    if [ "${LIST_RC}" -ne 0 ]; then
        err "backup FAILED(図面): アーカイブを読み出せません rc=${LIST_RC}（壊れた書き込み／ディスク不足の疑い）"
        quarantine "${FILES_OUT}" "アーカイブ破損"
        exit 1
    fi
    ARCHIVED="$(grep -cE '^\./drawings/[^/]+/[0-9a-fA-F-]{36}\.(pdf|png|jpg|jpeg)$' "${LIST}" || true)"

    if [ "${ARCHIVED}" -eq 0 ]; then
        rm -f "${FILES_OUT}"
        if [ "${DB_DRAWINGS}" -gt 0 ]; then
            err "backup FAILED(図面): 台帳に ${DB_DRAWINGS} 件あるのに原本0件（${UPLOAD_ROOT} が空／保管場所の取り違え）"
        else
            err "backup FAILED(図面): 原本0件（台帳も0件）。保管済みのはずなら ${UPLOAD_ROOT} の消失を疑うこと"
        fi
        exit 1
    fi

    # 台帳の1件ずつがアーカイブに入っているかを照合する。
    # 件数比較だけだと、台帳に無い残骸ファイルが件数を埋めて
    # 「肝心の1件が欠けている」を見逃す（実際に残骸が2件ある）。
    #
    # 一覧の取得そのものが失敗すると、以前はループが0周して MISSING=0 のまま
    # 「台帳N件すべて収録」と嘘の成功を出していた。読めた行数を件数と突き合わせ、
    # 一致しないなら「照合できていない」と言う（照合しないまま成功と言わない）
    PATHS="$(mktmp)"
    PATHS_RC=0
    dc exec -T db psql -U postgres -d "${DB_NAME}" -t -A \
        -c 'select path from drawings' 2>/dev/null | tr -d '\r' > "${PATHS}" || PATHS_RC=$?
    PATH_ROWS="$(grep -c . "${PATHS}" || true)"
    if [ "${PATHS_RC}" -ne 0 ] || [ "${PATH_ROWS}" -ne "${DB_DRAWINGS}" ]; then
        err "backup FAILED(図面): 台帳の一覧を取得できません（件数 ${DB_DRAWINGS} 件に対し ${PATH_ROWS} 行 / rc=${PATHS_RC}）。1件ずつの照合ができていないため成功とは言いません: $(basename "${FILES_OUT}")"
        quarantine "${FILES_OUT}" "台帳との照合未実施"
        exit 1
    fi

    MISSING=0
    while IFS= read -r p; do
        [ -n "${p}" ] || continue
        # 保管先の根が何であれ drawings/ 以降は同じ形（save_upload が決めている）
        if ! grep -qxF "./drawings/${p##*/drawings/}" "${LIST}"; then
            err "  欠落: ${p}"
            MISSING=$((MISSING + 1))
        fi
    done < "${PATHS}"

    if [ "${MISSING}" -gt 0 ]; then
        # アーカイブは消さずに quarantine/ へ退ける（部分的にでも原本があるほうが復旧できる）。
        # ただし成功とは言わないし、正常世代としても数えない。
        # BACKUP_DIR から外れるので、同じ日の次の実行は skip せず取り直しに入る
        err "backup INCOMPLETE(図面): 台帳 ${DB_DRAWINGS} 件のうち ${MISSING} 件の実体が欠落: $(basename "${FILES_OUT}")"
        quarantine "${FILES_OUT}" "台帳 ${MISSING} 件の実体が欠落"
        STATUS=1
    else
        log "backup ok(図面): $(basename "${FILES_OUT}") ($(du -h "${FILES_OUT}" | cut -f1) / 原本${ARCHIVED}件 / 台帳${DB_DRAWINGS}件すべて収録)"
        if [ "${TAR_RC}" -eq 0 ]; then
            mark_mirror_ready "${FILES_OUT}" uploads
        fi
        # 14世代を超えた分を削除（隔離済みの不良物はこの glob に入らない）
        ls -1t "${BACKUP_DIR}"/formwork_uploads_*.tar.gz | tail -n +$((KEEP + 1)) | xargs -r rm -f
    fi
fi

# 隔離した不良世代も14世代で頭打ちにする（無限に溜めない）
if [ -d "${QUARANTINE_DIR}" ]; then
    ls -1t "${QUARANTINE_DIR}"/* 2>/dev/null | tail -n +$((KEEP + 1)) | xargs -r rm -f
fi

# 本体の DB・図面の両方が成功した時だけ写す。同日スキップでも写しは再試行する。
# 設定は専用ファイルか環境変数。失敗を本体の退避の終了値に混ぜない。
if [ "${STATUS}" -eq 0 ]; then
    python3 "${PROJECT_DIR}/scripts/backup_mirror.py" "${BACKUP_DIR}" "${DB_NAME}" "${TODAY}" \
        || err "backup mirror FAILED: 写しの処理を実行できません（本体の退避の成功は維持）"
fi

exit "${STATUS}"
