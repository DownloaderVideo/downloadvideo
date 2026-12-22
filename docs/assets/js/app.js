import { endSession, postJson, requestDownload, wakeServer } from './api.js';
import { detectPlatform, PLATFORMS, platformNames } from './platforms.js';

const $ = (selector) => document.querySelector(selector);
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
  downloadButton.disabled = !current || (audio ? !current.has_audio || !current.ffmpeg : !qualitySelect.value);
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
    syncType();
    message(urlStatus, 'Opções carregadas. Escolha o formato e a qualidade.');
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

