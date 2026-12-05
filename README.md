# Painel de TV da Prefeitura

Alterna sites na TV, cada um pelo tempo escolhido, com barra de relógio, data e clima.

## Instalação
```
pip install -r requirements.txt
python app.py
```

Ao iniciar, o programa mostra no terminal os endereços na rede, por exemplo:

| Para quê | Endereço |
|---|---|
| Tela da TV | `http://IP-DO-SERVIDOR:5000/` |
| Administração (sites, tempos, clima, tamanho da tela) | `http://IP-DO-SERVIDOR:5000/admin` |
| Controle remoto (qualquer computador da rede) | `http://IP-DO-SERVIDOR:5000/controle` |
| Transmitir a tela (Excel, PowerPoint, navegador...) | `https://IP-DO-SERVIDOR:5443/transmitir` |

Senha padrão: `prefeitura` (troque, veja abaixo).

**Firewall do Windows:** na primeira execução, o Windows pergunta se o Python pode receber conexões.
Marque **Redes privadas** e permita; sem isso, os outros computadores não conseguem acessar.

## Controle remoto
Em `/controle`, de qualquer computador da rede: pausar/continuar, anterior/próximo, mostrar um
site cadastrado agora, mostrar qualquer link (por alguns minutos ou até parar) e voltar para a rotação.

## Transmitir a tela
1. Abra `https://IP-DO-SERVIDOR:5443/transmitir` (ou clique em **Transmitir minha tela** no Controle).
2. Na primeira vez o navegador avisa que a conexão "não é particular" (o certificado é gerado pelo
   próprio servidor). Clique em **Avançado → Continuar**.
3. Clique em **Transmitir minha tela** e escolha uma **janela** (Excel, PowerPoint, PDF), uma
   **guia** do navegador ou a **tela inteira** (para PowerPoint em modo apresentação).
4. A TV mostra ao vivo, com o selo **AO VIVO**. Para encerrar, clique em **Parar** (ou em
   "Voltar para a rotação" no Controle).

O vídeo vai direto do computador para a TV pela rede local. Use Chrome, Edge ou Firefox.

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
