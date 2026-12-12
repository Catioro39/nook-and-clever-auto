# Nook & Clever — Pinterest + Blog Conversion Strategy (US Market)

## 1. Posicionamento e Identidade (Anti-"AI Slop")
* **Marca:** **Nook & Clever** (*Smart Weekend DIY, Renter-Friendly Makeovers & Small-Space Organization*)
* **Mercado:** Estados Unidos (`en-US`, dólares USD, medidas em inches/feet, problemas reais de apartamentos alugados e casas pequenas nos EUA).
* **Diferencial Editorial:** Em vez de pins genéricos de IA que tomam shadowban ou só geram *saves* sem clique, todo projeto da Nook & Clever tem:
  1. **Orçamento real e visível** (*"Under $35"*, *"$28 Weekend Flip"*) — aumenta muito a intenção de compra.
  2. **Tempo real + Selo Renter-Friendly** (*"45 Min • Landlord-Safe"*) — remove a objeção de quem mora de aluguel.
  3. **Lista exata de materiais clicável ("Shop the Project")** — converte diretamente em Amazon Associates.
  4. **Variedade visual controlada** — 5 templates editoriais distintos dentro da mesma paleta (Cream, Linen, Terracotta, Sage, Cool Blue, Espresso).

---

## 2. Os 8 Boards (SEO Americano)
Crie exatamente estes 8 boards na sua conta **Pinterest Business (US/English)** usando as descrições de `config/boards.json`:
1. **Small Laundry Room Organization & Utility Hacks** *(tendência +390%)*
2. **Renter Friendly Kitchen & Bathroom Upgrades** *(campeão evergreen de conversão)*
3. **Weekend Micro Makeovers & Cool Blue Sanctuaries** *(tendência 2026 de micro-reformas)*
4. **IKEA Hacks & Neo-Deco Thrift Furniture Flips** *(tendência Neo-Deco + FunHaus)*
5. **Tiny Entryway & Small Closet Storage DIY** *(alta intenção de compra para organizadores)*
6. **Budget DIY Wall Art, Plaster & Upcycled Decor** *(tendência +130%–220%)*
7. **Under $30 Amazon Home Organization Finds** *(maior taxa de conversão direta na Amazon)*
8. **Seasonal Home Resets, Cozy Hosting & Cleaning Hacks** *(publicar 45–60 dias antes de cada estação)*

---

## 3. Protocolo Anti-Ban & Cadência Segura (Lições dos Fóruns)
* **Volume seguro:** **3 a 5 pins novos por dia** (nunca dispare 20–50 pins/dia de uma vez).
* **Espaçamento por URL:** Espere **no mínimo 7 dias** antes de apontar outro pin para o mesmo artigo — e sempre use um template visual diferente + título/gancho diferente.
* **Horários de pico EUA (EST):** `08:30`, `12:15`, `16:30`, `20:00` e `21:30`.
* **Agendamento:** Prefira o **agendador nativo do Pinterest** (gratuito, até 30 dias à frente) ou upload manual revisado usando o arquivo `output/pinterest_schedule.csv`.
* **Saúde do domínio:** Mantenha páginas rápidas (Netlify estático), Política de Privacidade, Disclosure de Afiliado visível no topo e zero popups agressivos.
* **Meta realista de tração:**
  * **Mês 1:** Indexação e testes de palavras-chave (baixas views — normal!).
  * **Mês 2–3:** 50k–150k views/mês e primeiros 1.500–3.500 cliques de saída.
  * **Mês 4–6:** Escalar para 10.000 sessões/mês no blog → aplicar para **Journey by Mediavine** (anúncios + afiliados juntos).

---

## 4. Rotina Semanal de 25 Minutos ("Sunday Studio")
1. **Rodar o Agente de Tendências:** Execute `python scripts/trend_scout.py` (ou peça no chat: *"Roda a skill pinterest-trend-scout para pesquisar as tendências da semana e sugerir 3 novos projetos"*).
2. **Aprovar 2 a 3 novos projetos:** Crie os JSONs em `content/projects/` (com ajuda da IA + suas fotos/imagens editoriais) e cole seus links reais da Amazon (SiteStripe) no campo `amazon_url`.
3. **Rebuild do site + Pins:**
   ```powershell
   python scripts/build_site.py
   python scripts/generate_pins.py
   ```
4. **Publicar:** Faça deploy da pasta `dist/` no Netlify (arrastar e soltar ou `git push` conectado ao Netlify).
5. **Agendar a semana:** Pegue os 21–28 pins variados da pasta `output/pins/` + textos do `output/pinterest_schedule.csv` e agende 3–4 por dia no Pinterest para a semana inteira.

---

## 5. Monetização em Camadas
1. **Camada 1 (Dia 1): Amazon Associates (US)**
   * Cadastre usando o domínio do site no Netlify (ou domínio próprio `.com`) + perfil do Pinterest.
   * Lembre de marcar **"No"** na pergunta sobre público infantil (<13 anos) e gerar **3 vendas qualificadas em 180 dias**.
   * Substitua `"amazon_associates_tag": "nookandclever-20"` em `config/brand.json` pela sua tag real e use links do **SiteStripe** nos itens dos projetos.
2. **Camada 2 (Mês 2–3): Google AdSense**
   * Os blocos `<aside class="ad-slot">` já estão posicionados estrategicamente nos artigos para ativação imediata sem poluir a leitura.
3. **Camada 3 (10k sessões/mês): Journey by Mediavine + Produtos Digitais**
   * Adicione um PDF barato (\$7–\$12) como *"The 30-Day Small-Space Reset Workbook"* no bloco de newsletter/CTA do site.
