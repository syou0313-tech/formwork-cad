        });

// イベントデリゲーション: data-action属性 (完全版)
const self = this;
document.addEventListener('click', function (e) {
    // data-action属性を持つ要素を探す (クリックされた要素から親要素へ遡る)
    let target = e.target;
    let action = null;
    let actionElement = null;

    // 最大10階層まで親要素を遡る
    for (let i = 0; i < 10 && target && target !== document; i++) {
        if (target.dataset && target.dataset.action) {
            action = target.dataset.action;
            actionElement = target;
            break;
        }
        target = target.parentElement;
    }

    if (action && actionElement) {
        // app.メソッド名 の形式の場合、app.を削除
        action = action.replace(/^app\./, '');

        if (typeof self[action] === 'function') {
            e.preventDefault();
            e.stopPropagation();

            // data-id等の追加パラメータを取得
            const id = actionElement.dataset.id;
            const params = actionElement.dataset;

            // IDがある場合はIDを渡す、なければイベントを渡す
            if (id) {
                self[action](id, e);
            } else if (Object.keys(params).length > 1) {
                self[action](params, e);
            } else {
                self[action](e);
            }
        }
    }
});

// select要素のイベント
document.addEventListener('change', function (e) {
    let action = e.target.dataset.action;
    if (action) {
        action = action.replace(/^app\./, '');
        if (typeof self[action] === 'function') {
            self[action](e);
        }
    }
});
    },
