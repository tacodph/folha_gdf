"""Regras implementadas, por código. Regra no catálogo e fora daqui ainda não roda."""
from .qualidade import Q01, Q02, Q03, Q04
from .situacao import D01, E01, E02, J01
from .teto import B01, B02, B03
from .variacao import H01, H02, I01, I02, L01, L02, L03

REGRAS = {r.codigo: r for r in (Q01(), Q02(), Q03(), Q04(), B01(), B02(), B03(),
                                 L01(), L02(), L03(), I01(), I02(), H01(), H02(), E01(), E02(), J01(), D01())}
