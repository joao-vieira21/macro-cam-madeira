# Macro Cam

Hardware para identificação e classificação de espécies de madeira utilizando visão computacional.

Uma pistola com câmera macro fotografa o topo da peça e um modelo de ML (MobileNetV3) rodando no notebook mostra a espécie na tela da pistola.

## Hardware

- Freenove ESP32-S3 CAM (N16R8) com OV5640
- Tela TFT ILI9341 2.8"
- 8 LEDs brancos acionados por um BC337
- 3 baterias 18650, carregador TP4056 e elevador MT3608 (5 V)

![Esquemático](docs/esquematico.png)

[Esquemático em PDF](docs/esquematico.pdf)

Na montagem final o gatilho ficou no GPIO39 e os LEDs no GPIO40 (o esquemático ainda mostra 38 e 39). O botão MODE não é usado.

## Como funciona

O ESP cria o Wi-Fi `MacroCam` (senha `macrocam123`). O notebook entra nele e roda um dos servidores:

- `servidor_treino.py` (porta 8001) salva as fotos em `fotos/dataset/<especie>/`
- `servidor_inspecao.py` (porta 8000) passa a foto pelo modelo e devolve a espécie pra tela

A pistola manda a foto pro servidor que estiver ligado, então rode só um por vez.

## Uso

```
cd servidor
pip install -r requirements.txt

python servidor_treino.py Ipe    # coleta: aperta = 1 foto, segura = 1 foto/s
python treinar.py                # gera o modelo.pt
python servidor_inspecao.py      # identifica
```

As páginas http://localhost:8001 e http://localhost:8000 mostram a última foto e o resultado. Vale juntar umas 50 fotos por espécie, de peças diferentes. Na primeira vez o treino precisa de internet pra baixar a rede pré-treinada.

## Firmware

Arduino IDE com a placa ESP32S3 Dev Module, PSRAM OPI, Flash 16MB e partição Huge APP. Bibliotecas: Adafruit ILI9341 e ArduinoJson 7.

O Monitor Serial (115200) mostra o que está acontecendo. Comandos: `f` tira foto, `s` mostra o status e `l` liga/desliga os LEDs.

`firmware/teste_gatilho_leds` testa só o gatilho e os LEDs.

## Problemas comuns

- Tela "PC nao respondeu": libere o Python no firewall do Windows (rede privada e pública).
- Tela "SEM PC": o notebook não está no Wi-Fi MacroCam ou nenhum servidor está rodando.
- Erro de DataLoader no Windows: `python treinar.py --workers 0`.
