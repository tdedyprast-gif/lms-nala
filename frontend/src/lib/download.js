import { api, formatApiError } from './api';

export async function parseBlobError(err) {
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

export function extractFilename(contentDisposition, fallback) {
  if (!contentDisposition) return fallback;
  const match = /filename\*?=(?:UTF-8'')?["']?([^"';]+)["']?/i.exec(contentDisposition);
  return match?.[1] ? decodeURIComponent(match[1]) : fallback;
}

export function triggerBlobDownload(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

export async function downloadApiFile(url, { params, fallbackFilename } = {}) {
  const res = await api.get(url, {
    params,
    responseType: 'blob',
  });
  const filename = extractFilename(
    res.headers?.['content-disposition'],
    fallbackFilename || 'download.zip'
  );
  triggerBlobDownload(res.data, filename);
  return filename;
}
