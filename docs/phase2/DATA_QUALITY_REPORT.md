# Qualidade dos dados — Fase 2

40 datasets catalogados: 12 preservados +28 novos; 32 pares diários, incluindo 20 criptoativos iniciais, ouro e FX. Os 32 hashes lógicos OHLCV/UTC foram verificados; hash lógico não é hash físico Parquet. Novos arquivos ZSTD imutáveis registram ambos, páginas brutas gzip com SHA256 e checkpoints para retomada. Último dia completo: 12/12/2026 UTC. Dados ausentes não são fabricados.

Flags do catálogo:

```json
[
  {
    "symbol": "BNBUSDT",
    "tf": "1h",
    "flags": [
      "OFF_GRID_TIMESTAMPS",
      "GAPS_PRESENT"
    ]
  },
  {
    "symbol": "BNBUSDT",
    "tf": "4h",
    "flags": [
      "GAPS_PRESENT"
    ]
  },
  {
    "symbol": "BTCUSDT",
    "tf": "1h",
    "flags": [
      "OFF_GRID_TIMESTAMPS",
      "GAPS_PRESENT"
    ]
  },
  {
    "symbol": "BTCUSDT",
    "tf": "4h",
    "flags": [
      "GAPS_PRESENT"
    ]
  },
  {
    "symbol": "ETHUSDT",
    "tf": "1h",
    "flags": [
      "OFF_GRID_TIMESTAMPS",
      "GAPS_PRESENT"
    ]
  },
  {
    "symbol": "ETHUSDT",
    "tf": "4h",
    "flags": [
      "GAPS_PRESENT"
    ]
  },
  {
    "symbol": "SOLUSDT",
    "tf": "1h",
    "flags": [
      "GAPS_PRESENT"
    ]
  },
  {
    "symbol": "USDCUSDT",
    "tf": "1d",
    "flags": [
      "GAPS_PRESENT"
    ]
  }
]
```

Candles iniciais observados NÃO certificam datas oficiais de listagem. Disponibilidade anterior à listagem permanece ausente. Universo selecionado sem deslistados: survivorship bias não eliminado. Sem corporate actions, vintages macro históricos, filtros históricos ou calendários de ações. Datasets com gaps não autorizam aprovação econômica. Microsegundos desde 2025 são normalizados pelo coletor; testes/validação de continuidade constam dos catálogos. Downloads1m/5m/15m/30m/1h ampliado/1w não foram concluídos. O cache tem limite de requests/concorrência e checkpoint, mas ainda não implementa quota global de armazenamento nem catálogo Data Vision incremental para todo o universo.
