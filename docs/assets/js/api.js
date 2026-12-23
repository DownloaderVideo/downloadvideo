/** Cliente HTTP da API (hospedada separadamente, ex.: Render). */
import { CONFIG } from './config.js';

const BASE = CONFIG.apiBase.replace(/\/+$/, '');

// Tarefas desta visita: são apagadas no servidor quando o visitante fecha o site.
const SESSION_JOBS = new Set();

/** Avisa o servidor que o visitante saiu, para apagar as tarefas e os arquivos dele. */
export function endSession() {
  if (!SESSION_JOBS.size || !navigator.sendBeacon) return;
  const body = new Blob([JSON.stringify({ jobs: [...SESSION_JOBS] })], { type: 'text/plain' });
  navigator.sendBeacon(`${BASE}/api/session/end`, body);
  SESSION_JOBS.clear();
}

async function readError(response, fallback) {
  const body = await response.json().catch(() => ({}));
  return new Error(typeof body.detail === 'string' ? body.detail : fallback);
}

async function call(path, init = {}) {
  try {
    return await fetch(`${BASE}${path}`, init);
  } catch {
    throw new Error('Não foi possível conectar ao servidor. Verifique sua internet e tente novamente.');
  }
}

/** Acorda o servidor gratuito do Render, que hiberna após um período sem uso. */
export function wakeServer() {
  return call('/api/health', { cache: 'no-store' }).then((r) => r.ok).catch(() => false);
}

export async function postJson(path, payload) {
  const response = await call(path, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  if (!response.ok) throw await readError(response, 'Não foi possível concluir a solicitação.');
  return response.json();
}

function filenameFrom(response) {
  const disposition = response.headers.get('content-disposition') || '';
  const encoded = disposition.match(/filename\*=UTF-8''([^;]+)/i)?.[1];
  const quoted = disposition.match(/filename="?([^";]+)"?/i)?.[1];
  try {
    return decodeURIComponent(encoded || quoted || 'downloadvideo-download');
  } catch {
    return quoted || 'downloadvideo-download';
  }
}

/**
 * Inicia um job e consulta seu progresso. O callback recebe (percent, message, state).
 * O arquivo só é solicitado após o servidor concluir download e processamento.
 */
export async function requestDownload(payload, onProgress = () => {}) {
  const { job_id: jobId } = await postJson('/api/download', payload);
  if (!jobId) throw new Error('O servidor não retornou a identificação da tarefa.');
  SESSION_JOBS.add(jobId);

  let status;
  let failures = 0;
  do {
    const response = await call(`/api/download/${encodeURIComponent(jobId)}/status`, { cache: 'no-store' }).catch((e) => {
      // Servidor gratuito ocupado convertendo: tolera ~1 minuto sem resposta antes de desistir
      if (++failures > 30) throw e;
      return null;
    });
    if (response) {
      if (response.status === 404) {
        throw new Error('O servidor reiniciou no meio do processo (falta de memória no plano gratuito). '
          + 'Tente de novo escolhendo uma qualidade menor.');
      }
      if (!response.ok) throw await readError(response, 'Não foi possível consultar o progresso.');
      failures = 0;
      status = await response.json();
      onProgress(status.percent ?? 0, status.message || 'Preparando…', status.state);
      if (status.state === 'failed') throw new Error(status.message || 'Falha ao preparar o arquivo.');
    }
    if (status?.state !== 'ready') await new Promise((resolve) => window.setTimeout(resolve, failures ? 2000 : 1000));
  } while (status?.state !== 'ready');

  const response = await call(`/api/download/${encodeURIComponent(jobId)}/file`);
  if (!response.ok) throw await readError(response, 'O arquivo ficou pronto, mas não foi possível recebê-lo.');
  const filename = filenameFrom(response);
  const total = Number(response.headers.get('content-length')) || 0;
  const reader = response.body?.getReader();
  if (!reader) return { blob: await response.blob(), filename };

  const chunks = [];
  let received = 0;
  while (true) {
    const { done, value } = await reader.read();
    if (done) break;
    chunks.push(value);
    received += value.byteLength;
    const percent = total ? 90 + Math.min(10, Math.floor((received / total) * 10)) : 90;
    const transferred = total ? `${Math.round((received / total) * 100)}% recebido` : 'Recebendo arquivo…';
    onProgress(percent, transferred, 'sending');
  }
  const mimeType = response.headers.get('content-type') || 'application/octet-stream';
  return { blob: new Blob(chunks, { type: mimeType }), filename };
}
