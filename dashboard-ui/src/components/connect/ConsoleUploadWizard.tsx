"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
    importTradeHistory,
    fetchImportJobStatus,
    type ImportJobStatus,
} from "@/lib/api";

type WizardStep = "instructions" | "upload" | "result";

interface Props {
    onComplete?: (rowsImported: number) => void;
}

export function ConsoleUploadWizard({ onComplete }: Props) {
    const [step, setStep] = useState<WizardStep>("instructions");
    const [dragging, setDragging] = useState(false);
    const [uploading, setUploading] = useState(false);
    const [jobId, setJobId] = useState<string | null>(null);
    const [jobStatus, setJobStatus] = useState<ImportJobStatus | null>(null);
    const [uploadError, setUploadError] = useState<string | null>(null);
    const fileInputRef = useRef<HTMLInputElement>(null);
    const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

    // Poll job status until done or failed
    useEffect(() => {
        if (!jobId) return;
        pollRef.current = setInterval(async () => {
            try {
                const status = await fetchImportJobStatus(jobId);
                setJobStatus(status);
                if (status.status === "done" || status.status === "failed") {
                    clearInterval(pollRef.current!);
                    setUploading(false);
                    setStep("result");
                    if (status.status === "done") {
                        onComplete?.(status.rows_imported);
                    }
                }
            } catch {
                // keep polling
            }
        }, 1500);
        return () => clearInterval(pollRef.current!);
    }, [jobId, onComplete]);

    async function handleFile(file: File) {
        const lower = file.name.toLowerCase();
        if (!lower.endsWith(".xlsx") && !lower.endsWith(".csv")) {
            setUploadError("Only .xlsx and .csv files are supported.");
            return;
        }
        setUploadError(null);
        setUploading(true);
        setStep("upload");
        try {
            const { job_id } = await importTradeHistory(file);
            setJobId(job_id);
        } catch (err: unknown) {
            const msg =
                err && typeof err === "object" && "response" in err
                    ? ((err as { response?: { data?: { detail?: { message?: string } } } }).response?.data?.detail?.message ?? "Upload failed.")
                    : "Upload failed. Please try again.";
            setUploadError(msg);
            setUploading(false);
            setStep("upload");
        }
    }

    const onDrop = useCallback(
        (e: React.DragEvent) => {
            e.preventDefault();
            setDragging(false);
            const file = e.dataTransfer.files[0];
            if (file) handleFile(file);
        },
        // eslint-disable-next-line react-hooks/exhaustive-deps
        [],
    );

    const onInputChange = (e: React.ChangeEvent<HTMLInputElement>) => {
        const file = e.target.files?.[0];
        if (file) handleFile(file);
        e.target.value = "";
    };

    function reset() {
        setStep("instructions");
        setJobId(null);
        setJobStatus(null);
        setUploadError(null);
        setUploading(false);
    }

    const isSuccess = jobStatus?.status === "done";
    const isFailed = jobStatus?.status === "failed";

    return (
        <div className="cuw-wrap">
            <div className="cuw-header">
                <p className="cuw-eyebrow">Step 2</p>
                <h2 className="cuw-title">Import your trade history</h2>
                <p className="cuw-subtitle">
                    Upload your Zerodha Console tradebook to unlock Mirror — your personal investing behaviour audit.
                </p>
            </div>

            {step === "instructions" && (
                <div className="cuw-instructions">
                    <ol className="cuw-steps">
                        <li className="cuw-step">
                            <span className="cuw-step__num">1</span>
                            <span className="cuw-step__text">
                                Open{" "}
                                <span className="cuw-link-hint">console.zerodha.com</span> in a new tab
                            </span>
                        </li>
                        <li className="cuw-step">
                            <span className="cuw-step__num">2</span>
                            <span className="cuw-step__text">
                                Navigate to <strong>Reports → Tradebook</strong>
                            </span>
                        </li>
                        <li className="cuw-step">
                            <span className="cuw-step__num">3</span>
                            <span className="cuw-step__text">
                                Select <strong>all financial years</strong> from the filter
                            </span>
                        </li>
                        <li className="cuw-step">
                            <span className="cuw-step__num">4</span>
                            <span className="cuw-step__text">
                                Click <strong>Download</strong> and choose <strong>XLSX</strong>
                            </span>
                        </li>
                        <li className="cuw-step">
                            <span className="cuw-step__num">5</span>
                            <span className="cuw-step__text">
                                Come back here and upload the file below
                            </span>
                        </li>
                    </ol>
                    <button className="cuw-btn-primary" onClick={() => setStep("upload")}>
                        I have the file →
                    </button>
                </div>
            )}

            {step === "upload" && (
                <div className="cuw-upload">
                    {!uploading ? (
                        <>
                            <div
                                className={`cuw-dropzone${dragging ? " cuw-dropzone--active" : ""}`}
                                role="button"
                                tabIndex={0}
                                aria-label="Drop your tradebook file here or click to browse"
                                onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
                                onDragLeave={() => setDragging(false)}
                                onDrop={onDrop}
                                onClick={() => fileInputRef.current?.click()}
                                onKeyDown={(e) => e.key === "Enter" && fileInputRef.current?.click()}
                            >
                                <svg width="36" height="36" viewBox="0 0 36 36" fill="none" aria-hidden="true">
                                    <rect width="36" height="36" rx="8" fill="#0F172A" />
                                    <path d="M18 10v10M13 15l5-5 5 5" stroke="#22C55E" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" />
                                    <path d="M10 24h16" stroke="#334155" strokeWidth="1.5" strokeLinecap="round" />
                                    <path d="M10 28h16" stroke="#1E293B" strokeWidth="1.5" strokeLinecap="round" />
                                </svg>
                                <p className="cuw-dz-text">
                                    {dragging ? "Release to upload" : "Drag & drop your XLSX or CSV here"}
                                </p>
                                <p className="cuw-dz-sub">or click to browse</p>
                                <input
                                    ref={fileInputRef}
                                    type="file"
                                    accept=".xlsx,.csv"
                                    className="cuw-file-input"
                                    onChange={onInputChange}
                                    aria-hidden="true"
                                    tabIndex={-1}
                                />
                            </div>
                            {uploadError && (
                                <p className="cuw-error" role="alert">{uploadError}</p>
                            )}
                            <button className="cuw-btn-ghost" onClick={() => setStep("instructions")}>
                                ← Back to instructions
                            </button>
                        </>
                    ) : (
                        <div className="cuw-progress">
                            <div className="cuw-spinner" aria-label="Importing…" />
                            <p className="cuw-progress-text">
                                {jobStatus?.status === "running"
                                    ? "Parsing your trade history…"
                                    : "Uploading…"}
                            </p>
                            <p className="cuw-progress-sub">This usually takes under 10 seconds.</p>
                        </div>
                    )}
                </div>
            )}

            {step === "result" && jobStatus && (
                <div className={`cuw-result${isSuccess ? " cuw-result--ok" : " cuw-result--err"}`}>
                    {isSuccess ? (
                        <>
                            <svg className="cuw-result-icon" width="40" height="40" viewBox="0 0 40 40" fill="none" aria-hidden="true">
                                <circle cx="20" cy="20" r="20" fill="rgba(34,197,94,0.12)" />
                                <path d="M12 20l6 6 10-12" stroke="#22C55E" strokeWidth="2.5" strokeLinecap="round" strokeLinejoin="round" />
                            </svg>
                            <p className="cuw-result-headline">
                                {jobStatus.rows_imported.toLocaleString("en-IN")} trades imported
                            </p>
                            <p className="cuw-result-sub">
                                Your trade history is ready for Mirror analysis.
                            </p>
                            {jobStatus.errors.length > 0 && (
                                <details className="cuw-errors">
                                    <summary className="cuw-errors-summary">
                                        {jobStatus.errors.length} row{jobStatus.errors.length !== 1 ? "s" : ""} skipped
                                    </summary>
                                    <ul className="cuw-errors-list">
                                        {jobStatus.errors.slice(0, 20).map((e, i) => (
                                            <li key={i}>{e}</li>
                                        ))}
                                        {jobStatus.errors.length > 20 && (
                                            <li>…and {jobStatus.errors.length - 20} more</li>
                                        )}
                                    </ul>
                                </details>
                            )}
                        </>
                    ) : (
                        <>
                            <svg className="cuw-result-icon" width="40" height="40" viewBox="0 0 40 40" fill="none" aria-hidden="true">
                                <circle cx="20" cy="20" r="20" fill="rgba(239,68,68,0.12)" />
                                <path d="M14 14l12 12M26 14L14 26" stroke="#EF4444" strokeWidth="2.5" strokeLinecap="round" />
                            </svg>
                            <p className="cuw-result-headline">Import failed</p>
                            <p className="cuw-result-sub">
                                {jobStatus.errors[0] ?? "An unexpected error occurred."}
                            </p>
                            <button className="cuw-btn-primary" onClick={reset}>
                                Try again
                            </button>
                        </>
                    )}
                    {isFailed && (
                        <button className="cuw-btn-ghost" onClick={reset}>
                            Try a different file
                        </button>
                    )}
                </div>
            )}

            <style>{`
                .cuw-wrap {
                    background: #0F172A;
                    border: 1px solid #1E293B;
                    border-radius: 10px;
                    padding: 24px;
                }
                .cuw-header { margin-bottom: 20px; }
                .cuw-eyebrow {
                    font-size: 11px;
                    font-weight: 600;
                    letter-spacing: 1.2px;
                    text-transform: uppercase;
                    color: #22C55E;
                    margin: 0 0 6px;
                    font-family: 'IBM Plex Sans', sans-serif;
                }
                .cuw-title {
                    font-size: 18px;
                    font-weight: 700;
                    color: #F8FAFC;
                    margin: 0 0 6px;
                    font-family: 'IBM Plex Sans', sans-serif;
                }
                .cuw-subtitle {
                    font-size: 13px;
                    color: #64748B;
                    margin: 0;
                    line-height: 1.5;
                    font-family: 'IBM Plex Sans', sans-serif;
                }

                /* Instructions */
                .cuw-instructions { display: flex; flex-direction: column; gap: 20px; }
                .cuw-steps {
                    list-style: none;
                    padding: 0;
                    margin: 0;
                    display: flex;
                    flex-direction: column;
                    gap: 12px;
                }
                .cuw-step {
                    display: flex;
                    gap: 12px;
                    align-items: flex-start;
                    font-family: 'IBM Plex Sans', sans-serif;
                }
                .cuw-step__num {
                    width: 24px;
                    height: 24px;
                    border-radius: 50%;
                    background: #1E293B;
                    border: 1px solid #334155;
                    color: #22C55E;
                    font-size: 12px;
                    font-weight: 700;
                    display: flex;
                    align-items: center;
                    justify-content: center;
                    flex-shrink: 0;
                    margin-top: 1px;
                }
                .cuw-step__text {
                    font-size: 13px;
                    color: #94A3B8;
                    line-height: 1.5;
                }
                .cuw-step__text strong { color: #F8FAFC; font-weight: 600; }
                .cuw-link-hint {
                    font-family: 'IBM Plex Mono', monospace;
                    font-size: 12px;
                    color: #22C55E;
                    background: rgba(34,197,94,0.08);
                    padding: 1px 5px;
                    border-radius: 3px;
                }

                /* Buttons */
                .cuw-btn-primary {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 14px;
                    font-weight: 600;
                    padding: 10px 20px;
                    background: #22C55E;
                    color: #020617;
                    border: none;
                    border-radius: 6px;
                    cursor: pointer;
                    min-height: 44px;
                    align-self: flex-start;
                    transition: opacity 150ms ease;
                }
                .cuw-btn-primary:hover { opacity: 0.88; }
                .cuw-btn-primary:focus-visible { outline: 2px solid #22C55E; outline-offset: 2px; }
                .cuw-btn-ghost {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 13px;
                    font-weight: 500;
                    padding: 8px 14px;
                    background: transparent;
                    color: #64748B;
                    border: 1px solid #1E293B;
                    border-radius: 6px;
                    cursor: pointer;
                    min-height: 36px;
                    align-self: flex-start;
                    transition: color 150ms ease, border-color 150ms ease;
                }
                .cuw-btn-ghost:hover { color: #94A3B8; border-color: #334155; }
                .cuw-btn-ghost:focus-visible { outline: 2px solid #334155; outline-offset: 2px; }

                /* Upload */
                .cuw-upload { display: flex; flex-direction: column; gap: 16px; }
                .cuw-dropzone {
                    border: 1.5px dashed #334155;
                    border-radius: 8px;
                    padding: 32px 24px;
                    display: flex;
                    flex-direction: column;
                    align-items: center;
                    gap: 10px;
                    cursor: pointer;
                    transition: border-color 150ms ease, background 150ms ease;
                    position: relative;
                    min-height: 160px;
                    justify-content: center;
                }
                .cuw-dropzone:hover,
                .cuw-dropzone:focus-visible { border-color: #22C55E; background: rgba(34,197,94,0.04); }
                .cuw-dropzone:focus-visible { outline: 2px solid #22C55E; outline-offset: 2px; }
                .cuw-dropzone--active { border-color: #22C55E; background: rgba(34,197,94,0.08); }
                .cuw-file-input {
                    position: absolute;
                    width: 1px;
                    height: 1px;
                    opacity: 0;
                    pointer-events: none;
                }
                .cuw-dz-text {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 14px;
                    font-weight: 500;
                    color: #CBD5E1;
                    margin: 0;
                    text-align: center;
                }
                .cuw-dz-sub {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 12px;
                    color: #475569;
                    margin: 0;
                }
                .cuw-error {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 12px;
                    color: #EF4444;
                    margin: 0;
                }

                /* Progress */
                .cuw-progress {
                    display: flex;
                    flex-direction: column;
                    align-items: center;
                    gap: 14px;
                    padding: 32px 0;
                }
                .cuw-spinner {
                    width: 32px;
                    height: 32px;
                    border: 3px solid rgba(34,197,94,0.2);
                    border-top-color: #22C55E;
                    border-radius: 50%;
                    animation: cuw-spin 0.7s linear infinite;
                }
                @keyframes cuw-spin { to { transform: rotate(360deg); } }
                .cuw-progress-text {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 14px;
                    font-weight: 500;
                    color: #CBD5E1;
                    margin: 0;
                }
                .cuw-progress-sub {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 12px;
                    color: #475569;
                    margin: 0;
                }

                /* Result */
                .cuw-result {
                    display: flex;
                    flex-direction: column;
                    align-items: center;
                    gap: 10px;
                    padding: 24px 0 8px;
                    text-align: center;
                }
                .cuw-result-icon { flex-shrink: 0; }
                .cuw-result-headline {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 18px;
                    font-weight: 700;
                    margin: 0;
                }
                .cuw-result--ok .cuw-result-headline { color: #22C55E; }
                .cuw-result--err .cuw-result-headline { color: #EF4444; }
                .cuw-result-sub {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 13px;
                    color: #64748B;
                    margin: 0;
                    line-height: 1.5;
                }

                /* Skipped-rows accordion */
                .cuw-errors {
                    width: 100%;
                    text-align: left;
                    margin-top: 6px;
                }
                .cuw-errors-summary {
                    font-family: 'IBM Plex Sans', sans-serif;
                    font-size: 12px;
                    color: #FBBF24;
                    cursor: pointer;
                    list-style: none;
                    padding: 4px 0;
                }
                .cuw-errors-summary::-webkit-details-marker { display: none; }
                .cuw-errors-list {
                    font-family: 'IBM Plex Mono', monospace;
                    font-size: 11px;
                    color: #64748B;
                    margin: 8px 0 0;
                    padding-left: 16px;
                    display: flex;
                    flex-direction: column;
                    gap: 4px;
                }
            `}</style>
        </div>
    );
}
