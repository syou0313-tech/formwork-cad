// イベントリスナー設定
setupEventListeners() {
    // ナビゲーション
    document.querySelectorAll('.nav-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            const view = e.target.dataset.view;
            this.switchView(view);
        });
    });

    // タブ切り替え
    document.querySelectorAll('.tab-btn').forEach(btn => {
        btn.addEventListener('click', (e) => {
            const tab = e.target.dataset.tab;
            this.switchTab(tab);
        });
    });

    // イベントデリゲーション: data-action属性 (正しい実装)
    document.body.addEventListener('click', (e) => {
        // data-action属性を持つ要素を探す
        let target = e.target;
        let actionElement = null;

        // 最大10階層まで親要素を遡る
        while (target && target !== document.body) {
            if (target.dataset && target.dataset.action) {
                actionElement = target;
                break;
            }
            target = target.parentElement;
        }

        if (actionElement) {
            let action = actionElement.dataset.action;

            // app.メソッド名 の形式の場合、app.を削除
            action = action.replace(/^app\./, '');

            if (typeof this[action] === 'function') {
                e.preventDefault();
                e.stopPropagation();

                // data-id等のパラメータを取得
                const id = actionElement.dataset.id;

                // IDがある場合はIDを渡す、なければイベントを渡す
                if (id !== undefined) {
                    this[action](id, e);
                } else {
                    this[action](e);
                }
            }
        }
    });

    // select要素のイベント
    document.body.addEventListener('change', (e) => {
        if (e.target.dataset && e.target.dataset.action) {
            let action = e.target.dataset.action;
            action = action.replace(/^app\./, '');
            if (typeof this[action] === 'function') {
                this[action](e);
            }
        }
    });
},
