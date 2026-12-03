"""Ponto de entrada único (código geral).

  python main.py modulos                      lista módulos disponíveis e ativos
  python main.py api                          sobe a API (http://127.0.0.1:8000/docs)
  python main.py <modulo> <comando> [opções]  roda um comando de um módulo
  python main.py <modulo>                     lista os comandos do módulo

Exemplos:
  python main.py dados_abertos recursos
  python main.py dados_abertos sincronizar --desde 2026-01
"""
import sys

from nucleo import config as configuracao
from nucleo import modulos as carregador


def criar_app():
    """Usado por `uvicorn main:criar_app --factory` e pelos testes."""
    from nucleo.aplicacao import criar_app as _criar
    cfg = configuracao.carregar()
    return _criar(cfg, carregador.carregar(cfg.modulos))


def principal(argv: list[str]) -> int:
    cfg = configuracao.carregar()
    if not argv or argv[0] in ("-h", "--help", "ajuda"):
        print(__doc__); return 0
    if argv[0] == "modulos":
        for nome in carregador.disponiveis():
            print(f"{'[ativo]' if nome in cfg.modulos else '[     ]'} {nome}")
        return 0
    if argv[0] == "api":
        import uvicorn
        uvicorn.run("main:criar_app", factory=True, host=cfg.host, port=cfg.porta)
        return 0
    nome = argv[0]
    if nome not in carregador.disponiveis():
        print(f"Módulo desconhecido: {nome}. Use: python main.py modulos"); return 2
    # Comandos podem rodar mesmo com o módulo desligado na API (ex.: sigrh).
    (m,) = carregador.carregar([nome])
    if len(argv) < 2 or argv[1] not in m.comandos:
        print(f"Comandos de {nome}: {', '.join(sorted(m.comandos)) or '(nenhum)'}"); return 0 if len(argv) < 2 else 2
    return m.comandos[argv[1]](cfg, argv[2:])


if __name__ == "__main__":
    sys.exit(principal(sys.argv[1:]))
