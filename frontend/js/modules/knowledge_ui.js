
// ==========================================
// Phase 6: Knowledge Master UI Components
// The "Unified Editor" Interface
// ==========================================

export const KnowledgeComponents = {

    // Main Container (Split View)
    mainView(elements) {
        return `
            <div class="knowledge-master-container" style="display: flex; height: calc(100vh - 140px); gap: 1rem;">
                
                <!-- Sidebar: Element List -->
                <aside class="km-sidebar" style="width: 300px; background: white; border-radius: 8px; border: 1px solid #e2e8f0; display: flex; flex-direction: column;">
                    <div style="padding: 1rem; border-bottom: 1px solid #e2e8f0;">
                        <h3 style="font-size: 1.1rem; margin-bottom: 0.5rem;">🏗️ 統合ナレッジ</h3>
                        <input type="text" id="km-search" placeholder="検索: 壁, W20..." style="width: 100%; padding: 0.5rem; border: 1px solid #cbd5e1; border-radius: 4px;">
                        <button class="btn btn-primary" id="btn-new-element" style="width: 100%; margin-top: 0.5rem;">+ 新規エレメント定義</button>
                    </div>
                    <div id="km-list" style="flex: 1; overflow-y: auto; padding: 0.5rem;">
                        ${this.elementListParams(elements)}
                    </div>
                </aside>

                <!-- Main: Editor Area -->
                <main id="km-editor-area" style="flex: 1; background: white; border-radius: 8px; border: 1px solid #e2e8f0; padding: 2rem; overflow-y: auto;">
                    <div style="text-align: center; color: #94a3b8; margin-top: 20%;">
                        <div style="font-size: 4rem;">🧠</div>
                        <p>左側のリストからエレメントを選択するか、<br>新規作成してください。</p>
                    </div>
                </main>
            </div>
        `;
    },

    // Sidebar List Items
    elementListParams(elements) {
        if (!elements || elements.length === 0) {
            return '<div style="padding:1rem; color:#94a3b8; text-align:center;">データがありません</div>';
        }

        return elements.map(el => `
            <div class="km-list-item" data-id="${el.id}" style="padding: 0.75rem; border-bottom: 1px solid #f1f5f9; cursor: pointer; transition: background 0.2s;">
                <div style="display:flex; justify-content:space-between; align-items:center;">
                    <span style="font-weight:600; color:#334155;">${el.name}</span>
                    <span style="font-size:0.7rem; background:#f1f5f9; color:#64748b; padding:2px 6px; border-radius:4px;">${el.id}</span>
                </div>
                <div style="font-size:0.8rem; color:#64748b; margin-top:4px;">
                    ${el.tags ? el.tags.map(t => `<span style="margin-right:4px;">#${t}</span>`).join('') : ''}
                </div>
            </div>
        `).join('');
    },

    // The Unified Editor Form (Core & Layers)
    editorForm(element = null) {
        const isNew = !element;
        const id = (element && element.id) || '';
        const name = (element && element.name) || '';
        const tags = (element && element.tags) ? element.tags.join(', ') : '';
        const pattern = (element && element.recognition && element.recognition.pattern) || '';
        const methodName = (element && element.assembly && element.assembly.methodName) || '';
        const unitPrice = (element && element.price && element.price.unit_price) || 0;

        // Components List for Assembly Layer
        const componentsHtml = (element && element.assembly && element.assembly.components) ?
            element.assembly.components.map((c, idx) => `
                <div class="assembly-row" style="display: grid; grid-template-columns: 2fr 1fr 1fr auto; gap: 0.5rem; margin-bottom: 0.5rem; align-items: center;">
                    <input type="text" value="${c.name || ''}" placeholder="部材名" class="cmp-name" disabled style="background:#f8fafc;">
                    <input type="number" value="${c.factor || 0}" step="0.01" class="cmp-factor" disabled style="background:#f8fafc;">
                    <span style="font-size:0.8rem;">(係数)</span>
                </div>
            `).join('') : '<div style="color:#94a3b8; font-size:0.9rem;">構成部材は未設定です(あとで実装)</div>';

        return `
            <div class="km-editor">
                <header style="border-bottom: 2px solid #f1f5f9; padding-bottom: 1rem; margin-bottom: 2rem; display: flex; justify-content: space-between; align-items: center;">
                    <div>
                        <h2 style="font-size: 1.5rem; color: #1e293b;">${isNew ? '✨ 新規エレメント定義' : `🛠️ ${name}`}</h2>
                        <p style="color: #64748b;">ID: ${isNew ? '<span style="color:#f59e0b;">自動生成</span>' : id}</p>
                    </div>
                    <div style="display:flex; gap:1rem;">
                        ${!isNew ? `<button class="btn btn-danger" id="btn-delete-element" data-id="${id}">削除</button>` : ''}
                        <button class="btn btn-primary" id="btn-save-element">保存</button>
                    </div>
                </header>

                <form id="km-form">
                    ${isNew ? `<input type="hidden" name="isNew" value="true">` : `<input type="hidden" name="id" value="${id}">`}
                    
                    <!-- 1. The Core (Identity) -->
                    <section style="margin-bottom: 2rem;">
                        <h4 style="color: #3b82f6; border-left: 4px solid #3b82f6; padding-left: 0.5rem; margin-bottom: 1rem;">1. コア情報 (Identity) <span style="font-size:0.8rem; color:#64748b; font-weight:normal;">- 何を作るか？</span></h4>
                        <div style="display: grid; grid-template-columns: 1fr 2fr; gap: 1rem;">
                            <div class="form-group">
                                <label>エレメントID (キー) *</label>
                                <input type="text" name="id" value="${id}" ${isNew ? '' : 'readonly style="background:#f1f5f9;"'} placeholder="例: wall_rc_std" required>
                            </div>
                            <div class="form-group">
                                <label>名称 *</label>
                                <input type="text" name="name" value="${name}" placeholder="例: 一般RC壁 t=200" required>
                            </div>
                        </div>
                        <div class="form-group">
                            <label>タグ (水平分類)</label>
                            <input type="text" name="tags" value="${tags}" placeholder="カンマ区切り (例: wall, external, rc)">
                            <p style="font-size:0.8rem; color:#64748b;">AIの分類の手がかりになります。</p>
                        </div>
                    </section>

                    <!-- 2. Recognition Layer -->
                    <section style="margin-bottom: 2rem; background: #f8fafc; padding: 1.5rem; border-radius: 8px;">
                        <h4 style="color: #8b5cf6; margin-bottom: 1rem;">👁️ 認識レイヤー (Input)</h4>
                        <div class="form-group">
                            <label>抽出パターン (Regex/String)</label>
                            <input type="text" name="recognition_pattern" value="${pattern}" placeholder="例: ^W20$">
                        </div>
                    </section>

                    <!-- 3. Assembly Layer -->
                    <section style="margin-bottom: 2rem; background: #fffbeb; padding: 1.5rem; border-radius: 8px;">
                        <h4 style="color: #d97706; margin-bottom: 1rem;">🔨 工法レイヤー (Assembly)</h4>
                        <div class="form-group">
                            <label>適用工法名</label>
                            <input type="text" name="method_name" value="${methodName}" placeholder="例: 在来工法(金物)">
                        </div>
                        <div style="margin-top: 1rem;">
                            <label style="display:block; margin-bottom:0.5rem;">構成部材プレビュー</label>
                            ${componentsHtml}
                        </div>
                        <p style="font-size:0.8rem; color:#64748b; text-align:right;">※部材の編集は詳細モードで行います(今回は省略)</p>
                    </section>

                    <!-- 4. Price Layer -->
                    <section style="margin-bottom: 2rem; background: #f0fdf4; padding: 1.5rem; border-radius: 8px;">
                        <h4 style="color: #15803d; margin-bottom: 1rem;">💰 単価レイヤー (Cost)</h4>
                        <div class="form-group">
                            <label>標準単価 (材工共/m2)</label>
                            <input type="number" name="unit_price" value="${unitPrice}" step="1">
                        </div>
                    </section>

                </form>
            </div>
        `;
    }
};
