'use client';

/**
 * 階ごとの「処理中」（2026-11-11）
 *
 * 読取確認の「部材になっていない符号」の帯の処理（足す・対象外にする・戻す）が、どの階で走っているかを持つ。
 * 帯の中に持たない理由: 帯は、階を変えて戻る・読取確認を読めなかった・3 つとも 0 になった、で作り直される。
 * 処理中の印が帯の中にあると、前の処理が終わる前に印が外れて、作り直された帯から同じ符号をもう一度足せてしまう
 * （同じ位置に同じ符号の部材が 2 つ＝型枠の面積が二重）。画面（ReadingReview）が、階ごとに持つ。
 *
 * - run(階, 処理): その階で前の処理が走っている間は、始めない（描き直しを待たずに二度押されても、1 回しか走らせない）
 * - busyFloors: 処理が走っている階。帯はこれを見て操作を止め、「処理しています…」を出す
 */
import { useCallback, useRef, useState } from 'react';

export interface FloorTasks {
    /** 処理が走っている階の ID */
    busyFloors: ReadonlySet<string>;
    /** その階で処理を 1 つ走らせる。前の処理が走っている間は始めず、false を返す。走らせた時は、終わってから true を返す */
    run: (floorId: string, work: () => Promise<void>) => Promise<boolean>;
}

export function useFloorTasks(): FloorTasks {
    // 二度押しを止める印。状態（busyFloors）は描き直しの後にしか変わらないので、こちらで先に止める
    const running = useRef(new Set<string>());
    const [busyFloors, setBusyFloors] = useState<ReadonlySet<string>>(() => new Set<string>());

    const run = useCallback(async (floorId: string, work: () => Promise<void>): Promise<boolean> => {
        if (running.current.has(floorId)) return false;
        running.current.add(floorId);
        setBusyFloors(current => new Set(current).add(floorId));
        try {
            await work();
        } finally {
            // 処理が失敗で終わっても、印は必ず外す（外れないと、その階の帯が操作できないままになる）
            running.current.delete(floorId);
            setBusyFloors(current => {
                const next = new Set(current);
                next.delete(floorId);
                return next;
            });
        }
        return true;
    }, []);

    return { busyFloors, run };
}
