// UIコンポーネントを生成する関数群 - 完全版

const components = {

    // ダッシュボードビュー(ホーム画面)
    dashboardView() {
        return `
            <div class="dashboard-container" style="max-width: 1200px; margin: 0 auto;">
                <header class="dashboard-header" style="text-align: center; margin-bottom: 3rem;">
                    <h2 style="font-size: 2rem; margin-bottom: 0.5rem;">🏗️ 型枠工事積算システム</h2>
                    <p class="dashboard-subtitle" style="font-size: 1.1rem; color: #64748b;">工事管理・積算・マスタ管理を一元化</p>
                </header>

                <div class="dashboard-grid" style="display: grid; grid-template-columns: repeat(auto-fit, minmax(300px, 1fr)); gap: 2rem;">
                    
                    <!-- 積算・プロジェクト管理 -->
                    <div class="dashboard-card primary-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem;">
                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">📋</div>
                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">プロジェクト管理</h3>
                        <p style="color: #64748b; margin-bottom: 2rem;">プロジェクト一覧・新規作成</p>
                        <div class="card-actions" style="width: 100%; display: flex; flex-direction: column; gap: 1rem;">
                            <button class="btn btn-primary" data-action="switchView" data-params="'projects'" style="width: 100%; padding: 1rem; font-size: 1.1rem;">プロジェクト一覧を見る</button>
                            <button class="btn btn-outline" data-action="showProjectForm" data-params="" style="width: 100%; padding: 0.8rem;">+ 新規作成</button>
                        </div>
                    </div>

                    <!-- 見積り・積算データ -->
                    <div class="dashboard-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem; border-top: 5px solid #10b981;">
                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">📊</div>
                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">見積り・積算</h3>
                        <p style="color: #64748b; margin-bottom: 2rem;">積算データの確認・編集</p>
                        <div class="card-actions" style="width: 100%;">
                            <button class="btn btn-secondary" data-action="switchView" data-params="'estimations'" style="width: 100%; padding: 1rem; font-size: 1.1rem; background: #10b981; color: white; border: none;">見積りデータを開く</button>
                        </div>
                    </div>

                    <!-- AI図面解析 -->
                    <div class="dashboard-card accent-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem; border-top: 5px solid #0ea5e9;">
                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">🤖</div>
                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">AI図面解析</h3>
                        <p style="color: #64748b; margin-bottom: 2rem;">図面(PDF)から自動積算</p>
                        <div class="card-actions" style="width: 100%;">
                            <button class="btn btn-accent" data-action="switchView" data-params="'pdf-analysis'" style="width: 100%; padding: 1.2rem; font-size: 1.2rem; background: #0ea5e9; color: white;">✨ 解析を開始する</button>
                        </div>
                    </div>

                    <!-- パネル割付シミュレーション (CAD) -->
                    <div class="dashboard-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem; border-top: 5px solid #8b5cf6;">
                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">📐</div>
                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">パネル割付(CAD)</h3>
                        <p style="color: #64748b; margin-bottom: 2rem;">寸法から割付シミュレーション</p>
                        <div class="card-actions" style="width: 100%;">
                            <button class="btn btn-secondary" data-action="showStandalonePanelLayout" data-params="" style="width: 100%; padding: 1rem; font-size: 1.1rem;">シミュレーターを開く</button>
                        </div>
                    </div>

                    <!-- 部材在庫管理 (New Phase 17) -->
                    <div class="dashboard-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem; border-top: 5px solid #f59e0b;">
                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">📦</div>
                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">部材在庫管理</h3>
                        <p style="color: #64748b; margin-bottom: 2rem;">在庫照会・引当て設定</p>
                        <div class="card-actions" style="width: 100%;">
                            <button class="btn btn-secondary" data-action="switchView" data-params="'inventory'" style="width: 100%; padding: 1rem; font-size: 1.1rem; background: #f59e0b; color: white; border: none;">在庫を確認する</button>
                        </div>
                    </div>

                    <!-- マスタ管理 -->
                    <div class="dashboard-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem;">
                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">⚙️</div>
                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">マスタ設定</h3>
                        <p style="color: #64748b; margin-bottom: 2rem;">材料・労務の設定管理</p>
                        <div class="card-actions" style="width: 100%;">
                            <button class="btn btn-secondary" data-action="switchView" data-params="'masters'" style="width: 100%; padding: 1rem; font-size: 1.1rem;">設定画面へ</button>
                        </div>
                    </div>
                </div>

                <!-- システム情報 (下部) -->
                <div style="margin-top: 3rem; text-align: center; color: #94a3b8; font-size: 0.9rem;">
                    <p>System Version: 1.0.0 (Phase 18) | ✅ System Operational</p>
                </div>
            </div>
        `;
    },

    // プロジェクトカード    
    projectCard(project) {
        return `
            <div class="project-card" data-action="selectProject" data-params="${project.id}">
                <div class="project-card-header">
                    <h3 class="project-card-title">${project.name}</h3>
                    <span class="project-card-badge">進行中</span>
                </div>
                <div class="project-card-info">
                    <div class="project-card-info-item">
                        <span>👤</span>
                        <span>${project.client_name || '未設定'}</span>
                    </div>
                    <div class="project-card-info-item">
                        <span>📍</span>
                        <span>${project.location || '未設定'}</span>
                    </div>
                    <div class="project-card-info-item">
                        <span>📅</span>
                        <span>${project.start_date || '未設定'} 〜 ${project.end_date || '未設定'}</span>
                    </div>
                </div>
                <div class="project-card-actions">
                    <button class="project-card-btn project-card-btn-primary" data-action="selectProject" data-params="${project.id}">
                        開く
                    </button>
                    <button class="project-card-btn project-card-btn-secondary" data-action="showProjectForm" data-params="${project.id}">
                        編集
                    </button>
                    <button class="project-card-btn project-card-btn-secondary" data-action="deleteProject" data-params="${project.id}">
                        削除
                    </button>
                </div>
            </div>
        `;
    },

    // プロジェクトフォーム
    projectForm(project = null) {
        return `
            <h3>${project ? 'プロジェクト編集' : '新規プロジェクト'}</h3>
            <form id="project-form">
                <div class="form-group">
                    <label>プロジェクト名 *</label>
                    <input type="text" name="name" value="${(project && project.name) || ''}" required>
                </div>
                <div class="form-group">
                    <label>顧客名</label>
                    <input type="text" name="client_name" value="${(project && project.client_name) || ''}">
                </div>
                <div class="form-group">
                    <label>場所</label>
                    <input type="text" name="location" value="${(project && project.location) || ''}">
                </div>
                <div class="form-group">
                    <label>開始日</label>
                    <input type="date" name="start_date" value="${(project && project.start_date) || ''}">
                </div>
                <div class="form-group">
                    <label>終了日</label>
                    <input type="date" name="end_date" value="${(project && project.end_date) || ''}">
                </div>
                <div class="form-group">
                    <label>担当者</label>
                    <input type="text" name="manager" value="${(project && project.manager) || ''}">
                </div>
                <div class="form-group">
                    <label>説明</label>
                    <textarea name="description" rows="3">${(project && project.description) || ''}</textarea>
                </div>
                <button type="submit" class="btn btn-primary">保存</button>
                        <th>材料名</th>
                        <th>カテゴリ</th>
                        <th>規格</th>
                        <th>単位</th>
                        <th>単価</th>
                        <th>有効在庫 / 総数</th>
                        <th style="width: 140px;">操作</th>
                    </tr>
                </thead>
                <tbody>
                    ${rowsHtml || '<tr><td colspan="8" style="text-align: center; color: #94a3b8;">データがありません</td></tr>'}
                </tbody>
            </table>
        `;
    },

    // 労務マスタテーブル
    laborsTable(labors) {
        const rowsHtml = labors.map(l => `
            <tr>
                <td>${l.name}</td>
                <td>¥${l.daily_wage.toLocaleString()}</td>
                <td>${l.skill_level || '-'}</td>
                <td>${l.is_active ? '◯ 有効' : '× 無効'}</td>
                <td>
                    <button class="btn btn-danger btn-sm" data-action="deactivateLabor" data-params="${l.id}">無効化</button>
                </td>
            </tr>
        `).join('');

        return `
            <table>
                <thead>
                    <tr>
                        <th>労務種別</th>
                        <th>日額</th>
                        <th>技能レベル</th>
                        <th>状態</th>
                        <th>操作</th>
                    </tr>
                </thead>
                <tbody>
                    ${rowsHtml || '<tr><td colspan="5" style="text-align: center; color: #94a3b8;">データがありません</td></tr>'}
                </tbody>
            </table>
        `;
    },

    // コンクリート種別テーブル
    concretesTable(concretes) {
        const rowsHtml = concretes.map(c => `
            <tr>
                <td>${c.name}</td>
                <td>${c.strength}N/mm²</td>
                <td>${c.slump}cm</td>
                <td>¥${c.unit_price.toLocaleString()}</td>
                <td>
                    <button class="btn btn-danger btn-sm" data-action="deleteConcrete" data-params="${c.id}">削除</button>
                </td>
            </tr>
        `).join('');

        return `
            <table>
                <thead>
                    <tr>
                        <th>名称</th>
                        <th>呼び強度</th>
                        <th>スランプ</th>
                        <th>単価</th>
                        <th>操作</th>
                    </tr>
                </thead>
                <tbody>
                    ${rowsHtml || '<tr><td colspan="5" style="text-align: center; color: #94a3b8;">データがありません</td></tr>'}
                </tbody>
            </table>
        `;
    },

    // 型枠部位タイプテーブル
    formworkTypesTable(types) {
        // 配列チェック
        if (!Array.isArray(types)) {
            console.error('formworkTypesTable: types is not an array', types);
            return `
                <table>
                    <thead>
                        <tr>
                            <th>コード</th>
                            <th>名称</th>
                            <th>説明</th>
                            <th>操作</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr><td colspan="4" style="text-align: center; color: #ef4444;">データの読み込みに失敗しました</td></tr>
                    </tbody>
                </table>
            `;
        }

        if (types.length === 0) {
            return `
                <table>
                    <thead>
                        <tr>
                            <th>コード</th>
                            <th>名称</th>
                            <th>説明</th>
                            <th>操作</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr><td colspan="4" style="text-align: center; color: #94a3b8;">型枠部位タイプが登録されていません</td></tr>
                    </tbody>
                </table>
            `;
        }

        const rowsHtml = types.map(t => `
            <tr>
                <td>${t.code}</td>
                <td>${t.name}</td>
                <td>${t.description || '-'}</td>
                <td>
                    <button class="btn btn-danger btn-sm" data-action="deleteFormworkType" data-params="${t.id}">削除</button>
                </td>
            </tr>
        `).join('');

        return `
            <table>
                <thead>
                    <tr>
                        <th>コード</th>
                        <th>名称</th>
                        <th>説明</th>
                        <th>操作</th>
                    </tr>
                </thead>
                <tbody>
                    ${rowsHtml || '<tr><td colspan="4" style="text-align: center; color: #94a3b8;">データがありません</td></tr>'}
                </tbody>
            </table>
        `;
    },

    // 労務歩掛テーブル
    laborProductivitiesTable(productivities) {
        // 配列チェック
        if (!Array.isArray(productivities)) {
            console.error('laborProductivitiesTable: productivities is not an array', productivities);
            return `
                <table>
                    <thead>
                        <tr>
                            <th>部位タイプ</th>
                            <th>労務種別</th>
                            <th>歩掛(人工/m²)</th>
                            <th>操作</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr><td colspan="4" style="text-align: center; color: #ef4444;">データの読み込みに失敗しました</td></tr>
                    </tbody>
                </table>
            `;
        }

        if (productivities.length === 0) {
            return `
                <table>
                    <thead>
                        <tr>
                            <th>部位タイプ</th>
                            <th>労務種別</th>
                            <th>歩掛(人工/m²)</th>
                            <th>難易度係数</th>
                            <th>操作</th>
                        </tr>
                    </thead>
                    <tbody>
                        <tr><td colspan="5" style="text-align: center; color: #94a3b8;">データがありません</td></tr>
                    </tbody>
                </table>
            `;
        }

        const rowsHtml = productivities.map(p => `
            <tr>
                <td>${p.formwork_type ? p.formwork_type.name : '未設定'}</td>
                <td>${p.labor_type ? p.labor_type.name : '未設定'}</td>
                <td>${p.productivity_per_sqm ? Number(p.productivity_per_sqm).toFixed(2) : '0.00'}</td>
                <td>${p.difficulty_factor ? Number(p.difficulty_factor).toFixed(2) : '1.00'}</td>
                <td>
                    <button class="btn btn-danger btn-sm" data-action="deleteLaborProductivity" data-params="${p.id}">削除</button>
                </td>
            </tr>
        `).join('');

        return `
            <table>
                <thead>
                    <tr>
                        <th>部位タイプ</th>
                        <th>労務種別</th>
                        <th>歩掛(人工/m²)</th>
                        <th>操作</th>
                    </tr>
                </thead>
                <tbody>
                    ${rowsHtml || '<tr><td colspan="4" style="text-align: center; color: #94a3b8;">データがありません</td></tr>'}
                </tbody>
            </table>
        `;
    },

    // 積算区分アイテム
    estimationItem(estimation) {
        return `
            <div class="estimation-item" data-action="selectEstimation" data-params="${estimation.id}">
                <strong>${estimation.name}</strong>
                <div style="font-size: 0.85rem; color: #64748b; margin-top: 0.25rem;">
                    ${estimation.status === 'draft' ? '下書き' : '確定'}
                </div>
            </div>
        `;
    },

    // 積算区分フォーム
    estimationForm(projectId) {
        return `
            <h3>新規積算区分</h3>
            <form id="estimation-form">
                <div class="form-group">
                    <label>区分名 *</label>
                    <input type="text" name="name" placeholder="例: 1階床部分" required>
                </div>
                <div class="form-group">
                    <label>ステータス</label>
                    <select name="status">
                        <option value="draft">下書き</option>
                        <option value="completed">確定</option>
                    </select>
                </div>
                <button type="submit" class="btn btn-primary">作成</button>
            </form>
        `;
    },

    // 積算明細詳細
    estimationDetail(estimation) {
        const itemsHtml = estimation.items.map(item => {
            let quantityDisplay = `${item.quantity} ${item.unit}`;
            let amountDisplay = `¥${(item.amount || 0).toLocaleString()}`;

            // 在庫引当がある場合の表示
            if (item.stock_allocated && item.stock_allocated > 0) {
                const stock = parseFloat(item.stock_allocated);
                const buy = parseFloat(item.purchase_required || 0);

                quantityDisplay = `
                    <div>${item.quantity} ${item.unit}</div>
                    <div style="font-size: 0.75rem; color: #64748b; margin-top: 2px;">
                        <span class="badge badge-secondary" style="font-size: 0.7rem;">在庫: ${stock.toLocaleString()}</span>
                        ${buy > 0 ? `<span class="badge badge-warning" style="font-size: 0.7rem; background: #eab308; color: white;">購入: ${buy.toLocaleString()}</span>` : '<span class="badge badge-success" style="font-size: 0.7rem;">在庫で完結</span>'}
                    </div>
                `;

                amountDisplay += `<div style="font-size: 0.75rem; color: #10b981;">(在庫引当済)</div>`;
            }

            return `
            <tr>
                <td>${item.item_type || '-'}</td>
                <td>${item.name}</td>
                <td>${quantityDisplay}</td>
                <td>${item.unit}</td>
                <td>¥${(item.unit_price || 0).toLocaleString()}</td>
                <td style="font-weight: bold;">${amountDisplay}</td>
                <td>${item.remarks || '-'}</td>
                <td>
                    <button class="btn btn-danger btn-sm" data-action="deleteItem" data-params="${estimation.id}, ${item.id}">削除</button>
                </td>
            </tr>
        `}).join('');

        return `
            <div style="display: flex; justify-content: space-between; align-items: center; margin-bottom: 1.5rem;">
                <h3>${estimation.name}</h3>
                <div style="display: flex; gap: 0.5rem;">
                    <button class="btn btn-primary" data-action="calculateEstimation" data-params="${estimation.id}">🧮 計算</button>
                    <button class="btn btn-secondary" data-action="showConcreteCalculator" data-params="${estimation.id}">🏗️ コンクリート計算</button>
                    <button class="btn btn-secondary" data-action="showFormworkCalculator" data-params="${estimation.id}">📐 型枠面積計算</button>
                    <button class="btn btn-primary" style="background-color: #8b5cf6; border-color: #7c3aed;" data-action="createQuotation" data-params="${estimation.id}">📑 見積作成</button>
                    <button class="btn btn-secondary" data-action="showItemForm" data-params="${estimation.id}">+ 明細追加</button>
                </div>
            </div>
            <table>
                <thead>
                    <tr>
                        <th>種別</th>
                        <th>名称</th>
                        <th>数量</th>
                        <th>単位</th>
                        <th>単価</th>
                        <th>金額</th>
                        <th>備考</th>
                        <th>操作</th>
                    </tr>
                </thead>
                <tbody>
                    ${itemsHtml || '<tr><td colspan="8" style="text-align: center; color: #94a3b8;">明細がありません</td></tr>'}
                </tbody>
            </table>
            <div style="margin-top: 1.5rem; padding: 1rem; background: #f8fafc; border-radius: 8px;">
                <div style="display: grid; grid-template-columns: repeat(2, 1fr); gap: 1rem;">
                    <div>
                        <div style="color: #64748b; font-size: 0.875rem;">材料費</div>
                        <div style="font-size: 1.25rem; font-weight: 600;">¥${(estimation.material_cost || 0).toLocaleString()}</div>
                    </div>
                    <div>
                        <div style="color: #64748b; font-size: 0.875rem;">労務費</div>
                        <div style="font-size: 1.25rem; font-weight: 600;">¥${(estimation.labor_cost || 0).toLocaleString()}</div>
                    </div>
                    <div>
                        <div style="color: #64748b; font-size: 0.875rem;">諸経費</div>
                        <div style="font-size: 1.25rem; font-weight: 600;">¥${(estimation.overhead_cost || 0).toLocaleString()}</div>
                    </div>
                    <div>
                        <div style="color: #64748b; font-size: 0.875rem;">消費税</div>
                        <div style="font-size: 1.25rem; font-weight: 600;">¥${(estimation.tax_amount || 0).toLocaleString()}</div>
                    </div>
                </div>
                <div style="margin-top: 1rem; padding-top: 1rem; border-top: 2px solid #e2e8f0;">
                    <div style="display: flex; justify-content: space-between; align-items: center;">
                        <div style="color: #1e293b; font-size: 1rem; font-weight: 600;">合計金額</div>
                        <div style="color: #0ea5e9; font-size: 1.75rem; font-weight: 700;">¥${(estimation.total_amount || 0).toLocaleString()}</div>
                    </div>
                </div>
            </div>
        `;
    },

    // 明細フォーム
    itemForm(estimationId) {
        return `
            <h3>明細追加</h3>
            <form id="item-form">
                <div class="form-group">
                    <label>種別 *</label>
                    <select name="item_type" required>
                        <option value="material">材料</option>
                        <option value="labor">労務</option>
                        <option value="overhead">諸経費</option>
                    </select>
                </div>
                <div class="form-group">
                    <label>名称 *</label>
                    <input type="text" name="name" placeholder="例: C1壁" required>
                </div>
                <div class="form-group">
                    <label>数量 *</label>
                    <input type="number" step="0.01" name="quantity" required>
                </div>
                <div class="form-group">
                    <label>単位 *</label>
                    <input type="text" name="unit" placeholder="例: m3" required>
                </div>
                <div class="form-group">
                    <label>単価 *</label>
                    <input type="number" step="0.01" name="unit_price" required>
                </div>
                <div class="form-group">
                    <label>備考</label>
                    <textarea name="remarks" rows="2"></textarea>
                </div>
                <button type="submit" class="btn btn-primary">追加</button>
            </form>
        `;
    },

    // 材料マスタフォーム
    materialForm(initialData = null) {
        return `
            <h3>${initialData ? '材料編集 (自動入力)' : '材料追加'}</h3>
            <form id="material-form">
                <div class="form-group">
                    <label>材料名 *</label>
                    <input type="text" name="name" value="${(initialData && initialData.name) || ''}" required>
                </div>
                <div class="form-group">
                    <label>カテゴリ *</label>
                    <input type="text" name="category" value="${(initialData && initialData.category) || ''}" placeholder="例: コンクリート" required>
                </div>
                <div class="form-group">
                    <label>規格</label>
                    <input type="text" name="specification" value="${(initialData && initialData.specification) || ''}">
                </div>
                <div class="form-group">
                    <label>単位 *</label>
                    <input type="text" name="unit" value="${(initialData && initialData.unit) || ''}" placeholder="例: m3" required>
                </div>
                <div class="form-group">
                    <label>単価 *</label>
                    <input type="number" step="0.01" name="unit_price" value="${(initialData && initialData.unit_price) || ''}" required>
                </div>
                <div class="form-group">
                    <label>転用回数 (初期値)</label>
                    <input type="number" step="1" name="reuse_count" value="${(initialData && initialData.reuse_count) || 1}" min="1">
                </div>
                <button type="submit" class="btn btn-primary">登録</button>
            </form>
        `;
    },

    // 労務フォーム
    laborForm() {
        return `
            <h3>労務追加</h3>
            <form id="labor-form">
                <div class="form-group">
                    <label>労務種別 *</label>
                    <input type="text" name="name" placeholder="例: 型枠大工" required>
                </div>
                <div class="form-group">
                    <label>日額 *</label>
                    <input type="number" step="0.01" name="daily_wage" required>
                </div>
                <div class="form-group">
                    <label>技能レベル</label>
                    <input type="text" name="skill_level" placeholder="例: 熟練">
                </div>
                <button type="submit" class="btn btn-primary">追加</button>
            </form>
        `;
    },

    // PDFアップロードフォーム
    pdfUploadForm() {
        return `
            <div class="pdf-upload-container">
                <h3>🤖 AI図面解析・自動積算</h3>
                <p style="color: #64748b; margin-bottom: 1.5rem;">
                    図面PDFをアップロードすると、AIが自動的に部材を拾い出して積算見積を作成します。
                </p>
                
                <form id="pdf-upload-form" class="upload-area">
                    <div class="upload-icon">📋</div>
                    <p style="font-weight: 600; margin-bottom: 0.5rem;">PDFファイルをここにドロップ</p>
                    <p style="font-size: 0.875rem; color: #94a3b8; margin-bottom: 1rem;">または</p>
                    <label class="btn btn-secondary" style="cursor: pointer;">
                        ファイルを選択
                        <input type="file" id="pdf-file-input" name="file" accept=".pdf" multiple style="display: none;">
                    </label>
                </form>

                <div id="upload-loading" style="display: none; text-align: center; margin-top: 2rem;">
                    <div class="spinner"></div>
                    <p style="margin-top: 1rem; font-weight: 600; color: #0ea5e9;">AIが図面を解析中...</p>
                    <p style="font-size: 0.875rem; color: #64748b;">部材の拾い出しと計算を行っています</p>
                </div>
            </div>
            <div id="pdf-analysis-result" style="margin-top: 2rem;"></div>
        `;
    },

    // 解析結果表示
    analysisResult(data, newMaterials = []) {
        const projectInfo = data.project_info;
        const items = data.estimation_items;
        const totalAmount = items.reduce((sum, item) => sum + item.amount, 0);

        // レビューが必要なアイテム数
        const reviewCount = items.filter(i => i.review_needed || (i.confidence && i.confidence < 0.8)).length;

        const itemsHtml = items.map((item, index) => {
            const isLowConfidence = item.confidence && item.confidence < 0.6;
            const isMediumConfidence = item.confidence && item.confidence < 0.8 && item.confidence >= 0.6;
            const needsReview = item.review_needed || isLowConfidence || isMediumConfidence;

            let rowStyle = '';
            let statusIcon = '';

            if (isLowConfidence) {
                rowStyle = 'background-color: #fef2f2;';
                statusIcon = '<span title="信頼度低 - 確認必須">⚠️</span>';
            } else if (isMediumConfidence) {
                rowStyle = 'background-color: #fffbeb;';
                statusIcon = '<span title="信頼度中 - 確認推奨">⚠️</span>';
            } else {
                statusIcon = '<span title="信頼度高" style="color: #10b981;">✓</span>';
            }

            return `
            <tr style="${rowStyle}">
                <td>${statusIcon} ${item.item_type === 'material' ? '材料費' : '労務費'}</td>
                <td>
                    ${item.name}
                    ${item.review_needed ? '<br><span style="font-size: 0.8em; color: #dc2626; font-weight: bold;">確認必須: 文字が不明瞭</span>' : ''}
                </td>
                <td>
                    <div style="display: flex; align-items: center; justify-content: flex-end; gap: 0.5rem;">
                        ${item.quantity.toLocaleString()}
                        ${needsReview ? `<button class="btn btn-sm btn-secondary" data-action="editAnalysisItem" data-params="${index}">修正</button>` : ''}
                    </div>
                </td>
                <td>${item.unit}</td>
                <td>¥${item.unit_price.toLocaleString()}</td>
                <td>¥${item.amount.toLocaleString()}</td>
            </tr>
            `;
        }).join('');

        return `
            <div class="analysis-result-card">
                <div class="result-header">
                    <h4>✓ 解析完了(シミュレーション)</h4>
                    <p>AIによる図面解析が完了しました。内容を確認してください。</p>
                </div>

                <div class="result-grid">
                    <div class="project-summary">
                        <h5>📋 プロジェクト情報</h5>
                        <div class="info-row"><span class="label">名称:</span> <span>${projectInfo.name}</span></div>
                        <div class="info-row"><span class="label">場所:</span> <span>${projectInfo.location}</span></div>
                        <div class="info-row"><span class="label">発注者:</span> <span>${projectInfo.client_name}</span></div>
                    </div>

                    <div class="estimation-summary">
                        <h5>📊 積算概要</h5>
                        <div class="total-amount">¥${totalAmount.toLocaleString()}</div>
                        <div class="item-count">${items.length} 項目を検出</div>
                    </div>
                </div>

                ${reviewCount > 0 ? `
                    <div style="margin-top: 1.5rem; padding: 1rem; background: #fee2e2; border: 1px solid #fca5a5; border-radius: 8px;">
                        <h5 style="color: #b91c1c; display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.5rem;">
                            <span>⚠</span> 確認が必要な項目があります(${reviewCount}件)
                        </h5>
                        <p style="font-size: 0.875rem; color: #7f1d1d;">
                            AIが自信を持って読み取れなかった箇所や、図面の文字が含まれています。
                            一覧のハイライトされている項目を確認・修正してください。
                        </p>
                    </div>
                ` : ''}

                ${newMaterials.length > 0 ? `
                    <div style="margin-top: 1.5rem; padding: 1rem; background: #fff7ed; border: 1px solid #ffedd5; border-radius: 8px;">
                        <h5 style="color: #c2410c; display: flex; align-items: center; gap: 0.5rem; margin-bottom: 0.5rem;">
                            <span>ℹ</span> 未登録の材料が見つかりました (${newMaterials.length}件)
                        </h5>
                        <p style="font-size: 0.875rem; color: #9a3412; margin-bottom: 1rem;">
                            マスタに登録されていない材料が含まれています。
                        </p>
                        <div style="display: grid; gap: 0.5rem;">
                            ${newMaterials.map(m => `
                                <div style="display: flex; justify-content: space-between; align-items: center; background: white; padding: 0.5rem 1rem; border-radius: 4px; border: 1px solid #fed7aa;">
                                    <div style="flex: 1;">
                                        <span style="font-weight: 600; color: #7c2d12;">${m.name}</span>
                                        <span style="font-size: 0.8rem; color: #9a3412; margin-left: 0.5rem;">(単価: ¥${m.unit_price})</span>
                                    </div>
                                    <button class="btn btn-sm btn-warning" style="background: #fff7ed; border: 1px solid #fdba74; color: #c2410c;" data-action="openRegisterNewMaterialModal" data-params="'${m.name}', '${m.unit}', ${m.unit_price}">マスタ登録</button>
                                </div>
                            `).join('')}
                        </div>
                    </div>
                ` : ''}

                <div class="items-preview">
                    <h5>📊 抽出された明細</h5>
                    <div class="table-wrapper">
                        <table>
                            <thead>
                                <tr>
                                    <th>状態</th>
                                    <th>名称</th>
                                    <th>数量</th>
                                    <th>単位</th>
                                    <th>単価</th>
                                    <th>金額</th>
                                </tr>
                            </thead>
                            <tbody>
                                ${itemsHtml}
                            </tbody>
                        </table>
                    </div>
                </div>

                <div class="action-buttons" style="margin-top: 2rem; display: flex; justify-content: flex-end; gap: 1rem;">
                    <button class="btn btn-secondary" data-action="resetUpload" data-params="">キャンセル</button>
                    ${reviewCount > 0 ?
                `<button class="btn btn-warning" data-action="saveAnalysisWithReview" data-params="">⚠ 確認後に保存</button>` :
                `<button class="btn btn-primary" data-action="saveAnalysisResult" data-params="">✓ プロジェクトとして保存</button>`
            }
                </div>
            </div>
        `;
    },

    // コンクリートフォーム
    concreteForm() {
        return `
            <h3>コンクリート種別追加</h3>
            <form id="concrete-form">
                <div class="form-group">
                    <label>名称 *</label>
                    <input type="text" name="name" placeholder="例: 普通コンクリート" required>
                </div>
                <div class="form-group">
                    <label>呼び強度 (N/mm²) *</label>
                    <input type="number" step="1" name="strength" required>
                </div>
                <div class="form-group">
                    <label>スランプ (cm) *</label>
                    <input type="number" step="0.5" name="slump" required>
                </div>
                <div class="form-group">
                    <label>単価 *</label>
                    <input type="number" step="0.01" name="unit_price" required>
                </div>
                <button type="submit" class="btn btn-primary">追加</button>
            </form>
        `;
    },

    // 型枠部位フォーム
    formworkTypeForm() {
        return `
            <h3>型枠部位タイプ追加</h3>
            <form id="formwork-type-form">
                <div class="form-group">
                    <label>コード *</label>
                    <input type="text" name="code" placeholder="例: wall" required>
                </div>
                <div class="form-group">
                    <label>名称 *</label>
                    <input type="text" name="name" placeholder="例: 壁" required>
                </div>
                <div class="form-group">
                    <label>説明</label>
                    <textarea name="description" rows="2" placeholder="例: 壁型枠の面積計算"></textarea>
                </div>
                <button type="submit" class="btn btn-primary">追加</button>
            </form>
        `;
    },

    // 歩掛フォーム
    laborProductivityForm() {
        return `
            <h3>労務歩掛追加</h3>
            <form id="labor-productivity-form">
                <div class="form-group">
                    <label>型枠部位タイプ *</label>
                    <select name="formwork_type_id" required>
                        <option value="">選択してください</option>
                    </select>
                </div>
                <div class="form-group">
                    <label>労務種別 *</label>
                    <select name="labor_type_id" required>
                        <option value="">選択してください</option>
                    </select>
                </div>
                <div class="form-group">
                    <label>歩掛 (人工/m²) *</label>
                    <input type="number" step="0.001" name="productivity_per_sqm" required>
                </div>
                <button type="submit" class="btn btn-primary">追加</button>
            </form>
        `;
    }
};

// ========================================
// 新規画面コンポーネント (AI積算システム)
// ========================================

// PDF解析画面
components.pdfAnalysisView = function () {
    return `
        <div class="pdf-analysis-view">
            <h2>📄 PDF図面解析</h2>
            <p class="subtitle">図面PDFをアップロードして、AIが自動的に情報を抽出します</p>
            
            <div class="upload-section">
                <div class="upload-area" id="pdf-upload-area">
                    <input type="file" id="pdf-file-input" accept=".pdf" multiple style="display:none;">
                    <div class="upload-icon">📁</div>
                    <h3>図面PDFをドラッグ&ドロップ</h3>
                    <p>または クリックして選択</p>
                    <button class="btn btn-primary" data-action="triggerFileInput" data-params="pdf-file-input">
                        ファイルを選択
                    </button>
                </div>
                
                <div id="pdf-analysis-progress" style="display:none;">
                    <div class="progress-bar">
                        <div class="progress-fill" id="analysis-progress-fill"></div>
                    </div>
                    <p id="analysis-status">AI解析中... 0%</p>
                </div>
                
                <div id="pdf-analysis-result" style="display:none;">
                    <!-- AI解析結果が表示されます -->
                </div>
            </div>
        </div>
    `;
};

// 図面確認・修正画面
components.drawingReviewView = function (drawing, aiResults) {
    // Mock implementation
    return `
        <div class="drawing-review-view">
            <h2>📐 図面確認・修正</h2>
            <p class="placeholder">図面解析結果がここに表示されます</p>
            <div class="drawing-container">
                 <canvas id="pdf-canvas"></canvas>
            </div>
            <!-- AI Results Pannel would go here -->
        </div>
    `;
};

// 見積作成画面
components.quotationView = function (estimation) {
    if (!estimation) {
        return `
            <div class="quotation-view">
                <h2>📑 見積作成</h2>
                <div class="empty-state">
                    <p>積算データを選択して見積を作成してください</p>
                </div>
            </div>
        `;
    }

    // 見積明細テーブル生成
    const itemsHtml = (estimation.items || []).map((item, index) => {
        const amount = item.quantity * item.unit_price;
        return `
            <tr>
                <td>${item.name}</td>
                <td>${item.item_type === 'material' ? '材料' : item.item_type === 'labor' ? '労務' : '諸経費'}</td>
                <td>${item.quantity}</td>
                <td>${item.unit}</td>
                <td>
                    <input type="number" class="price-input" value="${item.unit_price}" step="0.01"
                        data-action="updateQuotationPrice" data-params="${index}, this.value">
                </td>
                <td class="amount">¥${amount.toLocaleString()}</td>
            </tr>
        `;
    }).join('');

    return `
        <div class="quotation-view">
            <h2>📑 見積作成</h2>
            <div class="estimation-reference">
                <h3>📊 参照積算データ: ${estimation.name}</h3>
            </div>
            
            <div class="quotation-table">
                <h3>見積明細 (単価編集可能)</h3>
                <table>
                    <thead>
                        <tr>
                            <th>項目名</th>
                            <th>種別</th>
                            <th>数量</th>
                            <th>単位</th>
                            <th>単価 (編集可)</th>
                            <th>金額</th>
                        </tr>
                    </thead>
                    <tbody>
                        ${itemsHtml}
                    </tbody>
                    <tfoot>
                        <tr>
                            <td colspan="5" style="text-align: right; font-weight: 600;">合計金額</td>
                            <td class="total-amount">¥${(estimation.total_amount || 0).toLocaleString()}</td>
                        </tr>
                    </tfoot>
                </table>
            </div>
            
            <div class="quotation-actions">
                <button class="btn btn-secondary" data-action="saveQuotation">💾 見積保存</button>
                <button class="btn btn-primary" data-action="generateQuotationPDF">📄 見積書PDF作成</button>
            </div>
        </div>
    `;
};

// 積算データ画面（Visual Estimation / Split View）
components.estimationsView = function () {
    return `
        <div class="view-header">
            <h2>積算データ</h2>
            <div style="display: flex; gap: 1rem; align-items: center;">
                <select id="project-select" class="select" data-action="loadEstimations">
                    <option value="">プロジェクトを選択...</option>
                    <!-- プロジェクトリストは初期化時に設定 -->
                </select>
            </div>
        </div>
        <div class="split-view-container">
            <!-- 左ペイン: 図面ビューワー -->
            <div class="drawing-pane">
                <div class="drawing-toolbar">
                    <div class="btn-group">
                        <button class="btn btn-secondary btn-sm" data-action="uploadDrawing" title="図面アップロード">
                            📤 図面追加
                        </button>
                        <select id="drawing-select" class="select-sm" data-action="switchDrawing">
                            <option value="">図面を選択...</option>
                        </select>
                    </div>
                    <div class="divider-vertical"></div>
                    <div class="btn-group">
                        <button class="btn btn-icon btn-sm" data-action="setTool" data-params="select" title="選択">👆</button>
                        <button class="btn btn-icon btn-sm active" data-action="setTool" data-params="pan" title="移動">✋</button>
                        <button class="btn btn-icon btn-sm" data-action="setTool" data-params="paint" title="エリア塗りつぶし">🖌️</button>
                        <button class="btn btn-icon btn-sm" data-action="zoomIn" title="拡大">➕</button>
                        <button class="btn btn-icon btn-sm" data-action="zoomOut" title="縮小">➖</button>
                    </div>
                    <div class="divider-vertical"></div>
                    <div class="layer-control">
                        <span style="font-size: 0.8rem; font-weight: 600;">Layers:</span>
                        <label><input type="checkbox" checked data-action="toggleLayer" data-params="base"> 図面</label>
                        <label><input type="checkbox" checked data-action="toggleLayer" data-params="annotation"> 寸法線</label>
                        <label><input type="checkbox" checked data-action="toggleLayer" data-params="estimation"> 積算</label>
                    </div>
                </div>
                
                <div class="drawing-canvas-container" id="drawing-container">
                    <canvas id="estimation-drawing-canvas"></canvas>
                </div>
            </div>

            <!-- 右ペイン: 積算集計リスト -->
            <div class="estimation-pane">
                <div class="estimation-list-header">
                    <span>📊 積算集計 (現在の図面)</span>
                    <div>
                        <span id="total-estimation-amount" class="badge badge-primary" style="font-size: 1rem;">¥0</span>
                    </div>
                </div>
                <div class="estimation-list-content" id="estimation-list-content">
                    <div class="empty-state" style="text-align: center; margin-top: 2rem; color: #94a3b8;">
                        <p>図面を選択してください</p>
                        <button class="btn btn-primary btn-sm mt-4" data-action="uploadDrawing">図面をアップロードして開始</button>
                    </div>
                </div>
            </div>
        </div>
    `;
};

// コンクリート計算フォーム
components.concreteCalculatorForm = function (estimationId) {
    return `
        <h3>🏗️ コンクリート体積計算</h3>
        <form id="concrete-calculator-form">
            <div class="form-group">
                <label>長さ (m) *</label>
                <input type="number" step="0.01" name="length" required>
            </div>
            <div class="form-group">
                <label>幅 (m) *</label>
                <input type="number" step="0.01" name="width" required>
            </div>
            <div class="form-group">
                <label>高さ (m) *</label>
                <input type="number" step="0.01" name="height" required>
            </div>
            <div class="form-group">
                <label>部材名 *</label>
                <input type="text" name="name" placeholder="例: 1階床スラブ" required>
            </div>
            <button type="submit" class="btn btn-primary">計算して追加</button>
        </form>
    `;
};

// 型枠面積計算フォーム
components.formworkCalculatorForm = function (estimationId) {
    return `
        <h3>📐 型枠面積計算</h3>
        <form id="formwork-calculator-form">
            <div class="form-group">
                <label>部位タイプ *</label>
                <select name="formwork_type" required>
                    <option value="">選択してください</option>
                    <option value="wall">壁</option>
                    <option value="slab">スラブ</option>
                    <option value="beam">梁</option>
                    <option value="column">柱</option>
                </select>
            </div>
            <div class="form-group">
                <label>長さ (m) *</label>
                <input type="number" step="0.01" name="length" required>
            </div>
            <div class="form-group">
                <label>高さ (m) *</label>
                <input type="number" step="0.01" name="height" required>
            </div>
            <div class="form-group">
                <label>部材名 *</label>
                <input type="text" name="name" placeholder="例: C1壁" required>
            </div>
            <button type="submit" class="btn btn-primary">計算して追加</button>
        </form>
    `;
};

// パネル割付シミュレーター
components.standalonePanelLayoutForm = function () {
    return `
        <h3>📐 パネル割付シミュレーター</h3>
        <p style="color: #64748b; margin-bottom: 1.5rem;">
            型枠パネルの最適な割付を自動計算します
        </p>
        <form id="panel-layout-form">
            <div class="form-group">
                <label>壁の長さ (mm) *</label>
                <input type="number" name="wall_length" placeholder="例: 5000" required>
            </div>
            <div class="form-group">
                <label>壁の高さ (mm) *</label>
                <input type="number" name="wall_height" placeholder="例: 3000" required>
            </div>
            <div class="form-group">
                <label>使用可能パネル</label>
                <div style="display: grid; grid-template-columns: repeat(3, 1fr); gap: 0.5rem; margin-top: 0.5rem;">
                    <label style="display: flex; align-items: center; gap: 0.5rem;">
                        <input type="checkbox" name="panels" value="900" checked> 900mm
                    </label>
                    <label style="display: flex; align-items: center; gap: 0.5rem;">
                        <input type="checkbox" name="panels" value="600" checked> 600mm
                    </label>
                    <label style="display: flex; align-items: center; gap: 0.5rem;">
                        <input type="checkbox" name="panels" value="450" checked> 450mm
                    </label>
                    <label style="display: flex; align-items: center; gap: 0.5rem;">
                        <input type="checkbox" name="panels" value="300" checked> 300mm
                    </label>
                    <label style="display: flex; align-items: center; gap: 0.5rem;">
                        <input type="checkbox" name="panels" value="150" checked> 150mm
                    </label>
                </div>
            </div>
            <button type="submit" class="btn btn-primary">割付計算</button>
        </form>
        <div id="panel-layout-result" style="margin-top: 2rem;"></div>
    `;
};

// componentsオブジェクトをグローバルに公開
if (typeof window !== 'undefined') {
    window.components = components;
}
