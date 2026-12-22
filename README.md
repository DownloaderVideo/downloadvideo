# DownloadVideo: ferramenta de download (GitHub Pages + Render)

## O que vai em cada lugar

```
downloadvideo/                ← suba esta pasta inteira para o GitHub
├── docs/                     → a página da ferramenta (o GitHub Pages publica esta pasta)
│   ├── index.html
│   └── assets/
│       ├── css/styles.css
│       ├── img/favicon.svg
│       └── js/
│           ├── config.js     ← EDITE AQUI: endereço da API e plataformas
│           ├── app.js
│           ├── api.js
│           └── platforms.js
├── backend/                  → a API (o Render publica esta pasta)
│   ├── app.py
│   ├── requirements.txt
│   ├── Dockerfile
│   └── .dockerignore
├── render.yaml               → configuração do Render (usada pelo Blueprint)
├── .gitignore
└── README.md
```

O repositório é um só. O GitHub Pages usa a pasta `docs/` e o Render usa a pasta `backend/`.

Como as partes se ligam:

```
Visitante → página no GitHub Pages ──(link do vídeo)──▶ API no Render ──▶ yt-dlp + FFmpeg
          ◀────────────────── arquivo MP4/MP3 pronto ──────────────────┘
```

Endereços finais (sem domínio próprio):
- Ferramenta: `https://SEU-USUARIO.github.io/downloadvideo/`
- API: `https://downloadvideo-api.onrender.com`

---

## Passo 1: Subir os arquivos para o GitHub

1. Entre em github.com e clique em **New repository**.
2. **Repository name:** `downloadvideo`. Marque **Public**, porque o GitHub Pages gratuito só funciona em repositório público. Clique em **Create repository**.
3. Envie os arquivos por **um** destes caminhos:

   **A) Pelo site (sem instalar nada):**
   - Na página do repositório recém-criado, clique em **uploading an existing file**.
   - Abra a pasta `downloadvideo` no seu computador, selecione **tudo o que está dentro dela** (`docs`, `backend`, `render.yaml`, `README.md`, `.gitignore`) e arraste para a página.
   - Confira se as pastas `docs` e `backend` apareceram na lista e clique em **Commit changes**.

   **B) Pelo terminal (Git instalado):**
   ```bash
   cd downloadvideo
   git init
   git add .
   git commit -m "DownloadVideo"
   git branch -M main
   git remote add origin https://github.com/SEU-USUARIO/downloadvideo.git
   git push -u origin main
   ```

Ao final, a página do repositório deve mostrar `backend/`, `docs/`, `render.yaml` e `README.md` na raiz. Se aparecer uma pasta `downloadvideo/` com tudo dentro, os arquivos subiram um nível abaixo do certo. Apague o repositório e envie de novo só o conteúdo da pasta.

## Passo 2: Criar a API no Render (ligado ao GitHub)

1. Entre em render.com e clique em **Get Started**. Faça login **com o GitHub**, o que já liga as duas contas.
2. No painel, clique em **New → Web Service**.
3. Em **Source Code**, clique em **GitHub** e autorize o Render. Você pode liberar só o repositório `downloadvideo`. Depois, selecione o repositório.
4. Preencha:

   | Campo | Valor |
   |---|---|
   | Name | `downloadvideo-api` |
   | Language | **Docker** |
   | Branch | `main` |
   | Region | a mais próxima (ex.: Ohio ou Virginia) |
   | Root Directory | `backend` |
   | Instance Type | **Free** |

5. Em **Environment Variables**, clique em **Add Environment Variable**:

   | Nome | Valor |
   |---|---|
   | `ALLOWED_ORIGINS` | `https://SEU-USUARIO.github.io` |

   Use o seu usuário do GitHub em letras minúsculas, sem barra no final e sem `/downloadvideo`.
6. Abra **Advanced** e preencha **Health Check Path** com `/api/health`.
7. Clique em **Deploy Web Service** e espere aparecer **Live**. O primeiro deploy leva de 5 a 10 minutos.
8. Copie o endereço que aparece no topo (ex.: `https://downloadvideo-api.onrender.com`) e teste no navegador: `https://downloadvideo-api.onrender.com/api/health`.
   Deve aparecer algo como `{"ok":true,"ffmpeg":true,...}`.

> Atalho: em vez dos itens 2 a 6, use **New → Blueprint** e escolha o repositório. O Render lê o `render.yaml` e preenche tudo sozinho. Depois, só ajuste o valor de `ALLOWED_ORIGINS`.

## Passo 3: Ligar a página à API

1. No GitHub, abra `docs/assets/js/config.js` e clique no lápis (**Edit**).
2. Confira se o `apiBase` é exatamente o endereço do Render, sem barra no final:
   ```js
   apiBase: 'https://downloadvideo-api.onrender.com',
   ```
3. Se for diferente, corrija e clique em **Commit changes**.

## Passo 4: Publicar a página no GitHub Pages

1. No repositório, clique em **Settings → Pages** (menu da esquerda).
2. Em **Build and deployment → Source**, escolha **Deploy from a branch**.
3. Em **Branch**, escolha `main` e a pasta `/docs`. Clique em **Save**.
4. Espere de 1 a 2 minutos e recarregue a página de configurações. Vai aparecer: *Your site is live at `https://SEU-USUARIO.github.io/downloadvideo/`*.

## Passo 5: Testar

1. Abra `https://SEU-USUARIO.github.io/downloadvideo/`.
2. Cole o link de um vídeo **seu** e clique em **Verificar link**. Se o Render estiver dormindo, aparece o aviso "O servidor está iniciando" e a resposta leva até 1 minuto.
3. Escolha o formato e a qualidade e clique em **Baixar para este dispositivo**.

## Como a integração funciona daqui pra frente

Toda alteração enviada ao GitHub atualiza os dois lados sozinha:
- O **Render** refaz o deploy da API quando algo muda na branch `main` (auto-deploy).
- O **GitHub Pages** republica a página em 1 a 2 minutos.

Você só edita os arquivos no GitHub e faz commit.

---

## Problemas comuns

| Sintoma | Causa provável | Solução |
|---|---|---|
| "Não foi possível conectar ao servidor" | `apiBase` errado ou API fora do ar | Confira o `config.js` e abra `/api/health` no navegador |
| Erro de CORS no console do navegador (F12) | `ALLOWED_ORIGINS` diferente do endereço do site | Use `https://seu-usuario.github.io`, em minúsculas e sem barra |
| Demora de ~1 minuto na primeira consulta | Plano gratuito do Render dormindo | Normal; as próximas consultas são rápidas |
| "A plataforma bloqueou temporariamente o acesso" | O YouTube bloqueia servidores de data center | Tente mais tarde, ou use links de Facebook, Instagram ou Twitch |
| "Muitos downloads em pouco tempo" | Limite de 15 downloads por IP por hora | Aguarde ou aumente `RATE_LIMIT_PER_HOUR` no Render |
| Página do GitHub mostra erro 404 | Pages não configurado ou ainda publicando | Confira o passo 4 e espere 2 minutos |
| Deploy do Render falha | Root Directory errado | Deve ser `backend` (onde está o Dockerfile) |

## Ajustes opcionais (variáveis no Render → Environment)

| Variável | Padrão | O que faz |
|---|---|---|
| `ENABLED_PLATFORMS` | `youtube,facebook,instagram,twitch` | Plataformas aceitas. Altere também o `platforms` no `config.js` |
| `MAX_DURATION_MIN` | `30` | Duração máxima do vídeo, em minutos |
| `MAX_FILESIZE_MB` | `500` | Tamanho máximo do arquivo |
| `RATE_LIMIT_PER_HOUR` | `15` | Downloads por IP por hora |
| `MAX_WORKERS` | `2` | Downloads ao mesmo tempo |
| `MAX_QUEUE` | `6` | Tarefas na fila |
| `JOB_TTL_MIN` | `30` | Minutos até um arquivo pronto ser apagado |

## Plano gratuito do Render
- O servidor dorme após 15 minutos sem uso e leva cerca de 1 minuto para acordar. A página já avisa o visitante. Não use serviços de "ping" para mantê-lo acordado; o Render considera isso abuso.
- A memória é de 512 MB, por isso existem os limites de duração e tamanho.
- O Render pode suspender um serviço gratuito com tráfego muito alto. Se a ferramenta crescer, mude para o plano Starter.

## Testar no computador (opcional)
```bash
cd backend
pip install -r requirements.txt
uvicorn app:app --port 8001
# Em outro terminal: troque apiBase em docs/assets/js/config.js para http://127.0.0.1:8001
cd docs
python -m http.server 8788    # abra http://127.0.0.1:8788
```
(Precisa do FFmpeg instalado no computador.)

## Privacidade do IP dos visitantes
- O IP **nunca é guardado**. Ao chegar, ele é transformado num código irreversível (HMAC-SHA256) com uma chave secreta aleatória que existe só na memória do servidor e muda a cada reinício. Não dá para recuperar o IP a partir do código.
- Esse código serve só para o limite de downloads por hora e é **apagado automaticamente em até 1 hora** sem atividade.
- Quando o visitante **fecha o site**, o navegador avisa o servidor (`/api/session/end`) e as tarefas e os arquivos daquela visita são excluídos. Downloads ainda em andamento são interrompidos.
- O servidor roda com `--no-access-log`, então o IP também não vai para os logs do app. (O Render pode manter registros próprios da plataforma, fora do controle do app.)

## YouTube pelo aplicativo
O YouTube bloqueia downloads feitos por servidores, então o site encaminha os links do YouTube para os aplicativos, que baixam pela internet do próprio usuário:
- Uma faixa abaixo do campo de link avisa que o YouTube é só pelo app, com os botões **Download Android** e **Download Windows**.
- Ao colar um link do YouTube, o site não consulta o servidor: mostra a tela de escolha (Android ou Windows) com a explicação de por que o app é necessário.
- **Windows:** `docs/downloads/DownloadVideo-Setup.exe` (instalador com atalhos e desinstalador).
- **Android:** página `docs/android/` (instalação pelo Termux, com `instalar.sh` e `downloadvideo-android.tar.gz`).
- Instagram, Facebook e Twitch continuam baixando direto pelo site.
