# Telas Kronos e Meshtastic no modo web

Data: 2026-12-05
Proposta visual: https://claude.ai/artifact/AKte9gm5B2ybZaFeqJgpa1

## Decisões

| Tema | Escolha |
|---|---|
| Coleta do Kronos | timer no Kronos grava `status.json` no Apache existente |
| Coleta do Meshtastic | conexão TCP permanente (porta 4403) com a biblioteca `meshtastic` |
| Mensagens do canal | exibidas, com opção de ocultar no gerenciamento |

## Kronos (10.100.99.90)

Um script só de leitura, disparado por um timer do systemd a cada 10 s, junta:

- `ntpq`: stratum, refid, offset, jitter, frequência, dispersão e lista de fontes;
- `gpsd`: modo do fix, satélites em uso e visíveis, HDOP, PDOP, sinal por satélite;
- sistema: temperatura, carga, memória, disco e uptime.

Grava em arquivo temporário e renomeia para `/run/matrixui/status.json` (tmpfs, servido
pelo Apache por um link em `/var/www/html/matrixui`), com o campo `gerado_em` (epoch). O arquivo não leva latitude, longitude nem altitude.

## Meshtastic (10.100.99.101)

A biblioteca é bloqueante, então roda em uma thread própria e entrega os eventos
ao event loop do display. Guarda nós, telemetria local, últimas mensagens e o
histórico de SNR/RSSI. Reconecta com espera crescente. Somente leitura: nada é
enviado à malha e nenhuma configuração é alterada. Chaves, senhas e posições não
saem do coletor.

## Mudanças no MatrixUI

| Arquivo | Mudança |
|---|---|
| `web_collectors.py` | classes `Kronos` e `Mesh` |
| `web_screens.py` | telas `kronos` e `meshtastic`, fonte `local`; endereços e opção de ocultar mensagens |
| `web_display.py` | laços de coleta, `FULL`, `LIVE`, rotação padrão |
| `static/views.js`, `static/app.css` | desenho das duas telas |
| `requirements.txt` | `meshtastic` |

## Falhas

- Kronos: se `gerado_em` tiver mais de 60 s, a tela mostra "sem contato há X" e
  não apresenta os valores antigos como atuais.
- Meshtastic: sem conexão, a tela indica o estado e a hora do último dado.
- Campo ausente aparece como "—".

## Testes

- Normalização dos dados com amostras gravadas dos dois aparelhos.
- Tela com fonte indisponível e com dado velho.
- No aparelho real: ver se o nó aceita o MatrixUI junto com o app ou o CLI pela rede.

## Verificado em 2026-12-05

- As duas telas com os aparelhos reais, no PC e no Orange Pi (JARVIS).
- O Orange Pi alcança `10.100.99.90:80` e `10.100.99.101:4403`, sem regra no firewall.
- Telemetria do nó para o cliente TCP: `deviceMetrics` a cada 1 a 2 min e `localStats`
  (pacotes enviados e recebidos) a cada 15 min. Depois de reiniciar o display, as
  estatísticas do rádio podem levar até 15 min para aparecer.

## Pendente

- Segundo cliente TCP no nó: um teste de 20 s não interrompeu o MatrixUI, mas numa
  conexão de 4,5 min o display precisou reconectar. Causa não confirmada.
- Mensagens do canal: nenhuma chegou durante os testes com o aparelho real.
- Uma rotação já salva não ganha as telas sozinha; incluí-las em `/admin`.
