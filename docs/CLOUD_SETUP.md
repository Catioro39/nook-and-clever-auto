# Guia de Configuração 100% Nuvem (GitHub Actions + Netlify + Gemini + Telegram + Pinterest)

Com esta configuração, o projeto roda **100% sozinho na nuvem (PC desligado, sem Render, hospedagem R$ 0)**:
- **Todo domingo (10h BRT):** Pesquisa tendências + evergreen, usa o Gemini (com retry e fallback automático entre modelos) para escrever 2 novos guias completos + gerar fotos editoriais + renderizar 6 novos pins variados + fazer deploy no Netlify + mandar resumo no Telegram.
- **Todo dia 3x ao dia (horários de pico EUA):** Publica 1 pin por vez no board exato via API oficial do Pinterest v5 (com trava anti-ban e cooldown de 7 dias por URL) + manda confirmação no Telegram.

---

## Passo 1: Subir esta pasta para um repositório privado no GitHub
1. Crie um repositório **privado** no GitHub (ex.: `nook-and-clever-auto`).
2. Na pasta `pinterestauto`, rode:
   ```powershell
   git init
   git add .
   git commit -m "Initial Nook & Clever autonomous crew"
   git branch -M main
   git remote add origin https://github.com/SEU_USUARIO/nook-and-clever-auto.git
   git push -u origin main
   ```

---

## Passo 2: As 4 Chaves / APIs gratuitas que você precisa criar

Vá no seu repositório no GitHub → **Settings → Secrets and variables → Actions → New repository secret** e cadastre exatamente estes 6 secrets:

### 1. Google Gemini API (`GEMINI_API_KEY`) — *Grátis no AI Studio*
- Acesse [aistudio.google.com/apikey](https://aistudio.google.com/apikey) → clique em **Create API key**.
- **Fallback automático já programado:**
  - Texto: tenta `gemini-2.5-pro` (3x com backoff) → se falhar/estiver ocupado, cai para `gemini-2.5-flash` → depois `gemini-2.0-flash` e te avisa no Telegram.
  - Imagem: tenta `imagen-3.0-generate-002` → `gemini-2.5-flash-image` → `gemini-2.0-flash-exp-image-generation` → se todos falharem, usa foto reserva da biblioteca e avisa no Telegram para não travar a semana.

### 2. Bot do Telegram (`TELEGRAM_BOT_TOKEN` e `TELEGRAM_CHAT_ID`) — *100% Grátis*
1. Abra o Telegram e mande mensagem para **@BotFather** → digite `/newbot` → escolha um nome (ex.: `Nook & Clever Bot`) → copie o **Token** (`TELEGRAM_BOT_TOKEN`).
2. Abra uma conversa com o seu novo bot e clique em **Iniciar / Start** (obrigatório para o bot poder te mandar mensagem!).
3. Mande `/start` para **@userinfobot** (ou **@RawDataBot**) e copie seu número `Id` (`TELEGRAM_CHAT_ID`).

### 3. Netlify Auto-Deploy (`NETLIFY_AUTH_TOKEN` e `NETLIFY_SITE_ID`) — *100% Grátis*
1. Acesse [app.netlify.com/user/applications](https://app.netlify.com/user/applications) → **Personal access tokens → New access token** → copie para `NETLIFY_AUTH_TOKEN`.
2. Para `NETLIFY_SITE_ID`, cole exatamente o ID do seu site já criado:
   ```text
   9464523c-4e47-4878-a85b-98b773fe377c
   ```

### 4. Pinterest API Oficial v5 (`PINTEREST_ACCESS_TOKEN`) — *100% Grátis*
1. Acesse [developers.pinterest.com](https://developers.pinterest.com/) logado na sua conta Business **Nook & Clever**.
2. Clique em **Apps → Connect app / Create app** (ex.: `Nook & Clever Publisher`).
3. Solicite acesso **Standard** (ou use o token de teste inicial enquanto aprova) com as permissões `boards:read` e `pins:write`.
4. Gere o Access Token e salve em `PINTEREST_ACCESS_TOKEN`.
*(Enquanto a aprovação Standard do app da API v5 sai — costuma levar alguns dias — você já pode deixar o **Auto-Publish por RSS** ligado no Pinterest usando `https://nook-and-clever.netlify.app/pins-rss.xml`!)*

---

## Passo 3: Testar com 1 clique no GitHub
- No GitHub, abra a aba **Actions**:
  - Clique em **Weekly Content Factory** → **Run workflow** (teste criar 1 ou 2 guias e veja a mensagem chegar no Telegram!).
  - Clique em **Daily Safe Pinterest Publisher** → **Run workflow** (teste publicar 1 pin no board exato!).
