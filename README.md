# Comparador de Preços

Site que busca um produto em várias lojas ao mesmo tempo e mostra em qual delas está mais barato.

## Como rodar

```powershell
.\run.ps1
```

Depois abra http://127.0.0.1:8000. Na primeira execução o script cria o `.venv`, instala as dependências e cria o arquivo `.env` a partir do `.env.example`.

## Ativar o Google Shopping (centenas de lojas)

1. Crie uma conta em https://serpapi.com. O plano gratuito dá 250 buscas por mês.
2. Copie sua chave em https://serpapi.com/manage-api-key.
3. Abra o arquivo `.env` e cole a chave em `SERPAPI_KEY=`.
4. Reinicie o `run.ps1`.

Uma busca no Google Shopping traz ofertas de várias lojas de uma vez (Mercado Livre, Magalu, Casas Bahia etc.), cada uma com o nome da loja de origem.

**Lojas prioritárias:** quando Mercado Livre, Shopee ou AliExpress não vêm na busca principal, o site faz uma busca extra focada em cada loja que faltou (ex.: "fone jbl shopee") e fica com até 10 ofertas dela. A lista fica em `GOOGLE_PRIORITY_STORES` no `.env`.

**Orçamento:** `SERPAPI_DAILY_BUDGET` (padrão 8) limita as chamadas ao SerpApi por dia, somando todos os visitantes. Uma busca no site usa de 1 a 4 chamadas (a principal e mais uma por loja prioritária que faltou). Resultados repetidos ficam em cache por 30 minutos sem gastar cota. Quando o orçamento acaba, a página mostra "limite diário atingido" e as outras fontes continuam.

**Lojas populares:** abaixo da melhor oferta, a página sempre lista Mercado Livre, Shopee, AliExpress, Amazon, Magalu, Americanas, Casas Bahia e KaBuM, com o menor preço encontrado em cada uma ou com um botão "Buscar na loja", que abre a busca no próprio site da loja.

## Segurança

- **A chave fica só no `.env`**, que está no `.gitignore`. Nunca coloque a chave no código, em prints ou em mensagens.
- A chave nunca vai para o navegador: a página só conversa com o nosso servidor, e é ele que chama o SerpApi.
- Erros mostram ao usuário apenas mensagens genéricas. Detalhes técnicos ficam no log do servidor, e qualquer `api_key=`, `token=` ou o valor da chave é trocado por `***` antes de ser registrado (`app/security.py`).
- Links e imagens vindos das lojas só passam se forem `http(s)`, o que bloqueia `javascript:` e similares. Todo texto é escapado antes de entrar no HTML.
- Cabeçalhos de segurança: CSP (só scripts do próprio site), `X-Frame-Options: DENY`, `nosniff` e `Referrer-Policy: no-referrer`.
- Limite por IP: `SEARCHES_PER_MINUTE` (padrão 15). Orçamento diário global do SerpApi: `SERPAPI_DAILY_BUDGET` (padrão 8).
- A API só responde a requisições com o cabeçalho `X-Comparador: 1`, que a nossa página envia. Assim outro site aberto no seu navegador não consegue usar a API escondido nem gastar a cota.
- Só aceita requisições endereçadas a `ALLOWED_HOSTS` (padrão `127.0.0.1,localhost`), o que protege contra DNS rebinding. Ao publicar, inclua o seu domínio.
- `/docs` e `/openapi.json` estão desligados. O servidor escuta só em `127.0.0.1` e não envia cabeçalho `Server`.
- Se a chave vazar, gere uma nova no painel do SerpApi e troque no `.env`.

Se for publicar na internet: rode atrás de um proxy com HTTPS (Caddy ou Nginx), inicie o uvicorn com `--proxy-headers` para o limite por IP funcionar, e configure `SERPAPI_KEY` como variável de ambiente do servidor em vez de arquivo.

## Publicar na internet (GitHub Pages + Render)

O GitHub Pages só hospeda arquivos estáticos, então o site fica em duas partes:

- **Página** (HTML, CSS e JS) no GitHub Pages: https://lucaspradolps.github.io/Comparador-de-pre-os-/
- **Servidor da API** (Python, guarda a chave do SerpApi) no Render, plano gratuito.

A chave nunca vai para o Pages. A página só conhece o endereço do servidor.

### 1. Servidor no Render
1. Crie uma conta em https://render.com (pode entrar com o GitHub).
2. **New → Blueprint** e escolha este repositório. O Render lê o `render.yaml`.
3. Quando ele pedir `SERPAPI_KEY`, cole a sua chave. Ela fica só no painel do Render.
4. Ao terminar, copie o endereço do serviço (ex.: `https://comparador-api.onrender.com`).

### 2. Página no GitHub Pages
1. No repositório: **Settings → Pages → Build and deployment → Source: GitHub Actions**.
2. **Settings → Secrets and variables → Actions → Variables → New repository variable**:
   nome `API_URL`, valor = o endereço do Render (sem barra no final).
3. Em **Actions**, rode o workflow "Publicar no GitHub Pages" (ou faça um push).

O workflow roda os testes, monta o site com o endereço do servidor e publica.

**Observação:** no plano gratuito, o Render "dorme" após 15 minutos sem uso. A primeira busca depois disso pode levar cerca de 1 minuto.

## Como funciona

- `app/main.py`: API FastAPI. `GET /api/search?q=...` consulta todas as fontes em paralelo, filtra e ordena por preço.
  - `strict=true` (padrão): só mantém títulos que contêm todas as palavras da busca e esconde acessórios (capa, película, ponteira, cabo…) quando a busca não pediu acessório.
  - `used=false` (padrão): esconde itens usados, recondicionados, de vitrine ou open box.
  - Guarda o resultado em cache por 30 minutos quando todas as fontes responderam. O Google Shopping tem cache próprio de 30 minutos, para buscas repetidas não gastarem cota.
- `app/security.py`: ocultação de segredos, validação de links, limites e cabeçalhos.
- `app/config.py`: lê o `.env`.
- `app/popular.py`: bloco das lojas populares (menor preço ou link de busca na loja).
- `app/scrapers/`: um arquivo por fonte.
  - `google_shopping.py`: Google Shopping via SerpApi (precisa de chave).
  - `kabum.py`: lê o JSON `__NEXT_DATA__` da página de busca e pega o menor preço entre o normal e o do Pix.
  - `amazon.py`: lê os cards de resultado da busca.
  - `carrefour.py`: lê os cards da busca (preço no Pix e preço parcelado).
- `app/static/`: a página (`index.html`) e o script (`app.js`).

## Testes

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -m pytest -q
```

São mais de 110 testes. Eles rodam sem internet e sem gastar cota: usam páginas de exemplo sintéticas, com a mesma estrutura das lojas mas sem conteúdo delas (`tests/fixtures/`) e respostas simuladas do SerpApi. Cobrem a leitura das lojas, os filtros (palavras, números, acessórios, usados), duplicatas, lojas prioritárias, orçamento e cache do Google, mensagens de erro, ocultação da chave em respostas e logs, links maliciosos, acesso a arquivos fora da pasta, cabeçalhos de segurança, limite por IP e acesso de outros sites.

## Adicionar uma fonte

1. Crie `app/scrapers/minhaloja.py` com uma classe que herda de `Scraper` e implementa `search()`, devolvendo uma lista de `Product`.
2. Registre a classe em `app/scrapers/__init__.py`.

Se a loja recusar o acesso, lance `StoreBlocked`. Se faltar configuração, lance `NotConfigured`. Nos dois casos as outras fontes continuam funcionando.

## Limitações

- Mercado Livre, Magazine Luiza, Casas Bahia, Pichau, Extra, Ponto, Terabyte e Leroy Merlin bloqueiam acesso automático direto. Americanas e Fast Shop carregam os produtos só via JavaScript. Pelo Google Shopping essas lojas aparecem.
- A Amazon às vezes responde HTTP 503 a requisições automáticas; basta tentar de novo.
- No Google Shopping, o link às vezes abre a página da oferta no Google, que leva até a loja.
- Preços vêm das páginas de busca. Frete e cupons não entram na conta.
