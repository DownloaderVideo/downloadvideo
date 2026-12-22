#!/data/data/com.termux/files/usr/bin/bash
# DownloadVideo para Android — instalador para o Termux.
# Uso (dentro do Termux):
#   pkg install -y curl && curl -fsSL https://downloadervideo.github.io/downloadvideo/android/instalar.sh | bash
set -e

BASE="${DV_BASE:-https://downloadervideo.github.io/downloadvideo/android}"
DEST="$HOME/downloadvideo"
PREFIX="${PREFIX:-/data/data/com.termux/files/usr}"
TMP="${TMPDIR:-$PREFIX/tmp}"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$1"; }

if ! command -v pkg >/dev/null 2>&1; then
  echo "Este instalador deve ser executado dentro do app Termux (Android)."
  exit 1
fi

say "1/5 Instalando Python, FFmpeg e Node.js (pode levar alguns minutos)"
pkg update -y
pkg install -y python ffmpeg nodejs curl tar

say "2/5 Instalando o motor de download (yt-dlp)"
pip install -U yt-dlp yt-dlp-ejs 2>/dev/null || pip install --break-system-packages -U yt-dlp yt-dlp-ejs

say "3/5 Pedindo acesso à pasta Download do celular"
if [ ! -d "$HOME/storage/downloads" ]; then
  echo "Toque em PERMITIR na janela que vai aparecer."
  termux-setup-storage || true
  for _ in 1 2 3 4 5 6 7 8 9 10; do [ -d "$HOME/storage/downloads" ] && break; sleep 2; done
fi
if [ -d "$HOME/storage/downloads" ]; then
  echo "Os vídeos serão salvos em Download/DownloadVideo."
else
  echo "Sem acesso à pasta Download: os vídeos ficarão dentro do Termux. Rode termux-setup-storage depois para corrigir."
fi

say "4/5 Baixando o app"
mkdir -p "$DEST" "$TMP"
curl -fsSL "$BASE/downloadvideo-android.tar.gz" -o "$TMP/downloadvideo-android.tar.gz"
rm -rf "$DEST/app"
tar -xzf "$TMP/downloadvideo-android.tar.gz" -C "$DEST"
rm -f "$TMP/downloadvideo-android.tar.gz"
echo "$BASE" > "$DEST/.base"

say "5/5 Criando os atalhos"
cat > "$PREFIX/bin/downloadvideo" <<LAUNCH
#!$PREFIX/bin/bash
# Abre o DownloadVideo. Atualiza o motor de download uma vez por semana.
cd "$DEST"
STAMP="$DEST/.ultima-atualizacao"
if [ ! -f "\$STAMP" ] || [ -n "\$(find "\$STAMP" -mtime +6 2>/dev/null)" ]; then
  echo "Atualizando o motor de download..."
  (pip install -q -U yt-dlp yt-dlp-ejs 2>/dev/null || pip install -q --break-system-packages -U yt-dlp yt-dlp-ejs) && touch "\$STAMP" || echo "Sem internet para atualizar agora; seguindo assim mesmo."
fi
exec python app/mobile.py
LAUNCH
chmod +x "$PREFIX/bin/downloadvideo"

cat > "$PREFIX/bin/downloadvideo-atualizar" <<UPDATE
#!$PREFIX/bin/bash
# Atualiza o app e o motor de download.
set -e
BASE="\$(cat "$DEST/.base" 2>/dev/null || echo "$BASE")"
curl -fsSL "\$BASE/instalar.sh" | bash
UPDATE
chmod +x "$PREFIX/bin/downloadvideo-atualizar"

# Atalho para o widget Termux:Widget (ícone na tela inicial)
mkdir -p "$HOME/.shortcuts"
printf '#!%s/bin/bash\nexec %s/bin/downloadvideo\n' "$PREFIX" "$PREFIX" > "$HOME/.shortcuts/DownloadVideo"
chmod +x "$HOME/.shortcuts/DownloadVideo"
touch "$DEST/.ultima-atualizacao"

say "Pronto!"
cat <<MSG
Para abrir o app, digite no Termux:   downloadvideo
O navegador abre em http://127.0.0.1:8765

Dicas:
- Adicione à tela inicial pelo menu do navegador (Adicionar à tela inicial).
- Com o app Termux:Widget, você ganha um ícone que abre o DownloadVideo direto.
- Para atualizar o app depois:        downloadvideo-atualizar
MSG
