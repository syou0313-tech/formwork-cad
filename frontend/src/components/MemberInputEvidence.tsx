import type { Member } from '@/store/useProjectStore';

type RecordValue = Record<string, unknown>;
const object = (value: unknown): RecordValue => value && typeof value === 'object' && !Array.isArray(value) ? value as RecordValue : {};
const rows = (value: unknown): RecordValue[] => Array.isArray(value) ? value.map(object) : [];
const text = (value: unknown) => typeof value === 'string' && value.trim() ? value : '未記録';
const number = (value: unknown) => typeof value === 'number' && Number.isFinite(value) ? String(value) : '未読';
const basis = (value: unknown) => value === 'design' ? '構造寸法（設計）' : value === 'shop' ? '施工・増打寸法' : '基準不明';
const reference = (value: unknown) => value === 'top' ? '天端' : value === 'bottom' ? '下端' : value === 'center' ? '中心' : '基準位置不明';
const datum = (value: unknown) => value === 'floor' ? '当該階の基準から' : value === 'global' ? '絶対標高（階基準への換算が必要）' : '標高の起点不明';
const unresolvedLabels: Record<string, string> = { name: '符号', 'level.assumed': '高さの基準（既定値のまま。図面で確認）', 'level.special': '梁の天端（括弧つきの符号。注記の決まりで決める）', width: '幅', depth: '奥行・断面せい', height: '高さ', 'dimensions.basis': '構造／施工寸法の採用区分', 'level.reference': '天端／下端／中心', 'level.datum': '標高の起点', 'level.value_m': '標高の値', 'level.floor_conversion': '絶対標高から階基準への換算', variable_height: '可変高さ', 'tile.input_evidence': '分割画像間で読取候補が不一致' };

function Evidence({ evidence, label }: { evidence: RecordValue; label: string }) {
    const level = object(evidence.level), placement = object(evidence.placement), variable = object(evidence.variable_height);
    const rawUnresolved = evidence.unresolved_fields;
    const unresolved = rawUnresolved == null ? [] : Array.isArray(rawUnresolved) ? rawUnresolved : [rawUnresolved];
    const unresolvedText = (value: unknown) => typeof value === 'string'
        ? unresolvedLabels[value] ?? value
        : '形式不明（要確認）: ' + JSON.stringify(value);
    return <div className="space-y-2 rounded border border-zinc-700 p-2" aria-label={label}>
        <h4 className="font-semibold">{label}</h4>
        <p className="whitespace-pre-wrap break-words">原文: {text(evidence.source_text)}</p>
        {rows(evidence.dimension_candidates).map((candidate, index) => <div key={index} className="border-l-2 border-sky-800 pl-2">
            <p>寸法候補 {index + 1}: {basis(candidate.basis)}</p>
            <p>読取幅 (width): {number(candidate.width)} m / 読取奥行・せい (depth): {number(candidate.depth)} m / 読取高さ (height): {number(candidate.height)} m</p>
            <p className="whitespace-pre-wrap break-words">候補の原文: {text(candidate.source_text)}</p>
        </div>)}
        <p>標高候補: {reference(level.reference)} / {number(level.value_m)} m / {datum(level.datum)}</p>
        {Object.keys(placement).length > 0 && <div>
            <p>配置候補: X通り芯 {text(placement.grid_x)} / Y通り芯 {text(placement.grid_y)} / 区間 {text(placement.from_grid)} → {text(placement.to_grid)} / 方向 {text(placement.direction)}</p>
            <p>通り芯上の位置: {text(placement.grid_location)} / X偏心 {number(placement.offset_x_m)} m / Y偏心 {number(placement.offset_y_m)} m</p>
            <p className="whitespace-pre-wrap break-words">配置の原文: {text(placement.source_text)}</p>
        </div>}
        {Object.keys(variable).length > 0 && <div className="text-amber-200">
            <p className="whitespace-pre-wrap break-words">可変高さの原文: {text(variable.source_text)}</p>
            <p>高さ範囲: {number(variable.min_m)} ～ {number(variable.max_m)} m</p>
            {rows(variable.segments).map((segment, index) => <p key={index}>区間 {index + 1}: 位置 {number(segment.start_m)} ～ {number(segment.end_m)} m / 始点高さ {number(segment.start_height_m)} m → 終点高さ {number(segment.end_height_m)} m</p>)}
        </div>}
        {unresolved.length > 0 && <p className="text-amber-300">未解決: {unresolved.map(unresolvedText).join('、')}</p>}
    </div>;
}

/** AIとPDFの候補は読むだけ。採用入力へ自動転記したり原記録を変更したりしない。 */
export function MemberInputEvidence({ member }: { member: Member }) {
    const ai = member.ai_extracted;
    if (!ai) return null;
    const evidence = object(ai.input_evidence), alternatives = rows(ai.input_evidence_alternatives), pdfWords = rows(ai.pdf_text_candidates);
    if (Object.keys(ai).length === 0) return null;
    return <section className="space-y-2 border-t border-zinc-700 p-3 text-xs" aria-label="AIとPDFの読取根拠">
        <h3 className="text-sm font-semibold">AIとPDFの読取根拠（未確定の候補）</h3>
        <p className="text-zinc-400">以下は原文と読取候補です。括弧内外の意味は凡例と照合し、別候補を混ぜずに採用入力へ記入してください。候補は自動適用しません。</p>
        <p className="text-zinc-400">候補は読取時の項目です。梁の depth は断面せいで、採用入力の奥行（Y寸法）とは異なります。断面寸法・平面スパン・高さの対応を原図で確認してください。</p>
        <p className="text-zinc-400">図面の赤枠やPDF文字の位置は頁内の 0〜1 の比率です。部材の m 単位の寸法・座標ではありません。</p>
        {Object.keys(evidence).length > 0 && <Evidence evidence={evidence} label="主な読取候補" />}
        {alternatives.length > 0 && <details><summary className="cursor-pointer text-sky-300">分割画像ごとの別候補（{alternatives.length}件）</summary><div className="mt-2 space-y-2">{alternatives.map((item, index) => <Evidence key={index} evidence={item} label={`別候補 ${index + 1}`} />)}</div></details>}
        {pdfWords.length > 0 && <details><summary className="cursor-pointer text-sky-300">PDFの文字候補（{pdfWords.length}件）</summary><p className="my-1 text-zinc-400">枠付近から取得した文字です。この部材の寸法かどうかは原図で照合してください。</p><ul className="space-y-1">{pdfWords.map((word, index) => <li key={index} className="break-words">{text(word.text)}<span className="text-zinc-500"> — 頁内位置 [{Array.isArray(word.bbox_2d) ? word.bbox_2d.map(number).join(', ') : '未記録'}]</span></li>)}</ul></details>}
        <details><summary className="cursor-pointer text-sky-300">原読取記録（断面表・伏図・不明形式を含む全項目）</summary>
            <pre className="mt-2 whitespace-pre-wrap break-words">{JSON.stringify(ai, null, 2)}</pre>
        </details>
    </section>;
}
