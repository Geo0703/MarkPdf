from collections import OrderedDict
import threading
import time

# Limites conservadores para o plano gratuito do Render (RAM restrita)
MAX_ITENS_CACHE = 16
MAX_BYTES_CACHE = 45 * 1024 * 1024  # 45 MB no total
TTL_SEGUNDOS = 30 * 60  # 30 minutos


class CachePdfSessao:
    """
    Cache LRU em memória com TTL para armazenar os bytes dos PDFs originais já enviados
    pelo cliente, evitando re-upload de vários MB em Base64 a cada atualização do preview.
    Suporta descarte sob demanda (`remover`) para privacidade ativa (RF-08) e sessões MCP (RF-03).
    """

    def __init__(
        self,
        max_itens: int = MAX_ITENS_CACHE,
        max_bytes: int = MAX_BYTES_CACHE,
        ttl_segundos: int = TTL_SEGUNDOS,
    ) -> None:
        self._max_itens = max_itens
        self._max_bytes = max_bytes
        self._ttl_segundos = ttl_segundos
        self._itens: OrderedDict[str, tuple[bytes, float]] = OrderedDict()
        self._total_bytes = 0
        self._lock = threading.Lock()

    def _limpar_expirados(self, agora: float) -> None:
        expiradas = [
            chave for chave, (_, expira_em) in self._itens.items() if expira_em <= agora
        ]
        for chave in expiradas:
            dados, _ = self._itens.pop(chave)
            self._total_bytes -= len(dados)

    def obter(self, chave: str) -> bytes | None:
        """Retorna os bytes do PDF em cache e renova sua posição LRU, ou None se ausente/expirado."""
        if not chave:
            return None
        agora = time.monotonic()
        with self._lock:
            self._limpar_expirados(agora)
            entrada = self._itens.get(chave)
            if entrada is None:
                return None
            dados, _ = entrada
            # Renova TTL e move para o final (mais recentemente usado)
            self._itens[chave] = (dados, agora + self._ttl_segundos)
            self._itens.move_to_end(chave)
            return dados

    def salvar(self, chave: str, dados: bytes) -> None:
        """Armazena os bytes do PDF em cache respeitando limites de quantidade e memória."""
        if not chave or not dados or len(dados) > self._max_bytes:
            return
        agora = time.monotonic()
        with self._lock:
            self._limpar_expirados(agora)
            if chave in self._itens:
                antigos, _ = self._itens.pop(chave)
                self._total_bytes -= len(antigos)

            while (
                len(self._itens) >= self._max_itens
                or self._total_bytes + len(dados) > self._max_bytes
            ) and self._itens:
                _, (removidos, _) = self._itens.popitem(last=False)
                self._total_bytes -= len(removidos)

            self._itens[chave] = (dados, agora + self._ttl_segundos)
            self._total_bytes += len(dados)

    def remover(self, chave: str) -> bool:
        """
        Remove imediatamente uma entrada do cache LRU (RF-08 / RN-08.5).
        Retorna True se a chave existia e foi removida, ou False caso já estivesse ausente.
        """
        if not chave:
            return False
        with self._lock:
            entrada = self._itens.pop(chave, None)
            if entrada is None:
                return False
            dados, _ = entrada
            self._total_bytes = max(0, self._total_bytes - len(dados))
            return True


# Instância compartilhada pelo processo FastAPI
cache_pdf_sessao = CachePdfSessao()
