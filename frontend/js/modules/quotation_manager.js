
import { state } from './state.js';
import * as UI from './ui.js';
import * as EstimationManager from './estimation_manager.js';

export const QuotationManager = {
    // 見積もりの作成（積算データから）
    async createFromEstimation(estimationId) {
        try {
            // 積算データを取得（API経由またはStateから）
            // ここではStateのキャッシュまたはAPIを使用
            // 簡易的にAPIを呼ぶ（EstimationManager経由が望ましいが、依存回避のためAPI直接か、State参照）

            // NOTE: EstimationManager.selectEstimation has already loaded the estimation into UI, 
            // but we need the data object. 
            // For now, let's fetch it freshly to be safe.
            const estimation = await api.getEstimation(estimationId);

            if (!estimation) throw new Error('積算データが見つかりません');

            // 見積オブジェクトの初期化
            const quotation = {
                id: `qt_${Date.now()}`, // Temporary ID
                estimation_id: estimation.id,
                project_id: estimation.project_id,
                name: `${estimation.name} - 御見積`,
                items: estimation.items.map(item => ({
                    ...item,
                    // 見積用に単価を変更可能にするためコピー
                    original_unit_price: item.unit_price,
                    description: item.remarks // 備考を説明へ
                })),
                total_amount: estimation.total_amount,
                status: 'draft',
                created_at: new Date().toISOString()
            };

            // Stateにセット
            state.currentQuotation = quotation;

            // UI表示
            this.renderQuotationView();
            UI.showToast('見積ドラフトを作成しました', 'success');

        } catch (error) {
            console.error('Create Quotation Failed:', error);
            UI.showToast('見積作成に失敗しました', 'error');
        }
    },

    // 見積ビューのレンダリング
    renderQuotationView() {
        const container = document.getElementById('quotation-view'); // ID check required in HTML
        // Note: components.js has quotationView, ensure logic matches
        // switchView('quotations') should have been called

        // We need to ensure 'quotations-view' is the active view ID in index.html
        // Double check index.html: <div id="quotations-view" class="view">

        const view = document.getElementById('quotations-view');
        if (view && window.components && window.components.quotationView) {
            view.innerHTML = window.components.quotationView(state.currentQuotation);
        }
    },

    // 単価の更新
    updateItemPrice(index, newPrice) {
        if (!state.currentQuotation) return;

        const item = state.currentQuotation.items[index];
        if (item) {
            item.unit_price = parseFloat(newPrice);
            // 再計算
            this.recalculateTotal();
            this.renderQuotationView(); // Re-render to show updated totals
        }
    },

    // 合計再計算
    recalculateTotal() {
        if (!state.currentQuotation) return;

        const total = state.currentQuotation.items.reduce((sum, item) => {
            return sum + (item.quantity * item.unit_price);
        }, 0);

        state.currentQuotation.total_amount = total;
        // 消費税計算などもここに追加可能
    },

    // 見積の保存 (Mock)
    saveQuotation() {
        if (!state.currentQuotation) return;

        // Backend API would be called here
        // await api.saveQuotation(...)

        // Push to local state list
        state.quotations.push({ ...state.currentQuotation, status: 'saved' });
        UI.showToast('見積を保存しました');
    },

    // PDF生成 (jspdf + html2canvas)
    async generatePDF() {
        if (!state.currentQuotation) return;

        // Lazy load strategy or check if libraries exist
        if (!window.jspdf || !window.html2canvas) {
            UI.showToast('PDF生成ライブラリを読み込み中...', 'info');
            // Assuming loaded via CDN in index.html
            // If not available, might need to wait or alert
        }

        try {
            const { jsPDF } = window.jspdf;
            const doc = new jsPDF();

            // 簡易実装: 現在のビューをキャプチャ
            // 実際は専用の印刷用HTMLを用意してhtml2canvasにかける方が綺麗

            const element = document.querySelector('.quotation-view');

            if (!element) {
                throw new Error('出力対象が見つかりません');
            }

            // html2canvas execution
            const canvas = await html2canvas(element, { scale: 2 });
            const imgData = canvas.toDataURL('image/png');

            const imgWidth = 210; // A4 mm
            const pageHeight = 295;
            const imgHeight = canvas.height * imgWidth / canvas.width;

            doc.addImage(imgData, 'PNG', 0, 0, imgWidth, imgHeight);
            doc.save(`${state.currentQuotation.name}.pdf`);

            UI.showToast('PDFをダウンロードしました', 'success');

        } catch (error) {
            console.error('PDF Generation Failed:', error);
            UI.showToast('PDF作成に失敗しました: ' + error.message, 'error');
        }
    }
};
