# Cartas Avulsas MTG

Loja estática com o catálogo de cartas avulsas: busca por nome, filtros acumulativos (tipo, cor, custo de mana, preço, raridade e acabamento), ordenação por preço e carrinho com total em reais.

## Arquivos

- `index.html`: a página (não precisa editar).
- `data.js`: o catálogo, com imagem e preço de cada carta (preço de mercado do TCGplayer, em dólar).
- `config.js`: cotação do dólar, data dos preços e número de WhatsApp.

## Publicar no GitHub Pages

1. Crie um repositório público no GitHub (por exemplo `cartas-mtg`).
2. Envie os quatro arquivos desta pasta para a raiz do repositório.
3. Em **Settings > Pages**, escolha **Deploy from a branch**, branch `main` e pasta `/ (root)`.
4. Em um ou dois minutos o site abre em `https://SEU-USUARIO.github.io/cartas-mtg/`.

## Atualizar

- **Cotação ou WhatsApp:** edite `config.js` no próprio GitHub (botão de lápis) e salve.
- **Preços e estoque:** peça para atualizar o `data.js`, que é gerado a partir da sua planilha e do Scryfall.
