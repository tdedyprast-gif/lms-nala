import React, { useEffect, useRef, useState } from 'react';
import Shell from '../components/Shell';
import { api, formatApiError } from '../lib/api';
import { toast } from 'sonner';
import {
  Archive,
  Database,
  Download,
  FileText,
  Image,
  RefreshCw,
  RotateCcw,
  Upload,
  AlertTriangle,
  CheckCircle2,
  X,
} from 'lucide-react';

function formatBytes(bytes) {
  if (!bytes || bytes <= 0) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB'];
  const idx = Math.min(Math.floor(Math.log(bytes) / Math.log(1024)), units.length - 1);
  const val = bytes / Math.pow(1024, idx);
  return `${val >= 10 || idx === 0 ? val.toFixed(0) : val.toFixed(1)} ${units[idx]}`;
}

async function parseBlobError(err) {
  const data = err?.response?.data;
  if (data instanceof Blob) {
    try {
      const text = await data.text();
      const parsed = JSON.parse(text);
      if (parsed?.detail) {
        return typeof parsed.detail === 'string' ? parsed.detail : JSON.stringify(parsed.detail);
      }
      return text || formatApiError(err);
    } catch {
      return formatApiError(err);
    }
  }
  return formatApiError(err);
}

function extractFilename(contentDisposition, fallback) {
  if (!contentDisposition) return fallback;
  const match = /filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i.exec(contentDisposition);
  return match?.[1] ? decodeURIComponent(match[1]) : fallback;
}

function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export default function BackupRestore() {
  const [summary, setSummary] = useState(null);
  const [loadingSummary, setLoadingSummary] = useState(true);
  const [downloadingScope, setDownloadingScope] = useState('');
  const [downloadingPdf, setDownloadingPdf] = useState('');

  // Restore state
  const [restoreFile, setRestoreFile] = useState(null);
  const [restoreDatabase, setRestoreDatabase] = useState(true);
  const [restoreFiles, setRestoreFiles] = useState(true);
  const [restoreMode, setRestoreMode] = useState('replace');
  const [confirmOpen, setConfirmOpen] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [restoreResult, setRestoreResult] = useState(null);
  const fileInputRef = useRef(null);

  const loadSummary = async () => {
    setLoadingSummary(true);
    try {
      const r = await api.get('/admin/backup/summary');
      setSummary(r.data);
    } catch (err) {
      toast.error(formatApiError(err));
    }
    setLoadingSummary(false);
  };

  useEffect(() => {
    loadSummary();
  }, []);

  const handleExport = async (scope) => {
    setDownloadingScope(scope);
    try {
      const res = await api.get('/admin/backup/export', {
        params: { scope },
        responseType: 'blob',
      });
      const fallback = `lms-backup-${scope}.zip`;
      const filename = extractFilename(res.headers?.['content-disposition'], fallback);
      triggerBlobDownload(res.data, filename);
      toast.success(`Backup (${scope}) berhasil diunduh`);
    } catch (err) {
      toast.error(await parseBlobError(err));
    }
    setDownloadingScope('');
  };

  const handleDownloadSinglePdf = async (filename) => {
    setDownloadingPdf(filename);
    try {
      const res = await api.get(`/uploads/${encodeURIComponent(filename)}`, {
        params: { download: true },
        responseType: 'blob',
      });
      triggerBlobDownload(res.data, filename);
    } catch (err) {
      toast.error(await parseBlobError(err));
    }
    setDownloadingPdf('');
  };

  const openConfirmRestore = (e) => {
    e.preventDefault();
    if (!restoreFile) {
      toast.error('Pilih file backup (.zip) terlebih dahulu');
      return;
    }
    if (!restoreDatabase && !restoreFiles) {
      toast.error('Pilih minimal satu target restore (Database atau File PDF/Uploads)');
      return;
    }
    setConfirmOpen(true);
  };

  const executeRestore = async () => {
    setConfirmOpen(false);
    setRestoring(true);
    setRestoreResult(null);
    try {
      const fd = new FormData();
      fd.append('file', restoreFile);
      fd.append('restore_database', String(restoreDatabase));
      fd.append('restore_files', String(restoreFiles));
      fd.append('mode', restoreMode);

      const res = await api.post('/admin/backup/restore', fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
      });
      setRestoreResult(res.data);
      toast.success('Restore backup berhasil dijalankan');
      setRestoreFile(null);
      if (fileInputRef.current) fileInputRef.current.value = '';
      await loadSummary();
    } catch (err) {
      toast.error(formatApiError(err));
    }
    setRestoring(false);
  };

  const collections = summary?.collections || {};
  const pdfs = summary?.pdfs || [];

  return (
    <Shell>
      <div className="flex flex-wrap items-center justify-between gap-4 mb-6">
        <div>
          <h2 className="text-2xl sm:text-3xl font-semibold">Backup & Restore</h2>
          <p className="text-[#666] mt-1">
            Export cadangan database MongoDB dan file PDF materi, serta pulihkan data dari arsip backup.
          </p>
        </div>
        <button
          type="button"
          onClick={loadSummary}
          disabled={loadingSummary}
          className="btn btn-outline flex items-center gap-2 text-sm"
          data-testid="refresh-backup-summary"
        >
          <RefreshCw size={16} className={loadingSummary ? 'animate-spin' : ''} />
          Muat Ulang
        </button>
      </div>

      {/* Ringkasan Data Server */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-4 mb-6">
        <div className="card p-6" data-testid="summary-database-card">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg flex items-center justify-center bg-[#E9F1EC] text-[#1A4D2E]">
              <Database size={20} />
            </div>
            <p className="label">Dokumen Database</p>
          </div>
          <p className="text-3xl font-bold mt-4">
            {loadingSummary ? '—' : summary?.total_documents ?? 0}
          </p>
          <div className="flex flex-wrap gap-1.5 mt-3">
            {Object.entries(collections).map(([col, count]) => (
              <span key={col} className="chip text-xs">
                {col}: {count}
              </span>
            ))}
          </div>
        </div>

        <div className="card p-6" data-testid="summary-pdf-card">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg flex items-center justify-center bg-[#FFF3EC] text-[#E86A33]">
              <FileText size={20} />
            </div>
            <p className="label">File PDF Materi</p>
          </div>
          <p className="text-3xl font-bold mt-4">
            {loadingSummary ? '—' : summary?.pdf_count ?? 0}
          </p>
          <p className="text-sm text-[#666] mt-2">
            Total ukuran: <strong>{formatBytes(summary?.pdf_total_bytes)}</strong>
          </p>
        </div>

        <div className="card p-6" data-testid="summary-files-card">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg flex items-center justify-center bg-[#E9F1EC] text-[#1A4D2E]">
              <Image size={20} />
            </div>
            <p className="label">Thumbnail & Lainnya</p>
          </div>
          <p className="text-3xl font-bold mt-4">
            {loadingSummary ? '—' : summary?.thumbnails_count ?? 0}
          </p>
          <p className="text-sm text-[#666] mt-2">
            Total semua file: <strong>{formatBytes(summary?.total_files_bytes)}</strong>
          </p>
        </div>
      </div>

      {/* Export & Restore */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6 mb-6">
        {/* Export / Download Backup */}
        <div className="card p-6">
          <div className="flex items-center gap-3 mb-2">
            <Archive size={20} className="text-[#1A4D2E]" />
            <h3 className="text-xl font-semibold">Export & Download Backup</h3>
          </div>
          <p className="text-sm text-[#666] mb-5">
            Unduh arsip <code>.zip</code> berisi koleksi MongoDB (format BSON/JSON) dan file upload materi agar aman disimpan di luar server.
          </p>

          <div className="space-y-3">
            <button
              type="button"
              onClick={() => handleExport('full')}
              disabled={!!downloadingScope}
              className="btn btn-primary w-full flex items-center justify-center gap-2"
              data-testid="export-full-btn"
            >
              <Download size={16} />
              {downloadingScope === 'full' ? 'Menyiapkan Backup Lengkap…' : 'Backup Lengkap (Database + PDF)'}
            </button>

            <button
              type="button"
              onClick={() => handleExport('pdfs')}
              disabled={!!downloadingScope}
              className="btn btn-secondary w-full flex items-center justify-center gap-2"
              data-testid="export-pdfs-btn"
            >
              <FileText size={16} />
              {downloadingScope === 'pdfs' ? 'Menyiapkan Backup PDF…' : 'Download Backup PDF Saja'}
            </button>

            <button
              type="button"
              onClick={() => handleExport('database')}
              disabled={!!downloadingScope}
              className="btn btn-outline w-full flex items-center justify-center gap-2"
              data-testid="export-database-btn"
            >
              <Database size={16} />
              {downloadingScope === 'database' ? 'Menyiapkan Backup Database…' : 'Download Backup Database Saja'}
            </button>
          </div>
        </div>

        {/* Restore Backup */}
        <div className="card p-6">
          <div className="flex items-center gap-3 mb-2">
            <RotateCcw size={20} className="text-[#E86A33]" />
            <h3 className="text-xl font-semibold">Restore Database & File PDF</h3>
          </div>
          <p className="text-sm text-[#666] mb-4">
            Unggah file arsip <code>.zip</code> hasil export untuk memulihkan database dan/atau file PDF materi.
          </p>

          <form onSubmit={openConfirmRestore} className="space-y-4">
            <div>
              <label className="label">File Backup (.zip)</label>
              <input
                ref={fileInputRef}
                type="file"
                accept=".zip,application/zip"
                className="input mt-1"
                onChange={(e) => setRestoreFile(e.target.files?.[0] || null)}
                data-testid="restore-file-input"
              />
              {restoreFile && (
                <p className="text-xs text-[#666] mt-1">
                  Terpilih: <strong>{restoreFile.name}</strong> ({formatBytes(restoreFile.size)})
                </p>
              )}
            </div>

            <div className="space-y-2">
              <p className="label">Target Restore</p>
              <label className="flex items-center gap-2 text-sm cursor-pointer">
                <input
                  type="checkbox"
                  checked={restoreDatabase}
                  onChange={(e) => setRestoreDatabase(e.target.checked)}
                  data-testid="restore-db-checkbox"
                />
                Restore Database (MongoDB collections)
              </label>
              <label className="flex items-center gap-2 text-sm cursor-pointer">
                <input
                  type="checkbox"
                  checked={restoreFiles}
                  onChange={(e) => setRestoreFiles(e.target.checked)}
                  data-testid="restore-files-checkbox"
                />
                Restore File PDF & Uploads (Thumbnail)
              </label>
            </div>

            <div className="space-y-2">
              <p className="label">Mode Restore Database</p>
              <label className="flex items-start gap-2 text-sm cursor-pointer">
                <input
                  type="radio"
                  name="restoreMode"
                  value="replace"
                  checked={restoreMode === 'replace'}
                  onChange={() => setRestoreMode('replace')}
                  className="mt-1"
                  data-testid="restore-mode-replace"
                />
                <span>
                  <strong>Replace (Timpa data lama)</strong> — Menghapus isi koleksi yang ada di arsip lalu mengisi ulang dari backup.
                </span>
              </label>
              <label className="flex items-start gap-2 text-sm cursor-pointer">
                <input
                  type="radio"
                  name="restoreMode"
                  value="merge"
                  checked={restoreMode === 'merge'}
                  onChange={() => setRestoreMode('merge')}
                  className="mt-1"
                  data-testid="restore-mode-merge"
                />
                <span>
                  <strong>Merge (Gabungkan / Upsert)</strong> — Mempertahankan data lain yang ada dan memperbarui dokumen dengan ID yang sama.
                </span>
              </label>
            </div>

            {restoreDatabase && restoreMode === 'replace' && (
              <div className="flex items-start gap-2 rounded-lg bg-[#FFF3EC] border border-[#F6D6C4] p-3 text-xs text-[#9E4216]">
                <AlertTriangle size={16} className="shrink-0 mt-0.5" />
                <span>
                  Mode <strong>Replace</strong> akan menimpa koleksi database yang ada di file backup. Pastikan Anda sudah membuat backup terbaru sebelum melanjutkan.
                </span>
              </div>
            )}

            <button
              type="submit"
              disabled={restoring}
              className="btn btn-accent w-full flex items-center justify-center gap-2"
              data-testid="restore-submit-btn"
            >
              <Upload size={16} />
              {restoring ? 'Memproses Restore…' : 'Restore Backup'}
            </button>
          </form>

          {restoreResult && (
            <div className="mt-5 rounded-lg bg-[#EAF3ED] border border-[#CFE0D4] p-4 space-y-2" data-testid="restore-result-box">
              <div className="flex items-center gap-2 text-[#1A4D2E] font-semibold">
                <CheckCircle2 size={18} />
                <span>Restore Selesai ({restoreResult.mode})</span>
              </div>
              <p className="text-sm">
                Total dokumen dipulihkan: <strong>{restoreResult.total_documents_restored}</strong>
              </p>
              {Object.keys(restoreResult.restored_collections || {}).length > 0 && (
                <div className="flex flex-wrap gap-1.5">
                  {Object.entries(restoreResult.restored_collections).map(([col, cnt]) => (
                    <span key={col} className="chip chip-primary">
                      {col}: {cnt}
                    </span>
                  ))}
                </div>
              )}
              <p className="text-sm">
                File dipulihkan: <strong>{restoreResult.restored_pdfs?.length || 0} PDF</strong>,{' '}
                <strong>{restoreResult.restored_thumbnails?.length || 0} thumbnail</strong>
              </p>
              {restoreResult.warnings?.length > 0 && (
                <div className="text-xs text-[#9E4216] bg-[#FFF3EC] rounded p-2">
                  {restoreResult.warnings.map((w, idx) => (
                    <p key={idx}>• {w}</p>
                  ))}
                </div>
              )}
            </div>
          )}
        </div>
      </div>

      {/* Daftar File PDF Tersimpan */}
      <div className="card p-6">
        <div className="flex flex-wrap items-center justify-between gap-2 mb-4">
          <div>
            <h3 className="text-xl font-semibold">Daftar File PDF Tersimpan</h3>
            <p className="text-sm text-[#666]">
              Unduh file PDF materi satu per satu atau gunakan tombol Backup PDF di atas untuk mengunduh semuanya sekaligus.
            </p>
          </div>
          <span className="chip chip-accent">{pdfs.length} file PDF</span>
        </div>

        {pdfs.length === 0 ? (
          <div className="text-center py-8 text-[#666] text-sm border border-dashed border-[#E5E5E0] rounded-lg">
            Belum ada file PDF materi yang tersimpan di server.
          </div>
        ) : (
          <div className="overflow-x-auto border border-[#E5E5E0] rounded-lg">
            <table className="table" data-testid="pdf-backup-table">
              <thead>
                <tr>
                  <th>Nama File</th>
                  <th>Course & Modul Terkait</th>
                  <th>Ukuran</th>
                  <th>Diubah</th>
                  <th>Aksi</th>
                </tr>
              </thead>
              <tbody>
                {pdfs.map((pdf) => (
                  <tr key={pdf.filename}>
                    <td className="font-mono text-xs sm:text-sm break-all">{pdf.filename}</td>
                    <td>
                      {pdf.module_title || pdf.course_title ? (
                        <div>
                          <p className="font-medium text-sm">{pdf.module_title || '—'}</p>
                          {pdf.course_title && (
                            <p className="text-xs text-[#666]">{pdf.course_title}</p>
                          )}
                        </div>
                      ) : (
                        <span className="text-xs text-[#888]">Tidak tertaut ke modul</span>
                      )}
                    </td>
                    <td className="whitespace-nowrap">{formatBytes(pdf.size_bytes)}</td>
                    <td className="whitespace-nowrap text-xs text-[#666]">
                      {pdf.modified_at ? new Date(pdf.modified_at).toLocaleString('id-ID') : '—'}
                    </td>
                    <td>
                      <button
                        type="button"
                        onClick={() => handleDownloadSinglePdf(pdf.filename)}
                        disabled={downloadingPdf === pdf.filename}
                        className="btn btn-outline text-xs py-1.5 px-3 inline-flex items-center gap-1.5"
                        data-testid={`download-pdf-${pdf.filename}`}
                      >
                        <Download size={14} />
                        {downloadingPdf === pdf.filename ? 'Mengunduh…' : 'Download'}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Confirmation Modal */}
      {confirmOpen && (
        <div
          className="fixed inset-0 z-50 flex items-center justify-center bg-black/40 p-4"
          data-testid="confirm-restore-dialog"
        >
          <div className="card p-6 w-full max-w-md bg-white">
            <div className="flex items-center justify-between mb-3">
              <h3 className="text-lg font-semibold">Konfirmasi Restore Backup</h3>
              <button
                type="button"
                onClick={() => setConfirmOpen(false)}
                className="text-[#666] hover:text-black"
              >
                <X size={20} />
              </button>
            </div>
            <div className="text-sm text-[#444] space-y-2 mb-5">
              <p>
                File: <strong className="break-all">{restoreFile?.name}</strong>
              </p>
              <p>
                Target:{' '}
                <strong>
                  {[restoreDatabase && 'Database', restoreFiles && 'File PDF & Uploads']
                    .filter(Boolean)
                    .join(' + ')}
                </strong>
              </p>
              {restoreDatabase && (
                <p>
                  Mode Database: <strong>{restoreMode === 'replace' ? 'Replace (Timpa)' : 'Merge (Upsert)'}</strong>
                </p>
              )}
              {restoreDatabase && restoreMode === 'replace' && (
                <p className="text-xs text-[#9E4216] bg-[#FFF3EC] p-2.5 rounded">
                  Data koleksi yang ada di arsip akan ditimpa seluruhnya. Lanjutkan?
                </p>
              )}
            </div>
            <div className="flex gap-3 justify-end">
              <button
                type="button"
                onClick={() => setConfirmOpen(false)}
                className="btn btn-outline"
              >
                Batal
              </button>
              <button
                type="button"
                onClick={executeRestore}
                className="btn btn-accent"
                data-testid="confirm-restore-btn"
              >
                Ya, Jalankan Restore
              </button>
            </div>
          </div>
        </div>
      )}
    </Shell>
  );
}
