# fs2004-mcp

> **É um grande "e se?".** E se a gente pegar um simulador de voo de quase 30 anos atrás e ligar uma IA nele?

Ponte MCP entre o Claude e o **Flight Simulator 2004**. O Claude lê os instrumentos, mexe no piloto automático e nos comandos, e pousa o avião.

> **Só para simulador.** Nada aqui serve para aviação real.

## Como funciona

```
Claude  <-- MCP (stdio) -->  fs04_mcp.py  <-- IPC -->  FSUIPC 3  <-->  FS2004
```

O script fala direto com o FSUIPC pelo protocolo IPC dele (memória compartilhada + mensagem de janela), sem DLL extra. A única dependência Python é o pacote `mcp`.

## O que precisa

| Dependência | Para quê | Onde pegar |
|---|---|---|
| Windows e Flight Simulator 2004 (FS9) | O simulador | Sua cópia |
| FSUIPC 3 (`FSUIPC.dll`) | Porta de entrada para o simulador | [fsuipc.com](https://fsuipc.com/downloadspage/), seção do FS2004 |
| MakeRunways (`MakeRwys.exe`) | Gera o `r5.csv`, o `t5.csv` e o `f5.csv`, com as pistas, taxiways e frequências do seu simulador | [fsuipc.com](https://fsuipc.com/downloadspage/) |
| Python 3.10 ou mais novo | Roda a ponte | [python.org](https://www.python.org/downloads/) |
| Claude Desktop | Ou outro cliente MCP que rode servidor local | [claude.ai](https://claude.ai/download) |

O pacote Python `mcp` é instalado pelo `instalar.bat`.

Nada de terceiros vem neste repositório: baixe cada um da página do autor. O projeto foi desenvolvido com o FSUIPC 3.999z9b. FSUIPC 4 em diante é para simuladores mais novos e não serve no FS2004.

## Instalação

1. **FSUIPC:** com o simulador fechado, copie `FSUIPC.dll` para a pasta `Modules` do FS2004. Abra o simulador e confira se o FSUIPC aparece no menu de módulos. O registro gratuito está na página de download.
2. **Pistas:** copie `MakeRwys.exe` para a pasta principal do FS2004 e execute. Ele cria o `r5.csv` ali mesmo. No Windows 10 ou 11 use a versão atual; em Windows mais antigo, a 4.70. Rode de novo sempre que instalar cenário.
3. **Ponte:** baixe este repositório e rode `instalar.bat`. Ele cria o `.venv` e instala o `mcp`.
4. Abra o FS2004 com um voo carregado e rode `teste.bat`. Tem que aparecer o estado do avião.
5. Adicione o servidor na configuração do Claude Desktop, trocando o caminho pelo seu:

```json
{
  "mcpServers": {
    "fs04": {
      "command": "C:\\caminho\\fs04\\.venv\\Scripts\\python.exe",
      "args": ["C:\\caminho\\fs04\\fs04_mcp.py"]
    }
  }
}
```

6. Reinicie o Claude Desktop.

## Ferramentas

| Ferramenta | O que faz |
|---|---|
| `estado` | Posição, altitude, proa, velocidades, comandos, AP, rádios, meteo, tempo de perna e alarmes |
| `piloto_automatico` | Liga e desliga modos e ajusta proa, altitude, razão e velocidade |
| `comandos` | Manete, flaps, trem, freio, profundor, aileron, leme, compensador e spoiler |
| `pulso` | Aplica um comando por alguns segundos e volta ao neutro |
| `radios` | COM1, NAV1, curso do NAV1 e transponder |
| `pausa` | Pausa e despausa |
| `velocidade_simulacao` | Velocidade do simulador, até 16x |
| `acertar_relogio` | Hora local e UTC juntas; espera o FS2004 recarregar o cenário |
| `combustivel` | Lê os tanques, prevê o gasto da perna + 10% + 100 galões de reserva e abastece |
| `voar_rota` | Segue uma lista de pontos pela proa do AP, corrigindo o vento |
| `rota_situacao` | Acompanha a rota; responde na hora se pausarem ou se um alarme acender |
| `rota_cancelar` | Para de seguir a rota |
| `final` | Distância, desvio lateral e altura em relação à rampa |
| `pousar` | Pouso automático: eixo, rampa, velocidade, arredondamento e freio. Com `pista_curta`, a mira sai da tabela (5 m a mais por grau: 3° = 20 m, 4° = 25 m) |
| `pousar_situacao` | Acompanha o pouso em andamento |
| `pousar_cancelar` | Interrompe o pouso |
| `rolagem` | Só o arredondamento, o toque e a frenagem |
| `taxiar` | Com o avião em cima da pista: volta até a cabeceira e alinha |
| `taxiar_rota` | Segue as taxiways ponto a ponto (dados do `t5.csv`), freia nas curvas e espera se houver avião na frente |
| `decolar` | Freio, 90%, confere os motores, corrida, rotação, trem e passagem para o AP |
| `solo_situacao` | Acompanha o táxi ou a decolagem |
| `solo_cancelar` | Interrompe o táxi ou a decolagem |
| `salvar_voo` | Salva o voo no FS2004 com o nome dado |
| `ir_pra_pista` | Põe o avião direto numa cabeceira. É o atalho pra pular o táxi |
| `taxi_mapa` | Acha o caminho pelo mapa do aeroporto (`t5.csv`) e taxia até a espera da pista, pelas taxiways que o solo mandou |
| `entrar_na_pista` | Da espera, olha o radar, entra e alinha |
| `decolar_da_pista` / `pousar_em` | `decolar` e `pousar` com os dados da pista tirados do mapa |
| `chegada` | Monta os pontos até a final, do jeito que a torre pediu |
| `livrar_pista` | Depois de parar, sai pela primeira saída que leva ao pátio |
| `atc` | Lê a janela do controle e escolhe uma opção dela |
| `radio_pedir` | Faz um pedido inteiro no rádio: autorização IFR, táxi, decolagem ou pouso |
| `radio_vigiar` | Copiloto do rádio: lê cada fala, acusa, troca de frequência e, no IFR, cumpre proa, altitude e transponder |
| `ler_memoria` / `procurar_texto` | Leitura crua da memória do FS2004, para depuração |
| `ler_offset` / `escrever_offset` | Acesso cru aos offsets do FSUIPC |

### Plano do dia num arquivo só

`ferramentas/plano_do_dia.py` escreve um único `.PLN` do FS2004 com todas as pernas do dia e os pontos de cada uma no meio:

```
python ferramentas/plano_do_dia.py r5.csv dia.PLN SVMI SKBO SEQU
```

Cada aeroporto aceita pista e pontos: `"SVMI/9:MAR3 10.80 -67.80"`. O arquivo gerado ainda não foi carregado no GPS do simulador.

## O projeto por trás

Os ajustes nascem de uma volta ao mundo no FS2004, perna por perna. O diário da viagem e as regras da rota estão em [VOLTA_AO_MUNDO.md](VOLTA_AO_MUNDO.md). O que cada teste ensinou está em [APRENDIZADOS.md](APRENDIZADOS.md).

## Jeitos de pousar

- **Manual:** quem pilota é o Claude, não a pessoa. Ele lê `estado` e `final` e vai corrigindo a cada chamada, com `rolagem` no fim.
- **Piloto automático:** a ferramenta `pousar` faz as correções sozinha, sem esperar o Claude a cada ajuste.

## Pouso automático

`pousar` corrige a trajetória cerca de 4 vezes por segundo. Para chamar:

- piloto automático ligado e avião no ar
- até uns 15 nm da pista, com menos de 2 km de desvio
- proa a menos de 40 graus do rumo da pista
- trem e flaps por conta de quem chama

A cabeceira (latitude, longitude, rumo verdadeiro, elevação e comprimento) tem que vir dos dados do próprio simulador, porque as pistas do FS2004 podem não bater com as atuais. Aqui eles saem do `r5.csv`, gerado pelo MakeRunways a partir da sua instalação.

### Lendo o `r5.csv`

As ferramentas com nome de aeroporto (`pousar_em`, `decolar_da_pista`, `chegada`, `taxi_mapa`) abrem sozinhas o `r5.csv`, o `t5.csv` e o `f5.csv` na pasta do simulador. As outras recebem os valores de quem chama. Colunas usadas:

| Coluna | Conteúdo |
|---|---|
| 1 e 2 | Código ICAO e pista |
| 3 e 4 | Latitude e longitude da cabeceira |
| 5 | Elevação (ft) |
| 6 | Rumo **magnético** |
| 7 | Comprimento (ft) |
| 10 | Declinação magnética |

`final`, `rolagem` e `pousar` pedem o rumo **verdadeiro**: some a coluna 6 com a coluna 10, respeitando o sinal.

### Arremetida

Por padrão o `pousar` arremete se a aproximação ficar instável.

Se o piloto automático cair durante o pouso:

- **1ª vez, acima de 500 ft:** religa sozinho, avisa e continua.
- **1ª vez, abaixo de 500 ft:** religa e arremete.
- **2ª vez:** entende que foi de propósito e devolve o comando ao piloto.

Para acompanhar, chame `pousar_situacao` com `esperar_s`: ela segura a resposta e volta na hora se a fase mudar ou o AP cair.

## Rádio e voo por instrumentos

O FSUIPC não mostra o que o controle fala. A ponte lê a janela do controle direto na memória do `fs9.exe`, só leitura, e responde pela tecla do menu, como uma pessoa faria.

1. Carregue um plano IFR no FS2004 (`plano_do_dia.py` com `IFR:28000` faz um) e deixe a janela do controle aberta.
2. `radio_vigiar(obedecer_ifr=true, destino="SBSV")`, `radio_pedir("ifr")`, `radio_pedir("taxi")`, `taxi_mapa`, `radio_pedir("decolagem")`.
3. No ar, o vigia cumpre os vetores e troca de setor sozinho. Velocidade, trem, flaps e a entrada na final (`pousar_em`) são de quem chama.

Se a torre mandar arremeter com o vigia ligado, o `pousar` arremete. Isso só foi testado na bancada.

Enquanto a ponte roda, ela também canta na tela do simulador ("No ar", "1000 pes", "TREM EM CIMA"), mesmo com uma pessoa pilotando.

## Por que esses números

Os valores do pouso vieram de voo, não de manual. No diário são 13 voos entre 20 e 22/12/2026: 7 terminaram na pista e 6 fora dela.

| O que deu errado | O que mudou no código |
|---|---|
| Volta Redonda → Salvador: ~71 m à direita, com dados de pista atuais | Os dados passaram a vir do próprio FS9 (MakeRunways, `r5.csv`) |
| Campina Grande → Lençóis: pião na rolagem, porque a ponte só mexia no motor 1 | `comandos` move as manetes dos 4 motores juntas |
| Mesmo voo: desvio arredondado em milhas escondia o erro | `final` mostra o desvio lateral em metros |
| Santa Cruz → Recife: tocou a 3 m do eixo e saiu ~28 m à esquerda na frenagem; o AP não segura a proa no chão | Nasceu a `rolagem`, que segura o eixo com o leme |
| Recife → Campina Grande: parou ~300 m além do fim da pista | Freio calculado pela pista que sobra, spoilers e nariz alinhado ainda no ar |
| Marselha → Roma: motor cortado a 143 ft, tocou ~3 m antes da cabeceira | Mira 300 m dentro da pista, arredondamento a 35 ft e corte só abaixo de 20 ft, já sobre a pista |
| Brasília → Campina Grande, Legacy: o painel trocou o alvo de velocidade para Mach | O pouso automático manda o equivalente em Mach quando o painel ignora o valor em nós |
| Rio → Guarulhos: o AP foi desligado de propósito a 6,7 nm, como teste. A ferramenta largou o comando sem avisar, o avião desceu solto e cruzou a cabeceira 40 m à direita. Arremetida, com 13 ft no ponto mais baixo lido | `pousar` religa o AP ou arremete; `pousar_situacao` ganhou `esperar_s`, que avisa na hora |
| Congonhas → Curitiba: spoilers abertos na subida, com a velocidade caindo a 208 kt em vez de subir a 280 (origem ainda não descoberta) | `estado` mostra `spoiler` e o alarme `spoiler_aberto_no_ar`; `comandos` ganhou `spoiler` |
| São Paulo, Curitiba e Florianópolis: tocou no eixo e ziguezagueou na frenagem. O desvio ficou em até 1,6 m, mas o nariz abria uns 8° para cada lado abaixo de 30 kt | Leme conforme a velocidade, e só quando passa de 3 m do eixo ou 1,5° de proa. Tocou alinhado, rola reto |
| Florianópolis: na primeira decolagem automática, tombou 72° à esquerda logo ao sair do chão e raspou a asa. O compensador de aileron estava em −17% (quem girou ainda não se sabe) | `decolar` zera os compensadores, tira AP e yaw damper, põe o rumo do AP na pista e segura as asas com mais força; `estado` mostra `compensador_aileron` e o alarme `compensador_lateral_torto` |

| La Paz, a 13.310 ft: decolagem abortada com os motores bons, porque a ponte exigia 35 kt em 8 s | O limite acompanha a densidade do ar |
| Cuiabá: tocou a 1.038 m. O cenário tinha carregado a pista 141 ft mais baixa que no arquivo, e voltou ao normal ao recarregar | A `pousar` mede o chão e corrige a rampa, ou arremete se a pista não der |
| Caracas: o comandante abriu os spoilers na final, como teste, e ninguém percebeu | A `pousar` fecha o spoiler e avisa; a `rota_situacao` mostra os alarmes |
| Tegucigalpa: rampa de 4° por causa de um morro, com a mira de 10 m que servia pra 3°. O trem de trás tocou uns 2 m antes do asfalto | A mira de pista curta passou a depender da rampa (`pista_curta`) |
| Guatemala: o comandante desligou o AP a 344 ft, como teste, e de novo na arremetida. O nariz foi a 25° e a velocidade caiu a 116 nós | A arremetida ganha velocidade primeiro, recolhe trem e flap no caminho, e religa o AP se ele cair com o avião lento |

O mesmo trecho Recife → Campina Grande, com o mesmo Learjet, antes e depois:

| | 21/12 | 22/12 |
|---|---|---|
| Resultado | Fora da pista | Na pista |
| Onde parou | ~300 m além do fim | 561 m antes do fim |

## Testes sem o simulador

`python testes/simulador.py` roda pouso, rota, táxi e decolagem num avião simplificado, sem Windows nem FS2004. São 93 casos; 15 deles, os de táxi pelo mapa, só rodam se você copiar os seus `r5.csv`, `t5.csv` e `f5.csv` para `testes/mapa`. Os outros 78 rodam direto. Tem rádio e IFR com um controle de mentira, pouso com vento, rajada, painel em Mach, chegada alta ou torta, queda do piloto automático, spoiler aberto e pista em outra altura; nível do mar; rota com vento em até 16x; táxi pela pista e pelas taxiways, avião na frente, alinhamento, decolagem torta, compensador esquecido, motor fraco e ar ralo. A física é grosseira: serve para pegar erro de lógica, não para calibrar pouso.

## Cuidados

- **Só passaram na bancada, ainda não no FS2004:** arremeter por ordem da torre, o aviso de velocidade do simulador trocada e o reverso pedido de novo depois de um quique.
- O voo por instrumentos completo foi feito em duas pernas (Recife → Salvador → Belo Horizonte). O controle do FS2004 às vezes manda descer perto de morro: confira a altura do terreno.
- Não cancele o pouso abaixo de 100 ft: na fase final o cancelamento zera as manetes. Deixe terminar ou assuma antes.
- `taxiar` só anda em cima da pista e não enxerga outros aviões. `taxiar_rota` espera quem está na frente, na mesma linha, mas não desvia de quem vem de frente e não confere se há avião na final antes de entrar na pista.
- `taxiar` e `decolar` foram usadas em mais de 15 aeroportos no FS2004, só com o Learjet 45. O táxi parou sempre a menos de 1 m do eixo, mas em pista estreita (Melilla, 23 m) passou uns 2 m da beirada na meia-volta. A primeira decolagem, em Florianópolis, tombou depois de sair do chão; corrigida, não aconteceu de novo.
- Pista perto do nível do mar: o toque sai mais longe que a mira. Com o Learjet no Recife foram 132 m a mais; antes da correção eram de 200 a 500 m, conforme o aeroporto.
- A previsão de `combustivel` foi ajustada para um único avião, o Learjet 45 a 30.000 ft e 280 kt.
- A ponte não enxerga teclado, menus nem janelas: só o efeito deles no avião.
- Joystick conectado pode brigar com os eixos.
- `escrever_offset` escreve em qualquer offset, sem validar. Offset errado pode travar o simulador.
- O comportamento muda de avião para avião.

## Licença

Copyright (C) 2026 pigmanbm. Distribuído sob a [GNU GPL v3](LICENSE).

Você pode usar, estudar, modificar e redistribuir. Quem distribuir uma versão, modificada ou não, precisa manter esta licença e disponibilizar o código-fonte. O programa vem **sem garantia**.

O Flight Simulator 2004, o FSUIPC e o MakeRunways são de seus respectivos donos, não fazem parte deste repositório e têm licenças próprias.
