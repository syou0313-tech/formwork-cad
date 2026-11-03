@AGENTS.md

## Claude Code
- 起動は `~/Projects/formwork-cad` 直下から（この CLAUDE.md と `.claude/` を読ませるため）。このセッションは formwork-cad 専用。`~/.claude/projects/-home-syou/memory/` の他案件記憶と他案件ディレクトリを自発的に読まない。
- plan mode を使う領域: 積算式・丸め・控除条件、`backend/alembic/` のスキーマ、Next/React/Fabric 等のメジャー依存更新、稼働 dev スタックへの反映手順。新規プランは `HANDOFF.md` の `CURRENT_PLAN` ブロックに紐付ける（既存プランの有無を先に grep する）。
- 使ってよいスキル: `implementation-patterns`（数値境界・Failure Path First）、`code-review`、`security-review`（認証・組織スコープ・キー取扱い）、`run`（スタック起動確認）。`system-building` は既存製品のため対象外。
- `.claude/` は worktree 置き場（`.claude/worktrees/`）を兼ねる。`.gitignore` は `/.claude/*` を除外しつつ `settings.json` だけ追跡する（2026-11-04）。
- `.company/` への記録更新は依頼があれば可（2026-11-04 決定）。案件側の報告は `REPORT.md` でも可。サブエージェントの報告は自分でコマンドを実行して裏取りしてから `HANDOFF.md` に書く。
- `HANDOFF.md` の `CURRENT_PLAN` が参照する `~/.claude/plans/formwork-cad-*.md` は本機に存在しない（2026-11-04 確認）。再作成せず、幽霊参照として翔さんに報告する。
