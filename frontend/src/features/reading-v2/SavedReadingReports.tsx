import { useEffect, useRef, useState } from 'react';
import { formatApiError } from '@/constants/errorMessages';
import { apiErrorStatus } from '@/services/api';
import { readingV2ViewApi, type ReadingReportFormat, type ReadingVersion, type Summary } from './readingV2ViewApi';
import styles from './ReadingV2View.module.css';

export function SavedReadingReports({ projectId, version, report, blocked, onStale }: {
    projectId: string; version: ReadingVersion; report: Summary['社内帳票']; blocked: boolean; onStale: () => void;
}) {
    const inFlight = useRef<AbortController | null>(null);
    const [downloading, setDownloading] = useState(false);
    const [error, setError] = useState('');
    const available = !blocked && report?.取得可能 === true;
    const { fingerprint, revision } = version;

    useEffect(() => () => inFlight.current?.abort(), [projectId, fingerprint, revision, available]);
    useEffect(() => { setError(''); }, [projectId, fingerprint, revision]);

    const download = async (format: ReadingReportFormat) => {
        if (!available || inFlight.current) return;
        const controller = new AbortController();
        inFlight.current = controller;
        setDownloading(true);
        setError('');
        try {
            const blob = await readingV2ViewApi.downloadReport(projectId, format, version, controller.signal);
            if (controller.signal.aborted) return;
            const url = URL.createObjectURL(blob);
            const anchor = document.createElement('a');
            anchor.href = url;
            anchor.download = `読取第2版-社内帳票-版${revision}.${format}`;
            anchor.click();
            window.setTimeout(() => URL.revokeObjectURL(url), 1000);
        } catch (error) {
            if (controller.signal.aborted) return;
            if (apiErrorStatus(error) === 409) onStale();
            else setError(formatApiError(error, '社内帳票を取得できませんでした'));
        } finally {
            inFlight.current = null;
            setDownloading(false);
        }
    };

    return <section aria-label="社内帳票" className={styles.reports}>
        <strong>社内帳票 <small>版 {revision}</small></strong>
        <button type="button" disabled={!available || downloading} onClick={() => void download('xlsx')}>Excelを取得</button>
        <button type="button" disabled={!available || downloading} onClick={() => void download('pdf')}>PDFを取得</button>
        {downloading && <span role="status">帳票を取得中</span>}
        {available && report?.理由 && <p>{report.理由}</p>}
        {!available && <p>{blocked ? '画面の更新・操作が終わると取得可否を確認できます。'
            : report?.理由 || '検査済みの社内帳票が用意できると取得できます。'}</p>}
        {error && <p role="alert">{error}</p>}
    </section>;
}
