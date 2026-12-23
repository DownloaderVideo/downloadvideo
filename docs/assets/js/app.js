import { endSession, postJson, requestDownload, wakeServer } from './api.js?v=20261222c';
import { detectPlatform, PLATFORMS, platformNames } from './platforms.js?v=20261222c';

const $ = (selector) => document.querySelector(selector);

// Garante os campos de trecho mesmo se o index.html publicado for de uma versão antiga.
if (!document.querySelector('#clip-box') && document.querySelector('#start-download')) {
  document.querySelector('#start-download').insertAdjacentHTML('beforebegin', `<fieldset class="clip-box" id="clip-box"><legend class="sr-only">Trecho do vídeo</legend><label class="clip-toggle"><input type="checkbox" id="clip-on"> <span>Baixar só um trecho</span></label><p class="clip-note" id="clip-note" hidden></p><div class="clip-fields" id="clip-fields" hidden><div><label class="field-label" for="clip-start">Início</label><input id="clip-start" type="text" inputmode="numeric" autocomplete="off" placeholder="0:00:00" value="0:00:00"></div><div><label class="field-label" for="clip-end">Fim</label><input id="clip-end" type="text" inputmode="numeric" autocomplete="off" placeholder="0:30:00"></div></div><p class="clip-hint" id="clip-hint" hidden></p></fieldset>`);
  if (!document.querySelector('#clip-style')) {
    const style = document.createElement('style');
    style.id = 'clip-style';
    style.textContent = `/* ---------- trecho ---------- */ .sr-only { position: absolute; width: 1px; height: 1px; padding: 0; margin: -1px; overflow: hidden; clip: rect(0 0 0 0); white-space: nowrap; border: 0; } .clip-box { border: 1px solid var(--line); border-radius: 12px; padding: 12px 14px; margin: 16px 0; min-width: 0; } .clip-toggle { display: flex; align-items: center; gap: 10px; min-height: 32px; font-weight: 700; font-size: 15px; cursor: pointer; } .clip-toggle input { width: 20px; height: 20px; accent-color: var(--blue); margin: 0; } .clip-toggle input:disabled + span { cursor: default; } .clip-note { font-size: 14px; color: #7a5a00; background: #fff8e6; border: 1px solid #f3e1a8; border-radius: 10px; padding: 10px 12px; margin: 10px 0 0; } .clip-note a { font-weight: 700; } .clip-fields { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; margin-top: 12px; } .clip-fields input { width: 100%; min-width: 0; height: 50px; padding: 0 14px; border: 1px solid var(--line); border-radius: 11px; background: #fff; color: var(--ink); font: inherit; font-size: 16px; font-variant-numeric: tabular-nums; } .clip-fields input:focus { border-color: var(--cyan); outline: 3px solid rgba(19, 161, 200, .2); outline-offset: 0; } .clip-fields input[aria-invalid="true"] { border-color: var(--danger); } .clip-hint { font-size: 13px; color: var(--muted); margin: 8px 0 0; } .clip-hint.status-error { color: var(--danger); } .clip-fields[hidden], .clip-hint[hidden], .clip-note[hidden] { display: none; } `;
    document.head.append(style);
  }
}
const urlField = $('#source-url');
const urlStatus = $('#url-status');
const downloadStatus = $('#download-status');
const checkButton = $('#check-link');
const options = $('#media-options');
const typeSelect = $('#media-type');
const qualitySelect = $('#quality');
const qualityWrap = $('#quality-wrap');
const downloadButton = $('#start-download');
const progressPanel = $('#download-progress');
const progressBar = $('#download-progress-bar');
const progressPercent = $('#download-progress-percent');
const progressText = $('#download-progress-text');
const wakeNote = $('#wake-note');
const thumb = $('#content-thumb');
const clipOn = $('#clip-on');
const clipNote = $('#clip-note');
const clipFields = $('#clip-fields');
const clipStart = $('#clip-start');
const clipEnd = $('#clip-end');
const clipHint = $('#clip-hint');
// Se a página for de uma versão antiga (sem os campos de trecho), o resto continua funcionando
const hasClip = Boolean(clipOn && clipNote && clipFields && clipStart && clipEnd && clipHint);
let current = null;

// Lista de plataformas e servidor acordando já ao abrir a página.
document.querySelector('#platform-list').replaceChildren(...Object.values(PLATFORMS).map((p) => {
  const li = document.createElement('li');
  li.textContent = p.label;
  return li;
}));
wakeServer();
// Ao fechar ou sair do site, o servidor apaga as tarefas e os arquivos desta visita.
window.addEventListener('pagehide', endSession);

// YouTube: o download é feito pelo aplicativo (o site mostra a tela de escolha).
const appScreen = $('#app-youtube');
function showAppScreen() {
  appScreen.hidden = false;
  message(urlStatus, 'Links do YouTube são baixados pelo aplicativo. Escolha abaixo.');
  appScreen.scrollIntoView({ behavior: 'smooth', block: 'start' });
  appScreen.focus({ preventScroll: true });
}
function hideAppScreen() {
  appScreen.hidden = true;
}
$('#app-back').addEventListener('click', () => {
  hideAppScreen();
  urlField.value = '';
  message(urlStatus, '');
  urlField.focus();
  window.scrollTo({ top: 0, behavior: 'smooth' });
});
if (location.hash === '#app-youtube') showAppScreen();

function message(node, text, isError = false) {
  node.textContent = text;
  node.classList.toggle('status-error', isError);
}

function setProgress(percent, text) {
  const value = Math.max(0, Math.min(100, Number(percent) || 0));
  progressPanel.hidden = false;
  progressBar.value = value;
  progressBar.setAttribute('aria-valuenow', String(value));
  progressPercent.textContent = `${value}%`;
  progressText.textContent = text;
}

function resetProgress() {
  progressPanel.hidden = true;
  progressBar.value = 0;
  progressBar.setAttribute('aria-valuenow', '0');
  progressPercent.textContent = '0%';
  progressText.textContent = '';
}

function formatDuration(seconds) {
  if (!Number.isFinite(seconds) || seconds <= 0) return '';
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const r = String(s % 60).padStart(2, '0');
  return h ? `${h}:${String(m).padStart(2, '0')}:${r}` : `${m}:${r}`;
}

/** Converte "1:02:03", "62:03", "45" ou "1h2m3s" em segundos (NaN se inválido). */
function parseTime(text) {
  const t = String(text || '').trim().toLowerCase().replace(/\s+/g, '');
  if (!t) return NaN;
  const hms = t.match(/^(?:(\d+)h)?(?:(\d+)m(?:in)?)?(?:(\d+)s)?$/);
  if (hms && /[hms]/.test(t)) return (+(hms[1] || 0)) * 3600 + (+(hms[2] || 0)) * 60 + (+(hms[3] || 0));
  if (!/^\d+(:\d{1,2}){0,2}$/.test(t)) return NaN;
  const parts = t.split(':').map(Number);
  if (parts.slice(1).some((n) => n > 59)) return NaN;
  return parts.reduce((acc, n) => acc * 60 + n, 0);
}

function clock(seconds) {
  const s = Math.max(0, Math.round(seconds));
  return `${Math.floor(s / 3600)}:${String(Math.floor((s % 3600) / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
}

function setupClip(data) {
  const duration = Number(data.duration) || 0;
  const maxMin = Number(data.max_clip_min) || 30;
  current.maxClip = maxMin * 60;
  if (!hasClip) {
    if (data.needs_clip) message(urlStatus, `Este vídeo passa de ${maxMin} minutos. Atualize a página (Ctrl+F5) para escolher um trecho, ou use o app para o vídeo inteiro.`, true);
    return;
  }
  clipStart.value = '0:00:00';
  clipEnd.value = clock(duration ? Math.min(duration, current.maxClip) : current.maxClip);
  clipEnd.placeholder = clipEnd.value;
  if (data.needs_clip) {
    clipOn.checked = true;
    clipOn.disabled = true;
    clipNote.hidden = false;
    clipNote.innerHTML = `Este vídeo tem <strong>${formatDuration(duration)}</strong>. No site você baixa trechos de até ${maxMin} minutos. `
      + 'Para o vídeo inteiro, use o app gratuito: <a href="downloads/DownloadVideo.apk" download>Android</a> ou '
      + '<a href="downloads/DownloadVideo-Setup.exe" download>Windows</a>.';
  } else {
    clipOn.checked = false;
    clipOn.disabled = false;
    clipNote.hidden = true;
  }
  syncClip();
}

/** Valida o trecho. Devolve {start, end} ou null quando inválido; undefined = vídeo inteiro. */
function readClip() {
  if (!hasClip || !current || !clipOn.checked) return undefined;
  const duration = Number(current.duration) || Infinity;
  const start = parseTime(clipStart.value);
  const end = parseTime(clipEnd.value);
  let error = '';
  if (!Number.isFinite(start)) error = 'Início inválido. Use horas:minutos:segundos, ex.: 1:20:00.';
  else if (!Number.isFinite(end)) error = 'Fim inválido. Use horas:minutos:segundos, ex.: 1:45:00.';
  else if (start >= duration) error = `O início passa do fim do vídeo (${formatDuration(duration)}).`;
  else if (end <= start) error = 'O fim precisa ser depois do início.';
  else if (Math.min(end, duration) - start > current.maxClip) error = `O trecho pode ter no máximo ${current.maxClip / 60} minutos.`;
  clipStart.setAttribute('aria-invalid', String(/Início|início/.test(error)));
  clipEnd.setAttribute('aria-invalid', String(Boolean(error) && !/Início|início/.test(error)));
  if (error) {
    message(clipHint, error, true);
    return null;
  }
  const realEnd = Math.min(end, duration);
  message(clipHint, `Trecho de ${formatDuration(realEnd - start)}: de ${clock(start)} até ${clock(realEnd)}.`);
  return { start, end: realEnd };
}

function syncClip() {
  if (!hasClip) { syncType(); return; }
  clipFields.hidden = !clipOn.checked;
  clipHint.hidden = !clipOn.checked;
  readClip();
  syncType();
}

/** Mostra um aviso se a API demorar (servidor gratuito acordando). */
function withWakeNotice(promise) {
  const timer = window.setTimeout(() => { wakeNote.hidden = false; }, 4000);
  return promise.finally(() => {
    window.clearTimeout(timer);
    wakeNote.hidden = true;
  });
}

function syncType() {
  const audio = typeSelect.value === 'MP3';
  qualityWrap.hidden = audio;
  const clipBad = readClip() === null;
  downloadButton.disabled = !current || clipBad || (audio ? !current.has_audio || !current.ffmpeg : !qualitySelect.value);
}

async function inspectLink() {
  const value = urlField.value.trim();
  const platform = detectPlatform(value);
  current = null;
  options.hidden = true;
  downloadButton.disabled = true;
  downloadStatus.textContent = '';
  resetProgress();
  hideAppScreen();
  if (platform === 'youtube') {
    showAppScreen();
    return;
  }
  if (!platform) {
    message(urlStatus, `Informe um link HTTPS de ${platformNames()}.`, true);
    return;
  }
  checkButton.disabled = true;
  checkButton.textContent = 'Verificando…';
  message(urlStatus, 'Consultando opções disponíveis…');
  try {
    const data = await withWakeNotice(postJson('/api/formats', { platform, url: value }));
    current = { ...data, platform, url: value };
    $('#content-title').textContent = data.title || 'Vídeo';
    const duration = formatDuration(data.duration);
    $('#platform-name').textContent = PLATFORMS[platform].label + (duration ? ` · ${duration}` : '');
    if (data.thumbnail && /^https:\/\//.test(data.thumbnail)) {
      thumb.src = data.thumbnail;
      thumb.hidden = false;
    } else {
      thumb.hidden = true;
    }
    qualitySelect.replaceChildren(...(data.heights || []).map((height) => {
      const option = document.createElement('option');
      option.value = String(height);
      option.textContent = `${height}p`;
      return option;
    }));
    if (!qualitySelect.options.length) {
      typeSelect.value = 'MP3';
      typeSelect.querySelector('option[value="MP4"]').disabled = true;
    } else {
      typeSelect.querySelector('option[value="MP4"]').disabled = false;
    }
    qualitySelect.disabled = !qualitySelect.options.length;
    options.hidden = false;
    setupClip(data);
    if (hasClip || !data.needs_clip) message(urlStatus, 'Opções carregadas. Escolha o formato e a qualidade.');
    if (!data.ffmpeg) message(downloadStatus, 'O servidor não está com o FFmpeg disponível; a conversão pode falhar.', true);
  } catch (error) {
    current = null;
    message(urlStatus, error.message, true);
  } finally {
    checkButton.disabled = false;
    checkButton.textContent = 'Verificar link';
  }
}

checkButton.addEventListener('click', inspectLink);
urlField.addEventListener('keydown', (event) => {
  if (event.key === 'Enter') { event.preventDefault(); inspectLink(); }
});
urlField.addEventListener('input', () => {
  current = null;
  options.hidden = true;
  downloadButton.disabled = true;
  resetProgress();
  message(urlStatus, 'Link alterado. Clique em Verificar link.');
});
typeSelect.addEventListener('change', syncType);
if (hasClip) {
  clipOn.addEventListener('change', syncClip);
  clipStart.addEventListener('input', syncType);
  clipEnd.addEventListener('input', syncType);
}
qualitySelect.addEventListener('change', syncType);

downloadButton.addEventListener('click', async () => {
  if (!current) return;
  downloadButton.disabled = true;
  checkButton.disabled = true;
  resetProgress();
  setProgress(0, 'Iniciando…');
  message(downloadStatus, 'Acompanhe abaixo o progresso. Não feche esta aba.');
  try {
    const payload = {
      platform: current.platform,
      url: current.url,
      media_type: typeSelect.value,
      resolution: typeSelect.value === 'MP4' ? Number(qualitySelect.value) : null,
    };
    const clip = readClip();
    if (clip === null) throw new Error('Corrija o trecho antes de baixar.');
    if (clip) Object.assign(payload, clip);
    const { blob, filename } = await requestDownload(payload, (percent, text) => setProgress(percent, text));
    const objectUrl = URL.createObjectURL(blob);
    const anchor = document.createElement('a');
    anchor.href = objectUrl;
    anchor.download = filename;
    document.body.append(anchor);
    anchor.click();
    anchor.remove();
    window.setTimeout(() => URL.revokeObjectURL(objectUrl), 60_000);
    setProgress(100, 'Concluído. Confira a pasta de downloads do navegador.');
    message(downloadStatus, 'O download foi iniciado no navegador.');
  } catch (error) {
    message(downloadStatus, error.message, true);
    progressText.textContent = 'Não foi possível concluir. Revise a mensagem acima e tente novamente.';
  } finally {
    checkButton.disabled = false;
    syncType();
  }
});

