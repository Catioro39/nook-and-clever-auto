# Nook & Clever — Sistema Completo de Blog + Pinterest Studio (Mercado EUA)

Projeto completo para operar uma marca editorial de **Small-Space DIY, Renter-Friendly Makeovers & Home Organization** voltada ao mercado americano (`en-US`, USD, Amazon Associates US + preparação para AdSense / Journey by Mediavine).

---

## Estrutura do Projeto
- `config/brand.json` — Identidade da marca, domínio, tag da Amazon Associates e limites anti-ban.
- `config/boards.json` — Os 8 boards do Pinterest com SEO americano e palavras-chave de alta conversão.
- `content/projects/*.json` — Fonte única de verdade dos artigos (7 guias completos prontos no lançamento).
- `assets/brand/` e `assets/photos/` — Logo, banner do Pinterest e fotografia editorial exclusiva para cada guia.
- `templates/site/` — Templates HTML/CSS do blog editorial (Rich Pins, Schema `HowTo`, disclosure FTC, blocos de afiliado e slots de anúncio).
- `templates/pins/` — **5 templates editoriais distintos de Pins** (`editorial_band`, `split_collage`, `magazine_cover`, `checklist_teaser`, `bold_lower_third`) para variedade visual real sem cara de spam.
- `scripts/build_site.py` — Gera o site estático completo pronto para o Netlify em `dist/`.
- `scripts/generate_pins.py` — Renderiza os pins via Chromium em `output/pins/` e cria o cronograma seguro `output/pinterest_schedule.csv`.
- `scripts/trend_scout.py` — **Agente de Pesquisa de Tendências** (coleta sinais reais de RSS/Reddit + calendário sazonal de 45–60 dias do Pinterest e gera `docs/WEEKLY_BRIEF.md`).
- `.agents/skills/pinterest-trend-scout/SKILL.md` — Skill nativa do Antigravity para rodar pesquisas semanais e criar novos guias/pins sob demanda.

---

## Como Começar Hoje (Passo a Passo)

### 1. Subir o Site de Graça no Netlify (2 minutos)
1. Acesse [app.netlify.com/drop](https://app.netlify.com/drop).
2. Arraste a pasta **`dist/`** para lá.
3. Copie a URL gerada (ou conecte um domínio próprio `.com`), atualize `"site_url"` e `"domain"` em `config/brand.json` e rode novamente:
   ```powershell
   python scripts/build_site.py
   python scripts/generate_pins.py
   ```

### 2. Configurar a Conta Pinterest Business (US)
1. Crie uma conta **Pinterest Business** gratuita (em inglês).
2. Suba a foto de perfil `assets/brand/brand-logo.jpg` e o banner `assets/brand/pinterest-banner.jpg`.
3. Use o nome **Nook & Clever | Small-Space DIY & Renter Makeovers** e a bio de `config/brand.json`.
4. Crie os **8 boards** exatamente como em `config/boards.json`.
5. **Reivindique seu site (Claim Website)** no Pinterest para liberar estatísticas reais de cliques de saída e *Rich Pins*.

### 3. Conectar Amazon Associates (US)
1. Cadastre-se no [Amazon Associates Central (US)](https://affiliate-program.amazon.com/) usando a URL do seu site + perfil do Pinterest.
2. Marque **"No"** na pergunta sobre conteúdo infantil (<13 anos).
3. Cole sua tag real em `config/brand.json` (`"amazon_associates_tag": "sua-tag-20"`).
4. Opcional (recomendado): substitua `"amazon_url": ""` em cada item dos JSONs de `content/projects/` pelo link direto do **SiteStripe** da Amazon, depois rode `python scripts/build_site.py`.

### 4. Agendar os 21 Pins de Lançamento (Cadência Anti-Ban)
- Abra `output/pinterest_schedule.csv` (já espaçado com **3 pins novos por dia** nos horários de pico dos EUA em EST, nunca repetindo o mesmo link em dias seguidos).
- Suba as imagens de `output/pins/` usando o **agendador nativo do Pinterest**.

### 5. Rodar o Agente de Tendências Toda Semana
Via terminal:
```powershell
python scripts/trend_scout.py
```
Ou direto aqui no chat: diga **"Roda o agente de tendências do Pinterest e prepara os 3 novos projetos da semana"** (ativa automaticamente a skill `pinterest-trend-scout`).

### Dica de Formato dos Pins
- Padrão 2:3 (`1000×1500`): `python scripts/generate_pins.py`
- Formato alto (`1080×1920`, igual ao vídeo): `python scripts/generate_pins.py --tall`
