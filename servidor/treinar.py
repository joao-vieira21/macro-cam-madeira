"""
Treina o modelo com as fotos de fotos/dataset/<especie>/ e gera modelo.pt.

    python treinar.py
    python treinar.py --epocas 25
    python treinar.py --workers 0     # se o Windows reclamar do DataLoader

Na primeira vez o notebook precisa de internet pra baixar a rede pré-treinada.
Use fotos de várias peças por espécie (30 no mínimo, 80+ é melhor). Como fotos
da mesma peça podem cair no treino e na validação, o acerto real tende a ser
um pouco menor que o mostrado.
"""

import argparse
import random
import time
from pathlib import Path

import torch
import torch.nn as nn
from torch.utils.data import DataLoader, Dataset

from modelo_madeira import (TRANSFORMACAO_TREINO, abrir_reduzida, criar_rede,
                            recortes_em_grade)

RAIZ = Path(__file__).resolve().parent
PASTA_DATASET = RAIZ / "fotos" / "dataset"
ARQ_MODELO = RAIZ / "modelo.pt"
MIN_FOTOS = 5


class FotosMadeira(Dataset):
    """Cada foto entra `repeticoes` vezes por época, com recortes diferentes."""

    def __init__(self, itens, repeticoes=4):
        self.itens = itens
        self.repeticoes = repeticoes

    def __len__(self):
        return len(self.itens) * self.repeticoes

    def __getitem__(self, i):
        caminho, classe = self.itens[i % len(self.itens)]
        return TRANSFORMACAO_TREINO(abrir_reduzida(caminho)), classe


def montar_listas(validacao: float, semente: int):
    classes, treino, valid = [], [], []
    pastas = sorted((p for p in PASTA_DATASET.iterdir() if p.is_dir()), key=lambda p: p.name.lower())
    rng = random.Random(semente)
    for pasta in pastas:
        fotos = sorted(pasta.glob("*.jpg"))
        if len(fotos) < MIN_FOTOS:
            print(f"   (pulando {pasta.name}: so {len(fotos)} fotos)")
            continue
        idx = len(classes)
        classes.append(pasta.name)
        rng.shuffle(fotos)
        n_val = max(1, round(len(fotos) * validacao))
        valid += [(f, idx) for f in fotos[:n_val]]
        treino += [(f, idx) for f in fotos[n_val:]]
    return classes, treino, valid


@torch.no_grad()
def avaliar(rede, itens, n_classes, dispositivo):
    """Mesmo cálculo do servidor de inspeção: média dos recortes em grade."""
    rede.eval()
    confusao = torch.zeros(n_classes, n_classes, dtype=torch.long)
    for caminho, classe in itens:
        lote = recortes_em_grade(abrir_reduzida(caminho)).to(dispositivo)
        previsto = int(torch.softmax(rede(lote), dim=1).mean(dim=0).argmax())
        confusao[classe, previsto] += 1
    acerto = confusao.diag().sum().item() / max(1, confusao.sum().item())
    return acerto, confusao


def main():
    ap = argparse.ArgumentParser(description="Treina o modelo de madeira a partir de fotos/dataset/")
    ap.add_argument("--epocas", type=int, default=15)
    ap.add_argument("--lote", type=int, default=32)
    ap.add_argument("--lr", type=float, default=3e-4)
    ap.add_argument("--validacao", type=float, default=0.2, help="fração das fotos separada pra conferir")
    ap.add_argument("--workers", type=int, default=2, help="processos lendo fotos (0 se der erro no Windows)")
    ap.add_argument("--cpu", action="store_true")
    ap.add_argument("--semente", type=int, default=42)
    args = ap.parse_args()

    torch.manual_seed(args.semente)
    if not PASTA_DATASET.exists():
        raise SystemExit(f"Nao achei {PASTA_DATASET}. Colete fotos primeiro com o servidor_treino.py.")

    classes, treino, valid = montar_listas(args.validacao, args.semente)
    if len(classes) < 2:
        raise SystemExit("Preciso de pelo menos 2 especies com fotos suficientes pra treinar.")

    dispositivo = "cuda" if torch.cuda.is_available() and not args.cpu else "cpu"
    print("=" * 62)
    print(f"  {len(classes)} especies | {len(treino)} fotos de treino | {len(valid)} de validacao")
    print(f"  Rodando em: {dispositivo.upper()}")
    for i, c in enumerate(classes):
        n_t = sum(1 for _, k in treino if k == i)
        n_v = sum(1 for _, k in valid if k == i)
        print(f"   - {c:<25} {n_t:4d} treino  {n_v:3d} valid")
    print("=" * 62)

    carregador = DataLoader(FotosMadeira(treino), batch_size=args.lote, shuffle=True,
                            num_workers=args.workers, drop_last=len(treino) * 4 > args.lote)
    rede = criar_rede(len(classes), pretreinada=True).to(dispositivo)
    otimizador = torch.optim.AdamW(rede.parameters(), lr=args.lr, weight_decay=1e-4)
    agenda = torch.optim.lr_scheduler.CosineAnnealingLR(otimizador, T_max=args.epocas)
    perda_fn = nn.CrossEntropyLoss(label_smoothing=0.1)

    melhor = -1.0
    for epoca in range(1, args.epocas + 1):
        rede.train()
        t0, soma, n = time.time(), 0.0, 0
        for x, y in carregador:
            x, y = x.to(dispositivo), y.to(dispositivo)
            otimizador.zero_grad()
            perda = perda_fn(rede(x), y)
            perda.backward()
            otimizador.step()
            soma += perda.item() * len(y)
            n += len(y)
        agenda.step()

        acerto, confusao = avaliar(rede, valid, len(classes), dispositivo)
        marca = ""
        if acerto >= melhor:
            melhor = acerto
            torch.save({"classes": classes, "pesos": rede.state_dict(),
                        "info": {"acerto_validacao": acerto, "epoca": epoca,
                                 "fotos_treino": len(treino), "data": time.strftime("%Y-%m-%d %H:%M")}},
                       ARQ_MODELO)
            marca = "  <- salvo"
        print(f"epoca {epoca:2d}/{args.epocas}  perda {soma / max(n, 1):.3f}  "
              f"acerto validacao {acerto * 100:5.1f}%  ({time.time() - t0:.0f} s){marca}")

    print("\nMatriz de confusao da ultima epoca (linha = especie certa, coluna = o que o modelo disse):")
    largura = max(len(c) for c in classes)
    print(" " * (largura + 2) + " ".join(f"{i:>4d}" for i in range(len(classes))))
    for i, c in enumerate(classes):
        print(f"{c:<{largura}} {i:>1d} " + " ".join(f"{v:>4d}" for v in confusao[i].tolist()))
    print(f"\nMelhor acerto: {melhor * 100:.1f}%  ->  {ARQ_MODELO}")
    print("Se o servidor_inspecao.py estiver rodando, ele carrega o modelo novo na proxima foto.")


if __name__ == "__main__":
    main()
