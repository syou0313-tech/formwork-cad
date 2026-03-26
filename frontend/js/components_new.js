// UIコンポーネントを生成する関数群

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

                            <button class="btn btn-primary" onclick="app.switchView('projects')" style="width: 100%; padding: 1rem; font-size: 1.1rem;">プロジェクト一覧を見る</button>

                            <button class="btn btn-outline" onclick="app.showProjectForm()" style="width: 100%; padding: 0.8rem;">+ 新規作成</button>

                        </div>

                    </div>



                    <!-- 見積り・積算データ -->

                    <div class="dashboard-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem; border-top: 5px solid #10b981;">

                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">📊</div>

                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">見積り・積算</h3>

                        <p style="color: #64748b; margin-bottom: 2rem;">積算データの確認・編集</p>

                        <div class="card-actions" style="width: 100%;">

                            <button class="btn btn-secondary" onclick="app.switchView('estimations')" style="width: 100%; padding: 1rem; font-size: 1.1rem; background: #10b981; color: white; border: none;">見積りデータを開く</button>

                        </div>

                    </div>



                    <!-- AI図面解析 -->

                    <div class="dashboard-card accent-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem; border-top: 5px solid #0ea5e9;">

                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">🤖</div>

                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">AI図面解析</h3>

                        <p style="color: #64748b; margin-bottom: 2rem;">図面(PDF)から自動積算</p>

                        <div class="card-actions" style="width: 100%;">

                            <button class="btn btn-accent" onclick="app.switchView('pdf')" style="width: 100%; padding: 1.2rem; font-size: 1.2rem; background: #0ea5e9; color: white;">✨ 解析を開始する</button>

                        </div>

                    </div>



                    <!-- パネル割付シミュレーション (CAD) -->

                    <div class="dashboard-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem; border-top: 5px solid #8b5cf6;">

                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">📐</div>

                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">パネル割付(CAD)</h3>

                        <p style="color: #64748b; margin-bottom: 2rem;">寸法から割付シミュレーション</p>

                        <div class="card-actions" style="width: 100%;">

                            <button class="btn btn-secondary" onclick="app.showStandalonePanelLayout()" style="width: 100%; padding: 1rem; font-size: 1.1rem;">シミュレーターを開く</button>

                        </div>

                    </div>



                    <!-- 部材在庫管理 (New Phase 17) -->

                    <div class="dashboard-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem; border-top: 5px solid #f59e0b;">

                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">📦</div>

                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">部材在庫管理</h3>

                        <p style="color: #64748b; margin-bottom: 2rem;">在庫照会・引当て設定</p>

                        <div class="card-actions" style="width: 100%;">

                            <button class="btn btn-secondary" onclick="app.switchView('inventory')" style="width: 100%; padding: 1rem; font-size: 1.1rem; background: #f59e0b; color: white; border: none;">在庫を確認する</button>

                        </div>

                    </div>



                    <!-- マスタ管理 -->

                    <div class="dashboard-card" style="display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem;">

                        <div class="card-icon" style="font-size: 4rem; margin-bottom: 1rem;">⚙️</div>

                        <h3 style="font-size: 1.5rem; margin-bottom: 0.5rem;">マスタ設定</h3>

                        <p style="color: #64748b; margin-bottom: 2rem;">材料・労務の設定管理</p>

                        <div class="card-actions" style="width: 100%;">

                            <button class="btn btn-secondary" onclick="app.switchView('masters')" style="width: 100%; padding: 1rem; font-size: 1.1rem;">設定画面へ</button>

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

            <div class="project-card" onclick="app.selectProject(${project.id})">

                <h3>${project.name}</h3>

                <p>📍 ${project.location || '場所未設定'}</p>

                <p>👤 ${project.manager || '担当者未設定'}</p>

                <div style="display: flex; justify-content: space-between; align-items: flex-end;">

                    <p>📅 ${project.start_date || '開始日未設定'} ~ ${project.end_date || '終了日未設定'}</p>

                    <button class="btn btn-danger btn-sm" onclick="window.app.deleteProject(${project.id}, event)">削除</button>

                </div>

            </div>

        `;

    },
