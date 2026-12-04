"""
Rede e pré-processamento usados tanto no treino quanto na inspeção.
Os dois precisam tratar a foto do mesmo jeito, por isso ficam aqui.

A foto (1600x1200) é reduzida pra 448 px no lado menor e a rede vê recortes
de 224x224. No treino os recortes são aleatórios, com giros e espelhos (a
madeira não tem lado certo). Na inspeção é a média de recortes em grade.
Rede: MobileNetV3-Large pré-treinada no ImageNet.
"""

from pathlib import Path

import torch
import torch.nn as nn
from PIL import Image
from torchvision import models, transforms
import torchvision.transforms.functional as TF

LADO_MENOR = 448
RECORTE = 224
GRADE = (3, 2)     # recortes na inspeção (colunas x linhas)
MEDIA = [0.485, 0.456, 0.406]  # ImageNet
DESVIO = [0.229, 0.224, 0.225]


def criar_rede(num_classes: int, pretreinada: bool = True) -> nn.Module:
    pesos = None
    if pretreinada:
        try:
            pesos = models.MobileNet_V3_Large_Weights.IMAGENET1K_V2
            rede = models.mobilenet_v3_large(weights=pesos)
        except Exception as e:
            print(f"!! Nao consegui baixar os pesos pre-treinados ({e!r}).")
            print("!! Conecte o notebook na internet (NAO no Wi-Fi do ESP) e rode de novo.")
            print("!! Continuando SEM pre-treino; a precisao vai ser bem mais baixa.")
            rede = models.mobilenet_v3_large(weights=None)
    else:
        rede = models.mobilenet_v3_large(weights=None)
    entrada = rede.classifier[-1].in_features
    rede.classifier[-1] = nn.Linear(entrada, num_classes)
    return rede


def abrir_reduzida(caminho) -> Image.Image:
    img = Image.open(caminho)
    img.draft("RGB", (LADO_MENOR * 2, LADO_MENOR * 2))  # decodifica o JPEG já reduzido
    return TF.resize(img.convert("RGB"), LADO_MENOR, antialias=True)


class GiroDe90:
    def __call__(self, img):
        return img.rotate(90 * int(torch.randint(0, 4, (1,))), expand=True)


TRANSFORMACAO_TREINO = transforms.Compose([
    transforms.RandomCrop(RECORTE),
    GiroDe90(),
    transforms.RandomHorizontalFlip(),
    transforms.RandomVerticalFlip(),
    transforms.ColorJitter(brightness=0.15, contrast=0.15, saturation=0.10, hue=0.02),
    transforms.ToTensor(),
    transforms.Normalize(MEDIA, DESVIO),
])

_PARA_TENSOR = transforms.Compose([transforms.ToTensor(), transforms.Normalize(MEDIA, DESVIO)])


def recortes_em_grade(img: Image.Image) -> torch.Tensor:
    largura, altura = img.size
    nx, ny = GRADE
    if altura > largura:
        nx, ny = ny, nx
    xs = [round(i * (largura - RECORTE) / max(nx - 1, 1)) for i in range(nx)]
    ys = [round(j * (altura - RECORTE) / max(ny - 1, 1)) for j in range(ny)]
    pedacos = [_PARA_TENSOR(img.crop((x, y, x + RECORTE, y + RECORTE))) for y in ys for x in xs]
    return torch.stack(pedacos)


class Identificador:
    def __init__(self, arquivo: Path):
        pacote = torch.load(arquivo, map_location="cpu", weights_only=False)
        self.classes = pacote["classes"]
        self.rede = criar_rede(len(self.classes), pretreinada=False)
        self.rede.load_state_dict(pacote["pesos"])
        self.rede.eval()
        self.info = pacote.get("info", {})

    @torch.no_grad()
    def __call__(self, caminho_jpg) -> list:
        """[(classe, prob), ...] da mais provável pra menos."""
        lote = recortes_em_grade(abrir_reduzida(caminho_jpg))
        probs = torch.softmax(self.rede(lote), dim=1).mean(dim=0)
        ordem = torch.argsort(probs, descending=True)
        return [(self.classes[i], float(probs[i])) for i in ordem]
