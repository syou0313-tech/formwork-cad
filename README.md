# 型枠工事積算システム - README

## 概要

型枠工事の積算業務を支援するWebアプリケーション

## 主な機能

- プロジェクト管理
- マスタデータ管理 (材料、労務、歩掛)
- 補正計算 (高所、狭小、冬季)
- 原価計算
- 在庫管理
- 実績データ分析

## 技術スタック

- **バックエンド**: FastAPI, Python 3.11
- **データベース**: SQLite
- **フロントエンド**: Vanilla JavaScript, HTML, CSS

## セットアップ

```bash
# Dockerで起動
docker-compose up -d

# ブラウザでアクセス
http://localhost:8000
```

## API仕様

詳細は `docs/API_SPEC.md` を参照

## ユーザーマニュアル

詳細は `docs/USER_MANUAL.md` を参照

## 開発者

- 型枠工事積算システム開発チーム

## ライセンス

MIT License

---

**最終更新**: 2025-12-07
