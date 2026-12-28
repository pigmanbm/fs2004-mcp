# Volta ao mundo

Este projeto é o campo de provas da ponte. A cada perna aparece uma situação nova, ou se confirma o que já estava no código. Os ajustes saem daqui.

## Regras da rota

- **Pouso dentro da capital.** Aeroporto em cidade vizinha só se a capital não tiver nenhum.
- **Outro país:** vai direto se o aeroporto da capital for internacional e couber na perna. Senão, para antes num internacional, para nacionalizar, e depois segue até a capital.
- **Ida:** pelo continente, em zigue-zague entre capital de país e capital de estado do Brasil.
- **Volta:** ilhas, países que faltarem e o resto dos estados.
- **Extremos:** pouso e decolagem no aeroporto mais ao sul e no mais ao norte da América.
- **Pernas de até 2 h** de voo no relógio do simulador; entre capitais, aceita um pouco mais, até 2h45.
- Pistas, frequências e distâncias sempre dos dados do próprio FS2004.

## Diário das pernas

| Perna | Trecho | Toque | Maior desvio do eixo | Pista que sobrou |
|---|---|---|---|---|
| 1 | Rio (SBGL) → São Paulo (SBSP) | 326 m | 1,6 m | 759 m |
| 2 | São Paulo (SBSP) → Curitiba (SBBI) | 201 m | 1,6 m | 501 m |
| 3 | Curitiba (SBBI) → Florianópolis (SBFL) | 674 m | 1,1 m | 754 m |
| 4 | Florianópolis (SBFL) → Porto Alegre (SBPA) | 730 m | 0,3 m | 709 m |
| 5 | Porto Alegre (SBPA) → Montevidéu (SUMU, Carrasco) | 437 m | 0,9 m | 1.216 m |
| 6 | Montevidéu: Carrasco (SUMU) → Melilla (SUAA) | 201 m | 0,2 m | 408 m |
| 7 | Montevidéu (SUAA) → Buenos Aires (SABE, Aeroparque) | 657 m | 0,6 m | 604 m |
| 8 | Buenos Aires (SABE) → Comodoro Rivadavia (SAVC) | 304 m | 2,3 m | 1.434 m |
| 9 | Comodoro Rivadavia (SAVC) → Puerto Williams (SCGZ), a mais ao sul | 205 m | 1,0 m | 404 m |
| 10 | Puerto Williams (SCGZ) → José de San Martín (SAWS), pista de grama | 202 m | 1,4 m | 404 m |
| 11 | José de San Martín (SAWS) → Santiago (SCTB, Tobalaba) | 149 m | 0,5 m | 297 m |
| 12 | Santiago (SCTB) → Assunção (SGAS) | 307 m | 0,2 m | 2.140 m |
| 13 | Assunção (SGAS) → Campo Grande (SBCG) | 301 m | 0,8 m | 1.421 m |
| 14 | Campo Grande (SBCG) → Cuiabá (SBCY) | 1.038 m | 0,6 m | 545 m |
| 15 | Cuiabá (SBCY) → La Paz (SLLP) | 253 m | 1,5 m | 2.544 m |
| 16 | La Paz (SLLP) → Lima (SPIM) | 349 m | 0,4 m | 2.270 m |
| 17 | Lima (SPIM) → Rio Branco (SBRB) | 336 m | 1,5 m | 1.017 m |
| 18 | Rio Branco (SBRB) → Porto Velho (SBPV) | 385 m | 0,2 m | 1.174 m |
| 19 | Porto Velho (SBPV) → Manaus (SBEG) | 307 m | 0,9 m | 1.536 m |
| 20 | Manaus (SBEG) → Boa Vista (SBBV) | 327 m | 0,8 m | 1.506 m |
| 21 | Boa Vista (SBBV) → Caracas (SVMI) | 302 m | 0,2 m | 2.332 m |
| 22 | Caracas (SVMI) → Bogotá (SKBO) | 337 m | 0,5 m | 2.396 m |
| 23 | Bogotá (SKBO) → Quito (SEQU) | 333 m | 0,7 m | 1.734 m |
| 24 | Quito (SEQU) → Panamá (MPTO) | 333 m | 0,8 m | 1.822 m |
| 25 | Panamá (MPTO) → San José (MROC) | 312 m | 0,8 m | 1.781 m |
| 26 | San José (MROC) → Manágua (MNMG) | 347 m | 0,5 m | 1.228 m |
| 27 | Manágua (MNMG) → Tegucigalpa (MHTG) | 15 m antes | 0,5 m | 1.202 m |
| 28 | Tegucigalpa (MHTG) → San Salvador (MSSS) | 2 m | 0,1 m | 1.347 m |
| 29 | San Salvador (MSSS) → Guatemala (MGGT) | 314 m | 0,5 m | 1.713 m |
| 30 | Guatemala (MGGT) → Cidade de Belize (MZBZ) | 811 m | 0,1 m | 650 m |
| 31 | Belize (MZBZ) → Cidade do México (MMMX) | 309 m | 1,0 m | 2.941 m |
| 32 | Cidade do México (MMMX) → Nova Orleans (KMSY) | 767 m | 0,4 m | 1.804 m |
| 33 | Nova Orleans (KMSY) → Washington (KDCA) | 513 m | 0,5 m | 764 m |
| 34 | Washington (KDCA) → Ottawa (CYOW) | 343 m | 0,4 m | não anotado |

**Fechado até aqui:** capitais da América do Sul previstas na ida, América Central e América do Norte continental. Ficam para a volta as Guianas, os outros estados do Brasil e as ilhas.

Todas com o Learjet 45, com pouso automático e reverso. O toque é medido a partir da cabeceira.

## O que cada teste ensinou

### Perna 1: desligar o piloto automático na final

O comandante desligou o AP a 6,7 nm sem avisar, para ver quando o Claude perceberia. Percebeu tarde: a ferramenta largou o comando na hora, mas ninguém foi avisado. O avião cruzou a cabeceira de Guarulhos 40 m à direita e arremeteu, com 13 ft no ponto mais baixo lido.

**Ficou:** o `pousar` religa o AP ou arremete, e a `pousar_situacao` responde assim que algo muda.

No mesmo voo o destino mudou de Guarulhos para Congonhas, porque Guarulhos não é a capital.

### Perna 2: spoilers abertos na subida

A velocidade caía em vez de subir. Os spoilers estavam todos abertos. Na conferência seguinte, a ferramenta de pouso fechou os spoilers direito, então a origem ainda não foi descoberta.

**Ficou:** o `estado` mostra o spoiler e dá alarme se ele estiver aberto no ar.

### Perna 3: taxiar e decolar com o que já existia

Antes de criar ferramenta, o comandante pediu para fazer na mão: meia-volta, 1 km de volta pela pista, alinhamento e decolagem.

| O que aconteceu | Medida |
|---|---|
| Volta pela pista | chegou a uns 15 m do eixo, na beirada |
| Última meia-volta | 4 m para fora da borda |
| Alinhamento | 1 m do eixo |
| Corrida de decolagem | no máximo 6 m do eixo |
| Logo depois de sair do chão | inclinou 23° à esquerda a 50 ft |
| Pausas no simulador | umas 10 |

O atraso entre um comando e outro foi o problema. Pausar, ler, corrigir e soltar contornou.

**Ficou:** `taxiar` e `decolar`, com os ganhos tirados dessas medidas. **O método:** primeiro faz com o que tem e mede; só depois vira ferramenta. Assim ela nasce perto do certo, em vez de precisar de vários ajustes.

### Perna 3: pista ao nível do mar

Em Florianópolis (19 ft) o avião tocou a 674 m. A altitude-alvo do AP não aceita valor negativo: o FS2004 transforma em 99.900 ft. Com o alvo em 0 ft, ele nivela perto do chão e flutua.

**Em aberto:** outra forma de descer os últimos 100 ft em pista ao nível do mar. Em pista longa só gasta pista; em pista curta seria problema.

### Pernas 1 a 3: zigue-zague depois do toque

O avião tocava no eixo e começava a ziguezaguear na frenagem. Quem viu foi o comandante, olhando a tela. Os números que o Claude acompanhava, em metros do eixo, pareciam ótimos (até 1,6 m), mas o nariz abria uns 8° para cada lado.

Duas lições:

- **A bancada estava boazinha demais.** Com o código que voou, ela não mostrava o defeito. Foi calibrada com as respostas do leme medidas em Curitiba até errar igual ao FS2004 (4 a 9 zigue-zagues). Só depois disso a correção foi testada.
- **Se tocou alinhado, não mexe.** Regra do comandante: o leme só entra acima de 3 m de desvio ou 1,5° de proa. O freio funciona sempre.

### Perna 4: a decolagem que tombou

Primeiro voo do `taxiar` e do `decolar`. O táxi parou a 0,7 m do eixo e a corrida ficou em até 1,3 m. Ao sair do chão, o avião tombou 72° à esquerda e raspou a asa. O comandante pausou, e o Claude recuperou com o avião ainda voando.

A pista veio do comandante: tinha algo armado para um lado, puxando desde o chão. Ele suspeitou do rumo do AP; o Claude, do yaw damper. Nenhum dos dois, e um teste a 8.000 ft mostrou:

| Teste, com os comandos no zero e o AP desligado | Resultado |
|---|---|
| Yaw damper ligado | tombou de 3° para 43° à esquerda e continuou tombando |
| Yaw damper desligado | tombou de 25° para 38° em poucos segundos |
| Compensador de aileron zerado (estava em −17%) | ficou parado em 12° por uns 3 segundos |

O Claude já tinha conferido os compensadores antes e dito que estavam no zero. Leu o endereço errado: o certo é `0x2EB0`. Com o AP ligado ninguém percebia, porque ele compensava.

**Ficou:** a `decolar` zera tudo que puxa para um lado antes de correr e põe o rumo do AP na pista, regra do comandante. O `estado` dá alarme se um compensador lateral estiver torto.

**Em aberto:** quem girou o compensador.

### Perna 4: rolagem reta e toque longo de novo

Primeiro pouso com a rolagem corrigida no FS2004: tocou no eixo, não usou o leme e ficou em até 0,3 m. O comandante confirmou pela tela: sem zigue-zague.

O toque foi a 730 m, em outra pista quase ao nível do mar (11 ft). Confirma o problema aberto na perna 3.

### Porto Alegre: era pane elétrica?

O comandante achou as falhas aleatórias selecionadas no FS2004 (Aeronave → Falhas) e levantou a hipótese de pane elétrica. Testada no chão, com a falha elétrica ativa: barramento em 0 V, telas e piloto automático apagados, e nem o compensador nem o spoiler se mexeram em uns 40 segundos. Nas pernas com problema o painel estava aceso, então a hipótese ficou fraca. As falhas aleatórias foram desligadas.

### Perna 5: a decolagem corrigida

Porto Alegre, pista 11, tanques cheios. O táxi parou a 0,6 m do eixo. A corrida ficou em até 0,7 m e o avião saiu do chão a 154 kt com as asas em 0,0°, até o AP assumir a uns 400 ft.

O comandante percebeu que o Flight Director às vezes aparece ligado sem ninguém pedir. A ponte não mexe nele: tudo indica que o FS2004 liga o FD junto com o AP. O `estado` passou a mostrar.

### Perna 5: o modo que fica armado

Teste do comandante no FL280, com o piloto automático todo desligado:

| O que ele fez | FD | AP | O avião |
|---|---|---|---|
| Girou a proa de 237 para 300 | apagado | desligado | nada |
| Ligou o HDG | acendeu sozinho | desligado | não virou, embora o FD pedisse 25° de curva |

Neste avião, no ar, o modo ligado sem o AP só desenha na tela. O comandante já viu um avião executar mesmo assim; falta testar no chão e em outros aviões.

Em Carrasco, a `pousar` parou com o AP desligado, mas com HDG, ALT e FD ainda ligados. **Ficou:** ela passa a desarmar os modos ao parar.

O toque foi a 437 m, com a pista a 105 ft. Em Florianópolis (19 ft) e Porto Alegre (11 ft) passou de 670 m, o que reforça que o toque longe é coisa de pista ao nível do mar.

### Perna 6: pista curta

Melilla tem 1.252 m, a pista mais curta até aqui. Com `mira_m=200`, o avião tocou a 201 m da cabeceira.

**Regra do comandante:** em pista curta, a mira pode descer até uns 150 m, mas o toque nunca pode ser antes de 50 m depois da cabeceira. Em Roma o avião tocou 3 m antes dela.

**Ficou:** a `decolar` desarma todos os modos do AP antes da corrida, e não só o HDG. O ALT tinha ficado ligado desde o pouso.

### Perna 7: por que segurar no freio

Saída de Melilla, 1.252 m: com freio, 90% e rotação a 120 kt, o avião saiu do chão com 293 m de pista sobrando.

A explicação do procedimento é de um instrutor do comandante: é como estacionar o carro num lugar pouco confiável, já pronto para sair rápido numa emergência. Vale para qualquer pista, e não só para as curtas. Com o motor já cheio, o avião acelera desde o primeiro metro; e, se algo estiver errado, a descoberta acontece parado. O número exato (80% ou 90%) importa menos.

### Perna 7: tráfego de frente

Em Aeroparque o vento estava calmo e o tráfego do FS2004 usava a pista no sentido contrário. Um avião pousou de frente uns 4 minutos antes, e outro (N31856) estava na final oposta durante o nosso pouso.

O comandante preferiu não pausar, para ver o que o FS2004 faria. Com o Learjet parado na pista, o outro avião desceu até uns 200 ft e arremeteu sozinho.

**Em aberto:** a `pousar` não enxerga tráfego. Hoje quem confere é o Claude, lendo as tabelas do FSUIPC. Também falta escolher a pista pelo sentido que o tráfego está usando.

O toque foi a 657 m, em mais uma pista quase ao nível do mar (18 ft).

### Perna 8: subir pesado

Com os tanques cheios e o AP pedindo de 1.400 a 1.800 ft/min acima de 30.000 ft, a velocidade caiu de 241 para 204 kt com a manete em 92%. Quem viu primeiro foi o comandante. Nivelado no FL390, o avião recuperou os 235 kt com 68% de manete.

**Lição:** acima de 30.000 ft, reduzir a razão de subida antes de a velocidade começar a cair.

### Perna 8: pausa e velocidade do simulador

O FS2004 parecia pausar a cada Alt+Tab. Em uma dessas pausas o simulador estava em 4x; ao voltar, o avião passou do eixo da final antes de o Claude perceber.

**Lição:** depois de uma pausa, conferir posição e velocidade do simulador antes de qualquer outra coisa.

### Perna 8: a luz do trem

O comandante viu o Master Caution e a luz GEAR acenderem e apagarem sozinhos, com o trem recolhido. As falhas estavam zeradas e as três rodas baixaram e travaram normalmente.

**Hipótese, ainda sem teste:** aviso de trem recolhido com a manete reduzida, que o AP leva a zero nas descidas.

O toque em Comodoro (190 ft) foi a 304 m, com a mira em 300. Longe do nível do mar, a mira é obedecida.

### Horas da sessão de 25/12/2026

O diário do FS2004 não salvou a sessão. As horas abaixo são **estimativa** do Claude, refeitas pelas distâncias, altitudes e velocidades lidas no voo. As três primeiras são as menos precisas.

| Perna | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | Total |
|---|---|---|---|---|---|---|---|---|---|
| Horas | 1,0 | 0,8 | 0,6 | 0,9 | 1,2 | 0,1 | 0,5 | 2,4 | 7,5 |

A perna 8 passou do limite de 2 h por perna sem que o Claude percebesse durante o voo.

**Resolvido na perna 12:** a ponte marca o tempo de cada perna e avisa quando o limite está chegando.

### Perna 9: ler antes de falar

O Claude anunciou "passando de 10.000" e curvou a 9.031 ft. O comandante estava olhando o altímetro.

**Ficou:** altitude só se anuncia depois de lida. A `voar_rota` espera o altímetro passar do valor pedido (`curvar_acima_ft`) para virar.

### Pernas 10 e 11: o relógio

Mudar só a hora local não segura: ao trocar de fuso, o FS2004 refaz a conta pela UTC, e o relógio pulou de 8h para 12h55. E, ao mudar a hora, o cenário recarrega: por alguns segundos o simulador se diz pausado e mostra a alavanca do trem em cima.

**Ficou:** `acertar_relogio` muda as duas horas e só volta quando a recarga termina.

### Perna 12: o avião leva a rota sozinho

Estreia da `voar_rota`: 850 nm pela proa do piloto automático, com o vento corrigido pela deriva medida. Na curva, ela carregava a correção do trecho antigo; passou a medir só quando o avião está na proa pedida.

### Perna 14: a pista que afundou

Em Cuiabá o toque foi a 1.038 m. O arquivo dizia 614 ft e o simulador mostrava 473. A primeira conclusão foi que o arquivo estava errado, e a ponte passou a guardar a altura medida. Parado no mesmo lugar, ao recarregar o cenário, a pista voltou aos 614 ft: o defeito era do cenário carregado, e guardar a medida para sempre estragaria o pouso seguinte.

**Ficou:** a medida vale 20 minutos e nunca vai para o disco.

### Perna 15: rádio também é voo

O comandante perguntou do transponder. Estava em 1200, o código dos Estados Unidos, desde a decolagem. E o NAV estava na frequência certa por acaso, com o curso errado.

**Ficou:** a `decolar` avisa se o transponder estiver em 1200, e a `radios` ajusta o curso junto com a frequência.

### Combustível: a regra é do comandante

Gasto da perna mais 10%, e desde a perna 27 mais 100 galões, pra nunca pousar com menos de 100. Só se reabastece quando o tanque não cobre. A conta de 0,45 galão por milha ignorava subida e vento. Com as pernas voadas, virou 35 galões fixos mais 0,37 por milha de ar.

| | Previsto | Gasto |
|---|---|---|
| La Paz → Lima | 293 | 270 |
| Porto Velho → Manaus | 190 | 174 |
| Manaus → Boa Vista | 178 | 172 |
| Boa Vista → Caracas | 301 | 301 |

### Perna 16: decolar a 13.310 ft

A primeira tentativa em La Paz foi abortada pela própria ponte, que exigia 35 kt em 8 segundos. No ar ralo o avião fez uns 30. Na segunda, saiu do chão com 1.850 m de corrida.

**Ficou:** o limite acompanha a altitude. A bancada, refeita com o empuxo de lá, deu 2.158 m de pista sobrando; no simulador foram 2.160.

### Pernas 16 a 21: seis seguidas

O comandante deixou a tela gravando e o Claude encadeou seis pernas. A final é interceptada uns 2.700 ft acima da pista, nivelado, em 4x; a rampa desce em 2x e as últimas 3 milhas em 1x.

### Perna 21: a tecla na final

O comandante apertou uma tecla na final de Caracas para ver quando o Claude perceberia. Não percebeu. Eram os spoilers: no teclado brasileiro, o `;` ocupa o lugar da `/` do teclado americano. O único rastro nos números lidos foi a velocidade cair de 116,7 para 115 kt.

**Ficou:** a `pousar` fecha o spoiler e avisa. Isso só foi testado na bancada.

No mesmo pouso apareceu outro defeito: antes da cabeceira tem mar, 235 ft abaixo da pista, e a ponte tomava isso por pista afundada. Com 3,5 km não fez diferença; numa pista curta, arremeteria à toa. Agora ela só decide depois de estar em cima da pista.

### Horas da sessão de 26/12/2026

Medidas pelo relógio do simulador.

| Perna | 9 | 10 | 11 | 12 | 13 | 14 | 15 | 16 | 17 | 18 | 19 | 20 | 21 | Total |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| Horas | 1,7 | 1,9 | 1,9 | 2,3 | 0,9 | 0,9 | 2,0 | 1,9 | 1,6 | 0,9 | 1,2 | 1,2 | 2,0 | 20,4 |

### Perna 27: a roda na terra

Pista curta com mira em 10 m e rampa de 4°: em Tegucigalpa o trem de trás tocou na terra uns 2 m antes do asfalto. O comandante viu; a ponte só sabia o número.

**Ficou:** a tabela da pista curta ganhou 10 m em tudo (3° = 20 m, 4° = 25 m).

### Perna 29: a arremetida

Teste do comandante: 14 aberturas de spoiler na final e o piloto automático desligado a 344 ft. A ponte arremeteu, mas o nariz foi a 25° e a velocidade caiu a 116 nós. Ele avisou do estol.

**Ficou:** a arremetida foi refeita, com a velocidade mandando no nariz. Isso só foi testado na bancada.

### Perna 34: sair da pista

Parar em cima da pista e taxiar por ela "na vida real já teria dado merda", palavras do comandante. A `taxiar_rota` segue as taxiways do `t5.csv`, freia nas curvas e para no ponto de espera.

Nas curvas que voltam para trás ela abria 16 m, como uma carreta. Passou a virar antes do vértice: caiu para 7 a 10 m.

### 28/12/2026: quatro voltas Recife x Campina Grande

**Reverso.** Pousos na 18 do Recife, um sim, outro não. Medido do toque até parar:

| Pouso | Reverso | Toque | Correu |
|---|---|---|---|
| 1 | não | 503 m | 1.202 m |
| 2 | sim | 493 m | 918 m |
| 3 | não | 592 m | 1.175 m |
| 4 | sim | 511 m | 898 m |
| 5 | sim | 432 m | 909 m |

Nos quatro primeiros, a média foi de 1.189 m sem e 908 m com: 24% a menos.

**Flutuação ao nível do mar.** Belize e Nova Orleans tocaram perto de 800 m, com mira em 300. A altitude-alvo do piloto automático não aceita número negativo, então ele frouxa a descida quando o nível do mar chega perto. A primeira correção piorou (pouso 3). Aí entrou um gravador: altura, razão, nariz e profundor até o toque. Ele mostrou as duas causas, o piloto automático a 524 pés/min em vez de 700 e o nariz subindo demais.

**Ficou:** em pista abaixo de 150 ft, a ponte assume o profundor a 120 ft, segura a rampa e arredonda pouco. No pouso 5 tocou a 432 m, a 207 pés/min. Foi testado uma vez, numa pista só.

**Avião na frente.** No táxi, o comandante pausou o simulador: o American Pacific 195 estava 85 m à frente e a ponte não via. Agora a `taxiar_rota` lê o tráfego no chão, para uns 70 m atrás e espera. Isso só foi testado na bancada.

**A pausa que não houve.** O FS2004 se diz pausado por meio segundo quando recarrega o cenário. A ponte leu bem nessa hora, o Claude ficou esperando e passou do ponto de descida. Agora só vale se durar 3 segundos.

## Mais para a frente

**Uma volta ao mundo dentro da volta ao mundo:** contornar a Antártica, ideia do comandante. No FS2004, de Puerto Williams até a base chilena Teniente Marsh (SCRM) são uns 510 nm.
