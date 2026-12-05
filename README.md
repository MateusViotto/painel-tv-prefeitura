# Painel de TV da Prefeitura

Alterna sites na TV, cada um pelo tempo escolhido, com barra de relógio, data e clima.

## Instalação
```
pip install -r requirements.txt
python app.py
```

- **Tela da TV:** `http://IP-DO-COMPUTADOR:5000/` (abra no navegador da TV e coloque em tela cheia, F11)
- **Administração:** `http://IP-DO-COMPUTADOR:5000/admin` — senha padrão `prefeitura`

## Trocar a senha
Defina variáveis de ambiente antes de iniciar (PowerShell):
```
$env:ADMIN_PASSWORD = "sua-senha"
$env:SECRET_KEY = "uma-frase-longa-e-aleatoria"
python app.py
```

## Ajustar o tamanho da tela
Se a TV cortar as bordas, abra **/admin → Tamanho e ajuste da tela**:
1. Marque **Mostrar moldura de ajuste na TV**.
2. Aumente as margens (em cima, embaixo, esquerda, direita) até ver a moldura e os 4 cantos inteiros na TV.
3. Ajuste a **altura da barra** (o texto acompanha) e desmarque a moldura.

Cada site também tem um **Zoom (%)** para aproximar ou afastar o conteúdo.
Na tela da TV, **duplo clique** ou a tecla **F** alterna a tela cheia.

## Observações
- As alterações feitas no admin aparecem na TV em até 10 segundos, sem recarregar.
- O clima vem da Open-Meteo (gratuito, sem chave) e é atualizado a cada 10 minutos.
- As configurações ficam salvas em `config.json`.
- Alguns sites bloqueiam exibição em iframe (Google, Facebook, Instagram, vários portais) e ficam em branco.
  Para YouTube use `https://www.youtube.com/embed/ID?autoplay=1&mute=1`.
