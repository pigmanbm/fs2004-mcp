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
