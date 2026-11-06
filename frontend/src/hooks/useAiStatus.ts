'use client';

import { useEffect, useState } from 'react';
import { aiStatusApi, type AiStatus } from '@/services/api';

export interface AiStatusState {
    status: AiStatus | null;
    /** 確かめられなかった時に true。使えるとも使えないとも言わない */
    failed: boolean;
    /** 使えないと分かっている時だけ true。確かめ中や確認失敗では開始を止めない */
    blocked: boolean;
}

export function useAiStatus(): AiStatusState {
    const [status, setStatus] = useState<AiStatus | null>(null);
    const [failed, setFailed] = useState(false);
    useEffect(() => {
        let active = true;
        (async () => {
            try {
                const next = await aiStatusApi.get();
                if (active) setStatus(next);
            } catch {
                if (active) setFailed(true);
            }
        })();
        return () => { active = false; };
    }, []);
    return { status, failed, blocked: !!status && !status.available };
}
