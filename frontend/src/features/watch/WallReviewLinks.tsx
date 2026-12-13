'use client';

import Link from 'next/link';
import { useState } from 'react';
import type { WatchSuspicion } from '@/services/api';
import { useProjectStore } from '@/store/useProjectStore';
import { canOpenDrawing } from './WatchDrawing';

/** 断面から位置は決められない。明示的な作成元または原図の一致がある部材だけを選択先に使う。 */
export function WallReviewLinks({ projectId, location, busy, mayLeave, reviewMember, onReview }: {
    reviewMember?: string; onReview: (memberId?: string) => void;
    projectId: string; location: WatchSuspicion['location']; busy: boolean; mayLeave: () => boolean;
}) {
    const floors = useProjectStore(s => s.currentProject?.floors) ?? [];
    const stale = useProjectStore(s => s.currentProject?.calculation_stale_at);
    const [selected, setSelected] = useState(reviewMember ?? '');
    const targets = location.section_walls ?? [];
    const wall = selected ? targets.find(item => item.member_id === selected) : targets[0];
    const params = new URLSearchParams();
    if (wall) {
        params.set('floor', wall.floor_id);
        params.set('member', wall.member_id);
        if (canOpenDrawing(location)) {
            params.set('drawing', location.drawing_id);
            params.set('page', String(location.page));
            if (location.source_sha256) params.set('source_sha256', location.source_sha256);
        }
    }
    const label = (item: typeof wall) => {
        const floor = floors.find(f => f.id === item.floor_id);
        return `${floor?.name || '階不明'}　${item.name}（${item.from_question ? 'この質問から作成' : '同じ頁の部材'}・${item.member_id.slice(0, 8)}）`;
    };
    return <section className="mt-3 rounded border border-sky-800 bg-sky-950/40 p-3 text-sm" aria-label="登録した壁を確認">
        {selected && !wall && <p role="alert" className="mb-1 text-amber-200">
            前に選んだ壁は現在の照合対象にありません。原図と登録内容を確認してください。
        </p>}
        {targets.length > 1 || (targets.length && !wall) ? <label>確認する壁　{targets.length}枚
            <select aria-label="確認する壁" value={wall?.member_id ?? ''} disabled={busy}
                onChange={event => setSelected(event.target.value)}
                className="mt-1 block w-full rounded border border-gray-600 bg-gray-950 p-2">
                {!wall && <option value="">壁を選んでください</option>}
                {targets.map(item => <option key={item.member_id} value={item.member_id}>{label(item)}</option>)}
            </select>
        </label> : wall ? <p className="break-all font-bold">{label(wall)}</p>
            : <p>この頁に対応する部材を特定できません。読取確認で階と原図を選んでください。</p>}
        {wall?.from_question && <p className="mt-1 text-sky-100">作成時の位置は仮です。原図で通り・区間・高さを確かめてください。</p>}
        {stale && <p className="mt-1 text-amber-200">要再計算です。確認と修正の後で積算を実行してください。</p>}
        {!busy && (wall || !targets.length) && <Link prefetch={false}
            href={`/projects/${encodeURIComponent(projectId)}/review${wall ? `?${params}` : ''}`}
            onNavigate={event => {
                if (!mayLeave()) event.preventDefault();
                else onReview(wall?.member_id);
            }}
            className="mt-2 flex min-h-11 items-center justify-center rounded bg-sky-700 px-3 py-2 font-bold text-white hover:bg-sky-600">
            {wall ? '読取確認で位置と寸法を確かめる' : '読取確認を開く'}
        </Link>}
    </section>;
}
