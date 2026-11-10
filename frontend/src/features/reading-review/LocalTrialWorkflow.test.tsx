import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { LocalTrialPreparationData, LocalTrialPreview } from '@/services/api';
const api = vi.hoisted(() => ({ prepareTrial: vi.fn(), getTrialPreparation: vi.fn(), approveTrial: vi.fn(), executeTrial: vi.fn(), revokeTrial: vi.fn() }));
vi.mock('@/services/api', () => ({ readingReviewApi: api }));
import { LocalTrialWorkflow, matchesTrialPreparation } from './LocalTrialWorkflow';

const preview: LocalTrialPreview = { profile: 'local_trial_preview_only', project_id: 'p1', floor_id: 'f1', mode: 'small', drawing_id: 'd1', page: 1, source_sha256: 'a'.repeat(64), regions: [[.1,.1,.3,.3]], selection_id: 'selection-1', preview_digest: 'b'.repeat(64), planned_call_count: 3, cost_status: 'unconfirmed', live_attempts_authorized: 0, approval_status: 'missing', snapshot_retained: false, render_geometry_verified: false };
function record(patch: Partial<LocalTrialPreparationData> = {}): LocalTrialPreparationData {
    return { ...preview, id: 'prep-1', status: 'prepared', generation: 1, contract_digest: 'c'.repeat(64), expires_at: new Date(Date.now()+600000).toISOString(), images: [{ index: 0, width: 1792, height: 800, sha256: 'd'.repeat(64), image_url: '/api/floors/f1/local-trial-preparations/prep-1/images/0' }], api_subtotal_upper_bound_usd: '22.83968', destination: 'https://api.anthropic.com/v1/messages', models: ['claude-fable-5-1','claude-sonnet-5-5'], live_enabled: false, result: null, ...patch };
}
function deferred<T>() { let resolve!: (value: T) => void; let reject!: (reason: unknown) => void; const promise = new Promise<T>((yes,no)=>{resolve=yes;reject=no;}); return {promise,resolve,reject}; }
const prepare = () => fireEvent.click(screen.getByRole('button',{name:'指定範囲を切り出して保存'}));
const approve = () => screen.getByRole('button',{name:'この条件を承認'});
const execute = () => screen.getByRole('button',{name:'承認した試験を実行'});
async function prepared(value = record()) {
    api.prepareTrial.mockResolvedValueOnce(value);
    const ui=render(<LocalTrialWorkflow preview={preview} onPreparedChange={vi.fn()} />);prepare();
    await screen.findByText('状態：画像準備済み・未承認');
    return {ui,value};
}
function loadImage() {fireEvent.load(screen.getByAltText('保存した試験画像1'));}
beforeEach(()=>{vi.resetAllMocks();api.revokeTrial.mockResolvedValue(record({status:'revoked',approval_status:'revoked',generation:2}));});
afterEach(()=>{cleanup();vi.useRealTimers();});

describe('saved local trial lifecycle',()=>{
    it('does not create a preparation automatically',()=>{render(<LocalTrialWorkflow preview={preview} onPreparedChange={vi.fn()}/>);expect(api.prepareTrial).not.toHaveBeenCalled();expect(api.approveTrial).not.toHaveBeenCalled();expect(api.executeTrial).not.toHaveBeenCalled();});
    it('sends only explicit selected fields and preview identity',async()=>{await prepared();expect(api.prepareTrial).toHaveBeenCalledWith('f1',{mode:'small',drawing_id:'d1',page:1,source_sha256:preview.source_sha256,regions:preview.regions,selection_id:preview.selection_id,preview_digest:preview.preview_digest});});
    it('shows saved images, destination, models, calls, subtotal and expiry',async()=>{const {value}=await prepared();expect(screen.getByAltText('保存した試験画像1')).toHaveAttribute('src',value.images[0].image_url);expect(screen.getByText(/22.83968米ドル/)).toHaveTextContent('税・為替換算・決済費用は別');expect(screen.getByText(/https:\/\/api.anthropic.com/)).toHaveTextContent('claude-fable-5-1');expect(screen.getByText(value.expires_at)).toBeVisible();expect(screen.getByText(/3回。抽出/)).toBeVisible();});
    it('keeps approval and execution disabled while live sending is stopped',async()=>{await prepared();loadImage();expect(screen.getByText(/この環境は送信停止中/)).toBeVisible();expect(screen.getByRole('checkbox')).toBeDisabled();expect(approve()).toBeDisabled();expect(execute()).toBeDisabled();});
    it('requires all saved images before consent can be given',async()=>{await prepared(record({live_enabled:true}));expect(screen.getByRole('checkbox')).toBeDisabled();loadImage();expect(screen.getByRole('checkbox')).toBeEnabled();expect(approve()).toBeDisabled();});
    it('requires explicit consent and separates approval from execution',async()=>{const {value}=await prepared(record({live_enabled:true}));loadImage();fireEvent.click(screen.getByRole('checkbox'));expect(approve()).toBeEnabled();api.approveTrial.mockResolvedValue({...value,status:'approved',approval_status:'approved',generation:2});fireEvent.click(approve());await screen.findByText('状態：承認済み・実行待ち');expect(api.approveTrial).toHaveBeenCalledWith('f1','prep-1',{generation:1,contract_digest:value.contract_digest,api_subtotal_limit_usd:'22.83968',consent:true});expect(api.executeTrial).not.toHaveBeenCalled();expect(execute()).toBeEnabled();});
    it('executes once and disables repeated execution while running',async()=>{const {value}=await prepared(record({live_enabled:true}));loadImage();fireEvent.click(screen.getByRole('checkbox'));api.approveTrial.mockResolvedValue({...value,status:'approved',approval_status:'approved',generation:2});fireEvent.click(approve());await screen.findByText('状態：承認済み・実行待ち');api.executeTrial.mockResolvedValue({...value,status:'running',approval_status:'approved',generation:3});fireEvent.click(execute());fireEvent.click(execute());await screen.findByText('状態：実行中');expect(api.executeTrial).toHaveBeenCalledTimes(1);expect(api.executeTrial).toHaveBeenCalledWith('f1','prep-1',{generation:2,contract_digest:value.contract_digest});expect(execute()).toBeDisabled();});
    it('disables approval after expiry',async()=>{await prepared(record({live_enabled:true,expires_at:new Date(Date.now()-1000).toISOString()}));loadImage();expect(screen.getByText(/有効期限が切れました/)).toBeVisible();expect(approve()).toBeDisabled();expect(execute()).toBeDisabled();});
    it('revokes the latest generation on unmount',async()=>{const {ui,value}=await prepared(record({live_enabled:true}));loadImage();fireEvent.click(screen.getByRole('checkbox'));api.approveTrial.mockResolvedValue({...value,status:'approved',approval_status:'approved',generation:2});fireEvent.click(approve());await screen.findByText('状態：承認済み・実行待ち');ui.unmount();expect(api.revokeTrial).toHaveBeenCalledWith('f1','prep-1',{generation:2});});
    it('revokes a late prepare response after unmount without showing it',async()=>{const late=deferred<LocalTrialPreparationData>();api.prepareTrial.mockReturnValue(late.promise);const ui=render(<LocalTrialWorkflow preview={preview} onPreparedChange={vi.fn()}/>);prepare();ui.unmount();await act(async()=>late.resolve(record()));expect(api.revokeTrial).toHaveBeenCalledWith('f1','prep-1',{generation:1});expect(screen.queryByAltText('保存した試験画像1')).toBeNull();});
    it('discards and revokes a previous selection response across A-B-A',async()=>{const late=deferred<LocalTrialPreparationData>();api.prepareTrial.mockReturnValue(late.promise);const ui=render(<LocalTrialWorkflow preview={preview} onPreparedChange={vi.fn()}/>);prepare();ui.rerender(<LocalTrialWorkflow preview={{...preview,selection_id:'selection-2'}} onPreparedChange={vi.fn()}/>);ui.rerender(<LocalTrialWorkflow preview={preview} onPreparedChange={vi.fn()}/>);await act(async()=>late.resolve(record()));expect(api.revokeTrial).toHaveBeenCalledTimes(1);expect(screen.queryByAltText('保存した試験画像1')).toBeNull();});
    it('deduplicates a pending prepare click',async()=>{const late=deferred<LocalTrialPreparationData>();api.prepareTrial.mockReturnValue(late.promise);render(<LocalTrialWorkflow preview={preview} onPreparedChange={vi.fn()}/>);prepare();fireEvent.click(screen.getByRole('button',{name:'範囲を保存中…'}));expect(api.prepareTrial).toHaveBeenCalledTimes(1);await act(async()=>late.resolve(record()));});
    it('reports a large range rejection without inventing saved data',async()=>{api.prepareTrial.mockRejectedValue({response:{status:422}});render(<LocalTrialWorkflow preview={preview} onPreparedChange={vi.fn()}/>);prepare();expect(await screen.findByRole('alert')).toHaveTextContent('範囲を狭めて再指定');expect(screen.queryByRole('checkbox')).toBeNull();});
    it('revokes and stops after a saved image fails',async()=>{await prepared(record({live_enabled:true}));loadImage();fireEvent.click(screen.getByRole('checkbox'));fireEvent.error(screen.getByAltText('保存した試験画像1'));expect(approve()).toBeDisabled();expect(execute()).toBeDisabled();expect(screen.getByRole('checkbox')).not.toBeChecked();expect(api.revokeTrial).toHaveBeenCalledWith('f1','prep-1',{generation:1});});
    it('explicitly revokes a preparation',async()=>{const {value}=await prepared();api.revokeTrial.mockResolvedValue({...value,status:'revoked',approval_status:'revoked',generation:2});fireEvent.click(screen.getByRole('button',{name:'準備と承認を取り消す'}));await screen.findByText('状態：取消済み');expect(approve()).toBeDisabled();expect(execute()).toBeDisabled();expect(screen.getByText(/既に送信を開始した1回は取り消せません/)).toBeVisible();});
    it('accepts cancellation before any approval existed',async()=>{const {value}=await prepared();api.revokeTrial.mockResolvedValue({...value,status:'revoked',approval_status:'missing',generation:2});fireEvent.click(screen.getByRole('button',{name:'準備と承認を取り消す'}));await screen.findByText('状態：取消済み');expect(screen.queryByRole('alert')).toBeNull();});
    it('cancels while the execute response is still pending and discards its later success',async()=>{
        const {value}=await prepared(record({live_enabled:true}));loadImage();fireEvent.click(screen.getByRole('checkbox'));
        api.approveTrial.mockResolvedValue({...value,status:'approved',approval_status:'approved'});fireEvent.click(approve());await screen.findByText('状態：承認済み・実行待ち');
        const late=deferred<LocalTrialPreparationData>();api.executeTrial.mockReturnValue(late.promise);fireEvent.click(execute());
        const revoke=screen.getByRole('button',{name:'準備と承認を取り消す'});expect(revoke).toBeEnabled();
        api.revokeTrial.mockResolvedValue({...value,status:'revoked',approval_status:'revoked',generation:2});fireEvent.click(revoke);await screen.findByText('状態：取消済み');
        await act(async()=>late.resolve({...value,status:'running',approval_status:'approved'}));
        expect(screen.getByText('状態：取消済み')).toBeVisible();expect(api.executeTrial).toHaveBeenCalledTimes(1);expect(execute()).toBeDisabled();
    });
    it('does not retry an unknown approval result and offers a read refresh',async()=>{const {value}=await prepared(record({live_enabled:true}));loadImage();fireEvent.click(screen.getByRole('checkbox'));api.approveTrial.mockRejectedValue(new Error('timeout'));fireEvent.click(approve());await screen.findByRole('alert');expect(api.approveTrial).toHaveBeenCalledTimes(1);expect(approve()).toBeDisabled();api.getTrialPreparation.mockResolvedValue(value);fireEvent.click(screen.getByRole('button',{name:'状態を再確認'}));await waitFor(()=>expect(screen.getByRole('checkbox')).toBeEnabled());expect(screen.getByRole('checkbox')).not.toBeChecked();});
    it('shows an unknown result without allowing retry or quantity adoption',async()=>{const {value}=await prepared();api.getTrialPreparation.mockResolvedValue({...value,status:'unknown'});fireEvent.click(screen.getByRole('button',{name:'状態を再確認'}));await screen.findByText('状態：実行結果が不明');expect(screen.getByText(/予約額は保持されます/)).toBeVisible();expect(execute()).toBeDisabled();});
    it('compares independent readings and renders model text without HTML or quantity adoption',async()=>{
        const {value}=await prepared();
        const first={classification:'foundation',observations:[{text:'<script>bad()</script>',bbox_px:[0,0,20,10],uncertain:true}],warnings:['文字が薄い']};
        api.getTrialPreparation.mockResolvedValue({...value,status:'review_ready',approval_status:'approved',generation:3,result:{regions:[{index:0,extract:first,independent_reread:{...first,observations:[{text:'F1 600',bbox_px:[0,0,20,10],uncertain:false}],warnings:[]},classify:{classification:'slab',observations:[],warnings:['分類に注意']},comparison:{mismatch:true,uncertain:true,requires_review:true}}],quantity_adoption:false}});
        fireEvent.click(screen.getByRole('button',{name:'状態を再確認'}));await screen.findByText('AIの読取候補');
        expect(screen.getByText(/正式な部材や確定数量には反映していません/)).toBeVisible();
        expect(screen.getByText('<script>bad()</script>')).toBeVisible();expect(document.querySelector('script')).toBeNull();
        expect(screen.getByText('初回の抽出')).toBeVisible();expect(screen.getByText('独立した再読')).toBeVisible();
        expect(screen.getByText('2回の読取に相違があります。')).toBeVisible();expect(screen.getByText('不確かな読取が含まれています。')).toBeVisible();
        expect(screen.getByText('分類工程の候補：床')).toBeVisible();expect(screen.getByText('分類が一致していません。原図との照合が必要です。')).toBeVisible();
        expect(screen.getByText('注意：文字が薄い')).toBeVisible();expect(screen.getByText('分類の注意：分類に注意')).toBeVisible();expect(execute()).toBeDisabled();
    });
    it('holds malformed result data without showing raw JSON',async()=>{
        const {value}=await prepared();api.getTrialPreparation.mockResolvedValue({...value,status:'review_ready',approval_status:'approved',result:{regions:[{invalid:'raw-internal-data'}],quantity_adoption:false}});
        fireEvent.click(screen.getByRole('button',{name:'状態を再確認'}));await screen.findByText('AIの読取候補');
        expect(screen.getByRole('alert')).toHaveTextContent('読取結果の形式を確認できません');expect(screen.queryByText(/raw-internal-data/)).toBeNull();
    });
    it('does not poll prepared records',async()=>{await prepared();vi.useFakeTimers();await act(async()=>vi.advanceTimersByTimeAsync(10000));expect(api.getTrialPreparation).not.toHaveBeenCalled();});
    it('polls only running records and stops after review-ready',async()=>{
        const {value}=await prepared(record({live_enabled:true}));loadImage();fireEvent.click(screen.getByRole('checkbox'));
        api.approveTrial.mockResolvedValue({...value,status:'approved',approval_status:'approved',generation:2});fireEvent.click(approve());await screen.findByText('状態：承認済み・実行待ち');
        vi.useFakeTimers();api.executeTrial.mockResolvedValue({...value,status:'running',approval_status:'approved',generation:3});
        await act(async()=>fireEvent.click(execute()));expect(screen.getByText('状態：実行中')).toBeVisible();
        api.getTrialPreparation.mockResolvedValue({...value,status:'review_ready',approval_status:'approved',generation:4,result:{quantity_adoption:false}});
        await act(async()=>vi.advanceTimersByTimeAsync(5100));expect(api.getTrialPreparation).toHaveBeenCalledTimes(1);expect(screen.getByText('AIの読取候補')).toBeVisible();
        await act(async()=>vi.advanceTimersByTimeAsync(10000));expect(api.getTrialPreparation).toHaveBeenCalledTimes(1);
    });
    it('rejects a changed monetary limit during refresh',async()=>{const {value}=await prepared(record({live_enabled:true}));loadImage();api.getTrialPreparation.mockResolvedValue({...value,api_subtotal_upper_bound_usd:'999'});fireEvent.click(screen.getByRole('button',{name:'状態を再確認'}));await screen.findByRole('alert');expect(approve()).toBeDisabled();expect(screen.queryByText(/999米ドル/)).toBeNull();});
});

describe('preparation response boundary',()=>{
    it.each([
        ['project', {project_id:'other'}], ['floor',{floor_id:'other'}], ['selection',{selection_id:'old'}],
        ['preview',{preview_digest:'e'.repeat(64)}], ['source',{source_sha256:'e'.repeat(64)}], ['generation',{generation:0}],
        ['unknown state',{status:'ready'}], ['invalid cost',{api_subtotal_upper_bound_usd:'NaN'}], ['destination',{destination:'https://example.invalid'}],
        ['missing models',{models:[]}], ['unexpected image',{images:[{index:0,width:1,height:1,sha256:'d'.repeat(64),image_url:'https://example.invalid/image'}]}],
        ['oversized image',{images:[{index:0,width:1793,height:1,sha256:'d'.repeat(64),image_url:'/api/floors/f1/local-trial-preparations/prep-1/images/0'}]}],
        ['region mismatch',{regions:[[0,0,1,1]]}], ['early approval',{approval_status:'approved'}],
    ])('rejects %s',(_name,patch)=>{expect(matchesTrialPreparation(record(patch as Partial<LocalTrialPreparationData>),preview)).toBe(false);});
});
