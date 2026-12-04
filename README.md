# Macro Cam: identificação de espécie de madeira

Hardware para identificação e classificação de espécies de madeira utilizando visão computacional.

Pistola com câmera macro (ESP32-S3 CAM + OV5640, tela TFT ILI9341, LEDs brancos) que fotografa o topo da madeira e identifica a espécie com um modelo de ML (MobileNetV3, PyTorch) rodando no notebook.


## Como funciona

- O ESP cria o Wi-Fi **MacroCam** (senha `macrocam123`) e fica em `192.168.4.1`.
- O notebook entra nesse Wi-Fi e roda **um** dos servidores:
  - `servidor_treino.py` (porta 8001): **coleta**. Toda foto vai pra `fotos/dataset/<especie>/`.
  - `servidor_inspecao.py` (porta 8000): **identifica** com o `modelo.pt` e devolve a espécie pra tela.
- A pistola **não tem modo**. Ela só tira foto e manda pro servidor que estiver ligado. O servidor avisa o ESP a cada 3 s quem ele é (`/registrar?papel=treino|inspecao`), então o ESP descobre o IP e o papel sozinho.
- Deixe só um servidor rodando por vez. Se os dois estiverem ligados, a tela mostra **2 SERVIDORES** e não tira foto.

Gatilho: aperto = 1 foto. No treino, **segurar = 1 foto por segundo** (vá deslizando a pistola pela peça).
LEDs: acendem no aperto e apagam depois de 20 s sem uso.

## Passo a passo

Todos os arquivos de `servidor/` ficam juntos na mesma pasta do notebook (ex.: `C:\projetocam`).

**Uma vez só, com o notebook na internet:**
```
pip install -r requirements.txt
```

**1. Coletar o dataset** (notebook no Wi-Fi MacroCam)
```
python servidor_treino.py Ipe
```
- Aperte ou segure o gatilho. A página http://localhost:8001 mostra a última foto (bom pra conferir o foco), a contagem por espécie e tem **Apagar última foto**.
- Pra trocar de espécie: digite na página e clique em **Coletar esta espécie** (ou feche e rode de novo com outro nome).
- Mire em 50+ fotos por espécie, de 3 ou 4 peças diferentes.

**2. Treinar** (notebook na internet na 1ª vez, pra baixar a rede pré-treinada)
```
python treinar.py
```
Gera `modelo.pt` e mostra o acerto e a matriz de confusão.

**3. Inspecionar** (feche o servidor de treino, volte pro Wi-Fi MacroCam)
```
python servidor_inspecao.py
```
- Aperte o gatilho: a espécie e a % aparecem na tela (verde = confiante, amarelo = incerto, com a 2ª opção).
- A página http://localhost:8000 mostra a foto e o top 3, bom pra deixar aberta na apresentação.

## Monitor Serial (115200)

O firmware escreve tudo que acontece, com etiquetas: `[WIFI]`, `[REDE]`, `[GATILHO]`, `[LED]`, `[FOTO]`, `[ENVIO]`, `[TELA]`, e um `[STATUS]` a cada 15 s.

Comandos (digite no campo do Monitor Serial e dê Enter):
- `f`: tira uma foto sem precisar do gatilho
- `s`: status completo (servidores, Wi-Fi, gatilho, LEDs)
- `l`: liga/desliga os LEDs (teste do circuito)

Se o Monitor Serial ficar vazio: confira **USB CDC On Boot** (Enabled na USB nativa, Disabled na porta UART/COM).

## Arquivos

| Arquivo | O que faz |
|---|---|
| `firmware/macro_cam/macro_cam.ino` | Firmware da pistola (Wi-Fi, câmera, gatilho, LEDs, tela, log no Serial) |
| `firmware/teste_gatilho_leds/teste_gatilho_leds.ino` | Teste só do gatilho e dos LEDs (diagnóstico) |
| `servidor/servidor_treino.py` | Servidor de coleta (porta 8001) |
| `servidor/servidor_inspecao.py` | Servidor de identificação (porta 8000) |
| `servidor/comum.py` | Código usado pelos dois servidores |
| `servidor/treinar.py` | Treina o modelo com `fotos/dataset/<especie>/` |
| `servidor/modelo_madeira.py` | Rede (MobileNetV3) e pré-processamento, usado pelo treino e pela inspeção |

## Problemas comuns

- **Tela "PC nao respondeu (firewall?)"**: quando o Windows perguntar, permita o Python em rede privada **e** pública. Ou libere as portas 8000 e 8001 no firewall.
- **Tela "SEM PC"**: o notebook não está no Wi-Fi MacroCam ou nenhum servidor está rodando. O `[STATUS]` no Serial mostra quantos aparelhos estão no Wi-Fi.
- **Treino diz que não baixou os pesos pré-treinados**: o notebook estava no Wi-Fi do ESP. Conecte na internet e rode de novo.
- **Erro de "DataLoader"/"workers" no Windows**: `python treinar.py --workers 0`.
- **Não grava o firmware**: segure BOOT, aperte e solte RST, solte BOOT e clique em Upload. Feche o Monitor Serial antes.
